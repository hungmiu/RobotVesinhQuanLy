"""Use case orchestration for freshness and alert delivery (UC 03.03–03.04)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from .domain import Alert, AlertRule, Freshness, FreshnessCheck, FreshnessSource, Receipt, Signal
from .repository import OperationsRepository


class OperationsNotFoundError(LookupError):
    pass


class OperationsConflictError(ValueError):
    pass


class OperationsService:
    def __init__(self, repository: OperationsRepository) -> None:
        self.repository = repository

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

    @staticmethod
    def _aware(value: datetime, name: str) -> None:
        if value.utcoffset() is None:
            raise OperationsConflictError(f"{name} phải có múi giờ")

    @staticmethod
    def _required(value: str, name: str) -> None:
        if not value.strip():
            raise OperationsConflictError(f"{name} không được để trống")

