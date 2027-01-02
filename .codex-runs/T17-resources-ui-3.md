# T17 — thiết bị, binding và vị trí nhân viên

Nhánh: `codex/T17-resources-ui-3`

## Đã làm

- Thêm thiết bị qua `POST /resources/devices` với `serial` và `kind`; nút chỉ hiện khi có `02.catalog`.
- Tải binding theo `GET /resources/bindings`; gắn bằng `POST /resources/bindings` với lựa chọn thiết bị, nhân viên, ca và thời gian; trả bằng `/resources/bindings/{id}/return` với thời điểm trả và checkbox làm mất. Quyền hiển thị khớp router.
- Tra vị trí nhân viên qua `GET /resources/positions/{employee_id}`; hiển thị tầng/khu vực/độ chính xác do server trả và thông báo “Chưa có vị trí.” khi response là `null`.
- Ánh xạ trạng thái sang tiếng Việt, giữ fallback, xử lý 403/409 bằng thông báo tiếng Việt. Không gửi vị trí hoặc lệnh robot.
- Thêm test endpoint/body, quyền, lỗi 403/409, vị trí có dữ liệu và `null`.

## Kiểm tra

- `npm test`: 146 tests passed.
- `npx tsc --noEmit`: passed.
- `npm run build`: passed.
- `git diff --check`: passed.

## Follow-up

`GET /resources/devices` chưa có nên lựa chọn thiết bị hiện dùng thiết bị vừa tạo trong phiên UI hoặc ID xuất hiện trong binding đã tải. Lệnh robot tiếp tục bị ẩn cho tới khi có API hãng và capability verifier đã xác minh.
