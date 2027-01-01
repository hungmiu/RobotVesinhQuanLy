"""Use case orchestration for freshness and alert delivery (UC 03.03–03.04)."""

from __future__ import annotations

import csv
from io import StringIO
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Protocol
from uuid import UUID, uuid4

from .domain import (
    Alert, AlertRule, CrossSiteSiteSummary, DashboardSnapshot, EmployeeDetail, FloorMap, IncidentKind,
    FloorMapSource, Freshness, FreshnessCheck, FreshnessSource, Incident, IncidentAction,
    Receipt, ReportExport, ReportJob, RobotDetail, Signal, StaffLocation, ZoneMap,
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


class ResourcesReadProvider(Protocol):
    def get_position(self, site_id: UUID, employee_id: UUID, *, now: datetime) -> object | None: ...
    def list_bindings(self, site_id: UUID) -> list[object]: ...
    def list_assignments(self, site_id: UUID) -> list[object]: ...
    def list_shifts(self, site_id: UUID) -> list[object]: ...
    def list_employees(self, org_id: UUID) -> list[object]: ...
    def list_robots(self, site_id: UUID) -> list[object]: ...
    def list_placements(self, site_id: UUID) -> list[object]: ...
    def robot_availability(self, site_id: UUID, robot_id: UUID) -> object: ...


class FloorMapReadProvider(Protocol):
    def get_floor_map(self, site_id: UUID, floor_id: UUID, *, at: datetime) -> FloorMapSource | None: ...


class ReportDataProvider(Protocol):
    def build_report(
        self, site_id: UUID, *, from_day: date, to_day: date,
        as_of: datetime, scope: tuple[str, UUID] | None,
    ) -> tuple[dict[str, int | float | None], dict[str, int | float | None], dict[str, str]]: ...


class OperationsService:
    def __init__(
        self, repository: OperationsRepository, *, work_summary: WorkSummaryProvider | None = None,
        inventory_summary: InventorySummaryProvider | None = None,
        robot_summary: RobotSummaryProvider | None = None,
        incident_assignees: IncidentAssigneeProvider | None = None,
        resources: ResourcesReadProvider | None = None,
        maps: FloorMapReadProvider | None = None,
        report_data: ReportDataProvider | None = None,
        future_time_tolerance: timedelta = timedelta(seconds=30),
    ) -> None:
        if future_time_tolerance < timedelta(0):
            raise ValueError("dung sai thời gian tương lai không được âm")
        self.repository = repository
        self.work_summary = work_summary
        self.inventory_summary = inventory_summary
        self.robot_summary = robot_summary
        self.incident_assignees = incident_assignees
        self.resources = resources
        self.maps = maps
        self.report_data = report_data
        self.future_time_tolerance = future_time_tolerance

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
        created_at: datetime, alert_id: UUID | None = None,
        order_id: UUID | None = None, placement_id: UUID | None = None,
    ) -> Incident:
        self._aware(created_at, "thời điểm lập sự cố")
        self._aware(due_at, "hạn sự cố")
        self._required(code, "mã sự cố")
        self._required(kind, "loại sự cố")
        try:
            normalized_kind = IncidentKind(kind).value
        except ValueError as exc:
            raise OperationsConflictError("loại sự cố không thuộc danh mục") from exc
        if due_at <= created_at:
            raise OperationsConflictError("hạn sự cố phải sau thời điểm lập")
        if self.incident_assignees is None:
            raise OperationsDependencyUnavailable("chưa cấu hình dịch vụ xác minh người được giao sự cố")
        if not self.incident_assignees.is_eligible_assignee(site_id, assignee_id, kind=normalized_kind):
            raise OperationsConflictError("người được giao không đủ điều kiện tại cơ sở")
        if any((alert_id, order_id, placement_id)) and not self.incident_assignees.is_valid_target(
            site_id, alert_id=alert_id, order_id=order_id, placement_id=placement_id,
        ):
            raise OperationsConflictError("tài nguyên liên kết không thuộc cơ sở")
        incident = Incident(
            uuid4(), site_id, code, normalized_kind, assignee_id, due_at,
            alert_id=alert_id, order_id=order_id, placement_id=placement_id,
            requires_confirmation=normalized_kind in {IncidentKind.CLEANING, IncidentKind.HYGIENE},
        )
        with self.repository.transaction():
            if any(row.site_id == site_id and row.code == code for row in self.repository.list_incidents(site_id)):
                raise OperationsConflictError("mã sự cố đã tồn tại tại cơ sở")
            self.repository.put_incident(incident)
        return incident

    def record_incident_action(
        self, site_id: UUID, incident_id: UUID, *, actor_id: UUID, action: str, note: str,
        at: datetime, file_id: UUID | None = None,
    ) -> IncidentAction:
        self._aware(at, "thời điểm xử lý")
        self._required(action, "thao tác")
        self._required(note, "ghi chú")
        with self.repository.transaction():
            incident = self.repository.get_incident_for_update(site_id, incident_id)
            if incident is None:
                raise OperationsNotFoundError("không tìm thấy sự cố tại cơ sở")
            if incident.state == "closed":
                raise OperationsConflictError("sự cố đã đóng")
            if action == "resolved" and incident.state != "assigned":
                raise OperationsConflictError("chỉ sự cố ở trạng thái assigned mới được ghi nhận đã xử lý")
            if actor_id != incident.assignee_id:
                raise OperationsConflictError("chỉ người được giao mới được ghi xử lý sự cố")
            record = IncidentAction(uuid4(), site_id, incident_id, actor_id, at, action, note, file_id)
            self.repository.add_incident_action(record)
            if action == "resolved":
                self.repository.put_incident(replace(incident, state="resolved"))
        return record

    def confirm_incident(self, site_id: UUID, incident_id: UUID, *, confirmer_id: UUID, at: datetime) -> Incident:
        self._aware(at, "thời điểm xác nhận")
        with self.repository.transaction():
            incident = self.repository.get_incident_for_update(site_id, incident_id)
            if incident is None:
                raise OperationsNotFoundError("không tìm thấy sự cố tại cơ sở")
            if not incident.requires_confirmation:
                raise OperationsConflictError("loại sự cố này không yêu cầu xác nhận")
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
        with self.repository.transaction():
            incident = self.repository.get_incident_for_update(site_id, incident_id)
            if incident is None:
                raise OperationsNotFoundError("không tìm thấy sự cố tại cơ sở")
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

    def employee_location(self, site_id: UUID, employee_id: UUID, *, now: datetime) -> StaffLocation | None:
        self._aware(now, "thời điểm tra cứu")
        resources = self._resources()
        position = resources.get_position(site_id, employee_id, now=now)
        if position is None or position.site_id != site_id or position.employee_id != employee_id:
            return None
        if position.expires_at <= now or position.measured_at > now:
            return None
        binding = next((row for row in resources.list_bindings(site_id) if row.id == position.binding_id), None)
        if binding is None or binding.site_id != site_id or binding.employee_id != employee_id:
            return None
        if binding.state != "active" or not (binding.start_at <= now < binding.end_at):
            return None
        shifts = resources.list_shifts(site_id)
        shift = next((row for row in shifts if row.id == binding.shift_id and row.site_id == site_id), None)
        if shift is None or not (shift.start_at <= now < shift.end_at):
            return None
        assignment = next((row for row in resources.list_assignments(site_id)
                           if row.employee_id == employee_id and row.shift_id == binding.shift_id
                           and row.state == "assigned" and row.start_at <= now < row.end_at), None)
        if assignment is None:
            return None
        zone_id = position.zone_id if position.calibrated and position.precision == "zone" else None
        return StaffLocation(site_id, employee_id, position.floor_id, zone_id, position.measured_at, position.expires_at)

    def employee_detail(
        self, site_id: UUID, org_id: UUID | None, employee_id: UUID, *, now: datetime,
    ) -> EmployeeDetail:
        if org_id is None:
            raise OperationsDependencyUnavailable("chưa cấu hình ngữ cảnh tổ chức")
        resources = self._resources()
        employee = next((row for row in resources.list_employees(org_id) if row.id == employee_id), None)
        if employee is None:
            raise OperationsNotFoundError("không tìm thấy nhân viên")
        active_assignment = any(
            row.employee_id == employee_id and row.state == "assigned" and row.start_at <= now < row.end_at
            and any(shift.id == row.shift_id and shift.site_id == site_id and shift.start_at <= now < shift.end_at
                    for shift in resources.list_shifts(site_id))
            for row in resources.list_assignments(site_id)
        )
        if not active_assignment:
            raise OperationsNotFoundError("nhân viên không có phân công đang hiệu lực tại cơ sở")
        return EmployeeDetail(site_id, employee.id, employee.code, employee.name, employee.state)

    def robot_detail(self, site_id: UUID, robot_id: UUID) -> RobotDetail:
        resources = self._resources()
        robot = next((row for row in resources.list_robots(site_id) if row.id == robot_id), None)
        placement = next((row for row in resources.list_placements(site_id)
                          if row.robot_id == robot_id and row.removed_at is None), None)
        if robot is None or placement is None:
            raise OperationsNotFoundError("không tìm thấy robot đang bố trí tại cơ sở")
        availability = resources.robot_availability(site_id, robot_id)
        return RobotDetail(
            site_id, robot_id, placement.id, placement.local_code, availability.state,
            availability.available, availability.blocked_reason,
        )

    def floor_map(self, site_id: UUID, floor_id: UUID, *, at: datetime) -> FloorMap:
        self._aware(at, "thời điểm xem sơ đồ")
        maps = self.maps
        if maps is None:
            raise OperationsDependencyUnavailable("chưa cấu hình dịch vụ sơ đồ cơ sở")
        source = maps.get_floor_map(site_id, floor_id, at=at)
        if source is None or source.site_id != site_id or source.floor_id != floor_id:
            raise OperationsNotFoundError("không tìm thấy sơ đồ tầng tại cơ sở")
        zones = tuple(ZoneMap(
            row.zone_id, row.name, row.state, row.polygon if source.calibrated else None,
        ) for row in source.zones)
        reason = (
            "Chưa có vị trí robot đã kiểm chứng để đặt lên sơ đồ."
            if source.calibrated else "Sơ đồ chưa hiệu chuẩn; chỉ hiển thị tầng và vùng."
        )
        return FloorMap(site_id, floor_id, source.revision, source.calibrated, zones, False, reason)

    def create_report(
        self, site_id: UUID, creator_id: UUID, *, from_day: date, to_day: date,
        as_of: datetime, scope: tuple[str, UUID] | None = None,
    ) -> ReportJob:
        self._aware(as_of, "mốc chốt báo cáo")
        if to_day < from_day:
            raise OperationsConflictError("ngày kết thúc báo cáo phải sau ngày bắt đầu")
        if scope is not None and scope[0] not in {"floor", "zone", "robot"}:
            raise OperationsConflictError("loại phạm vi báo cáo không được hỗ trợ")
        if self.report_data is None:
            raise OperationsDependencyUnavailable("chưa cấu hình dịch vụ nguồn số liệu báo cáo")
        actual, comparison, units = self.report_data.build_report(
            site_id, from_day=from_day, to_day=to_day, as_of=as_of, scope=scope,
        )
        metrics = set(actual)
        if not metrics or set(comparison) != metrics or not metrics.issubset(units):
            raise OperationsDependencyUnavailable(
                "dịch vụ nguồn báo cáo trả thiếu chỉ tiêu, đối chiếu hoặc đơn vị",
            )
        differences = {
            metric: (None if actual.get(metric) is None or comparison.get(metric) is None
                     else actual[metric] - comparison[metric])
            for metric in actual.keys() | comparison.keys()
        }
        job = ReportJob(
            uuid4(), site_id, creator_id, from_day, to_day, as_of,
            scope[0] if scope else None, scope[1] if scope else None,
            dict(actual), dict(comparison), differences, dict(units),
        )
        self.repository.put_report(job)
        return job

    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob:
        value = self.repository.get_report(site_id, report_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy báo cáo tại cơ sở")
        return value

    def export_report(
        self, site_id: UUID, report_id: UUID, requester_id: UUID, *, at: datetime,
        format: str = "csv",
    ) -> ReportExport:
        self._aware(at, "thời điểm xuất báo cáo")
        if format != "csv":
            raise OperationsConflictError("hiện chỉ hỗ trợ xuất CSV")
        job = self.get_report(site_id, report_id)
        output = StringIO(newline="")
        writer = csv.writer(output, lineterminator="\r\n")
        writer.writerow(("site_id", self._csv_safe(job.site_id)))
        writer.writerow(("from_day", self._csv_safe(job.from_day)))
        writer.writerow(("to_day", self._csv_safe(job.to_day)))
        writer.writerow(("as_of", self._csv_safe(job.as_of.isoformat())))
        writer.writerow(("scope", self._csv_safe(
            f"{job.scope_kind}:{job.scope_id}" if job.scope_kind and job.scope_id else "site",
        )))
        writer.writerow(())
        writer.writerow(("metric", "actual", "comparison", "difference", "unit"))
        for metric in sorted(job.actual.keys() | job.comparison.keys()):
            writer.writerow(tuple(self._csv_safe(value) for value in (
                metric, job.actual.get(metric), job.comparison.get(metric), job.differences.get(metric),
                job.units.get(metric, ""),
            )))
        record = ReportExport(uuid4(), report_id, requester_id, format, at, output.getvalue())
        self.repository.add_report_export(site_id, record)
        return record

    def get_report_export(self, site_id: UUID, export_id: UUID) -> ReportExport:
        value = self.repository.get_report_export(site_id, export_id)
        if value is None:
            raise OperationsNotFoundError("không tìm thấy tệp xuất tại cơ sở")
        return value

    def multisite_overview(self, site_ids: tuple[UUID, ...], *, now: datetime) -> list[CrossSiteSiteSummary]:
        self._aware(now, "mốc chốt liên cơ sở")
        if any(provider is None for provider in (self.work_summary, self.inventory_summary, self.robot_summary)):
            raise OperationsDependencyUnavailable("chưa cấu hình đủ nguồn giám sát liên cơ sở")
        result: list[CrossSiteSiteSummary] = []
        for site_id in dict.fromkeys(site_ids):
            missing: list[str] = []
            due = low_stock = faulty_robots = None
            try:
                ticket_counts = self.work_summary.summarize(
                    site_id, floor_id=None, day=None, shift_id=None, now=now,
                )
                due = ticket_counts.get("due", 0)
            except (OperationsDependencyUnavailable, TimeoutError, ConnectionError):
                missing.append("orders")
            try:
                low_stock = self.inventory_summary.count_low_stock(site_id)
            except (OperationsDependencyUnavailable, TimeoutError, ConnectionError):
                missing.append("inventory")
            try:
                faulty_robots = self.robot_summary.count_faulty_robots(site_id, floor_id=None)
            except (OperationsDependencyUnavailable, TimeoutError, ConnectionError):
                missing.append("robots")
            freshness = self.check_freshness(site_id, now=now)
            stale_sources = sum(row.state == "stale" for row in freshness)
            if not freshness or any(row.state == "missing" for row in freshness):
                missing.append("freshness")
            alerts = self.repository.list_alerts(site_id)
            result.append(CrossSiteSiteSummary(
                site_id, now, due, sum(alert.state in {"open", "acknowledged"} for alert in alerts),
                stale_sources, low_stock, faulty_robots, tuple(missing),
            ))
        return result

    def check_freshness(self, site_id: UUID, *, now: datetime) -> list[Freshness]:
        self._aware(now, "thời điểm kiểm tra")
        results: list[Freshness] = []
        for source in self.repository.list_fresh_sources(site_id):
            state = self._freshness_state(source, now)
            suppression_reason = self._freshness_alert_suppression(source, state)
            results.append(Freshness(
                source.id, source.code, source.name, state, now, source.last_measured_at,
                source.last_received_at, source.last_finalized_at,
                alert_suppressed=suppression_reason is not None,
                alert_suppression_reason=suppression_reason,
            ))
        return results

    def record_freshness_checks(self, site_id: UUID, *, now: datetime) -> list[Freshness]:
        """Persist one check per source and emit idempotent signals for stale events.

        This write path is intended for a scheduled worker. API reads use
        ``check_freshness`` so polling cannot create audit rows or alert signals.
        """
        recorded: list[Freshness] = []
        with self.repository.transaction():
            rows = self.check_freshness(site_id, now=now)
            sources = {source.id: source for source in self.repository.list_fresh_sources(site_id)}
            for row in rows:
                source = sources[row.source_id]
                suppression_reason = row.alert_suppression_reason
                if row.state == "stale" and source.alert_rule_id is not None and suppression_reason is None:
                    try:
                        self.publish_signal(
                            site_id, source.alert_rule_id,
                            event_key=f"freshness:{source.id}:{source.last_received_at.isoformat()}",
                            fingerprint=f"freshness:{source.id}",
                            summary=f"Nguồn {source.code} đã quá hạn cập nhật",
                            at=now, source_id=source.id,
                        )
                    except OperationsNotFoundError:
                        suppression_reason = "missing_rule"
                    except OperationsConflictError as exc:
                        if "đang tắt" not in str(exc):
                            raise
                        suppression_reason = "disabled_rule"
                check = FreshnessCheck(
                    uuid4(), site_id, source.id, now, source.last_measured_at, row.state,
                    alert_suppressed=suppression_reason is not None,
                    suppression_reason=suppression_reason,
                )
                self.repository.add_fresh_check(check)
                recorded.append(replace(
                    row, alert_suppressed=suppression_reason is not None,
                    alert_suppression_reason=suppression_reason,
                ))
        return recorded

    def receive_source_data(
        self, site_id: UUID, source_id: UUID, *, measured_at: datetime, received_at: datetime,
        finalized_at: datetime | None = None, now: datetime | None = None,
    ) -> FreshnessSource:
        self._aware(measured_at, "thời điểm đo")
        self._aware(received_at, "thời điểm nhận")
        if finalized_at is not None:
            self._aware(finalized_at, "thời điểm chốt")
        processing_at = now or datetime.now(timezone.utc)
        self._aware(processing_at, "thời điểm tiếp nhận")
        latest_accepted = processing_at + self.future_time_tolerance
        if measured_at > latest_accepted or received_at > latest_accepted or (
            finalized_at is not None and finalized_at > latest_accepted
        ):
            raise OperationsConflictError("mốc dữ liệu vượt dung sai thời gian tương lai")
        if measured_at > received_at:
            raise OperationsConflictError("thời điểm đo không thể sau thời điểm nhận")
        with self.repository.transaction():
            source = self.repository.get_fresh_source_for_update(site_id, source_id)
            if source is None:
                raise OperationsNotFoundError("không tìm thấy nguồn dữ liệu tại cơ sở")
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
            self.repository.lock_signal_event(site_id, event_key)
            prior_signal = self.repository.find_signal_by_event_key(site_id, event_key)
            if prior_signal is not None:
                prior_alert = self.repository.get_alert(site_id, prior_signal.alert_id)
                if prior_alert is None:
                    raise OperationsConflictError("sổ cảnh báo thiếu bản ghi liên kết")
                return prior_alert
            rule = self._rule(site_id, rule_id)
            if not rule.enabled:
                raise OperationsConflictError("quy tắc cảnh báo đang tắt")
            alert = self.repository.find_open_alert_for_update(site_id, rule.id, fingerprint)
            if alert is None:
                alert = Alert(
                    uuid4(), site_id, rule.id, fingerprint, at, at, 1, "open",
                    at + timedelta(seconds=rule.ack_seconds),
                )
                self.repository.put_alert(alert)
                for recipient_id in sorted(rule.recipients, key=str):
                    self.repository.put_receipt(Receipt(uuid4(), site_id, alert.id, recipient_id))
            else:
                alert = replace(alert, last_at=max(alert.last_at, at), count=alert.count + 1)
                self.repository.put_alert(alert)
            self.repository.put_signal(Signal(uuid4(), site_id, alert.id, event_key, at, source_id, summary))
            return alert

    def list_alerts(self, site_id: UUID) -> list[Alert]:
        return self.repository.list_alerts(site_id)

    def list_alerts_for_user(self, site_id: UUID, user_id: UUID) -> list[Alert]:
        return [alert for alert in self.repository.list_alerts(site_id)
                if self.repository.get_receipt(site_id, alert.id, user_id) is not None]

    def acknowledge_alert(self, site_id: UUID, alert_id: UUID, user_id: UUID, *, now: datetime) -> Alert:
        self._aware(now, "thời điểm nhận cảnh báo")
        with self.repository.transaction():
            alert = self.repository.get_alert_for_update(site_id, alert_id)
            if alert is None:
                raise OperationsNotFoundError("không tìm thấy cảnh báo tại cơ sở")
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
        if now - source.last_received_at > timedelta(seconds=source.period_s + source.grace_s):
            return "stale"
        return "fresh"

    def _freshness_alert_suppression(self, source: FreshnessSource, state: str) -> str | None:
        if state != "stale" or source.alert_rule_id is None:
            return None
        rule = self.repository.get_rule(source.site_id, source.alert_rule_id)
        if rule is None:
            return "missing_rule"
        if not rule.enabled:
            return "disabled_rule"
        return None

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

    def _resources(self) -> ResourcesReadProvider:
        if self.resources is None:
            raise OperationsDependencyUnavailable("chưa cấu hình dịch vụ nguồn lực P02")
        return self.resources

    @staticmethod
    def _aware(value: datetime, name: str) -> None:
        if value.utcoffset() is None:
            raise OperationsConflictError(f"{name} phải có múi giờ")

    @staticmethod
    def _required(value: str, name: str) -> None:
        if not value.strip():
            raise OperationsConflictError(f"{name} không được để trống")

    @staticmethod
    def _csv_safe(value: object) -> str:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        raw = "—" if value is None else str(value)
        if raw.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + raw
        index = 0
        while index < len(raw):
            codepoint = ord(raw[index])
            if codepoint < 32 or 127 <= codepoint <= 159 or codepoint == 160:
                index += 1
                continue
            break
        if index < len(raw) and raw[index] in "=+-@":
            return "'" + raw
        return raw

