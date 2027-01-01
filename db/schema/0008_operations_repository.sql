DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM ops.alerts
    WHERE count < 1 OR first_at > last_at OR state NOT IN ('open','acknowledged','resolved','closed')
  ) THEN
    RAISE EXCEPTION '0008 operations migration: existing ops.alerts violate ck_ops_alert_state; reconcile count, timestamps, and state before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.alerts
    WHERE state IN ('open','acknowledged')
    GROUP BY site_id, rule_id, fingerprint HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION '0008 operations migration: duplicate open ops.alerts exist for (site_id, rule_id, fingerprint); close or merge duplicates before upgrading';
  END IF;
  IF EXISTS (SELECT 1 FROM ops.incidents WHERE state NOT IN ('assigned','resolved','confirmed','closed')) THEN
    RAISE EXCEPTION '0008 operations migration: existing ops.incidents violate ck_ops_incident_state; reconcile states before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.incidents
    WHERE kind IN ('cleaning','hygiene') AND state IN ('confirmed','closed')
  ) THEN
    RAISE EXCEPTION '0008 operations migration: confirmed or closed cleaning/hygiene incidents have no confirmation audit fields; reconcile them before upgrading';
  END IF;
  IF EXISTS (SELECT 1 FROM ops.incidents WHERE state = 'confirmed' AND kind NOT IN ('cleaning','hygiene')) THEN
    RAISE EXCEPTION '0008 operations migration: confirmed incidents of a non-review kind cannot be represented; reconcile them before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.rules r
    WHERE r.enabled AND NOT EXISTS (
      SELECT 1 FROM ops.alerts a
      JOIN ops.notifications n ON n.site_id = a.site_id AND n.alert_id = a.id
      JOIN ops.receipts p ON p.site_id = n.site_id AND p.notification_id = n.id
      WHERE a.site_id = r.site_id AND a.rule_id = r.id
    )
  ) THEN
    RAISE EXCEPTION '0008 operations migration: enabled ops.rules have no recoverable recipients; add recipients before upgrading';
  END IF;
  IF EXISTS (
    SELECT job_id FROM (
      SELECT job_id, site_id FROM report.job_sites
      UNION
      SELECT job_id, site_id FROM report.facts
    ) scopes
    GROUP BY job_id HAVING count(DISTINCT site_id) > 1
  ) THEN
    RAISE EXCEPTION '0008 operations migration: existing report.jobs or report.facts span multiple sites; split or reconcile jobs before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM report.jobs j
    WHERE (j.filters ? 'from_day') <> (j.filters ? 'to_day')
       OR ((j.filters ? 'from_day') AND (
         coalesce(j.filters->>'from_day','') !~ '^\d{4}-\d{2}-\d{2}$'
         OR coalesce(j.filters->>'to_day','') !~ '^\d{4}-\d{2}-\d{2}$'
       ))
  ) THEN
    RAISE EXCEPTION '0008 operations migration: report.jobs contains an incomplete or invalid date range in filters; reconcile it before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.notifications
    WHERE alert_id IS NOT NULL AND purpose = 'alert'
    GROUP BY site_id, alert_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION '0008 operations migration: multiple alert notifications exist for an alert; merge notifications before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.receipts r
    JOIN ops.notifications n ON n.site_id = r.site_id AND n.id = r.notification_id
    WHERE n.alert_id IS NOT NULL
    GROUP BY r.site_id, n.alert_id, r.recipient_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION '0008 operations migration: duplicate alert receipts exist for one recipient; merge receipts before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.incidents
    WHERE alert_id IS NOT NULL AND state <> 'closed'
    GROUP BY site_id, alert_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION '0008 operations migration: multiple open incidents exist for an alert; reconcile them before upgrading';
  END IF;
  IF EXISTS (
    SELECT 1 FROM ops.incidents
    WHERE state = 'closed' AND (closed_by_id IS NULL OR closed_at IS NULL)
  ) THEN
    RAISE EXCEPTION '0008 operations migration: closed incidents lack a closing actor or timestamp; reconcile them before upgrading';
  END IF;
END $$;

ALTER TABLE iot.sources ADD COLUMN name text;
ALTER TABLE iot.sources ADD COLUMN alert_rule_id uuid;
ALTER TABLE iot.sources ADD COLUMN last_measured_at timestamptz;
ALTER TABLE iot.sources ADD COLUMN last_received_at timestamptz;
ALTER TABLE iot.sources ADD COLUMN last_finalized_at timestamptz;
UPDATE iot.sources SET name = code;
ALTER TABLE iot.sources ALTER COLUMN name SET NOT NULL;
ALTER TABLE iot.sources ALTER COLUMN endpoint_id DROP NOT NULL;
ALTER TABLE iot.sources ADD CONSTRAINT fk_sources_alert_rule_id
  FOREIGN KEY (site_id, alert_rule_id) REFERENCES ops.rules(site_id, id) ON DELETE RESTRICT;
ALTER TABLE iot.sources ADD CONSTRAINT ck_ops_sources_period CHECK (period_s > 0 AND grace_s >= 0);
ALTER TABLE iot.sources ADD CONSTRAINT ck_ops_sources_freshness_times
  CHECK (last_measured_at IS NULL OR last_received_at IS NULL OR last_measured_at <= last_received_at);

ALTER TABLE iot.fresh_checks ADD COLUMN alert_suppressed boolean NOT NULL DEFAULT false;
ALTER TABLE iot.fresh_checks ADD COLUMN suppression_reason text;
ALTER TABLE iot.fresh_checks DROP CONSTRAINT IF EXISTS fresh_checks_source_id_expected_at_key;
ALTER TABLE iot.fresh_checks ADD CONSTRAINT uq_fresh_checks_site_source_expected
  UNIQUE (site_id, source_id, expected_at);
ALTER TABLE iot.fresh_checks ADD CONSTRAINT ck_ops_fresh_checks_result CHECK (result IN ('fresh','stale','missing'));
ALTER TABLE iot.fresh_checks ADD CONSTRAINT ck_ops_fresh_checks_suppression
  CHECK ((alert_suppressed = false AND suppression_reason IS NULL)
      OR (alert_suppressed = true AND suppression_reason IS NOT NULL AND suppression_reason <> ''));

ALTER TABLE ops.rules ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.alerts ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.signals ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.incidents ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.actions ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.notifications ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE ops.receipts ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE iot.sources ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE iot.fresh_checks ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;

CREATE TABLE ops.rule_recipients (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  insert_seq bigint GENERATED BY DEFAULT AS IDENTITY,
  site_id uuid NOT NULL,
  rule_id uuid NOT NULL,
  recipient_id uuid NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (site_id, id),
  UNIQUE (site_id, rule_id, recipient_id),
  CONSTRAINT fk_ops_rule_recipients_site FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ops_rule_recipients_rule FOREIGN KEY (site_id, rule_id) REFERENCES ops.rules(site_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_ops_rule_recipients_user FOREIGN KEY (recipient_id) REFERENCES iam.users(id) ON DELETE RESTRICT
);
INSERT INTO ops.rule_recipients (site_id, rule_id, recipient_id)
SELECT DISTINCT a.site_id, a.rule_id, p.recipient_id
FROM ops.alerts a
JOIN ops.notifications n ON n.site_id = a.site_id AND n.alert_id = a.id
JOIN ops.receipts p ON p.site_id = n.site_id AND p.notification_id = n.id
ORDER BY a.site_id, a.rule_id, p.recipient_id;

ALTER TABLE ops.alerts ADD CONSTRAINT ck_ops_alert_state
  CHECK (count > 0 AND first_at <= last_at AND state IN ('open','acknowledged','resolved','closed'));
CREATE UNIQUE INDEX uq_ops_open_alert_fingerprint
  ON ops.alerts (site_id, rule_id, fingerprint) WHERE state IN ('open','acknowledged');
CREATE UNIQUE INDEX uq_ops_notification_alert
  ON ops.notifications (site_id, alert_id) WHERE alert_id IS NOT NULL AND purpose = 'alert';
ALTER TABLE ops.receipts ADD COLUMN alert_id uuid;
UPDATE ops.receipts r SET alert_id = n.alert_id
FROM ops.notifications n
WHERE n.site_id = r.site_id AND n.id = r.notification_id;
ALTER TABLE ops.receipts ADD CONSTRAINT fk_ops_receipts_alert
  FOREIGN KEY (site_id, alert_id) REFERENCES ops.alerts(site_id, id) ON DELETE RESTRICT;
CREATE UNIQUE INDEX uq_ops_receipts_alert_recipient
  ON ops.receipts (site_id, alert_id, recipient_id) WHERE alert_id IS NOT NULL;

ALTER TABLE ops.incidents ADD COLUMN requires_confirmation boolean NOT NULL DEFAULT false;
ALTER TABLE ops.incidents ADD COLUMN confirmed_by_id uuid;
ALTER TABLE ops.incidents ADD COLUMN confirmed_at timestamptz;
UPDATE ops.incidents SET requires_confirmation = kind IN ('cleaning','hygiene');
ALTER TABLE ops.incidents ADD CONSTRAINT fk_ops_incidents_confirmed_by
  FOREIGN KEY (confirmed_by_id) REFERENCES iam.users(id) ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT ck_ops_incident_state
  CHECK (state IN ('assigned','resolved','confirmed','closed'));
ALTER TABLE ops.incidents ADD CONSTRAINT ck_ops_incident_confirmation
  CHECK (
    (confirmed_by_id IS NULL) = (confirmed_at IS NULL)
    AND (state <> 'confirmed' OR requires_confirmation)
    AND (state NOT IN ('confirmed','closed') OR NOT requires_confirmation
         OR (confirmed_by_id IS NOT NULL AND confirmed_at IS NOT NULL))
    AND (state <> 'closed' OR (closed_by_id IS NOT NULL AND closed_at IS NOT NULL))
  );
CREATE UNIQUE INDEX uq_ops_open_incident_alert
  ON ops.incidents (site_id, alert_id) WHERE alert_id IS NOT NULL AND state <> 'closed';

ALTER TABLE report.jobs ADD COLUMN site_id uuid;
UPDATE report.jobs j SET site_id = scope.site_id
FROM (
  SELECT DISTINCT job_id, site_id FROM (
    SELECT job_id, site_id FROM report.job_sites
    UNION
    SELECT job_id, site_id FROM report.facts
  ) known_sites
) scope
WHERE scope.job_id = j.id;
ALTER TABLE report.jobs ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE report.jobs ADD CONSTRAINT uq_report_jobs_site_id_id UNIQUE (site_id, id);
ALTER TABLE report.jobs ADD CONSTRAINT fk_report_jobs_site_id FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT;

ALTER TABLE report.job_sites ADD CONSTRAINT fk_report_job_sites_job_site
  FOREIGN KEY (site_id, job_id) REFERENCES report.jobs(site_id, id) ON DELETE RESTRICT;
ALTER TABLE report.facts ADD CONSTRAINT fk_report_facts_job_site
  FOREIGN KEY (site_id, job_id) REFERENCES report.jobs(site_id, id) ON DELETE RESTRICT;
ALTER TABLE report.exports ADD COLUMN site_id uuid;
UPDATE report.exports e SET site_id = j.site_id
FROM report.jobs j WHERE j.id = e.job_id;
ALTER TABLE report.exports ADD COLUMN content text NOT NULL DEFAULT '';
ALTER TABLE report.exports ADD COLUMN insert_seq bigint GENERATED BY DEFAULT AS IDENTITY;
ALTER TABLE report.exports ADD CONSTRAINT uq_report_exports_site_id_id UNIQUE (site_id, id);
ALTER TABLE report.exports ADD CONSTRAINT fk_report_exports_site_id FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT;
ALTER TABLE report.exports ADD CONSTRAINT fk_report_exports_job_site
  FOREIGN KEY (site_id, job_id) REFERENCES report.jobs(site_id, id) ON DELETE RESTRICT;

INSERT INTO report.definitions (code, revision, title, formula, unit)
VALUES ('OPS_SNAPSHOT', 1, 'Operations snapshot', '{"kind":"stored_snapshot"}'::jsonb, 'mixed')
ON CONFLICT (code, revision) DO NOTHING;

UPDATE report.jobs j SET state = 'legacy_unavailable'
WHERE j.site_id IS NULL
   OR j.state NOT IN ('ready','legacy_unavailable','failed','expired')
   OR NOT (j.filters ? 'from_day' AND j.filters ? 'to_day')
   OR NOT EXISTS (
     SELECT 1 FROM report.facts f WHERE f.job_id = j.id AND f.site_id = j.site_id
       AND f.source_type = 'operations_snapshot' AND f.source_id = j.id AND f.dimension = 'actual'
   )
   OR NOT EXISTS (
     SELECT 1 FROM report.facts f WHERE f.job_id = j.id AND f.site_id = j.site_id
       AND f.source_type = 'operations_snapshot' AND f.source_id = j.id AND f.dimension = 'comparison'
   )
   OR NOT EXISTS (
     SELECT 1 FROM report.facts f WHERE f.job_id = j.id AND f.site_id = j.site_id
       AND f.source_type = 'operations_snapshot' AND f.source_id = j.id AND f.dimension = 'units'
   );
UPDATE report.exports SET state = 'legacy_unavailable' WHERE content = '';
UPDATE report.exports SET state = 'legacy_unavailable'
WHERE state NOT IN ('requested','ready','failed','expired','legacy_unavailable');
ALTER TABLE report.jobs ADD CONSTRAINT ck_report_jobs_snapshot_state
  CHECK (state IN ('ready','legacy_unavailable','failed','expired'));
ALTER TABLE report.jobs ADD CONSTRAINT ck_report_jobs_site_scope
  CHECK (state = 'legacy_unavailable' OR site_id IS NOT NULL);
ALTER TABLE report.exports ADD CONSTRAINT ck_report_exports_snapshot_state
  CHECK (state IN ('requested','ready','failed','expired','legacy_unavailable'));
ALTER TABLE report.exports ADD CONSTRAINT ck_report_exports_site_scope
  CHECK (state = 'legacy_unavailable' OR site_id IS NOT NULL);

UPDATE ops.rules r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.rules) ranked WHERE ranked.id = r.id;
UPDATE ops.alerts r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.alerts) ranked WHERE ranked.id = r.id;
UPDATE ops.signals r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.signals) ranked WHERE ranked.id = r.id;
UPDATE ops.incidents r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.incidents) ranked WHERE ranked.id = r.id;
UPDATE ops.actions r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.actions) ranked WHERE ranked.id = r.id;
UPDATE ops.notifications r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.notifications) ranked WHERE ranked.id = r.id;
UPDATE ops.receipts r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM ops.receipts) ranked WHERE ranked.id = r.id;
UPDATE iot.sources r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM iot.sources) ranked WHERE ranked.id = r.id;
UPDATE iot.fresh_checks r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM iot.fresh_checks) ranked WHERE ranked.id = r.id;
UPDATE report.jobs r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM report.jobs) ranked WHERE ranked.id = r.id;
UPDATE report.exports r SET insert_seq = ranked.seq
FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) seq FROM report.exports) ranked WHERE ranked.id = r.id;
