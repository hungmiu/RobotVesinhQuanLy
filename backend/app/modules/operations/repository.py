"""Operations repository contract and in-memory adapter for tests."""

from __future__ import annotations

from contextlib import AbstractContextManager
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
    def put_fresh_source(self, source: FreshnessSource) -> None: ...
    def add_fresh_check(self, check: FreshnessCheck) -> None: ...
    def list_fresh_checks(self, site_id: UUID) -> list[FreshnessCheck]: ...
    def get_rule(self, site_id: UUID, rule_id: UUID) -> AlertRule | None: ...
    def put_rule(self, rule: AlertRule) -> None: ...
    def find_signal_by_event_key(self, site_id: UUID, event_key: str) -> Signal | None: ...
    def find_open_alert(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None: ...
    def get_alert(self, site_id: UUID, alert_id: UUID) -> Alert | None: ...
    def list_alerts(self, site_id: UUID) -> list[Alert]: ...
    def put_alert(self, alert: Alert) -> None: ...
    def put_signal(self, signal: Signal) -> None: ...
    def list_signals(self, site_id: UUID) -> list[Signal]: ...
    def put_receipt(self, receipt: Receipt) -> None: ...
    def get_receipt(self, site_id: UUID, alert_id: UUID, recipient_id: UUID) -> Receipt | None: ...
    def list_receipts(self, site_id: UUID, alert_id: UUID) -> list[tuple[UUID, str]]: ...
    def get_incident(self, site_id: UUID, incident_id: UUID) -> Incident | None: ...
    def list_incidents(self, site_id: UUID) -> list[Incident]: ...
    def put_incident(self, incident: Incident) -> None: ...
    def add_incident_action(self, action: IncidentAction) -> None: ...
    def list_incident_actions(self, site_id: UUID, incident_id: UUID) -> list[IncidentAction]: ...
    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob | None: ...
    def list_reports(self, site_id: UUID) -> list[ReportJob]: ...
    def put_report(self, report: ReportJob) -> None: ...
    def add_report_export(self, export: ReportExport) -> None: ...
    def list_report_exports(self, report_id: UUID) -> list[ReportExport]: ...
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

    def transaction(self) -> AbstractContextManager[None]:
        return self._lock

    def list_fresh_sources(self, site_id: UUID) -> list[FreshnessSource]:
        return [row for (owner_site, _), row in self.sources.items() if owner_site == site_id]

    def get_fresh_source(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None:
        return self.sources.get((site_id, source_id))

    def put_fresh_source(self, source: FreshnessSource) -> None:
        self.sources[(source.site_id, source.id)] = source

    def add_fresh_check(self, check: FreshnessCheck) -> None:
        self.fresh_checks.append(check)

    def list_fresh_checks(self, site_id: UUID) -> list[FreshnessCheck]:
        return [check for check in self.fresh_checks if check.site_id == site_id]

    def get_rule(self, site_id: UUID, rule_id: UUID) -> AlertRule | None:
        return self.rules.get((site_id, rule_id))

    def put_rule(self, rule: AlertRule) -> None:
        self.rules[(rule.site_id, rule.id)] = rule

    def find_signal_by_event_key(self, site_id: UUID, event_key: str) -> Signal | None:
        return next((s for (owner_site, _), s in self.signals.items()
                     if owner_site == site_id and s.event_key == event_key), None)

    def find_open_alert(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None:
        return next((a for (owner_site, _), a in self.alerts.items()
                     if owner_site == site_id and a.rule_id == rule_id and a.fingerprint == fingerprint
                     and a.state in {"open", "acknowledged"}), None)

    def get_alert(self, site_id: UUID, alert_id: UUID) -> Alert | None:
        return self.alerts.get((site_id, alert_id))

    def list_alerts(self, site_id: UUID) -> list[Alert]:
        return sorted((a for (owner_site, _), a in self.alerts.items() if owner_site == site_id),
                      key=lambda alert: alert.last_at, reverse=True)

    def put_alert(self, alert: Alert) -> None:
        self.alerts[(alert.site_id, alert.id)] = alert

    def put_signal(self, signal: Signal) -> None:
        self.signals[(signal.site_id, signal.id)] = signal

    def list_signals(self, site_id: UUID) -> list[Signal]:
        return [signal for (owner_site, _), signal in self.signals.items() if owner_site == site_id]

    def put_receipt(self, receipt: Receipt) -> None:
        self.receipts[(receipt.site_id, receipt.alert_id, receipt.recipient_id)] = receipt

    def get_receipt(self, site_id: UUID, alert_id: UUID, recipient_id: UUID) -> Receipt | None:
        return self.receipts.get((site_id, alert_id, recipient_id))

    def list_receipts(self, site_id: UUID, alert_id: UUID) -> list[tuple[UUID, str]]:
        return [(row.recipient_id, row.state) for (owner_site, owner_alert, _), row in self.receipts.items()
                if owner_site == site_id and owner_alert == alert_id]

    def get_incident(self, site_id: UUID, incident_id: UUID) -> Incident | None:
        return self.incidents.get((site_id, incident_id))

    def list_incidents(self, site_id: UUID) -> list[Incident]:
        return [row for (owner_site, _), row in self.incidents.items() if owner_site == site_id]

    def put_incident(self, incident: Incident) -> None:
        self.incidents[(incident.site_id, incident.id)] = incident

    def add_incident_action(self, action: IncidentAction) -> None:
        self.incident_actions.append(action)

    def list_incident_actions(self, site_id: UUID, incident_id: UUID) -> list[IncidentAction]:
        return [action for action in self.incident_actions
                if action.site_id == site_id and action.incident_id == incident_id]

    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob | None:
        return self.reports.get((site_id, report_id))

    def list_reports(self, site_id: UUID) -> list[ReportJob]:
        return [row for (owner_site, _), row in self.reports.items() if owner_site == site_id]

    def put_report(self, report: ReportJob) -> None:
        self.reports[(report.site_id, report.id)] = report

    def add_report_export(self, export: ReportExport) -> None:
        self.report_exports.append(export)

    def list_report_exports(self, report_id: UUID) -> list[ReportExport]:
        return [row for row in self.report_exports if row.job_id == report_id]

    def get_report_export(self, site_id: UUID, export_id: UUID) -> ReportExport | None:
        row = next((item for item in self.report_exports if item.id == export_id), None)
        if row is None or self.get_report(site_id, row.job_id) is None:
            return None
        return row
