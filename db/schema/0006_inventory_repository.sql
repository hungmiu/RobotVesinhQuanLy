DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM stock.balances
    WHERE on_hand < 0 OR reserved < 0 OR minimum < 0 OR reserved > on_hand
  ) THEN
    RAISE EXCEPTION '0006 inventory migration: existing stock.balances violate ck_balances_nonnegative';
  END IF;
  IF EXISTS (SELECT 1 FROM stock.balances WHERE ver < 1) THEN
    RAISE EXCEPTION '0006 inventory migration: existing stock.balances.ver cannot populate ck_counts_nonnegative';
  END IF;
  IF EXISTS (
    SELECT 1 FROM stock.transfers
    WHERE shipped <= 0 OR received < 0 OR received > shipped
  ) THEN
    RAISE EXCEPTION '0006 inventory migration: existing stock.transfers violate ck_transfers_quantities';
  END IF;
  IF EXISTS (
    SELECT 1 FROM stock.counts
    WHERE expected < 0 OR actual < 0
  ) THEN
    RAISE EXCEPTION '0006 inventory migration: existing stock.counts violate ck_counts_nonnegative';
  END IF;
  IF EXISTS (
    SELECT 1 FROM stock.consumptions
    WHERE qty < 0 OR held_qty < 0
  ) THEN
    RAISE EXCEPTION '0006 inventory migration: existing stock.consumptions violate ck_consumptions_quantities';
  END IF;
END $$;

ALTER TABLE stock.documents ADD COLUMN machine_type text;
ALTER TABLE stock.documents ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE stock.lines ADD COLUMN insert_seq bigint GENERATED ALWAYS AS IDENTITY;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM stock.transfers t
    LEFT JOIN stock.warehouses source ON source.id = t.from_wh_id
    LEFT JOIN stock.warehouses destination ON destination.id = t.to_wh_id
    LEFT JOIN stock.lots l ON l.id = t.lot_id
    LEFT JOIN stock.materials m ON m.id = l.material_id
    LEFT JOIN org.sites s ON s.id = source.site_id
    LEFT JOIN org.site_groups g ON g.id = s.group_id
    WHERE source.id IS NULL OR destination.id IS NULL
       OR source.site_id <> destination.site_id
       OR l.id IS NULL OR m.id IS NULL OR g.org_id IS NULL OR m.org_id <> g.org_id
  ) THEN
    RAISE EXCEPTION '0006 inventory migration: stock.transfers contains missing or cross-site warehouse/lot references';
  END IF;
END $$;

ALTER TABLE stock.transfers ADD COLUMN site_id uuid;
UPDATE stock.transfers t
SET site_id = source.site_id
FROM stock.warehouses source
WHERE source.id = t.from_wh_id;
ALTER TABLE stock.transfers ALTER COLUMN site_id SET NOT NULL;
ALTER TABLE stock.transfers ADD CONSTRAINT uq_transfers_site_id_id UNIQUE (site_id, id);
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_site_id FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_source_site FOREIGN KEY (site_id, from_wh_id) REFERENCES stock.warehouses(site_id, id) ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_destination_site FOREIGN KEY (site_id, to_wh_id) REFERENCES stock.warehouses(site_id, id) ON DELETE RESTRICT;

ALTER TABLE stock.transfers ADD COLUMN sender_id uuid;
ALTER TABLE stock.transfers ADD COLUMN sender_confirmed_by_id uuid;
ALTER TABLE stock.transfers ADD COLUMN receiver_confirmed_by_id uuid;
UPDATE stock.transfers SET sender_confirmed_by_id = sender_id WHERE sender_id IS NOT NULL;
UPDATE stock.transfers t
SET receiver_confirmed_by_id = receipt.actor_id
FROM (
  SELECT DISTINCT ON (transfer_id) transfer_id, actor_id
  FROM stock.documents
  WHERE transfer_id IS NOT NULL AND kind = 'receipt'
  ORDER BY transfer_id, posted_at DESC NULLS LAST, created_at DESC
) AS receipt
WHERE receipt.transfer_id = t.id AND t.received > 0;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_sender_id FOREIGN KEY (sender_id) REFERENCES iam.users(id) ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_sender_confirmed_by_id FOREIGN KEY (sender_confirmed_by_id) REFERENCES iam.users(id) ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT fk_transfers_receiver_confirmed_by_id FOREIGN KEY (receiver_confirmed_by_id) REFERENCES iam.users(id) ON DELETE RESTRICT;
ALTER TABLE stock.transfers ADD CONSTRAINT ck_transfers_quantities CHECK (shipped > 0 AND received >= 0 AND received <= shipped);
ALTER TABLE stock.transfers ADD CONSTRAINT ck_transfers_sender_confirmation CHECK ((sender_id IS NULL) = (sender_confirmed_by_id IS NULL));
ALTER TABLE stock.transfers ADD CONSTRAINT ck_transfers_receiver_confirmation CHECK (receiver_confirmed_by_id IS NULL OR received > 0);

ALTER TABLE stock.counts ADD COLUMN state text NOT NULL DEFAULT 'pending';
ALTER TABLE stock.counts ADD COLUMN balance_ver bigint NOT NULL DEFAULT 1;
ALTER TABLE stock.counts ADD COLUMN approved_by_id uuid;
ALTER TABLE stock.counts ADD COLUMN before_qty numeric(18,4);
ALTER TABLE stock.counts ADD COLUMN after_qty numeric(18,4);
ALTER TABLE stock.counts ADD COLUMN decision_reason text;
ALTER TABLE stock.counts ADD CONSTRAINT fk_counts_approved_by_id FOREIGN KEY (approved_by_id) REFERENCES iam.users(id) ON DELETE RESTRICT;
UPDATE stock.counts c
SET state = CASE WHEN a.decision = 'approved' THEN 'approved' ELSE 'rejected' END,
    approved_by_id = a.reviewer_id,
    before_qty = c.expected,
    after_qty = CASE WHEN a.decision = 'approved' THEN c.actual ELSE NULL END
FROM iam.approvals a
WHERE a.site_id = c.site_id AND a.id = c.approval_id AND a.decision IN ('approved','rejected');
UPDATE stock.counts c
SET balance_ver = COALESCE(b.ver, 1),
    state = CASE WHEN c.approval_id IS NULL THEN 'stale' ELSE c.state END
FROM stock.balances b
WHERE b.site_id = c.site_id AND b.warehouse_id = c.warehouse_id AND b.lot_id = c.lot_id;
UPDATE stock.counts SET state = 'stale' WHERE state = 'pending';
ALTER TABLE stock.counts ADD CONSTRAINT ck_counts_state CHECK (state IN ('pending','stale','approved','rejected'));
ALTER TABLE stock.counts ADD CONSTRAINT ck_counts_nonnegative CHECK (expected >= 0 AND actual >= 0 AND balance_ver >= 1 AND (before_qty IS NULL OR before_qty >= 0) AND (after_qty IS NULL OR after_qty >= 0));

ALTER TABLE stock.consumptions ADD COLUMN returned_qty numeric(18,4) NOT NULL DEFAULT 0;
ALTER TABLE stock.consumptions ADD COLUMN status text NOT NULL DEFAULT 'undetermined';
ALTER TABLE stock.consumptions ADD CONSTRAINT ck_consumptions_quantities CHECK (returned_qty >= 0 AND (qty IS NULL OR qty >= 0) AND (held_qty IS NULL OR held_qty >= 0));
ALTER TABLE stock.consumptions ADD CONSTRAINT ck_consumptions_status CHECK (status IN ('undetermined','verified','discrepancy'));

ALTER TABLE stock.balances ADD CONSTRAINT ck_balances_nonnegative CHECK (on_hand >= 0 AND reserved >= 0 AND minimum >= 0 AND reserved <= on_hand);

CREATE TABLE stock.minimums (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  ver bigint NOT NULL DEFAULT 1,
  site_id uuid NOT NULL,
  warehouse_id uuid NOT NULL,
  material_id uuid NOT NULL,
  minimum numeric(18,4) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (site_id, warehouse_id, material_id),
  CONSTRAINT fk_minimums_site_id FOREIGN KEY (site_id) REFERENCES org.sites(id) ON DELETE RESTRICT,
  CONSTRAINT fk_minimums_warehouse_id FOREIGN KEY (site_id, warehouse_id) REFERENCES stock.warehouses(site_id, id) ON DELETE RESTRICT,
  CONSTRAINT fk_minimums_material_id FOREIGN KEY (material_id) REFERENCES stock.materials(id) ON DELETE RESTRICT,
  CONSTRAINT ck_minimums_nonnegative CHECK (minimum >= 0)
);
INSERT INTO stock.minimums (site_id, warehouse_id, material_id, minimum)
SELECT b.site_id, b.warehouse_id, l.material_id, max(b.minimum)
FROM stock.balances b
JOIN stock.lots l ON l.id = b.lot_id
WHERE b.minimum > 0
GROUP BY b.site_id, b.warehouse_id, l.material_id
ON CONFLICT (site_id, warehouse_id, material_id) DO NOTHING;
CREATE INDEX ix_minimums_material_id ON stock.minimums (material_id);
