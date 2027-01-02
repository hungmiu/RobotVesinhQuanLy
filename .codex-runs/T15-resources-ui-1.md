# T15 — Resources UI group 1

## Đã làm

- Thêm form tạo nhân viên, mẫu robot, robot và placement; model và robot được chọn từ danh sách API đã tải.
- Thêm thao tác rút placement đang hiệu lực, đổi người phụ trách và đối soát lượt chạy đang chờ.
- Dùng `can()` với `02.catalog`, `02.assign` và `02.record_run`; tải các danh sách theo quyền đọc tương ứng.
- Dịch trạng thái đã biết sang tiếng Việt, giữ nguyên mã lạ. Lỗi 403 hiển thị qua helper API; 409 có thông báo tiếng Việt.
- Bổ sung test cho POST/body của các thao tác, điều kiện ẩn/hiện theo quyền và lỗi 403/409.

## Chưa làm

- Không sửa backend. API chưa có danh sách vendor, work item hoặc nguồn lượt, nên UI giữ ô nhập ID và ghi chú rõ.
- API `AssignmentReassign` không nhận lý do; UI chỉ gửi `employee_id` và `robot_id` theo schema.

## Kiểm tra

- `npm test`: 129 tests passed.
- `npx tsc --noEmit`: passed.
- `npm run build`: passed.

## Claude kiểm

- Xác nhận danh sách trạng thái tiếng Việt phủ các giá trị nghiệp vụ cần hiển thị và fallback mã lạ phù hợp.
- Kiểm tra quyền catalog/assign/record_run trong auth grants thực tế khớp với quyền endpoint đã dùng ở UI.
