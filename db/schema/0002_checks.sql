-- Ràng buộc CHECK theo dòng (từ mục "Cách đọc từ điển" và cột "Khóa và quy tắc" của spec).
ALTER TABLE iam.approvals ADD CONSTRAINT ck_approvals_maker_ne_reviewer CHECK ("reviewer_id" IS NULL OR "reviewer_id" <> "maker_id");
ALTER TABLE contract.contracts ADD CONSTRAINT ck_contracts_dates CHECK ("end" >= "start");
ALTER TABLE contract.occurrences ADD CONSTRAINT ck_occurrences_due CHECK ("due_at" >= "slot_at");
ALTER TABLE contract.settlement_lines ADD CONSTRAINT ck_settlement_accepted CHECK ("accepted_qty" <= "due_qty");
ALTER TABLE org.zone_versions ADD CONSTRAINT ck_zone_versions_area CHECK ("area_m2" > 0);
ALTER TABLE iot.sources ADD CONSTRAINT ck_sources_period CHECK ("period_s" > 0 AND "grace_s" >= 0);
