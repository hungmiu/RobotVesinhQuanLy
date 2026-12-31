"""Use case orchestration for freshness and alert delivery (UC 03.03–03.04)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from .domain import (
    Alert, AlertRule, DashboardSnapshot, Freshness, FreshnessCheck, FreshnessSource,
    Incident, IncidentAction, Receipt, Signal,
)
from .repository import OperationsRepository


class OperationsNotFoundError(LookupError):
    pass


class OperationsConflictError(ValueError):
    pass


class OperationsDependencyUnavailable(RuntimeError):
    pass


class WorkSummaryProvider(Protocol):
    def summarize(
        self, site_id: UUID, *, floor_id: UUID | None, day: date | None, shift_id: UUID | None,
        now: datetime,
    ) -> dict[str, int]: ...


class InventorySummaryProvider(Protocol):
    def count_low_stock(self, site_id: UUID) -> int: ...


class RobotSummaryProvider(Protocol):
    def count_faulty_robots(self, site_id: UUID, *, floor_id: UUID | None) -> int: ...


class IncidentAssigneeProvider(Protocol):
    def is_eligible_assignee(self, site_id: UUID, user_id: UUID, *, kind: str) -> bool: ...
    def is_valid_target(
        self, site_id: UUID, *, alert_id: UUID | None, order_id: UUID | None,
        placement_id: UUID | None,
    ) -> bool: ...


class OperationsService:
    def __init__(
        self, repository: OperationsRepository, *, work_summary: WorkSummaryProvider | None = None,
        inventory_summary: InventorySummaryProvider | None = None,
        robot_summary: RobotSummaryProvider | None = None,
        incident_assignees: IncidentAssigneeProvider | None = None,
    ) -> None:
        self.repository = repository
        self.work_summary = work_summary
        self.inventory_summary = inventory_summary
        self.robot_summary = robot_summary
        self.incident_assignees = incident_assignees

    def dashboard(
        self, site_id: UUID, *, now: datetime, floor_id: UUID | None, day: date | None,
        shift_id: UUID | None,
    ) -> DashboardSnapshot:
        providers = (self.work_summary, self.inventory_summary, self.robot_summary)
        if any(provider is None for provider in providers):
            raise OperationsDependencyUnavailable("chưa cấu hình đủ nguồn tiến độ, vật tư và trạng thái robot")
        work = self.work_summary.summarize(
            site_id, floor_id=floor_id, day=day, shift_id=shift_id, now=now,
        )
        low_stock = self.inventory_summary.count_low_stock(site_id)
        faulty_robots = self.robot_summary.count_faulty_robots(site_id, floor_id=floor_id)
        freshness = self.check_freshness(site_id, now=now)
        open_alerts = sum(alert.state in {"open", "acknowledged"} for alert in self.repository.list_alerts(site_id))
        return DashboardSnapshot(
            site_id, now, work, open_alerts, sum(row.state == "stale" for row in freshness),
            low_stock, faulty_robots,
        )

    def create_incident(
        self, site_id: UUID, *, code: str, kind: str, assignee_id: UUID, due_at: datetime,
        created_at: datetime, requires_confirmation: bool = False, alert_id: UUID | None = None,
        order_id: UUID | None = None, placement_id: UUID | None = None,
    ) -> Incident:
        self._aware(created_at, "thời điểm lập sự cố")
        self._aware(due_at, "hạn sự cố")
        self._required(code, "mã sự cố")
        self._required(kind, "loại sự cố")
        if due_at <= created_at:
            raise OperationsConflictError("hạn sự cố phải sau thời điểm lập")
        if self.incident_assignees is None:
            raise OperationsDependencyUnavailable("chưa cấu hình dịch vụ xác minh người được giao sự cố")
        if not self.incident_assignees.is_eligible_assignee(site_id, assignee_id, kind=kind):
            raise OperationsConflictError("người được giao không đủ điều kiện tại cơ sở")
        if any((alert_id, order_id, placement_id)) and not self.incident_assignees.is_valid_target(
            site_id, alert_id=alert_id, order_id=order_id, placement_id=placement_id,
        ):
            raise OperationsConflictError("tài nguyên liên kết không thuộc cơ sở")
        if any(row.site_id == site_id and row.code == code for row in self.repository.list_incidents(site_id)):
            raise OperationsConflictError("mã sự cố đã tồn tại tại cơ sở")
        incident = Incident(
            uuid4(), site_id, code, kind, assignee_id, due_at, alert_id=alert_id, order_id=order_id,
            placement_id=placement_id, requires_confirmation=requires_confirmation,
        )
        self.repository.put_incident(incident)
        return incident

    def record_incident_action(
        self, site_id: UUID, incident_id: UUID, *, actor_id: UUID, action: str, note: str,
        at: datetime, file_id: UUID | None = None,
    ) -> IncidentAction:
        self._aware(at, "thời điểm xử lý")
        self._required(action, "thao tác")
        self._required(note, "ghi chú")
        incident = self._incident(site_id, incident_id)
        if incident.state == "closed":
            raise OperationsConflictError("sự cố đã đóng")
        if actor_id != incident.assignee_id:
            raise OperationsConflictError("chỉ người được giao mới được ghi xử lý sự cố")
        record = IncidentAction(uuid4(), site_id, incident_id, actor_id, at, action, note, file_id)
        self.repository.add_incident_action(record)
        if action == "resolved":
            self.repository.put_incident(replace(incident, state="resolved"))
        return record

    def confirm_incident(self, site_id: UUID, incident_id: UUID, *, confirmer_id: UUID, at: datetime) -> Incident:
        self._aware(at, "thời điểm xác nhận")
        incident = self._incident(site_id, incident_id)
        if incident.assignee_id == confirmer_id:
            raise OperationsConflictError("người xử lý không được xác nhận kết quả sự cố của mình")
        if incident.state != "resolved":
            raise OperationsConflictError("sự cố chưa được xử lý để xác nhận")
        if incident.confirmed_by_id is not None:
            raise OperationsConflictError("sự cố đã được xác nhận")
        updated = replace(incident, state="confirmed", confirmed_by_id=confirmer_id, confirmed_at=at)
        self.repository.put_incident(updated)
        return updated

    def close_incident(self, site_id: UUID, incident_id: UUID, *, actor_id: UUID, at: datetime) -> Incident:
        self._aware(at, "thời điểm đóng sự cố")
        incident = self._incident(site_id, incident_id)
        if incident.assignee_id == actor_id:
            raise OperationsConflictError("người xử lý không được tự đóng sự cố của mình")
        if incident.state == "closed":
            raise OperationsConflictError("sự cố đã đóng")
        if incident.requires_confirmation and incident.confirmed_by_id is None:
            raise OperationsConflictError("sự cố chưa được xác nhận độc lập")
        if not incident.requires_confirmation and incident.state != "resolved":
            raise OperationsConflictError("sự cố chưa được ghi nhận xử lý")
        updated = replace(incident, state="closed", closed_by_id=actor_id, closed_at=at)
        self.repository.put_incident(updated)
        return updated

    def list_incidents(self, site_id: UUID) -> list[Incident]:
        return self.repository.list_incidents(site_id)

    def check_freshness(self, site_id: UUID, *, now: datetime) -> list[Freshness]:
        self._aware(now, "thời điểm kiểm tra")
        results: list[Freshness] = []
        for source in self.repository.list_fresh_sources(site_id):
            state = self._freshness_state(source, now)
            check = FreshnessCheck(
                uuid4(), site_id, source.id, now, source.last_measured_at, state,
            )
            self.repository.add_fresh_check(check)
            results.append(Freshness(
                source.id, source.code, source.name, state, now, source.last_measured_at,
                source.last_received_at, source.last_finalized_at,
            ))
            # A stale source creates a normal alert signal. A source with no received
            # record remains explicitly "missing" and does not imply robot state.
            if state == "stale" and source.alert_rule_id is not None:
                self.publish_signal(
                    site_id, source.alert_rule_id,
                    event_key=f"freshness:{source.id}:{now.isoformat()}",
                    fingerprint=f"freshness:{source.id}",
                    summary=f"Nguồn {source.code} đã quá hạn cập nhật",
                    at=now, source_id=source.id,
                )
        return results

    def receive_source_data(
        self, site_id: UUID, source_id: UUID, *, measured_at: datetime, received_at: datetime,
        finalized_at: datetime | None = None,
    ) -> FreshnessSource:
        self._aware(measured_at, "thời điểm đo")
        self._aware(received_at, "thời điểm nhận")
        if finalized_at is not None:
            self._aware(finalized_at, "thời điểm chốt")
        if measured_at > received_at:
            raise OperationsConflictError("thời điểm đo không thể sau thời điểm nhận")
        source = self._source(site_id, source_id)
        if source.last_measured_at is not None and measured_at <= source.last_measured_at:
            return source
        updated = replace(
            source, last_measured_at=measured_at, last_received_at=received_at,
            last_finalized_at=finalized_at,
        )
        self.repository.put_fresh_source(updated)
        return updated

    def publish_signal(
        self, site_id: UUID, rule_id: UUID, *, event_key: str, fingerprint: str,
        summary: str, at: datetime, source_id: UUID | None = None,
    ) -> Alert:
        self._aware(at, "thời điểm cảnh báo")
        self._required(event_key, "khóa sự kiện")
        self._required(fingerprint, "khóa gom cảnh báo")
        self._required(summary, "nội dung cảnh báo")
        if len(event_key) > 200 or len(fingerprint) > 200 or len(summary) > 1000:
            raise OperationsConflictError("thông tin cảnh báo vượt giới hạn")
        with self.repository.transaction():
            prior_signal = self.repository.find_signal_by_event_key(site_id, event_key)
            if prior_signal is not None:
                prior_alert = self.repository.get_alert(site_id, prior_signal.alert_id)
                if prior_alert is None:
                    raise OperationsConflictError("sổ cảnh báo thiếu bản ghi liên kết")
                return prior_alert
            rule = self._rule(site_id, rule_id)
            if not rule.enabled:
                raise OperationsConflictError("quy tắc cảnh báo đang tắt")
            alert = self.repository.find_open_alert(site_id, rule.id, fingerprint)
            if alert is None:
                alert = Alert(
                    uuid4(), site_id, rule.id, fingerprint, at, at, 1, "open",
                    at + timedelta(seconds=rule.ack_seconds),
                )
                self.repository.put_alert(alert)
                for recipient_id in rule.recipients:
                    self.repository.put_receipt(Receipt(uuid4(), site_id, alert.id, recipient_id))
            else:
                alert = replace(alert, last_at=max(alert.last_at, at), count=alert.count + 1)
                self.repository.put_alert(alert)
            self.repository.put_signal(Signal(uuid4(), site_id, alert.id, event_key, at, source_id, summary))
            return alert

    def list_alerts(self, site_id: UUID) -> list[Alert]:
        return self.repository.list_alerts(site_id)

    def acknowledge_alert(self, site_id: UUID, alert_id: UUID, user_id: UUID, *, now: datetime) -> Alert:
        self._aware(now, "thời điểm nhận cảnh báo")
        with self.repository.transaction():
            alert = self._alert(site_id, alert_id)
            receipt = self.repository.get_receipt(site_id, alert_id, user_id)
            if receipt is None:
                raise OperationsConflictError("người nhận không thuộc danh sách cảnh báo")
            if alert.state == "acknowledged":
                if alert.owner_id != user_id:
                    raise OperationsConflictError("cảnh báo đã được người khác nhận")
                return alert
            if alert.state != "open":
                raise OperationsConflictError("cảnh báo không còn mở")
            updated = replace(alert, state="acknowledged", owner_id=user_id)
            self.repository.put_alert(updated)
            self.repository.put_receipt(replace(receipt, state="received", received_at=now))
            return updated

    @staticmethod
    def _freshness_state(source: FreshnessSource, now: datetime) -> str:
        if source.last_received_at is None:
            return "missing"
        if now - source.last_received_at > timedelta(seconds=source.threshold_seconds):
            return "stale"
        return "fresh"

    def _source(self, site_id: UUID, source_id: UUID) -> FreshnessSource:
        value = self.repository.get_fresh_source(site_id, source_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy nguồn dữ liệu tại cơ sở")
        return value

    def _rule(self, site_id: UUID, rule_id: UUID) -> AlertRule:
        value = self.repository.get_rule(site_id, rule_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy quy tắc cảnh báo tại cơ sở")
        return value

    def _alert(self, site_id: UUID, alert_id: UUID) -> Alert:
        value = self.repository.get_alert(site_id, alert_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy cảnh báo tại cơ sở")
        return value

    def _incident(self, site_id: UUID, incident_id: UUID) -> Incident:
        value = self.repository.get_incident(site_id, incident_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy sự cố tại cơ sở")
        return value

    @staticmethod
    def _aware(value: datetime, name: str) -> None:
        if value.utcoffset() is None:
            raise OperationsConflictError(f"{name} phải có múi giờ")

    @staticmethod
    def _required(value: str, name: str) -> None:
        if not value.strip():
            raise OperationsConflictError(f"{name} không được để trống")

