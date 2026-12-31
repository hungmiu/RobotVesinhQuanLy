# Ràng buộc DB chưa sinh tự động (T0-4)
`db/schema/0001_initial.sql` mới có: schema, bảng, khóa chính, `UNIQUE(site_id,id)`, `U(...)`, khóa ngoại (ghép theo `site_id` khi cả hai bảng có S), chỉ mục cột FK, `telemetry` phân vùng (partition mặc định, chưa tách theo tháng).
Chưa có, cần migration bổ sung do Claude (xem mục "Khóa, chỉ mục và kiểm soát đồng thời" trong spec):
- `EXCLUDE USING gist` chống trùng lịch/ca/phiên gán (grants, floor_maps, terms, bindings, robot/placements…).
- CHECK còn lại (0002_checks.sql đã có: người lập ≠ người duyệt, ngày/hạn, lượng đạt ≤ đến hạn, diện tích > 0, chu kỳ): `x,y` chỉ khi mức POINT, tầng thuộc công trình…
- Danh sách giá trị kiểm soát cho `state/kind/...` (spec chưa liệt kê đủ trong từ điển; cần chốt, xem `docs/QUESTIONS.md`).
- RLS theo `site_id`, chỉ mục làm việc riêng (orders, assignments, alerts, outbox), partition telemetry theo tháng, audit_log chỉ thêm (trigger).
- Chưa kiểm chứng trên PostgreSQL thật (máy dev chưa có Docker/Postgres): mới parse cú pháp bằng pglast.
