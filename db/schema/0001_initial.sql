-- Sinh tự động bởi tools/gen_schema.py từ từ điển 96 bảng. KHÔNG sửa tay.
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS contract;
CREATE SCHEMA IF NOT EXISTS fleet;
CREATE SCHEMA IF NOT EXISTS iam;
CREATE SCHEMA IF NOT EXISTS iot;
CREATE SCHEMA IF NOT EXISTS mobile;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS org;
CREATE SCHEMA IF NOT EXISTS report;
CREATE SCHEMA IF NOT EXISTS stock;
CREATE SCHEMA IF NOT EXISTS sys;
CREATE TABLE org.organizations (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("code")
);
CREATE TABLE org.site_groups (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","code")
);
CREATE TABLE org.sites (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "group_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  "timezone" text NOT NULL,
  "active" boolean NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("group_id","code")
);
CREATE TABLE org.buildings (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE org.floors (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "building_id" uuid NOT NULL,
  "code" text NOT NULL,
  "level" integer NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("building_id","code")
);
CREATE TABLE org.floor_maps (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "floor_id" uuid NOT NULL,
  "revision" integer NOT NULL,
  "file_id" uuid NOT NULL,
  "width_m" numeric(18,4) NOT NULL,
  "height_m" numeric(18,4) NOT NULL,
  "transform" jsonb NOT NULL,
  "valid" tstzrange NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("floor_id","revision")
);
CREATE TABLE org.zones (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "building_id" uuid NOT NULL,
  "floor_id" uuid NOT NULL,
  "code" text NOT NULL,
  "retired_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("building_id","code")
);
CREATE TABLE org.zone_versions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "zone_id" uuid NOT NULL,
  "map_id" uuid,
  "name" text NOT NULL,
  "area_m2" numeric(18,4) NOT NULL,
  "surface" text NOT NULL,
  "hours" jsonb NOT NULL,
  "polygon" jsonb,
  "valid" tstzrange NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE org.teams (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE iam.users (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "issuer" text NOT NULL,
  "subject" text NOT NULL,
  "display_name" text NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("issuer","subject")
);
CREATE TABLE iam.roles (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("code")
);
CREATE TABLE iam.permissions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "code" text NOT NULL,
  "description" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("code")
);
CREATE TABLE iam.role_permissions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "role_id" uuid NOT NULL,
  "permission_id" uuid NOT NULL,
  "conditional" boolean NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("role_id","permission_id")
);
CREATE TABLE iam.grants (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "user_id" uuid NOT NULL,
  "role_id" uuid NOT NULL,
  "team_id" uuid,
  "shift_id" uuid,
  "valid" tstzrange NOT NULL,
  "approval_id" uuid NOT NULL,
  "state" text NOT NULL,
  "policy_ver" integer NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE iam.grant_permissions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "grant_id" uuid NOT NULL,
  "permission_id" uuid NOT NULL,
  "effect" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("grant_id","permission_id")
);
CREATE TABLE iam.grant_scopes (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "grant_id" uuid NOT NULL,
  "scope_kind" text NOT NULL,
  "floor_id" uuid,
  "zone_id" uuid,
  "robot_id" uuid,
  "warehouse_id" uuid,
  "contract_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE iam.approvals (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "kind" text NOT NULL,
  "target_type" text NOT NULL,
  "target_id" uuid NOT NULL,
  "revision" integer NOT NULL,
  "maker_id" uuid NOT NULL,
  "reviewer_id" uuid,
  "decision" text NOT NULL,
  "reason" text,
  "decided_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("kind","target_type","target_id","revision")
);
CREATE TABLE iam.sessions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "user_id" uuid NOT NULL,
  "expires_at" timestamptz NOT NULL,
  "revoked_at" timestamptz,
  PRIMARY KEY ("id")
);
CREATE TABLE contract.customers (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","code")
);
CREATE TABLE contract.contracts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "customer_id" uuid NOT NULL,
  "code" text NOT NULL,
  "start" date NOT NULL,
  "end" date NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("customer_id","code")
);
CREATE TABLE contract.contract_sites (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "contract_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","contract_id")
);
CREATE TABLE contract.terms (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "contract_id" uuid NOT NULL,
  "revision" integer NOT NULL,
  "valid" tstzrange NOT NULL,
  "file_id" uuid NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("contract_id","revision")
);
CREATE TABLE contract.obligations (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "term_id" uuid NOT NULL,
  "zone_ver_id" uuid NOT NULL,
  "service_id" uuid NOT NULL,
  "code" text NOT NULL,
  "unit" text NOT NULL,
  "qty" numeric(18,4) NOT NULL,
  "cadence" jsonb NOT NULL,
  "criteria" jsonb NOT NULL,
  "approval_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","term_id","code")
);
CREATE TABLE contract.occurrences (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "obligation_id" uuid NOT NULL,
  "slot_at" timestamptz NOT NULL,
  "due_at" timestamptz NOT NULL,
  "qty" numeric(18,4) NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("obligation_id","slot_at")
);
CREATE TABLE contract.settlements (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "contract_id" uuid NOT NULL,
  "period" daterange NOT NULL,
  "revision" integer NOT NULL,
  "state" text NOT NULL,
  "previous_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","contract_id","period","revision")
);
CREATE TABLE contract.settlement_lines (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "settlement_id" uuid NOT NULL,
  "occurrence_id" uuid NOT NULL,
  "due_qty" numeric(18,4) NOT NULL,
  "accepted_qty" numeric(18,4) NOT NULL,
  "unit" text NOT NULL,
  "basis" jsonb NOT NULL,
  "reason" text,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("settlement_id","occurrence_id")
);
CREATE TABLE contract.confirmations (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "settlement_id" uuid NOT NULL,
  "side" text NOT NULL,
  "signer_id" uuid NOT NULL,
  "decision" text NOT NULL,
  "at" timestamptz NOT NULL,
  "mandate_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("settlement_id","side")
);
CREATE TABLE clean.services (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  "method" text NOT NULL,
  "evidence_rule" jsonb NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","code")
);
CREATE TABLE clean.plans (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "revision" integer NOT NULL,
  "valid" tstzrange NOT NULL,
  "cadence" jsonb NOT NULL,
  "exclusions" jsonb NOT NULL,
  "state" text NOT NULL,
  "owner_id" uuid NOT NULL,
  "approval_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code","revision")
);
CREATE TABLE clean.slots (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "plan_id" uuid NOT NULL,
  "zone_ver_id" uuid NOT NULL,
  "service_id" uuid NOT NULL,
  "occurrence_id" uuid,
  "start_at" timestamptz NOT NULL,
  "due_at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("plan_id","zone_ver_id","service_id","start_at")
);
CREATE TABLE clean.orders (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "slot_id" uuid,
  "occurrence_id" uuid,
  "zone_ver_id" uuid NOT NULL,
  "source" text NOT NULL,
  "approval_id" uuid,
  "priority" integer NOT NULL,
  "due_at" timestamptz NOT NULL,
  "state" text NOT NULL,
  "closed_at" timestamptz,
  "maker_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code"),
  UNIQUE ("slot_id")
);
CREATE TABLE clean.items (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "order_id" uuid NOT NULL,
  "service_id" uuid NOT NULL,
  "mandatory" boolean NOT NULL,
  "qty" numeric(18,4) NOT NULL,
  "unit" text NOT NULL,
  "state" text NOT NULL,
  "progress" numeric(18,4) NOT NULL,
  "parent_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE clean.assignments (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "item_id" uuid NOT NULL,
  "owner_id" uuid NOT NULL,
  "robot_id" uuid,
  "shift_id" uuid NOT NULL,
  "window" tstzrange NOT NULL,
  "state" text NOT NULL,
  "response_note" text,
  "assigned_by_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE clean.order_history (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "order_id" uuid NOT NULL,
  "item_id" uuid,
  "actor_id" uuid,
  "old_state" text,
  "new_state" text NOT NULL,
  "event_at" timestamptz NOT NULL,
  "reason" text,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE clean.inspections (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "order_id" uuid NOT NULL,
  "attempt" integer NOT NULL,
  "inspector_id" uuid NOT NULL,
  "verdict" text NOT NULL,
  "checklist" jsonb NOT NULL,
  "at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("order_id","attempt")
);
CREATE TABLE clean.reworks (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "item_id" uuid NOT NULL,
  "inspection_id" uuid,
  "followup_id" uuid NOT NULL,
  "reason" text NOT NULL,
  "location" jsonb NOT NULL,
  "file_id" uuid,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("followup_id")
);
CREATE TABLE clean.handovers (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "from_shift_id" uuid NOT NULL,
  "to_shift_id" uuid NOT NULL,
  "sender_id" uuid NOT NULL,
  "receiver_id" uuid,
  "accepted_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE clean.handover_lines (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "handover_id" uuid NOT NULL,
  "order_id" uuid NOT NULL,
  "note" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("handover_id","order_id")
);
CREATE TABLE fleet.employees (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "user_id" uuid,
  "code" text NOT NULL,
  "name" text NOT NULL,
  "skills" jsonb NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","code")
);
CREATE TABLE fleet.shifts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "window" tstzrange NOT NULL,
  "team_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code","window")
);
CREATE TABLE fleet.rosters (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "employee_id" uuid NOT NULL,
  "shift_id" uuid NOT NULL,
  "mode" text NOT NULL,
  "window" tstzrange NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE fleet.vendors (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("code")
);
CREATE TABLE fleet.models (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "vendor_id" uuid NOT NULL,
  "code" text NOT NULL,
  "capabilities" jsonb NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("vendor_id","code")
);
CREATE TABLE fleet.robots (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "model_id" uuid NOT NULL,
  "serial" text NOT NULL,
  "asset_code" text NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("model_id","serial"),
  UNIQUE ("asset_code")
);
CREATE TABLE fleet.placements (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "robot_id" uuid NOT NULL,
  "local_code" text NOT NULL,
  "vendor_ref" text NOT NULL,
  "valid" tstzrange NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE fleet.docks (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "floor_id" uuid NOT NULL,
  "vendor_ref" text NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE fleet.robot_state (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "mode" text NOT NULL,
  "technical" text NOT NULL,
  "connectivity" text NOT NULL,
  "battery" numeric(18,4),
  "progress" numeric(18,4),
  "measured_at" timestamptz NOT NULL,
  "received_at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("placement_id")
);
CREATE TABLE fleet.maintenance (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "technician_id" uuid NOT NULL,
  "reason" text NOT NULL,
  "state" text NOT NULL,
  "test_result" text,
  "returned_at" timestamptz,
  "accepted_by_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE fleet.runs (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "assignment_id" uuid,
  "source_id" uuid NOT NULL,
  "external_run" text NOT NULL,
  "start_at" timestamptz NOT NULL,
  "end_at" timestamptz,
  "status" text NOT NULL,
  "area_m2" numeric(18,4),
  "minutes" numeric(18,4),
  "warning" boolean NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("placement_id","source_id","external_run")
);
CREATE TABLE fleet.leases (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "robot_id" uuid NOT NULL,
  "grant_id" uuid NOT NULL,
  "holder_id" uuid NOT NULL,
  "window" tstzrange NOT NULL,
  "epoch" integer NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("robot_id","epoch")
);
CREATE TABLE fleet.commands (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "assignment_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "lease_id" uuid NOT NULL,
  "actor_id" uuid NOT NULL,
  "request_id" uuid NOT NULL,
  "action" text NOT NULL,
  "body_hash" text NOT NULL,
  "vendor_cmd" text,
  "state" text NOT NULL,
  "sent_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","request_id")
);
CREATE TABLE fleet.command_events (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "command_id" uuid NOT NULL,
  "status" text NOT NULL,
  "at" timestamptz NOT NULL,
  "source_ref" text,
  "detail" text,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE iot.sources (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "endpoint_id" uuid NOT NULL,
  "code" text NOT NULL,
  "kind" text NOT NULL,
  "period_s" integer NOT NULL,
  "grace_s" integer NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE iot.devices (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "serial" text NOT NULL,
  "kind" text NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","serial")
);
CREATE TABLE iot.bindings (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "device_id" uuid NOT NULL,
  "employee_id" uuid NOT NULL,
  "shift_id" uuid NOT NULL,
  "window" tstzrange NOT NULL,
  "issued_by_id" uuid NOT NULL,
  "returned_at" timestamptz,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE iot.staff_now (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "binding_id" uuid NOT NULL,
  "employee_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "floor_id" uuid NOT NULL,
  "zone_id" uuid,
  "map_id" uuid,
  "x" numeric(18,4),
  "y" numeric(18,4),
  "accuracy" numeric(18,4),
  "precision" text NOT NULL,
  "measured_at" timestamptz NOT NULL,
  "received_at" timestamptz NOT NULL,
  "expires_at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("employee_id")
);
CREATE TABLE iot.robot_now (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "floor_id" uuid NOT NULL,
  "map_id" uuid,
  "zone_id" uuid,
  "x" numeric(18,4),
  "y" numeric(18,4),
  "measured_at" timestamptz NOT NULL,
  "expires_at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("placement_id")
);
CREATE TABLE iot.telemetry (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "placement_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "event_key" text NOT NULL,
  "measured_at" timestamptz NOT NULL,
  "received_at" timestamptz NOT NULL,
  "battery" numeric(18,4),
  "mode" text NOT NULL,
  "fault" text,
  PRIMARY KEY ("id","measured_at")
) PARTITION BY RANGE ("measured_at");
CREATE TABLE iot.telemetry_default PARTITION OF iot.telemetry DEFAULT;
CREATE TABLE iot.fresh_checks (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "expected_at" timestamptz NOT NULL,
  "last_measure" timestamptz,
  "result" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("source_id","expected_at")
);
CREATE TABLE ops.rules (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "source_kind" text NOT NULL,
  "threshold" jsonb NOT NULL,
  "severity" text NOT NULL,
  "ack_s" integer NOT NULL,
  "enabled" boolean NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE ops.alerts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "rule_id" uuid NOT NULL,
  "fingerprint" text NOT NULL,
  "first_at" timestamptz NOT NULL,
  "last_at" timestamptz NOT NULL,
  "count" integer NOT NULL,
  "state" text NOT NULL,
  "owner_id" uuid,
  "ack_due" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE ops.signals (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "alert_id" uuid NOT NULL,
  "event_key" text NOT NULL,
  "at" timestamptz NOT NULL,
  "source_id" uuid,
  "summary" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","event_key")
);
CREATE TABLE ops.incidents (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "alert_id" uuid,
  "order_id" uuid,
  "placement_id" uuid,
  "kind" text NOT NULL,
  "assignee_id" uuid NOT NULL,
  "state" text NOT NULL,
  "due_at" timestamptz NOT NULL,
  "closed_by_id" uuid,
  "closed_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE ops.actions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "incident_id" uuid NOT NULL,
  "actor_id" uuid NOT NULL,
  "at" timestamptz NOT NULL,
  "action" text NOT NULL,
  "note" text NOT NULL,
  "file_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE ops.notifications (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "alert_id" uuid,
  "purpose" text NOT NULL,
  "channel" text NOT NULL,
  "created_by_id" uuid,
  "message" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE ops.receipts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "notification_id" uuid NOT NULL,
  "recipient_id" uuid NOT NULL,
  "state" text NOT NULL,
  "sent_at" timestamptz,
  "read_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("notification_id","recipient_id")
);
CREATE TABLE mobile.checkpoints (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "zone_id" uuid NOT NULL,
  "code" text NOT NULL,
  "valid" tstzrange NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE mobile.checkins (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "assignment_id" uuid NOT NULL,
  "checkpoint_id" uuid,
  "method" text NOT NULL,
  "at" timestamptz NOT NULL,
  "reason" text,
  "reviewer_id" uuid,
  "decision" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE mobile.evidence (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "assignment_id" uuid NOT NULL,
  "file_id" uuid NOT NULL,
  "kind" text NOT NULL,
  "captured_at" timestamptz NOT NULL,
  "uploaded_by_id" uuid NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("assignment_id","file_id","kind")
);
CREATE TABLE mobile.sync_ops (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "actor_id" uuid NOT NULL,
  "client_id" uuid NOT NULL,
  "op_id" uuid NOT NULL,
  "assignment_id" uuid NOT NULL,
  "base_ver" integer NOT NULL,
  "kind" text NOT NULL,
  "body_hash" text NOT NULL,
  "happened_at" timestamptz NOT NULL,
  "received_at" timestamptz NOT NULL,
  "state" text NOT NULL,
  "result" jsonb,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","actor_id","client_id","op_id")
);
CREATE TABLE stock.warehouses (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE stock.materials (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "code" text NOT NULL,
  "name" text NOT NULL,
  "base_unit" text NOT NULL,
  "compatible" jsonb NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("org_id","code")
);
CREATE TABLE stock.conversions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "material_id" uuid NOT NULL,
  "pack" text NOT NULL,
  "factor" numeric(18,4) NOT NULL,
  "valid" tstzrange NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE stock.lots (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "material_id" uuid NOT NULL,
  "code" text NOT NULL,
  "expires_on" date,
  PRIMARY KEY ("id"),
  UNIQUE ("material_id","code")
);
CREATE TABLE stock.balances (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "warehouse_id" uuid NOT NULL,
  "lot_id" uuid NOT NULL,
  "on_hand" numeric(18,4) NOT NULL,
  "reserved" numeric(18,4) NOT NULL,
  "minimum" numeric(18,4) NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("warehouse_id","lot_id")
);
CREATE TABLE stock.documents (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "warehouse_id" uuid NOT NULL,
  "code" text NOT NULL,
  "kind" text NOT NULL,
  "state" text NOT NULL,
  "actor_id" uuid NOT NULL,
  "recipient_id" uuid,
  "team_id" uuid,
  "robot_id" uuid,
  "posted_at" timestamptz,
  "transfer_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE stock.lines (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "document_id" uuid NOT NULL,
  "lot_id" uuid NOT NULL,
  "qty" numeric(18,4) NOT NULL,
  "factor" numeric(18,4) NOT NULL,
  "base_qty" numeric(18,4) NOT NULL,
  "original_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE stock.transfers (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "from_wh_id" uuid NOT NULL,
  "to_wh_id" uuid NOT NULL,
  "lot_id" uuid NOT NULL,
  "shipped" numeric(18,4) NOT NULL,
  "received" numeric(18,4) NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE stock.consumptions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "issue_id" uuid NOT NULL,
  "assignment_id" uuid,
  "maintenance_id" uuid,
  "qty" numeric(18,4),
  "held_qty" numeric(18,4),
  "source" text NOT NULL,
  "verified_by_id" uuid,
  "at" timestamptz NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE stock.counts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "warehouse_id" uuid NOT NULL,
  "lot_id" uuid NOT NULL,
  "expected" numeric(18,4) NOT NULL,
  "actual" numeric(18,4) NOT NULL,
  "counted_by_id" uuid NOT NULL,
  "approval_id" uuid,
  "adjustment_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE stock.replenishments (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "warehouse_id" uuid NOT NULL,
  "material_id" uuid NOT NULL,
  "qty" numeric(18,4) NOT NULL,
  "state" text NOT NULL,
  "maker_id" uuid NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE report.definitions (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "code" text NOT NULL,
  "revision" integer NOT NULL,
  "title" text NOT NULL,
  "formula" jsonb NOT NULL,
  "unit" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("code","revision")
);
CREATE TABLE report.jobs (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "definition_id" uuid NOT NULL,
  "creator_id" uuid NOT NULL,
  "filters" jsonb NOT NULL,
  "as_of" timestamptz NOT NULL,
  "state" text NOT NULL,
  "expires_at" timestamptz NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE report.job_sites (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "job_id" uuid NOT NULL,
  "policy_ver" integer NOT NULL,
  "coverage" text NOT NULL,
  "last_at" timestamptz,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("job_id","site_id")
);
CREATE TABLE report.facts (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "job_id" uuid NOT NULL,
  "source_type" text NOT NULL,
  "source_id" uuid NOT NULL,
  "dimension" text NOT NULL,
  "day" date NOT NULL,
  "measures" jsonb NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("job_id","site_id","source_type","source_id","dimension")
);
CREATE TABLE report.exports (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "job_id" uuid NOT NULL,
  "requester_id" uuid NOT NULL,
  "format" text NOT NULL,
  "state" text NOT NULL,
  "file_id" uuid,
  "requested_at" timestamptz NOT NULL,
  "expires_at" timestamptz NOT NULL,
  "reason" text,
  PRIMARY KEY ("id")
);
CREATE TABLE sys.endpoints (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "vendor_id" uuid,
  "code" text NOT NULL,
  "kind" text NOT NULL,
  "secret_ref" text NOT NULL,
  "storage_location" text NOT NULL,
  "approval_id" uuid NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","code")
);
CREATE TABLE sys.capabilities (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "endpoint_id" uuid NOT NULL,
  "action" text NOT NULL,
  "enabled" boolean NOT NULL,
  "verified_at" timestamptz,
  "evidence_ref" text,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("endpoint_id","action")
);
CREATE TABLE sys.files (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "org_id" uuid NOT NULL,
  "site_id" uuid,
  "object_key" text NOT NULL,
  "mime" text NOT NULL,
  "size_bytes" bigint NOT NULL,
  "digest" text NOT NULL,
  "state" text NOT NULL,
  "purpose" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("object_key")
);
CREATE TABLE sys.inbox (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "event_key" text NOT NULL,
  "received_at" timestamptz NOT NULL,
  "status" text NOT NULL,
  "reason" text,
  "body_hash" text,
  "result_id" uuid,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("source_id","event_key")
);
CREATE TABLE sys.outbox (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "kind" text NOT NULL,
  "entity_id" uuid NOT NULL,
  "entity_ver" integer NOT NULL,
  "available_at" timestamptz NOT NULL,
  "attempts" integer NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id"),
  UNIQUE ("site_id","kind","entity_id","entity_ver")
);
CREATE TABLE sys.outages (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "source_id" uuid NOT NULL,
  "start_at" timestamptz NOT NULL,
  "end_at" timestamptz,
  "reason" text NOT NULL,
  "pending" integer NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
CREATE TABLE sys.audit_log (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid,
  "actor_id" uuid,
  "action" text NOT NULL,
  "target_id" uuid,
  "at" timestamptz NOT NULL,
  "result" text NOT NULL,
  "reason" text,
  "trace_id" uuid NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE sys.backups (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "kind" text NOT NULL,
  "started_at" timestamptz NOT NULL,
  "finished_at" timestamptz,
  "recovery_point" timestamptz,
  "manifest_ref" text NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE sys.restores (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "backup_id" uuid NOT NULL,
  "environment" text NOT NULL,
  "approval_id" uuid,
  "started_at" timestamptz NOT NULL,
  "finished_at" timestamptz,
  "checks" jsonb NOT NULL,
  "state" text NOT NULL,
  PRIMARY KEY ("id")
);
CREATE TABLE sys.changes (
  "id" uuid NOT NULL DEFAULT gen_random_uuid(),
  "created_at" timestamptz NOT NULL DEFAULT now(),
  "ver" bigint NOT NULL DEFAULT 1,
  "site_id" uuid NOT NULL,
  "component" text NOT NULL,
  "operator_id" uuid NOT NULL,
  "before_ref" text NOT NULL,
  "after_ref" text NOT NULL,
  "at" timestamptz NOT NULL,
  "checks" jsonb NOT NULL,
  "status" text NOT NULL,
  PRIMARY KEY ("id"),
  UNIQUE ("site_id","id")
);
ALTER TABLE org.site_groups ADD CONSTRAINT fk_site_groups_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE org.sites ADD CONSTRAINT fk_sites_group_id FOREIGN KEY ("group_id") REFERENCES org.site_groups("id") ON DELETE RESTRICT;
ALTER TABLE org.buildings ADD CONSTRAINT fk_buildings_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE org.floors ADD CONSTRAINT fk_floors_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE org.floors ADD CONSTRAINT fk_floors_building_id FOREIGN KEY ("site_id","building_id") REFERENCES org.buildings("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.floor_maps ADD CONSTRAINT fk_floor_maps_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE org.floor_maps ADD CONSTRAINT fk_floor_maps_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.floor_maps ADD CONSTRAINT fk_floor_maps_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE org.zones ADD CONSTRAINT fk_zones_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE org.zones ADD CONSTRAINT fk_zones_building_id FOREIGN KEY ("site_id","building_id") REFERENCES org.buildings("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.zones ADD CONSTRAINT fk_zones_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.zone_versions ADD CONSTRAINT fk_zone_versions_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE org.zone_versions ADD CONSTRAINT fk_zone_versions_zone_id FOREIGN KEY ("site_id","zone_id") REFERENCES org.zones("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.zone_versions ADD CONSTRAINT fk_zone_versions_map_id FOREIGN KEY ("site_id","map_id") REFERENCES org.floor_maps("site_id","id") ON DELETE RESTRICT;
ALTER TABLE org.teams ADD CONSTRAINT fk_teams_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iam.role_permissions ADD CONSTRAINT fk_role_permissions_role_id FOREIGN KEY ("role_id") REFERENCES iam.roles("id") ON DELETE RESTRICT;
ALTER TABLE iam.role_permissions ADD CONSTRAINT fk_role_permissions_permission_id FOREIGN KEY ("permission_id") REFERENCES iam.permissions("id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_user_id FOREIGN KEY ("user_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_role_id FOREIGN KEY ("role_id") REFERENCES iam.roles("id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_team_id FOREIGN KEY ("site_id","team_id") REFERENCES org.teams("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_shift_id FOREIGN KEY ("site_id","shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grants ADD CONSTRAINT fk_grants_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_permissions ADD CONSTRAINT fk_grant_permissions_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_permissions ADD CONSTRAINT fk_grant_permissions_grant_id FOREIGN KEY ("site_id","grant_id") REFERENCES iam.grants("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_permissions ADD CONSTRAINT fk_grant_permissions_permission_id FOREIGN KEY ("permission_id") REFERENCES iam.permissions("id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_grant_id FOREIGN KEY ("site_id","grant_id") REFERENCES iam.grants("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_zone_id FOREIGN KEY ("site_id","zone_id") REFERENCES org.zones("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_robot_id FOREIGN KEY ("robot_id") REFERENCES fleet.robots("id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_warehouse_id FOREIGN KEY ("site_id","warehouse_id") REFERENCES stock.warehouses("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iam.grant_scopes ADD CONSTRAINT fk_grant_scopes_contract_id FOREIGN KEY ("contract_id") REFERENCES contract.contracts("id") ON DELETE RESTRICT;
ALTER TABLE iam.approvals ADD CONSTRAINT fk_approvals_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iam.approvals ADD CONSTRAINT fk_approvals_maker_id FOREIGN KEY ("maker_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE iam.approvals ADD CONSTRAINT fk_approvals_reviewer_id FOREIGN KEY ("reviewer_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE iam.sessions ADD CONSTRAINT fk_sessions_user_id FOREIGN KEY ("user_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE contract.customers ADD CONSTRAINT fk_customers_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE contract.contracts ADD CONSTRAINT fk_contracts_customer_id FOREIGN KEY ("customer_id") REFERENCES contract.customers("id") ON DELETE RESTRICT;
ALTER TABLE contract.contract_sites ADD CONSTRAINT fk_contract_sites_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.contract_sites ADD CONSTRAINT fk_contract_sites_contract_id FOREIGN KEY ("contract_id") REFERENCES contract.contracts("id") ON DELETE RESTRICT;
ALTER TABLE contract.terms ADD CONSTRAINT fk_terms_contract_id FOREIGN KEY ("contract_id") REFERENCES contract.contracts("id") ON DELETE RESTRICT;
ALTER TABLE contract.terms ADD CONSTRAINT fk_terms_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE contract.obligations ADD CONSTRAINT fk_obligations_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.obligations ADD CONSTRAINT fk_obligations_term_id FOREIGN KEY ("term_id") REFERENCES contract.terms("id") ON DELETE RESTRICT;
ALTER TABLE contract.obligations ADD CONSTRAINT fk_obligations_zone_ver_id FOREIGN KEY ("site_id","zone_ver_id") REFERENCES org.zone_versions("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.obligations ADD CONSTRAINT fk_obligations_service_id FOREIGN KEY ("service_id") REFERENCES clean.services("id") ON DELETE RESTRICT;
ALTER TABLE contract.obligations ADD CONSTRAINT fk_obligations_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.occurrences ADD CONSTRAINT fk_occurrences_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.occurrences ADD CONSTRAINT fk_occurrences_obligation_id FOREIGN KEY ("site_id","obligation_id") REFERENCES contract.obligations("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.settlements ADD CONSTRAINT fk_settlements_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.settlements ADD CONSTRAINT fk_settlements_contract_id FOREIGN KEY ("contract_id") REFERENCES contract.contracts("id") ON DELETE RESTRICT;
ALTER TABLE contract.settlements ADD CONSTRAINT fk_settlements_previous_id FOREIGN KEY ("site_id","previous_id") REFERENCES contract.settlements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.settlement_lines ADD CONSTRAINT fk_settlement_lines_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.settlement_lines ADD CONSTRAINT fk_settlement_lines_settlement_id FOREIGN KEY ("site_id","settlement_id") REFERENCES contract.settlements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.settlement_lines ADD CONSTRAINT fk_settlement_lines_occurrence_id FOREIGN KEY ("site_id","occurrence_id") REFERENCES contract.occurrences("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.confirmations ADD CONSTRAINT fk_confirmations_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE contract.confirmations ADD CONSTRAINT fk_confirmations_settlement_id FOREIGN KEY ("site_id","settlement_id") REFERENCES contract.settlements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE contract.confirmations ADD CONSTRAINT fk_confirmations_signer_id FOREIGN KEY ("signer_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE contract.confirmations ADD CONSTRAINT fk_confirmations_mandate_id FOREIGN KEY ("site_id","mandate_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.services ADD CONSTRAINT fk_services_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE clean.plans ADD CONSTRAINT fk_plans_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.plans ADD CONSTRAINT fk_plans_owner_id FOREIGN KEY ("owner_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.plans ADD CONSTRAINT fk_plans_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.slots ADD CONSTRAINT fk_slots_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.slots ADD CONSTRAINT fk_slots_plan_id FOREIGN KEY ("site_id","plan_id") REFERENCES clean.plans("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.slots ADD CONSTRAINT fk_slots_zone_ver_id FOREIGN KEY ("site_id","zone_ver_id") REFERENCES org.zone_versions("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.slots ADD CONSTRAINT fk_slots_service_id FOREIGN KEY ("service_id") REFERENCES clean.services("id") ON DELETE RESTRICT;
ALTER TABLE clean.slots ADD CONSTRAINT fk_slots_occurrence_id FOREIGN KEY ("site_id","occurrence_id") REFERENCES contract.occurrences("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_slot_id FOREIGN KEY ("site_id","slot_id") REFERENCES clean.slots("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_occurrence_id FOREIGN KEY ("site_id","occurrence_id") REFERENCES contract.occurrences("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_zone_ver_id FOREIGN KEY ("site_id","zone_ver_id") REFERENCES org.zone_versions("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.orders ADD CONSTRAINT fk_orders_maker_id FOREIGN KEY ("maker_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.items ADD CONSTRAINT fk_items_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.items ADD CONSTRAINT fk_items_order_id FOREIGN KEY ("site_id","order_id") REFERENCES clean.orders("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.items ADD CONSTRAINT fk_items_service_id FOREIGN KEY ("service_id") REFERENCES clean.services("id") ON DELETE RESTRICT;
ALTER TABLE clean.items ADD CONSTRAINT fk_items_parent_id FOREIGN KEY ("site_id","parent_id") REFERENCES clean.items("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_item_id FOREIGN KEY ("site_id","item_id") REFERENCES clean.items("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_owner_id FOREIGN KEY ("owner_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_robot_id FOREIGN KEY ("robot_id") REFERENCES fleet.robots("id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_shift_id FOREIGN KEY ("site_id","shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.assignments ADD CONSTRAINT fk_assignments_assigned_by_id FOREIGN KEY ("assigned_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.order_history ADD CONSTRAINT fk_order_history_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.order_history ADD CONSTRAINT fk_order_history_order_id FOREIGN KEY ("site_id","order_id") REFERENCES clean.orders("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.order_history ADD CONSTRAINT fk_order_history_item_id FOREIGN KEY ("site_id","item_id") REFERENCES clean.items("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.order_history ADD CONSTRAINT fk_order_history_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.inspections ADD CONSTRAINT fk_inspections_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.inspections ADD CONSTRAINT fk_inspections_order_id FOREIGN KEY ("site_id","order_id") REFERENCES clean.orders("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.inspections ADD CONSTRAINT fk_inspections_inspector_id FOREIGN KEY ("inspector_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.reworks ADD CONSTRAINT fk_reworks_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.reworks ADD CONSTRAINT fk_reworks_item_id FOREIGN KEY ("site_id","item_id") REFERENCES clean.items("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.reworks ADD CONSTRAINT fk_reworks_inspection_id FOREIGN KEY ("site_id","inspection_id") REFERENCES clean.inspections("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.reworks ADD CONSTRAINT fk_reworks_followup_id FOREIGN KEY ("site_id","followup_id") REFERENCES clean.items("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.reworks ADD CONSTRAINT fk_reworks_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE clean.handovers ADD CONSTRAINT fk_handovers_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.handovers ADD CONSTRAINT fk_handovers_from_shift_id FOREIGN KEY ("site_id","from_shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.handovers ADD CONSTRAINT fk_handovers_to_shift_id FOREIGN KEY ("site_id","to_shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.handovers ADD CONSTRAINT fk_handovers_sender_id FOREIGN KEY ("sender_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.handovers ADD CONSTRAINT fk_handovers_receiver_id FOREIGN KEY ("receiver_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE clean.handover_lines ADD CONSTRAINT fk_handover_lines_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE clean.handover_lines ADD CONSTRAINT fk_handover_lines_handover_id FOREIGN KEY ("site_id","handover_id") REFERENCES clean.handovers("site_id","id") ON DELETE RESTRICT;
ALTER TABLE clean.handover_lines ADD CONSTRAINT fk_handover_lines_order_id FOREIGN KEY ("site_id","order_id") REFERENCES clean.orders("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.employees ADD CONSTRAINT fk_employees_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE fleet.employees ADD CONSTRAINT fk_employees_user_id FOREIGN KEY ("user_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE fleet.shifts ADD CONSTRAINT fk_shifts_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.shifts ADD CONSTRAINT fk_shifts_team_id FOREIGN KEY ("site_id","team_id") REFERENCES org.teams("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.rosters ADD CONSTRAINT fk_rosters_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.rosters ADD CONSTRAINT fk_rosters_employee_id FOREIGN KEY ("employee_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE fleet.rosters ADD CONSTRAINT fk_rosters_shift_id FOREIGN KEY ("site_id","shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.models ADD CONSTRAINT fk_models_vendor_id FOREIGN KEY ("vendor_id") REFERENCES fleet.vendors("id") ON DELETE RESTRICT;
ALTER TABLE fleet.robots ADD CONSTRAINT fk_robots_model_id FOREIGN KEY ("model_id") REFERENCES fleet.models("id") ON DELETE RESTRICT;
ALTER TABLE fleet.placements ADD CONSTRAINT fk_placements_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.placements ADD CONSTRAINT fk_placements_robot_id FOREIGN KEY ("robot_id") REFERENCES fleet.robots("id") ON DELETE RESTRICT;
ALTER TABLE fleet.docks ADD CONSTRAINT fk_docks_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.docks ADD CONSTRAINT fk_docks_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.robot_state ADD CONSTRAINT fk_robot_state_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.robot_state ADD CONSTRAINT fk_robot_state_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.robot_state ADD CONSTRAINT fk_robot_state_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.maintenance ADD CONSTRAINT fk_maintenance_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.maintenance ADD CONSTRAINT fk_maintenance_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.maintenance ADD CONSTRAINT fk_maintenance_technician_id FOREIGN KEY ("technician_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE fleet.maintenance ADD CONSTRAINT fk_maintenance_accepted_by_id FOREIGN KEY ("accepted_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE fleet.runs ADD CONSTRAINT fk_runs_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.runs ADD CONSTRAINT fk_runs_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.runs ADD CONSTRAINT fk_runs_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.runs ADD CONSTRAINT fk_runs_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.leases ADD CONSTRAINT fk_leases_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.leases ADD CONSTRAINT fk_leases_robot_id FOREIGN KEY ("robot_id") REFERENCES fleet.robots("id") ON DELETE RESTRICT;
ALTER TABLE fleet.leases ADD CONSTRAINT fk_leases_grant_id FOREIGN KEY ("site_id","grant_id") REFERENCES iam.grants("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.leases ADD CONSTRAINT fk_leases_holder_id FOREIGN KEY ("holder_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE fleet.commands ADD CONSTRAINT fk_commands_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.commands ADD CONSTRAINT fk_commands_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.commands ADD CONSTRAINT fk_commands_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.commands ADD CONSTRAINT fk_commands_lease_id FOREIGN KEY ("site_id","lease_id") REFERENCES fleet.leases("site_id","id") ON DELETE RESTRICT;
ALTER TABLE fleet.commands ADD CONSTRAINT fk_commands_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE fleet.command_events ADD CONSTRAINT fk_command_events_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE fleet.command_events ADD CONSTRAINT fk_command_events_command_id FOREIGN KEY ("site_id","command_id") REFERENCES fleet.commands("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.sources ADD CONSTRAINT fk_sources_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.sources ADD CONSTRAINT fk_sources_endpoint_id FOREIGN KEY ("site_id","endpoint_id") REFERENCES sys.endpoints("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.devices ADD CONSTRAINT fk_devices_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE iot.bindings ADD CONSTRAINT fk_bindings_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.bindings ADD CONSTRAINT fk_bindings_device_id FOREIGN KEY ("device_id") REFERENCES iot.devices("id") ON DELETE RESTRICT;
ALTER TABLE iot.bindings ADD CONSTRAINT fk_bindings_employee_id FOREIGN KEY ("employee_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE iot.bindings ADD CONSTRAINT fk_bindings_shift_id FOREIGN KEY ("site_id","shift_id") REFERENCES fleet.shifts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.bindings ADD CONSTRAINT fk_bindings_issued_by_id FOREIGN KEY ("issued_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_binding_id FOREIGN KEY ("site_id","binding_id") REFERENCES iot.bindings("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_employee_id FOREIGN KEY ("employee_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_zone_id FOREIGN KEY ("site_id","zone_id") REFERENCES org.zones("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.staff_now ADD CONSTRAINT fk_staff_now_map_id FOREIGN KEY ("site_id","map_id") REFERENCES org.floor_maps("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_floor_id FOREIGN KEY ("site_id","floor_id") REFERENCES org.floors("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_map_id FOREIGN KEY ("site_id","map_id") REFERENCES org.floor_maps("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.robot_now ADD CONSTRAINT fk_robot_now_zone_id FOREIGN KEY ("site_id","zone_id") REFERENCES org.zones("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.telemetry ADD CONSTRAINT fk_telemetry_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.telemetry ADD CONSTRAINT fk_telemetry_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.telemetry ADD CONSTRAINT fk_telemetry_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE iot.fresh_checks ADD CONSTRAINT fk_fresh_checks_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE iot.fresh_checks ADD CONSTRAINT fk_fresh_checks_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.rules ADD CONSTRAINT fk_rules_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.alerts ADD CONSTRAINT fk_alerts_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.alerts ADD CONSTRAINT fk_alerts_rule_id FOREIGN KEY ("site_id","rule_id") REFERENCES ops.rules("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.alerts ADD CONSTRAINT fk_alerts_owner_id FOREIGN KEY ("owner_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE ops.signals ADD CONSTRAINT fk_signals_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.signals ADD CONSTRAINT fk_signals_alert_id FOREIGN KEY ("site_id","alert_id") REFERENCES ops.alerts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.signals ADD CONSTRAINT fk_signals_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_alert_id FOREIGN KEY ("site_id","alert_id") REFERENCES ops.alerts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_order_id FOREIGN KEY ("site_id","order_id") REFERENCES clean.orders("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_placement_id FOREIGN KEY ("site_id","placement_id") REFERENCES fleet.placements("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_assignee_id FOREIGN KEY ("assignee_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE ops.incidents ADD CONSTRAINT fk_incidents_closed_by_id FOREIGN KEY ("closed_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE ops.actions ADD CONSTRAINT fk_actions_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.actions ADD CONSTRAINT fk_actions_incident_id FOREIGN KEY ("site_id","incident_id") REFERENCES ops.incidents("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.actions ADD CONSTRAINT fk_actions_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE ops.actions ADD CONSTRAINT fk_actions_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE ops.notifications ADD CONSTRAINT fk_notifications_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.notifications ADD CONSTRAINT fk_notifications_alert_id FOREIGN KEY ("site_id","alert_id") REFERENCES ops.alerts("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.notifications ADD CONSTRAINT fk_notifications_created_by_id FOREIGN KEY ("created_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE ops.receipts ADD CONSTRAINT fk_receipts_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE ops.receipts ADD CONSTRAINT fk_receipts_notification_id FOREIGN KEY ("site_id","notification_id") REFERENCES ops.notifications("site_id","id") ON DELETE RESTRICT;
ALTER TABLE ops.receipts ADD CONSTRAINT fk_receipts_recipient_id FOREIGN KEY ("recipient_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkpoints ADD CONSTRAINT fk_checkpoints_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkpoints ADD CONSTRAINT fk_checkpoints_zone_id FOREIGN KEY ("site_id","zone_id") REFERENCES org.zones("site_id","id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkins ADD CONSTRAINT fk_checkins_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkins ADD CONSTRAINT fk_checkins_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkins ADD CONSTRAINT fk_checkins_checkpoint_id FOREIGN KEY ("site_id","checkpoint_id") REFERENCES mobile.checkpoints("site_id","id") ON DELETE RESTRICT;
ALTER TABLE mobile.checkins ADD CONSTRAINT fk_checkins_reviewer_id FOREIGN KEY ("reviewer_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE mobile.evidence ADD CONSTRAINT fk_evidence_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE mobile.evidence ADD CONSTRAINT fk_evidence_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE mobile.evidence ADD CONSTRAINT fk_evidence_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE mobile.evidence ADD CONSTRAINT fk_evidence_uploaded_by_id FOREIGN KEY ("uploaded_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE mobile.sync_ops ADD CONSTRAINT fk_sync_ops_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE mobile.sync_ops ADD CONSTRAINT fk_sync_ops_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE mobile.sync_ops ADD CONSTRAINT fk_sync_ops_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.warehouses ADD CONSTRAINT fk_warehouses_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.materials ADD CONSTRAINT fk_materials_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE stock.conversions ADD CONSTRAINT fk_conversions_material_id FOREIGN KEY ("material_id") REFERENCES stock.materials("id") ON DELETE RESTRICT;
ALTER TABLE stock.lots ADD CONSTRAINT fk_lots_material_id FOREIGN KEY ("material_id") REFERENCES stock.materials("id") ON DELETE RESTRICT;
ALTER TABLE stock.balances ADD CONSTRAINT fk_balances_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.balances ADD CONSTRAINT fk_balances_warehouse_id FOREIGN KEY ("site_id","warehouse_id") REFERENCES stock.warehouses("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.balances ADD CONSTRAINT fk_balances_lot_id FOREIGN KEY ("lot_id") REFERENCES stock.lots("id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_warehouse_id FOREIGN KEY ("site_id","warehouse_id") REFERENCES stock.warehouses("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_recipient_id FOREIGN KEY ("recipient_id") REFERENCES fleet.employees("id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_team_id FOREIGN KEY ("site_id","team_id") REFERENCES org.teams("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_robot_id FOREIGN KEY ("robot_id") REFERENCES fleet.robots("id") ON DELETE RESTRICT;
ALTER TABLE stock.documents ADD CONSTRAINT fk_documents_transfer_id FOREIGN KEY ("transfer_id") REFERENCES stock.transfers("id") ON DELETE RESTRICT;
ALTER TABLE stock.lines ADD CONSTRAINT fk_lines_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.lines ADD CONSTRAINT fk_lines_document_id FOREIGN KEY ("site_id","document_id") REFERENCES stock.documents("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.lines ADD CONSTRAINT fk_lines_lot_id FOREIGN KEY ("lot_id") REFERENCES stock.lots("id") ON DELETE RESTRICT;
ALTER TABLE stock.lines ADD CONSTRAINT fk_lines_original_id FOREIGN KEY ("site_id","original_id") REFERENCES stock.lines("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_from_wh_id FOREIGN KEY ("from_wh_id") REFERENCES stock.warehouses("id") ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_to_wh_id FOREIGN KEY ("to_wh_id") REFERENCES stock.warehouses("id") ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_lot_id FOREIGN KEY ("lot_id") REFERENCES stock.lots("id") ON DELETE RESTRICT;
ALTER TABLE stock.consumptions ADD CONSTRAINT fk_consumptions_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.consumptions ADD CONSTRAINT fk_consumptions_issue_id FOREIGN KEY ("site_id","issue_id") REFERENCES stock.lines("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.consumptions ADD CONSTRAINT fk_consumptions_assignment_id FOREIGN KEY ("site_id","assignment_id") REFERENCES clean.assignments("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.consumptions ADD CONSTRAINT fk_consumptions_maintenance_id FOREIGN KEY ("site_id","maintenance_id") REFERENCES fleet.maintenance("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.consumptions ADD CONSTRAINT fk_consumptions_verified_by_id FOREIGN KEY ("verified_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_warehouse_id FOREIGN KEY ("site_id","warehouse_id") REFERENCES stock.warehouses("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_lot_id FOREIGN KEY ("lot_id") REFERENCES stock.lots("id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_counted_by_id FOREIGN KEY ("counted_by_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_adjustment_id FOREIGN KEY ("site_id","adjustment_id") REFERENCES stock.documents("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.replenishments ADD CONSTRAINT fk_replenishments_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE stock.replenishments ADD CONSTRAINT fk_replenishments_warehouse_id FOREIGN KEY ("site_id","warehouse_id") REFERENCES stock.warehouses("site_id","id") ON DELETE RESTRICT;
ALTER TABLE stock.replenishments ADD CONSTRAINT fk_replenishments_material_id FOREIGN KEY ("material_id") REFERENCES stock.materials("id") ON DELETE RESTRICT;
ALTER TABLE stock.replenishments ADD CONSTRAINT fk_replenishments_maker_id FOREIGN KEY ("maker_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE report.jobs ADD CONSTRAINT fk_jobs_definition_id FOREIGN KEY ("definition_id") REFERENCES report.definitions("id") ON DELETE RESTRICT;
ALTER TABLE report.jobs ADD CONSTRAINT fk_jobs_creator_id FOREIGN KEY ("creator_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE report.job_sites ADD CONSTRAINT fk_job_sites_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE report.job_sites ADD CONSTRAINT fk_job_sites_job_id FOREIGN KEY ("job_id") REFERENCES report.jobs("id") ON DELETE RESTRICT;
ALTER TABLE report.facts ADD CONSTRAINT fk_facts_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE report.facts ADD CONSTRAINT fk_facts_job_id FOREIGN KEY ("job_id") REFERENCES report.jobs("id") ON DELETE RESTRICT;
ALTER TABLE report.exports ADD CONSTRAINT fk_exports_job_id FOREIGN KEY ("job_id") REFERENCES report.jobs("id") ON DELETE RESTRICT;
ALTER TABLE report.exports ADD CONSTRAINT fk_exports_requester_id FOREIGN KEY ("requester_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE report.exports ADD CONSTRAINT fk_exports_file_id FOREIGN KEY ("file_id") REFERENCES sys.files("id") ON DELETE RESTRICT;
ALTER TABLE sys.endpoints ADD CONSTRAINT fk_endpoints_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.endpoints ADD CONSTRAINT fk_endpoints_vendor_id FOREIGN KEY ("vendor_id") REFERENCES fleet.vendors("id") ON DELETE RESTRICT;
ALTER TABLE sys.endpoints ADD CONSTRAINT fk_endpoints_approval_id FOREIGN KEY ("site_id","approval_id") REFERENCES iam.approvals("site_id","id") ON DELETE RESTRICT;
ALTER TABLE sys.capabilities ADD CONSTRAINT fk_capabilities_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.capabilities ADD CONSTRAINT fk_capabilities_endpoint_id FOREIGN KEY ("site_id","endpoint_id") REFERENCES sys.endpoints("site_id","id") ON DELETE RESTRICT;
ALTER TABLE sys.files ADD CONSTRAINT fk_files_org_id FOREIGN KEY ("org_id") REFERENCES org.organizations("id") ON DELETE RESTRICT;
ALTER TABLE sys.files ADD CONSTRAINT fk_files_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.inbox ADD CONSTRAINT fk_inbox_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.inbox ADD CONSTRAINT fk_inbox_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE sys.outbox ADD CONSTRAINT fk_outbox_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.outages ADD CONSTRAINT fk_outages_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.outages ADD CONSTRAINT fk_outages_source_id FOREIGN KEY ("site_id","source_id") REFERENCES iot.sources("site_id","id") ON DELETE RESTRICT;
ALTER TABLE sys.audit_log ADD CONSTRAINT fk_audit_log_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.audit_log ADD CONSTRAINT fk_audit_log_actor_id FOREIGN KEY ("actor_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
ALTER TABLE sys.restores ADD CONSTRAINT fk_restores_backup_id FOREIGN KEY ("backup_id") REFERENCES sys.backups("id") ON DELETE RESTRICT;
ALTER TABLE sys.restores ADD CONSTRAINT fk_restores_approval_id FOREIGN KEY ("approval_id") REFERENCES iam.approvals("id") ON DELETE RESTRICT;
ALTER TABLE sys.changes ADD CONSTRAINT fk_changes_site_id FOREIGN KEY ("site_id") REFERENCES org.sites("id") ON DELETE RESTRICT;
ALTER TABLE sys.changes ADD CONSTRAINT fk_changes_operator_id FOREIGN KEY ("operator_id") REFERENCES iam.users("id") ON DELETE RESTRICT;
CREATE INDEX ON org.site_groups ("org_id");
CREATE INDEX ON org.sites ("group_id");
CREATE INDEX ON org.floors ("site_id","building_id");
CREATE INDEX ON org.floor_maps ("site_id","floor_id");
CREATE INDEX ON org.floor_maps ("file_id");
CREATE INDEX ON org.zones ("site_id","building_id");
CREATE INDEX ON org.zones ("site_id","floor_id");
CREATE INDEX ON org.zone_versions ("site_id","zone_id");
CREATE INDEX ON org.zone_versions ("site_id","map_id");
CREATE INDEX ON iam.role_permissions ("role_id");
CREATE INDEX ON iam.role_permissions ("permission_id");
CREATE INDEX ON iam.grants ("user_id");
CREATE INDEX ON iam.grants ("role_id");
CREATE INDEX ON iam.grants ("site_id","team_id");
CREATE INDEX ON iam.grants ("site_id","shift_id");
CREATE INDEX ON iam.grants ("site_id","approval_id");
CREATE INDEX ON iam.grant_permissions ("site_id","grant_id");
CREATE INDEX ON iam.grant_permissions ("permission_id");
CREATE INDEX ON iam.grant_scopes ("site_id","grant_id");
CREATE INDEX ON iam.grant_scopes ("site_id","floor_id");
CREATE INDEX ON iam.grant_scopes ("site_id","zone_id");
CREATE INDEX ON iam.grant_scopes ("robot_id");
CREATE INDEX ON iam.grant_scopes ("site_id","warehouse_id");
CREATE INDEX ON iam.grant_scopes ("contract_id");
CREATE INDEX ON iam.approvals ("maker_id");
CREATE INDEX ON iam.approvals ("reviewer_id");
CREATE INDEX ON iam.sessions ("user_id");
CREATE INDEX ON contract.customers ("org_id");
CREATE INDEX ON contract.contracts ("customer_id");
CREATE INDEX ON contract.contract_sites ("contract_id");
CREATE INDEX ON contract.terms ("contract_id");
CREATE INDEX ON contract.terms ("file_id");
CREATE INDEX ON contract.obligations ("term_id");
CREATE INDEX ON contract.obligations ("site_id","zone_ver_id");
CREATE INDEX ON contract.obligations ("service_id");
CREATE INDEX ON contract.obligations ("site_id","approval_id");
CREATE INDEX ON contract.occurrences ("site_id","obligation_id");
CREATE INDEX ON contract.settlements ("contract_id");
CREATE INDEX ON contract.settlements ("site_id","previous_id");
CREATE INDEX ON contract.settlement_lines ("site_id","settlement_id");
CREATE INDEX ON contract.settlement_lines ("site_id","occurrence_id");
CREATE INDEX ON contract.confirmations ("site_id","settlement_id");
CREATE INDEX ON contract.confirmations ("signer_id");
CREATE INDEX ON contract.confirmations ("site_id","mandate_id");
CREATE INDEX ON clean.services ("org_id");
CREATE INDEX ON clean.plans ("owner_id");
CREATE INDEX ON clean.plans ("site_id","approval_id");
CREATE INDEX ON clean.slots ("site_id","plan_id");
CREATE INDEX ON clean.slots ("site_id","zone_ver_id");
CREATE INDEX ON clean.slots ("service_id");
CREATE INDEX ON clean.slots ("site_id","occurrence_id");
CREATE INDEX ON clean.orders ("site_id","slot_id");
CREATE INDEX ON clean.orders ("site_id","occurrence_id");
CREATE INDEX ON clean.orders ("site_id","zone_ver_id");
CREATE INDEX ON clean.orders ("site_id","approval_id");
CREATE INDEX ON clean.orders ("maker_id");
CREATE INDEX ON clean.items ("site_id","order_id");
CREATE INDEX ON clean.items ("service_id");
CREATE INDEX ON clean.items ("site_id","parent_id");
CREATE INDEX ON clean.assignments ("site_id","item_id");
CREATE INDEX ON clean.assignments ("owner_id");
CREATE INDEX ON clean.assignments ("robot_id");
CREATE INDEX ON clean.assignments ("site_id","shift_id");
CREATE INDEX ON clean.assignments ("assigned_by_id");
CREATE INDEX ON clean.order_history ("site_id","order_id");
CREATE INDEX ON clean.order_history ("site_id","item_id");
CREATE INDEX ON clean.order_history ("actor_id");
CREATE INDEX ON clean.inspections ("site_id","order_id");
CREATE INDEX ON clean.inspections ("inspector_id");
CREATE INDEX ON clean.reworks ("site_id","item_id");
CREATE INDEX ON clean.reworks ("site_id","inspection_id");
CREATE INDEX ON clean.reworks ("site_id","followup_id");
CREATE INDEX ON clean.reworks ("file_id");
CREATE INDEX ON clean.handovers ("site_id","from_shift_id");
CREATE INDEX ON clean.handovers ("site_id","to_shift_id");
CREATE INDEX ON clean.handovers ("sender_id");
CREATE INDEX ON clean.handovers ("receiver_id");
CREATE INDEX ON clean.handover_lines ("site_id","handover_id");
CREATE INDEX ON clean.handover_lines ("site_id","order_id");
CREATE INDEX ON fleet.employees ("org_id");
CREATE INDEX ON fleet.employees ("user_id");
CREATE INDEX ON fleet.shifts ("site_id","team_id");
CREATE INDEX ON fleet.rosters ("employee_id");
CREATE INDEX ON fleet.rosters ("site_id","shift_id");
CREATE INDEX ON fleet.models ("vendor_id");
CREATE INDEX ON fleet.robots ("model_id");
CREATE INDEX ON fleet.placements ("robot_id");
CREATE INDEX ON fleet.docks ("site_id","floor_id");
CREATE INDEX ON fleet.robot_state ("site_id","placement_id");
CREATE INDEX ON fleet.robot_state ("site_id","source_id");
CREATE INDEX ON fleet.maintenance ("site_id","placement_id");
CREATE INDEX ON fleet.maintenance ("technician_id");
CREATE INDEX ON fleet.maintenance ("accepted_by_id");
CREATE INDEX ON fleet.runs ("site_id","placement_id");
CREATE INDEX ON fleet.runs ("site_id","assignment_id");
CREATE INDEX ON fleet.runs ("site_id","source_id");
CREATE INDEX ON fleet.leases ("robot_id");
CREATE INDEX ON fleet.leases ("site_id","grant_id");
CREATE INDEX ON fleet.leases ("holder_id");
CREATE INDEX ON fleet.commands ("site_id","assignment_id");
CREATE INDEX ON fleet.commands ("site_id","placement_id");
CREATE INDEX ON fleet.commands ("site_id","lease_id");
CREATE INDEX ON fleet.commands ("actor_id");
CREATE INDEX ON fleet.command_events ("site_id","command_id");
CREATE INDEX ON iot.sources ("site_id","endpoint_id");
CREATE INDEX ON iot.devices ("org_id");
CREATE INDEX ON iot.bindings ("device_id");
CREATE INDEX ON iot.bindings ("employee_id");
CREATE INDEX ON iot.bindings ("site_id","shift_id");
CREATE INDEX ON iot.bindings ("issued_by_id");
CREATE INDEX ON iot.staff_now ("site_id","binding_id");
CREATE INDEX ON iot.staff_now ("employee_id");
CREATE INDEX ON iot.staff_now ("site_id","source_id");
CREATE INDEX ON iot.staff_now ("site_id","floor_id");
CREATE INDEX ON iot.staff_now ("site_id","zone_id");
CREATE INDEX ON iot.staff_now ("site_id","map_id");
CREATE INDEX ON iot.robot_now ("site_id","placement_id");
CREATE INDEX ON iot.robot_now ("site_id","source_id");
CREATE INDEX ON iot.robot_now ("site_id","floor_id");
CREATE INDEX ON iot.robot_now ("site_id","map_id");
CREATE INDEX ON iot.robot_now ("site_id","zone_id");
CREATE INDEX ON iot.telemetry ("site_id","placement_id");
CREATE INDEX ON iot.telemetry ("site_id","source_id");
CREATE INDEX ON iot.fresh_checks ("site_id","source_id");
CREATE INDEX ON ops.alerts ("site_id","rule_id");
CREATE INDEX ON ops.alerts ("owner_id");
CREATE INDEX ON ops.signals ("site_id","alert_id");
CREATE INDEX ON ops.signals ("site_id","source_id");
CREATE INDEX ON ops.incidents ("site_id","alert_id");
CREATE INDEX ON ops.incidents ("site_id","order_id");
CREATE INDEX ON ops.incidents ("site_id","placement_id");
CREATE INDEX ON ops.incidents ("assignee_id");
CREATE INDEX ON ops.incidents ("closed_by_id");
CREATE INDEX ON ops.actions ("site_id","incident_id");
CREATE INDEX ON ops.actions ("actor_id");
CREATE INDEX ON ops.actions ("file_id");
CREATE INDEX ON ops.notifications ("site_id","alert_id");
CREATE INDEX ON ops.notifications ("created_by_id");
CREATE INDEX ON ops.receipts ("site_id","notification_id");
CREATE INDEX ON ops.receipts ("recipient_id");
CREATE INDEX ON mobile.checkpoints ("site_id","zone_id");
CREATE INDEX ON mobile.checkins ("site_id","assignment_id");
CREATE INDEX ON mobile.checkins ("site_id","checkpoint_id");
CREATE INDEX ON mobile.checkins ("reviewer_id");
CREATE INDEX ON mobile.evidence ("site_id","assignment_id");
CREATE INDEX ON mobile.evidence ("file_id");
CREATE INDEX ON mobile.evidence ("uploaded_by_id");
CREATE INDEX ON mobile.sync_ops ("actor_id");
CREATE INDEX ON mobile.sync_ops ("site_id","assignment_id");
CREATE INDEX ON stock.materials ("org_id");
CREATE INDEX ON stock.conversions ("material_id");
CREATE INDEX ON stock.lots ("material_id");
CREATE INDEX ON stock.balances ("site_id","warehouse_id");
CREATE INDEX ON stock.balances ("lot_id");
CREATE INDEX ON stock.documents ("site_id","warehouse_id");
CREATE INDEX ON stock.documents ("actor_id");
CREATE INDEX ON stock.documents ("recipient_id");
CREATE INDEX ON stock.documents ("site_id","team_id");
CREATE INDEX ON stock.documents ("robot_id");
CREATE INDEX ON stock.documents ("transfer_id");
CREATE INDEX ON stock.lines ("site_id","document_id");
CREATE INDEX ON stock.lines ("lot_id");
CREATE INDEX ON stock.lines ("site_id","original_id");
CREATE INDEX ON stock.transfers ("from_wh_id");
CREATE INDEX ON stock.transfers ("to_wh_id");
CREATE INDEX ON stock.transfers ("lot_id");
CREATE INDEX ON stock.consumptions ("site_id","issue_id");
CREATE INDEX ON stock.consumptions ("site_id","assignment_id");
CREATE INDEX ON stock.consumptions ("site_id","maintenance_id");
CREATE INDEX ON stock.consumptions ("verified_by_id");
CREATE INDEX ON stock.counts ("site_id","warehouse_id");
CREATE INDEX ON stock.counts ("lot_id");
CREATE INDEX ON stock.counts ("counted_by_id");
CREATE INDEX ON stock.counts ("site_id","approval_id");
CREATE INDEX ON stock.counts ("site_id","adjustment_id");
CREATE INDEX ON stock.replenishments ("site_id","warehouse_id");
CREATE INDEX ON stock.replenishments ("material_id");
CREATE INDEX ON stock.replenishments ("maker_id");
CREATE INDEX ON report.jobs ("definition_id");
CREATE INDEX ON report.jobs ("creator_id");
CREATE INDEX ON report.job_sites ("job_id");
CREATE INDEX ON report.facts ("job_id");
CREATE INDEX ON report.exports ("job_id");
CREATE INDEX ON report.exports ("requester_id");
CREATE INDEX ON report.exports ("file_id");
CREATE INDEX ON sys.endpoints ("vendor_id");
CREATE INDEX ON sys.endpoints ("site_id","approval_id");
CREATE INDEX ON sys.capabilities ("site_id","endpoint_id");
CREATE INDEX ON sys.files ("org_id");
CREATE INDEX ON sys.files ("site_id");
CREATE INDEX ON sys.inbox ("site_id","source_id");
CREATE INDEX ON sys.outages ("site_id","source_id");
CREATE INDEX ON sys.audit_log ("site_id");
CREATE INDEX ON sys.audit_log ("actor_id");
CREATE INDEX ON sys.restores ("backup_id");
CREATE INDEX ON sys.restores ("approval_id");
CREATE INDEX ON sys.changes ("operator_id");
