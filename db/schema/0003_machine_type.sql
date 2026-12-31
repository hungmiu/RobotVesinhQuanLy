-- Nguồn loại máy cho kiểm tương thích vật tư (UC 06.02) và phân công (UC 02.02). Spec từ điển
-- chưa có cột này (fleet.models chỉ có vendor, code, capabilities): xem docs/QUESTIONS.md.
ALTER TABLE fleet.models ADD COLUMN "machine_type" text;
