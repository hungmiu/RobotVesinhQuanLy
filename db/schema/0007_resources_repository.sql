-- Resources repository fields missing from the initial UC 02 schema.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM fleet.placements WHERE isempty(valid) OR lower_inf(valid) OR NOT lower_inc(valid) OR upper_inc(valid)) THEN
    RAISE EXCEPTION '0007 resources migration: fleet.placements contains an invalid validity range';
  END IF;
  IF EXISTS (SELECT 1 FROM fleet.runs WHERE end_at IS NOT NULL AND end_at < start_at) THEN
    RAISE EXCEPTION '0007 resources migration: fleet.runs contains end_at before start_at';
  END IF;
  IF EXISTS (SELECT 1 FROM fleet.runs WHERE area_m2 < 0 OR minutes < 0) THEN
    RAISE EXCEPTION '0007 resources migration: fleet.runs contains negative area_m2 or minutes';
  END IF;
  IF EXISTS (SELECT 1 FROM clean.assignments WHERE isempty("window") OR NOT lower_inc("window") OR upper_inc("window")) THEN
    RAISE EXCEPTION '0007 resources migration: clean.assignments contains an invalid window range';
  END IF;
  IF EXISTS (SELECT 1 FROM iot.bindings WHERE upper_inf("window") = false AND upper("window") <= lower("window")) THEN
    RAISE EXCEPTION '0007 resources migration: iot.bindings contains an empty or reversed window';
  END IF;
  IF EXISTS (SELECT 1 FROM iot.staff_now WHERE expires_at <= received_at OR measured_at > received_at) THEN
    RAISE EXCEPTION '0007 resources migration: iot.staff_now contains invalid measurement times';
  END IF;
  IF EXISTS (
    SELECT 1 FROM iot.staff_now n
    LEFT JOIN iot.bindings b ON b.site_id = n.site_id AND b.id = n.binding_id
    LEFT JOIN iot.devices d ON d.id = n.source_id
    LEFT JOIN org.sites s ON s.id = n.site_id
    LEFT JOIN org.site_groups g ON g.id = s.group_id
    LEFT JOIN fleet.employees e ON e.id = n.employee_id
    WHERE d.id IS NULL OR b.id IS NULL OR b.device_id <> n.source_id
       OR b.employee_id <> n.employee_id OR d.org_id <> g.org_id OR e.org_id <> g.org_id
  ) THEN
    RAISE EXCEPTION '0007 resources migration: iot.staff_now rows do not match the bound wearable device, employee, and site organization; reconcile legacy rows before migration';
  END IF;
  IF EXISTS (
    SELECT robot_id FROM fleet.placements
    WHERE upper_inf(valid)
    GROUP BY robot_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION '0007 resources migration: more than one open placement exists for a robot';
  END IF;
END $$;

ALTER TABLE clean.assignments ADD COLUMN required_skill text;
ALTER TABLE clean.assignments ADD COLUMN required_capability text;
ALTER TABLE clean.assignments ADD COLUMN obligation_id uuid;
ALTER TABLE clean.assignments ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE clean.assignments ADD CONSTRAINT ck_resources_assignment_window CHECK (NOT isempty("window") AND lower_inc("window") AND NOT upper_inc("window"));
ALTER TABLE clean.assignments ADD CONSTRAINT fk_resources_assignments_obligation FOREIGN KEY (site_id, obligation_id) REFERENCES contract.obligations(site_id, id) ON DELETE RESTRICT;

ALTER TABLE fleet.employees ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.models ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.robots ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.placements ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.placements ADD CONSTRAINT ck_resources_placement_window CHECK (NOT isempty(valid) AND NOT lower_inf(valid) AND lower_inc(valid) AND NOT upper_inc(valid));
ALTER TABLE fleet.shifts ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.rosters ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.runs ADD COLUMN needs_reconciliation boolean NOT NULL DEFAULT false;
ALTER TABLE fleet.runs ADD COLUMN obligation_recorded boolean NOT NULL DEFAULT false;
UPDATE fleet.runs SET needs_reconciliation = (assignment_id IS NULL);
ALTER TABLE fleet.runs ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.runs ADD CONSTRAINT ck_resources_run_window CHECK (end_at IS NULL OR end_at >= start_at);
ALTER TABLE fleet.runs ADD CONSTRAINT ck_resources_run_quantities CHECK ((area_m2 IS NULL OR area_m2 >= 0) AND (minutes IS NULL OR minutes >= 0));
ALTER TABLE fleet.maintenance ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.commands ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE fleet.command_events ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE iot.devices ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE iot.bindings ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE iot.bindings ADD CONSTRAINT ck_resources_binding_window CHECK (NOT isempty("window") AND lower_inc("window") AND NOT upper_inc("window"));
ALTER TABLE iot.staff_now ADD COLUMN calibrated boolean NOT NULL DEFAULT false;
ALTER TABLE iot.staff_now ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE iot.staff_now ADD CONSTRAINT ck_resources_staff_now_times CHECK (expires_at > received_at AND measured_at <= received_at);
ALTER TABLE iot.staff_now DROP CONSTRAINT fk_staff_now_source_id;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_resources_staff_now_device_id FOREIGN KEY (source_id) REFERENCES iot.devices(id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX uq_resources_one_open_placement_per_robot
  ON fleet.placements (robot_id) WHERE upper_inf(valid);

CREATE TABLE fleet.reworks (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  ver bigint NOT NULL DEFAULT 1,
  site_id uuid NOT NULL,
  assignment_id uuid NOT NULL,
  location text NOT NULL,
  reason text NOT NULL,
  created_by_id uuid NOT NULL,
  state text NOT NULL,
  handler_id uuid,
  completed_by_id uuid,
  reviewer_id uuid,
  insert_seq bigint GENERATED ALWAYS AS IDENTITY,
  PRIMARY KEY (id),
  UNIQUE (site_id, id),
  CONSTRAINT fk_resources_reworks_site FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_reworks_assignment FOREIGN KEY (site_id, assignment_id) REFERENCES clean.assignments(site_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_reworks_creator FOREIGN KEY (created_by_id) REFERENCES iam.users(id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_reworks_handler FOREIGN KEY (handler_id) REFERENCES fleet.employees(id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_reworks_completed FOREIGN KEY (completed_by_id) REFERENCES fleet.employees(id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_reworks_reviewer FOREIGN KEY (reviewer_id) REFERENCES fleet.employees(id) ON DELETE RESTRICT,
  CONSTRAINT ck_resources_reworks_state CHECK (state IN ('open','assigned','waiting_review','verified')),
  CONSTRAINT ck_resources_reworks_completion CHECK ((state NOT IN ('waiting_review','verified')) OR completed_by_id IS NOT NULL),
  CONSTRAINT ck_resources_reworks_review CHECK (state <> 'verified' OR reviewer_id IS NOT NULL)
);

CREATE TABLE fleet.obligation_run_counts (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  site_id uuid NOT NULL,
  obligation_id uuid NOT NULL,
  run_id uuid NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (site_id, obligation_id),
  UNIQUE (site_id, run_id),
  CONSTRAINT fk_resources_obligation_counts_site FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_obligation_counts_obligation FOREIGN KEY (site_id, obligation_id) REFERENCES contract.obligations(site_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_resources_obligation_counts_run FOREIGN KEY (site_id, run_id) REFERENCES fleet.runs(site_id, id) ON DELETE RESTRICT
);

-- One table provides a durable insertion order for all collections returned by the adapter.
CREATE TABLE fleet.resource_order (
  table_name text NOT NULL,
  row_id uuid NOT NULL,
  insert_seq bigint GENERATED ALWAYS AS IDENTITY,
  PRIMARY KEY (table_name, row_id),
  UNIQUE (table_name, insert_seq)
);
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'employees','models','robots','placements','shifts','rosters','assignments','runs',
    'maintenance','commands','command_events','reworks','devices','bindings','staff_now'
  ] LOOP
    EXECUTE format(
      'INSERT INTO fleet.resource_order(table_name,row_id) SELECT %L,id FROM %s ORDER BY created_at,id ON CONFLICT DO NOTHING',
      t, CASE WHEN t = 'assignments' THEN 'clean.assignments' WHEN t IN ('devices','bindings','staff_now') THEN 'iot.' || t ELSE 'fleet.' || t END
    );
  END LOOP;
END $$;

CREATE INDEX ix_resources_runs_site_assignment ON fleet.runs (site_id, assignment_id);
CREATE INDEX ix_resources_bindings_site_employee ON iot.bindings (site_id, employee_id);
CREATE INDEX ix_resources_reworks_site_assignment ON fleet.reworks (site_id, assignment_id);
