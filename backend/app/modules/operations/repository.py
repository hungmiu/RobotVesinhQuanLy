"""Operations repository contract and in-memory adapter for tests."""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from copy import deepcopy
from threading import RLock
from typing import Protocol
from uuid import UUID

from .domain import (
    Alert, AlertRule, FreshnessCheck, FreshnessSource, Incident, IncidentAction,
    Receipt, ReportExport, ReportJob, Signal,
)


class OperationsRepository(Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def list_fresh_sources(self, site_id: UUID) -> list[FreshnessSource]: ...
    def get_fresh_source(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None: ...
    def get_fresh_source_for_update(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None: ...
    def put_fresh_source(self, source: FreshnessSource) -> None: ...
    def add_fresh_check(self, check: FreshnessCheck) -> None: ...
    def list_fresh_checks(self, site_id: UUID) -> list[FreshnessCheck]: ...
    def get_rule(self, site_id: UUID, rule_id: UUID) -> AlertRule | None: ...
    def put_rule(self, rule: AlertRule) -> None: ...
    def find_signal_by_event_key(self, site_id: UUID, event_key: str) -> Signal | None: ...
    def lock_signal_event(self, site_id: UUID, event_key: str) -> None: ...
    def find_open_alert(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None: ...
    def find_open_alert_for_update(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None: ...
    def get_alert(self, site_id: UUID, alert_id: UUID) -> Alert | None: ...
    def get_alert_for_update(self, site_id: UUID, alert_id: UUID) -> Alert | None: ...
    def list_alerts(self, site_id: UUID) -> list[Alert]: ...
    def put_alert(self, alert: Alert) -> None: ...
    def put_signal(self, signal: Signal) -> None: ...
    def list_signals(self, site_id: UUID) -> list[Signal]: ...
    def put_receipt(self, receipt: Receipt) -> None: ...
    def get_receipt(self, site_id: UUID, alert_id: UUID, recipient_id: UUID) -> Receipt | None: ...
    def list_receipts(self, site_id: UUID, alert_id: UUID) -> list[tuple[UUID, str]]: ...
    def get_incident(self, site_id: UUID, incident_id: UUID) -> Incident | None: ...
    def get_incident_for_update(self, site_id: UUID, incident_id: UUID) -> Incident | None: ...
    def list_incidents(self, site_id: UUID) -> list[Incident]: ...
    def put_incident(self, incident: Incident) -> None: ...
    def add_incident_action(self, action: IncidentAction) -> None: ...
    def list_incident_actions(self, site_id: UUID, incident_id: UUID) -> list[IncidentAction]: ...
    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob | None: ...
    def list_reports(self, site_id: UUID) -> list[ReportJob]: ...
    def put_report(self, report: ReportJob) -> None: ...
    def add_report_export(self, site_id: UUID, export: ReportExport) -> None: ...
    def list_report_exports(self, site_id: UUID, report_id: UUID) -> list[ReportExport]: ...
    def get_report_export(self, site_id: UUID, export_id: UUID) -> ReportExport | None: ...


class InMemoryOperationsRepository:
    def __init__(self) -> None:
        self._lock = RLock()
        self.sources: dict[tuple[UUID, UUID], FreshnessSource] = {}
        self.fresh_checks: list[FreshnessCheck] = []
        self.rules: dict[tuple[UUID, UUID], AlertRule] = {}
        self.alerts: dict[tuple[UUID, UUID], Alert] = {}
        self.signals: dict[tuple[UUID, UUID], Signal] = {}
        self.receipts: dict[tuple[UUID, UUID, UUID], Receipt] = {}
        self.incidents: dict[tuple[UUID, UUID], Incident] = {}
        self.incident_actions: list[IncidentAction] = []
        self.reports: dict[tuple[UUID, UUID], ReportJob] = {}
        self.report_exports: list[ReportExport] = []

    @contextmanager
    def transaction(self) -> AbstractContextManager[None]:
        with self._lock:
            snapshot = deepcopy((
                self.sources, self.fresh_checks, self.rules, self.alerts, self.signals,
                self.receipts, self.incidents, self.incident_actions, self.reports, self.report_exports,
            ))
            try:
                yield
            except Exception:
                (self.sources, self.fresh_checks, self.rules, self.alerts, self.signals,
                 self.receipts, self.incidents, self.incident_actions, self.reports,
                 self.report_exports) = snapshot
                raise

    @staticmethod
    def _assert_id_stays_in_site(rows: dict, site_id: UUID, row_id: UUID, label: str) -> None:
        if any(owner_site != site_id and existing_id == row_id for owner_site, existing_id in rows):
            raise ValueError(f"không thể chuyển {label} giữa các cơ sở")

    def list_fresh_sources(self, site_id: UUID) -> list[FreshnessSource]:
        return [row for (owner_site, _), row in self.sources.items() if owner_site == site_id]

    def get_fresh_source(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None:
        return self.sources.get((site_id, source_id))

    def get_fresh_source_for_update(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None:
        return self.get_fresh_source(site_id, source_id)

    def put_fresh_source(self, source: FreshnessSource) -> None:
        self._assert_id_stays_in_site(self.sources, source.site_id, source.id, "nguồn dữ liệu")
        old = self.sources.get((source.site_id, source.id))
        if old is not None and (old.endpoint_id != source.endpoint_id or old.alert_rule_id != source.alert_rule_id):
            raise ValueError("không thể đổi liên kết của nguồn dữ liệu")
        if any(row.site_id == source.site_id and row.id != source.id and row.code == source.code
               for row in self.sources.values()):
            raise ValueError("mã nguồn dữ liệu đã tồn tại tại cơ sở")
        self.sources[(source.site_id, source.id)] = source

    def add_fresh_check(self, check: FreshnessCheck) -> None:
        if self.get_fresh_source(check.site_id, check.source_id) is None:
            raise ValueError("nguồn kiểm tra độ mới không thuộc cơ sở")
        if check.result not in {"fresh", "stale", "missing"}:
            raise ValueError("trạng thái kiểm tra độ mới không hợp lệ")
        if check.alert_suppressed != (check.suppression_reason is not None):
            raise ValueError("lý do ẩn cảnh báo phải khớp trạng thái suppression")
        if any(row.id == check.id and row != check for row in self.fresh_checks):
            raise ValueError("không thể chuyển lần kiểm tra giữa các cơ sở hoặc nguồn")
        if not any(row.site_id == check.site_id and row.source_id == check.source_id
                   and row.expected_at == check.expected_at for row in self.fresh_checks):
            self.fresh_checks.append(check)

    def list_fresh_checks(self, site_id: UUID) -> list[FreshnessCheck]:
        return [check for check in self.fresh_checks if check.site_id == site_id]

    def get_rule(self, site_id: UUID, rule_id: UUID) -> AlertRule | None:
        return self.rules.get((site_id, rule_id))

    def put_rule(self, rule: AlertRule) -> None:
        self._assert_id_stays_in_site(self.rules, rule.site_id, rule.id, "quy tắc cảnh báo")
        if any(row.site_id == rule.site_id and row.id != rule.id and row.code == rule.code
               for row in self.rules.values()):
            raise ValueError("mã quy tắc cảnh báo đã tồn tại tại cơ sở")
        self.rules[(rule.site_id, rule.id)] = rule

    def find_signal_by_event_key(self, site_id: UUID, event_key: str) -> Signal | None:
        return next((s for (owner_site, _), s in self.signals.items()
                     if owner_site == site_id and s.event_key == event_key), None)

    def lock_signal_event(self, site_id: UUID, event_key: str) -> None:
        # transaction() already owns the repository-wide re-entrant lock.
        return None

    def find_open_alert(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None:
        return next((a for (owner_site, _), a in self.alerts.items()
                     if owner_site == site_id and a.rule_id == rule_id and a.fingerprint == fingerprint
                     and a.state in {"open", "acknowledged"}), None)

    def find_open_alert_for_update(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None:
        return self.find_open_alert(site_id, rule_id, fingerprint)

    def get_alert(self, site_id: UUID, alert_id: UUID) -> Alert | None:
        return self.alerts.get((site_id, alert_id))

    def get_alert_for_update(self, site_id: UUID, alert_id: UUID) -> Alert | None:
        return self.get_alert(site_id, alert_id)

    def list_alerts(self, site_id: UUID) -> list[Alert]:
        return [a for (owner_site, _), a in self.alerts.items() if owner_site == site_id]

    def put_alert(self, alert: Alert) -> None:
        if alert.count < 1 or alert.first_at > alert.last_at or alert.state not in {
            "open", "acknowledged", "resolved", "closed",
        }:
            raise ValueError("trạng thái, số lần hoặc mốc cảnh báo không hợp lệ")
        self._assert_id_stays_in_site(self.alerts, alert.site_id, alert.id, "cảnh báo")
        if self.get_rule(alert.site_id, alert.rule_id) is None:
            raise ValueError("quy tắc cảnh báo không thuộc cơ sở")
        old = self.alerts.get((alert.site_id, alert.id))
        if old is not None and (old.rule_id != alert.rule_id or old.fingerprint != alert.fingerprint
                                or old.first_at != alert.first_at or old.ack_due != alert.ack_due):
            raise ValueError("không thể đổi khóa hoặc thời điểm gốc của cảnh báo")
        if alert.state in {"open", "acknowledged"} and any(
            row.site_id == alert.site_id and row.id != alert.id and row.rule_id == alert.rule_id
            and row.fingerprint == alert.fingerprint and row.state in {"open", "acknowledged"}
            for row in self.alerts.values()
        ):
            raise ValueError("đã có cảnh báo còn mở cùng nguyên nhân tại cơ sở")
        self.alerts[(alert.site_id, alert.id)] = alert

    def put_signal(self, signal: Signal) -> None:
        self._assert_id_stays_in_site(self.signals, signal.site_id, signal.id, "tín hiệu")
        if self.get_alert(signal.site_id, signal.alert_id) is None:
            raise ValueError("cảnh báo của tín hiệu không thuộc cơ sở")
        if signal.source_id is not None and self.get_fresh_source(signal.site_id, signal.source_id) is None:
            raise ValueError("nguồn tín hiệu không thuộc cơ sở")
        old = self.signals.get((signal.site_id, signal.id))
        if old is not None and (old.alert_id != signal.alert_id or old.event_key != signal.event_key):
            raise ValueError("không thể đổi khóa hoặc cảnh báo của tín hiệu")
        if any(row.site_id == signal.site_id and row.event_key == signal.event_key and row.id != signal.id
               for row in self.signals.values()):
            raise ValueError("khóa sự kiện cảnh báo đã tồn tại tại cơ sở")
        self.signals[(signal.site_id, signal.id)] = signal

    def list_signals(self, site_id: UUID) -> list[Signal]:
        return [signal for (owner_site, _), signal in self.signals.items() if owner_site == site_id]

    def put_receipt(self, receipt: Receipt) -> None:
        if self.get_alert(receipt.site_id, receipt.alert_id) is None:
            raise ValueError("cảnh báo biên nhận không thuộc cơ sở")
        if any(row.id == receipt.id and (row.site_id != receipt.site_id or row.alert_id != receipt.alert_id
                                         or row.recipient_id != receipt.recipient_id)
               for row in self.receipts.values()):
            raise ValueError("không thể chuyển biên nhận giữa các cơ sở, cảnh báo hoặc người nhận")
        existing = self.receipts.get((receipt.site_id, receipt.alert_id, receipt.recipient_id))
        if existing is not None and existing.id != receipt.id:
            raise ValueError("biên nhận alert/người nhận đã tồn tại")
        self.receipts[(receipt.site_id, receipt.alert_id, receipt.recipient_id)] = receipt

    def get_receipt(self, site_id: UUID, alert_id: UUID, recipient_id: UUID) -> Receipt | None:
        return self.receipts.get((site_id, alert_id, recipient_id))

    def list_receipts(self, site_id: UUID, alert_id: UUID) -> list[tuple[UUID, str]]:
        return [(row.recipient_id, row.state) for (owner_site, owner_alert, _), row in self.receipts.items()
                if owner_site == site_id and owner_alert == alert_id]

    def get_incident(self, site_id: UUID, incident_id: UUID) -> Incident | None:
        return self.incidents.get((site_id, incident_id))

    def get_incident_for_update(self, site_id: UUID, incident_id: UUID) -> Incident | None:
        return self.get_incident(site_id, incident_id)

    def list_incidents(self, site_id: UUID) -> list[Incident]:
        return [row for (owner_site, _), row in self.incidents.items() if owner_site == site_id]

    def put_incident(self, incident: Incident) -> None:
        if incident.state not in {"assigned", "resolved", "confirmed", "closed"}:
            raise ValueError("trạng thái sự cố không hợp lệ")
        if (incident.confirmed_by_id is None) != (incident.confirmed_at is None):
            raise ValueError("người và thời điểm xác nhận sự cố phải cùng có hoặc cùng rỗng")
        if incident.state == "confirmed" and not incident.requires_confirmation:
            raise ValueError("sự cố này không yêu cầu xác nhận")
        if incident.state in {"confirmed", "closed"} and incident.requires_confirmation \
                and incident.confirmed_by_id is None:
            raise ValueError("sự cố cần xác nhận độc lập trước khi hoàn tất")
        if incident.state == "closed" and (incident.closed_by_id is None or incident.closed_at is None):
            raise ValueError("sự cố đóng cần người và thời điểm đóng")
        self._assert_id_stays_in_site(self.incidents, incident.site_id, incident.id, "sự cố")
        if incident.alert_id is not None and self.get_alert(incident.site_id, incident.alert_id) is None:
            raise ValueError("cảnh báo liên kết sự cố không thuộc cơ sở")
        old = self.incidents.get((incident.site_id, incident.id))
        if old is not None and (old.code != incident.code or old.kind != incident.kind
                                or old.assignee_id != incident.assignee_id or old.alert_id != incident.alert_id
                                or old.order_id != incident.order_id or old.placement_id != incident.placement_id):
            raise ValueError("không thể đổi khóa hoặc liên kết của sự cố")
        if any(row.site_id == incident.site_id and row.id != incident.id and row.code == incident.code
               for row in self.incidents.values()):
            raise ValueError("mã sự cố đã tồn tại tại cơ sở")
        if incident.alert_id is not None and incident.state != "closed" and any(
            row.site_id == incident.site_id and row.id != incident.id and row.alert_id == incident.alert_id
            and row.state != "closed" for row in self.incidents.values()
        ):
            raise ValueError("cảnh báo đã liên kết với một sự cố đang mở")
        self.incidents[(incident.site_id, incident.id)] = incident

    def add_incident_action(self, action: IncidentAction) -> None:
        if self.get_incident(action.site_id, action.incident_id) is None:
            raise ValueError("sự cố của thao tác không thuộc cơ sở")
        if any(row.id == action.id for row in self.incident_actions):
            raise ValueError("mã thao tác sự cố đã tồn tại")
        self.incident_actions.append(action)

    def list_incident_actions(self, site_id: UUID, incident_id: UUID) -> list[IncidentAction]:
        return [action for action in self.incident_actions
                if action.site_id == site_id and action.incident_id == incident_id]

    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob | None:
        return self.reports.get((site_id, report_id))

    def list_reports(self, site_id: UUID) -> list[ReportJob]:
        return [row for (owner_site, _), row in self.reports.items() if owner_site == site_id]

    def put_report(self, report: ReportJob) -> None:
        self._assert_id_stays_in_site(self.reports, report.site_id, report.id, "báo cáo")
        old = self.reports.get((report.site_id, report.id))
        if old is not None and old.creator_id != report.creator_id:
            raise ValueError("không thể đổi người tạo báo cáo")
        self.reports[(report.site_id, report.id)] = report

    def add_report_export(self, site_id: UUID, export: ReportExport) -> None:
        if self.get_report(site_id, export.job_id) is None:
            raise ValueError("báo cáo xuất không thuộc cơ sở")
        if any(row.id == export.id and (row.job_id != export.job_id or row.requester_id != export.requester_id)
               for row in self.report_exports):
            raise ValueError("không thể chuyển tệp xuất giữa các báo cáo hoặc người yêu cầu")
        existing = next((index for index, row in enumerate(self.report_exports) if row.id == export.id), None)
        if existing is None:
            self.report_exports.append(export)
        else:
            self.report_exports[existing] = export

    def list_report_exports(self, site_id: UUID, report_id: UUID) -> list[ReportExport]:
        if self.get_report(site_id, report_id) is None:
            return []
        return [row for row in self.report_exports if row.job_id == report_id]

    def get_report_export(self, site_id: UUID, export_id: UUID) -> ReportExport | None:
        row = next((item for item in self.report_exports if item.id == export_id), None)
        if row is None or self.get_report(site_id, row.job_id) is None:
            return None
        return row
