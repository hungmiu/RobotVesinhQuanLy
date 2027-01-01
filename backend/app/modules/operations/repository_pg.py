"""PostgreSQL repository for the site-scoped operations domain."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta
from hashlib import sha256
from typing import Iterator
from uuid import UUID, uuid5, NAMESPACE_URL

from psycopg import Connection
from psycopg.errors import (
    CheckViolation, DataError, DeadlockDetected, ExclusionViolation, ForeignKeyViolation,
    IntegrityError, InvalidTextRepresentation, LockNotAvailable, NotNullViolation,
    OperationalError, QueryCanceled, SerializationFailure, UniqueViolation,
)
from psycopg.types.json import Jsonb

from app.core.pg import (
    DatabaseConflictError, DatabaseConstraintError, DatabaseReferenceError, DatabaseUnavailableError,
)
from .domain import (
    Alert, AlertRule, FreshnessCheck, FreshnessSource, Incident, IncidentAction,
    Receipt, ReportExport, ReportJob, Signal,
)
from .service import OperationsConflictError, OperationsDependencyUnavailable


_OPS_DEFINITION_CODE = "OPS_SNAPSHOT"
_FACT_SOURCE_TYPE = "operations_snapshot"


class PgOperationsRepository:
    """Maps operations records to PostgreSQL with savepoint-isolated writes."""

    def __init__(self, connect):
        self._connect = connect
        self._active: ContextVar[Connection | None] = ContextVar(f"operations_pg_{id(self)}", default=None)

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    yield active
            except Exception as error:
                self._raise_business_error(error)
            return
        try:
            with self._connect() as conn:
                with conn.transaction():
                    yield conn
        except Exception as error:
            self._raise_business_error(error)

    @contextmanager
    def transaction(self):
        """Group repository calls on one READ COMMITTED transaction."""
        factory_transaction = getattr(self._connect, "transaction", None)
        if callable(factory_transaction):
            try:
                with factory_transaction():
                    yield
            except Exception as error:
                self._raise_business_error(error)
            return

        active = self._active.get()
        if active is not None:
            try:
                with active.transaction():
                    yield
            except Exception as error:
                self._raise_business_error(error)
            return
        try:
            with self._connect() as conn:
                token = self._active.set(conn)
                try:
                    with conn.transaction():
                        yield
                finally:
                    self._active.reset(token)
        except Exception as error:
            self._raise_business_error(error)

    @staticmethod
    def _raise_business_error(error: Exception) -> None:
        if isinstance(error, (OperationsConflictError, OperationsDependencyUnavailable)):
            raise error
        if isinstance(error, (DatabaseUnavailableError, DeadlockDetected, SerializationFailure,
                              LockNotAvailable, QueryCanceled, OperationalError)):
            raise OperationsDependencyUnavailable("cơ sở dữ liệu tạm thời không khả dụng") from None
        if isinstance(error, (DatabaseConflictError, UniqueViolation, ExclusionViolation)):
            raise OperationsConflictError("dữ liệu giám sát đã tồn tại hoặc xung đột với bản ghi khác") from None
        if isinstance(error, (DatabaseReferenceError, ForeignKeyViolation)):
            raise OperationsConflictError("tham chiếu giám sát không tồn tại hoặc không thuộc cơ sở") from None
        if isinstance(error, (DatabaseConstraintError, CheckViolation, NotNullViolation,
                              InvalidTextRepresentation, DataError, IntegrityError)):
            raise OperationsConflictError("dữ liệu giám sát không đáp ứng ràng buộc nghiệp vụ") from None
        raise error

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        lock_id = int.from_bytes(sha256(key.encode("utf-8")).digest()[:8], "big", signed=True)
        conn.execute("select pg_advisory_xact_lock(%s)", (lock_id,))

    @staticmethod
    def _source(row) -> FreshnessSource:
        return FreshnessSource(
            row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9],
            row[11], row[10],
        )

    @staticmethod
    def _rule(row, recipients: frozenset[UUID]) -> AlertRule:
        return AlertRule(row[0], row[1], row[2], row[3], row[4], row[5], recipients, row[6], row[7])

    @staticmethod
    def _alert(row) -> Alert:
        return Alert(*row)

    @staticmethod
    def _signal(row) -> Signal:
        return Signal(*row)

    @staticmethod
    def _incident(row) -> Incident:
        return Incident(
            row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9],
            row[10], row[11], row[12], row[13], row[14],
        )

    @staticmethod
    def _report(conn: Connection, site_id: UUID, report_id: UUID) -> ReportJob | None:
        row = conn.execute(
            "select id, site_id, creator_id, filters, as_of, state from report.jobs "
            "where site_id = %s and id = %s and state = 'ready'",
            (site_id, report_id),
        ).fetchone()
        if row is None:
            return None
        filters = row[3]
        try:
            from_day = date.fromisoformat(filters["from_day"])
            to_day = date.fromisoformat(filters["to_day"])
        except (KeyError, TypeError, ValueError):
            return None
        facts = {
            fact[0]: fact[1]
            for fact in conn.execute(
                "select dimension, measures from report.facts where site_id = %s and job_id = %s "
                "and source_type = %s and source_id = %s order by created_at, id",
                (site_id, report_id, _FACT_SOURCE_TYPE, report_id),
            )
        }
        actual = facts.get("actual")
        comparison = facts.get("comparison")
        units = facts.get("units")
        if not isinstance(actual, dict) or not isinstance(comparison, dict) or not isinstance(units, dict):
            return None
        metrics = set(actual) | set(comparison)
        differences = {
            metric: (None if actual.get(metric) is None or comparison.get(metric) is None
                     else actual[metric] - comparison[metric])
            for metric in metrics
        }
        scope_kind, scope_id = filters.get("scope_kind"), filters.get("scope_id")
        try:
            parsed_scope = UUID(scope_id) if scope_id is not None else None
        except (TypeError, ValueError):
            return None
        return ReportJob(
            row[0], row[1], row[2], from_day, to_day, row[4], scope_kind, parsed_scope,
            actual, comparison, differences, units,
        )

    def list_fresh_sources(self, site_id: UUID) -> list[FreshnessSource]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,site_id,code,name,period_s,grace_s,alert_rule_id,last_measured_at,last_received_at,"
                "last_finalized_at,kind,endpoint_id from iot.sources where site_id=%s order by insert_seq",
                (site_id,),
            )
            return [self._source(row) for row in rows]

    def get_fresh_source(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,code,name,period_s,grace_s,alert_rule_id,last_measured_at,last_received_at,"
                "last_finalized_at,kind,endpoint_id from iot.sources where site_id=%s and id=%s",
                (site_id, source_id),
            ).fetchone()
        return self._source(row) if row else None

    def get_fresh_source_for_update(self, site_id: UUID, source_id: UUID) -> FreshnessSource | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,code,name,period_s,grace_s,alert_rule_id,last_measured_at,last_received_at,"
                "last_finalized_at,kind,endpoint_id from iot.sources where site_id=%s and id=%s for update",
                (site_id, source_id),
            ).fetchone()
        return self._source(row) if row else None

    def put_fresh_source(self, source: FreshnessSource) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into iot.sources(id,site_id,endpoint_id,code,kind,period_s,grace_s,state,name,alert_rule_id,"
                "last_measured_at,last_received_at,last_finalized_at) values (%s,%s,%s,%s,%s,%s,%s,'active',%s,%s,%s,%s,%s) "
                "on conflict (id) do update set code=excluded.code,kind=excluded.kind,name=excluded.name,period_s=excluded.period_s,"
                "grace_s=excluded.grace_s,last_measured_at=excluded.last_measured_at,"
                "last_received_at=excluded.last_received_at,last_finalized_at=excluded.last_finalized_at "
                "where iot.sources.site_id=excluded.site_id "
                "and iot.sources.endpoint_id is not distinct from excluded.endpoint_id "
                "and iot.sources.alert_rule_id is not distinct from excluded.alert_rule_id returning id",
                (source.id, source.site_id, source.endpoint_id, source.code, source.kind, source.period_s,
                 source.grace_s, source.name, source.alert_rule_id, source.last_measured_at,
                 source.last_received_at, source.last_finalized_at),
            ).fetchone()
        if row is None:
            raise OperationsConflictError("không thể chuyển nguồn dữ liệu hoặc liên kết của nguồn giữa các cơ sở")

    def add_fresh_check(self, check: FreshnessCheck) -> None:
        with self._connection() as conn:
            conn.execute(
                "insert into iot.fresh_checks(id,site_id,source_id,expected_at,last_measure,result,alert_suppressed,"
                "suppression_reason) values (%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (site_id,source_id,expected_at) do nothing",
                (check.id, check.site_id, check.source_id, check.expected_at, check.last_measure, check.result,
                 check.alert_suppressed, check.suppression_reason),
            )

    def list_fresh_checks(self, site_id: UUID) -> list[FreshnessCheck]:
        with self._connection() as conn:
            return [FreshnessCheck(*row) for row in conn.execute(
                "select id,site_id,source_id,expected_at,last_measure,result,alert_suppressed,suppression_reason "
                "from iot.fresh_checks where site_id=%s order by insert_seq", (site_id,),
            )]

    def get_rule(self, site_id: UUID, rule_id: UUID) -> AlertRule | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,code,source_kind,severity,ack_s,enabled,threshold from ops.rules "
                "where site_id=%s and id=%s", (site_id, rule_id),
            ).fetchone()
            if row is None:
                return None
            recipients = frozenset(r[0] for r in conn.execute(
                "select recipient_id from ops.rule_recipients where site_id=%s and rule_id=%s order by insert_seq",
                (site_id, rule_id),
            ))
        return self._rule(row, recipients)

    def put_rule(self, rule: AlertRule) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into ops.rules(id,site_id,code,source_kind,threshold,severity,ack_s,enabled) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "source_kind=excluded.source_kind,threshold=excluded.threshold,severity=excluded.severity,"
                "ack_s=excluded.ack_s,enabled=excluded.enabled "
                "where ops.rules.site_id=excluded.site_id and ops.rules.code=excluded.code returning id",
                (rule.id, rule.site_id, rule.code, rule.source_kind, Jsonb(rule.threshold or {}),
                 rule.severity, rule.ack_seconds, rule.enabled),
            ).fetchone()
            if row is None:
                raise OperationsConflictError("không thể chuyển quy tắc cảnh báo giữa các cơ sở")
            if rule.recipients:
                conn.execute(
                    "delete from ops.rule_recipients where site_id=%s and rule_id=%s and recipient_id <> all(%s)",
                    (rule.site_id, rule.id, list(rule.recipients)),
                )
            else:
                conn.execute("delete from ops.rule_recipients where site_id=%s and rule_id=%s",
                             (rule.site_id, rule.id))
            for recipient_id in sorted(rule.recipients, key=str):
                conn.execute(
                    "insert into ops.rule_recipients(site_id,rule_id,recipient_id) values (%s,%s,%s) "
                    "on conflict (site_id,rule_id,recipient_id) do nothing",
                    (rule.site_id, rule.id, recipient_id),
                )

    def find_signal_by_event_key(self, site_id: UUID, event_key: str) -> Signal | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,alert_id,event_key,at,source_id,summary from ops.signals "
                "where site_id=%s and event_key=%s", (site_id, event_key),
            ).fetchone()
        return self._signal(row) if row else None

    def lock_signal_event(self, site_id: UUID, event_key: str) -> None:
        with self._connection() as conn:
            self._lock(conn, f"ops-signal:{site_id}:{event_key}")

    def find_open_alert(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due,owner_id from ops.alerts "
                "where site_id=%s and rule_id=%s and fingerprint=%s and state in ('open','acknowledged') "
                "order by insert_seq limit 1", (site_id, rule_id, fingerprint),
            ).fetchone()
        return self._alert(row) if row else None

    def find_open_alert_for_update(self, site_id: UUID, rule_id: UUID, fingerprint: str) -> Alert | None:
        with self._connection() as conn:
            self._lock(conn, f"ops-alert:{site_id}:{rule_id}:{fingerprint}")
            row = conn.execute(
                "select id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due,owner_id from ops.alerts "
                "where site_id=%s and rule_id=%s and fingerprint=%s and state in ('open','acknowledged') "
                "order by insert_seq limit 1 for update", (site_id, rule_id, fingerprint),
            ).fetchone()
        return self._alert(row) if row else None

    def get_alert(self, site_id: UUID, alert_id: UUID) -> Alert | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due,owner_id "
                "from ops.alerts where site_id=%s and id=%s", (site_id, alert_id),
            ).fetchone()
        return self._alert(row) if row else None

    def get_alert_for_update(self, site_id: UUID, alert_id: UUID) -> Alert | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due,owner_id "
                "from ops.alerts where site_id=%s and id=%s for update", (site_id, alert_id),
            ).fetchone()
        return self._alert(row) if row else None

    def list_alerts(self, site_id: UUID) -> list[Alert]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,site_id,rule_id,fingerprint,first_at,last_at,count,state,ack_due,owner_id "
                "from ops.alerts where site_id=%s order by insert_seq", (site_id,),
            )
            return [self._alert(row) for row in rows]

    def put_alert(self, alert: Alert) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into ops.alerts(id,site_id,rule_id,fingerprint,first_at,last_at,count,state,owner_id,ack_due) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "last_at=excluded.last_at,count=excluded.count,state=excluded.state,owner_id=excluded.owner_id,ack_due=excluded.ack_due "
                "where ops.alerts.site_id=excluded.site_id and ops.alerts.rule_id=excluded.rule_id "
                "and ops.alerts.fingerprint=excluded.fingerprint and ops.alerts.first_at=excluded.first_at "
                "and ops.alerts.ack_due=excluded.ack_due returning id",
                (alert.id, alert.site_id, alert.rule_id, alert.fingerprint, alert.first_at, alert.last_at,
                 alert.count, alert.state, alert.owner_id, alert.ack_due),
            ).fetchone()
        if row is None:
            raise OperationsConflictError("không thể chuyển cảnh báo hoặc liên kết giữa các cơ sở")

    def put_signal(self, signal: Signal) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into ops.signals(id,site_id,alert_id,event_key,at,source_id,summary) "
                "values (%s,%s,%s,%s,%s,%s,%s) on conflict (site_id,event_key) do nothing returning id",
                (signal.id, signal.site_id, signal.alert_id, signal.event_key, signal.at, signal.source_id,
                 signal.summary),
            ).fetchone()
            if row is None:
                existing = conn.execute(
                    "select id,alert_id,at,source_id,summary from ops.signals where site_id=%s and event_key=%s",
                    (signal.site_id, signal.event_key),
                ).fetchone()
                if existing is None or tuple(existing) != (
                    signal.id, signal.alert_id, signal.at, signal.source_id, signal.summary,
                ):
                    raise OperationsConflictError("khóa sự kiện cảnh báo đã được dùng với dữ liệu khác")

    def list_signals(self, site_id: UUID) -> list[Signal]:
        with self._connection() as conn:
            return [self._signal(row) for row in conn.execute(
                "select id,site_id,alert_id,event_key,at,source_id,summary from ops.signals "
                "where site_id=%s order by insert_seq", (site_id,),
            )]

    def _notification_id(self, site_id: UUID, alert_id: UUID) -> UUID:
        return uuid5(NAMESPACE_URL, f"vclean:ops-alert-notification:{site_id}:{alert_id}")

    def put_receipt(self, receipt: Receipt) -> None:
        with self._connection() as conn:
            notification_id = self._notification_id(receipt.site_id, receipt.alert_id)
            conn.execute(
                "insert into ops.notifications(id,site_id,alert_id,purpose,channel,message) "
                "values (%s,%s,%s,'alert','in_app','Alert notification') "
                "on conflict (site_id,alert_id) where alert_id is not null and purpose='alert' do nothing",
                (notification_id, receipt.site_id, receipt.alert_id),
            )
            actual_notification = conn.execute(
                "select id from ops.notifications where site_id=%s and alert_id=%s and purpose='alert' "
                "order by insert_seq limit 1", (receipt.site_id, receipt.alert_id),
            ).fetchone()
            if actual_notification is None:
                raise OperationsConflictError("không thể tạo thông báo cho cảnh báo tại cơ sở")
            row = conn.execute(
                "insert into ops.receipts(id,site_id,notification_id,alert_id,recipient_id,state,sent_at,read_at) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (site_id,alert_id,recipient_id) where alert_id is not null do update set "
                "state=excluded.state,read_at=excluded.read_at "
                "where ops.receipts.site_id=excluded.site_id and ops.receipts.alert_id=excluded.alert_id "
                "and ops.receipts.recipient_id=excluded.recipient_id returning id",
                (receipt.id, receipt.site_id, actual_notification[0], receipt.alert_id, receipt.recipient_id,
                 receipt.state, None, receipt.received_at),
            ).fetchone()
        if row is None:
            raise OperationsConflictError("không thể chuyển biên nhận cảnh báo giữa các cơ sở")

    def get_receipt(self, site_id: UUID, alert_id: UUID, recipient_id: UUID) -> Receipt | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,alert_id,recipient_id,state,read_at from ops.receipts "
                "where site_id=%s and alert_id=%s and recipient_id=%s",
                (site_id, alert_id, recipient_id),
            ).fetchone()
        return Receipt(*row) if row else None

    def list_receipts(self, site_id: UUID, alert_id: UUID) -> list[tuple[UUID, str]]:
        with self._connection() as conn:
            return list(conn.execute(
                "select recipient_id,state from ops.receipts where site_id=%s and alert_id=%s order by insert_seq",
                (site_id, alert_id),
            ))

    def get_incident(self, site_id: UUID, incident_id: UUID) -> Incident | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,code,kind,assignee_id,due_at,state,alert_id,order_id,placement_id,"
                "requires_confirmation,confirmed_by_id,confirmed_at,closed_by_id,closed_at from ops.incidents "
                "where site_id=%s and id=%s", (site_id, incident_id),
            ).fetchone()
        return self._incident(row) if row else None

    def get_incident_for_update(self, site_id: UUID, incident_id: UUID) -> Incident | None:
        with self._connection() as conn:
            row = conn.execute(
                "select id,site_id,code,kind,assignee_id,due_at,state,alert_id,order_id,placement_id,"
                "requires_confirmation,confirmed_by_id,confirmed_at,closed_by_id,closed_at from ops.incidents "
                "where site_id=%s and id=%s for update", (site_id, incident_id),
            ).fetchone()
        return self._incident(row) if row else None

    def list_incidents(self, site_id: UUID) -> list[Incident]:
        with self._connection() as conn:
            rows = conn.execute(
                "select id,site_id,code,kind,assignee_id,due_at,state,alert_id,order_id,placement_id,"
                "requires_confirmation,confirmed_by_id,confirmed_at,closed_by_id,closed_at from ops.incidents "
                "where site_id=%s order by insert_seq", (site_id,),
            )
            return [self._incident(row) for row in rows]

    def put_incident(self, incident: Incident) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into ops.incidents(id,site_id,code,alert_id,order_id,placement_id,kind,assignee_id,state,due_at,"
                "closed_by_id,closed_at,requires_confirmation,confirmed_by_id,confirmed_at) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do update set "
                "state=excluded.state,due_at=excluded.due_at,closed_by_id=excluded.closed_by_id,closed_at=excluded.closed_at,"
                "requires_confirmation=excluded.requires_confirmation,confirmed_by_id=excluded.confirmed_by_id,"
                "confirmed_at=excluded.confirmed_at where ops.incidents.site_id=excluded.site_id "
                "and ops.incidents.code=excluded.code and ops.incidents.alert_id is not distinct from excluded.alert_id "
                "and ops.incidents.order_id is not distinct from excluded.order_id "
                "and ops.incidents.placement_id is not distinct from excluded.placement_id "
                "and ops.incidents.assignee_id=excluded.assignee_id returning id",
                (incident.id, incident.site_id, incident.code, incident.alert_id, incident.order_id,
                 incident.placement_id, incident.kind, incident.assignee_id, incident.state, incident.due_at,
                 incident.closed_by_id, incident.closed_at, incident.requires_confirmation,
                 incident.confirmed_by_id, incident.confirmed_at),
            ).fetchone()
        if row is None:
            raise OperationsConflictError("không thể chuyển sự cố hoặc liên kết của sự cố giữa các cơ sở")

    def add_incident_action(self, action: IncidentAction) -> None:
        with self._connection() as conn:
            conn.execute(
                "insert into ops.actions(id,site_id,incident_id,actor_id,at,action,note,file_id) "
                "values (%s,%s,%s,%s,%s,%s,%s,%s)",
                (action.id, action.site_id, action.incident_id, action.actor_id, action.at,
                 action.action, action.note, action.file_id),
            )

    def list_incident_actions(self, site_id: UUID, incident_id: UUID) -> list[IncidentAction]:
        with self._connection() as conn:
            return [IncidentAction(*row) for row in conn.execute(
                "select id,site_id,incident_id,actor_id,at,action,note,file_id from ops.actions "
                "where site_id=%s and incident_id=%s order by insert_seq", (site_id, incident_id),
            )]

    def get_report(self, site_id: UUID, report_id: UUID) -> ReportJob | None:
        with self._connection() as conn:
            return self._report(conn, site_id, report_id)

    def list_reports(self, site_id: UUID) -> list[ReportJob]:
        with self._connection() as conn:
            ids = [row[0] for row in conn.execute(
                "select id from report.jobs where site_id=%s and state='ready' order by insert_seq", (site_id,),
            )]
            return [report for report_id in ids if (report := self._report(conn, site_id, report_id)) is not None]

    def put_report(self, report: ReportJob) -> None:
        filters = {
            "from_day": report.from_day.isoformat(), "to_day": report.to_day.isoformat(),
            "scope_kind": report.scope_kind, "scope_id": str(report.scope_id) if report.scope_id else None,
        }
        definition_id = None
        with self._connection() as conn:
            definition_id = conn.execute(
                "select id from report.definitions where code=%s and revision=1", (_OPS_DEFINITION_CODE,),
            ).fetchone()
            if definition_id is None:
                raise OperationsDependencyUnavailable("thiếu định nghĩa báo cáo operations")
            row = conn.execute(
                "insert into report.jobs(id,site_id,definition_id,creator_id,filters,as_of,state,expires_at) "
                "values (%s,%s,%s,%s,%s,%s,'ready',%s) on conflict (id) do update set "
                "filters=excluded.filters,as_of=excluded.as_of,state='ready' "
                "where report.jobs.site_id=excluded.site_id and report.jobs.creator_id=excluded.creator_id "
                "and report.jobs.definition_id=excluded.definition_id returning id",
                (report.id, report.site_id, definition_id[0], report.creator_id, Jsonb(filters), report.as_of,
                 report.as_of + timedelta(days=365)),
            ).fetchone()
            if row is None:
                raise OperationsConflictError("không thể chuyển báo cáo giữa các cơ sở hoặc người tạo")
            conn.execute(
                "insert into report.job_sites(site_id,job_id,policy_ver,coverage,last_at) "
                "values (%s,%s,1,'complete',%s) on conflict (job_id,site_id) do update set "
                "coverage='complete',last_at=excluded.last_at where report.job_sites.site_id=excluded.site_id",
                (report.site_id, report.id, report.as_of),
            )
            conn.execute(
                "delete from report.facts where site_id=%s and job_id=%s and source_type=%s and source_id=%s",
                (report.site_id, report.id, _FACT_SOURCE_TYPE, report.id),
            )
            for dimension, values in (("actual", report.actual), ("comparison", report.comparison),
                                      ("units", report.units)):
                conn.execute(
                    "insert into report.facts(site_id,job_id,source_type,source_id,dimension,day,measures) "
                    "values (%s,%s,%s,%s,%s,%s,%s)",
                    (report.site_id, report.id, _FACT_SOURCE_TYPE, report.id, dimension,
                     report.from_day, Jsonb(values)),
                )

    def add_report_export(self, site_id: UUID, export: ReportExport) -> None:
        with self._connection() as conn:
            row = conn.execute(
                "insert into report.exports(id,site_id,job_id,requester_id,format,state,requested_at,expires_at,content) "
                "values (%s,%s,%s,%s,%s,'ready',%s,%s,%s) on conflict (id) do update set "
                "content=excluded.content where report.exports.site_id=excluded.site_id "
                "and report.exports.job_id=excluded.job_id and report.exports.requester_id=excluded.requester_id "
                "and report.exports.format=excluded.format and report.exports.requested_at=excluded.requested_at "
                "returning id",
                (export.id, site_id, export.job_id, export.requester_id, export.format, export.requested_at,
                 export.requested_at + timedelta(days=365), export.content),
            ).fetchone()
        if row is None:
            raise OperationsConflictError("không thể chuyển tệp xuất giữa các cơ sở hoặc báo cáo")

    def list_report_exports(self, site_id: UUID, report_id: UUID) -> list[ReportExport]:
        with self._connection() as conn:
            rows = conn.execute(
                "select e.id,e.job_id,e.requester_id,e.format,e.requested_at,e.content from report.exports e "
                "join report.jobs j on j.site_id=e.site_id and j.id=e.job_id "
                "where e.site_id=%s and e.job_id=%s and e.state='ready' and j.state='ready' order by e.insert_seq",
                (site_id, report_id),
            )
            return [ReportExport(*row) for row in rows]

    def get_report_export(self, site_id: UUID, export_id: UUID) -> ReportExport | None:
        with self._connection() as conn:
            row = conn.execute(
                "select e.id,e.job_id,e.requester_id,e.format,e.requested_at,e.content from report.exports e "
                "join report.jobs j on j.site_id=e.site_id and j.id=e.job_id "
                "where e.site_id=%s and e.id=%s and e.state='ready' and j.state='ready'",
                (site_id, export_id),
            ).fetchone()
        return ReportExport(*row) if row else None
