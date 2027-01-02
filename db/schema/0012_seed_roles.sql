-- Gieo 10 vai trò cố định (khớp app.modules.admin.domain.Role). Không gieo quyền: iam.permissions do API cấp quyền tạo khi cần.
INSERT INTO iam.roles (code, name) VALUES
  ('VH', 'Vận hành robot'),
  ('VS', 'Nhân viên vệ sinh'),
  ('QL', 'Quản lý vận hành'),
  ('GS', 'Giám sát vận hành'),
  ('KH', 'Đại diện khách hàng'),
  ('HD', 'Cán bộ hợp đồng'),
  ('KT', 'Kỹ thuật viên bảo trì'),
  ('TK', 'Thủ kho'),
  ('QT', 'Quản trị nghiệp vụ'),
  ('HT', 'Quản trị hệ thống')
ON CONFLICT (code) DO NOTHING;
