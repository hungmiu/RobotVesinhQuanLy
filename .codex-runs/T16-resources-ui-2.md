# T16 — P02 làm lại, bảo trì và trạng thái robot

Đã hoàn thành trên nhánh `codex/T16-resources-ui-2`.

- Thêm danh sách/tạo/giao/hoàn tất/xác nhận phiếu làm lại; danh sách/tạo/chạy thử/nghiệm thu bảo trì; dropdown nhân viên và robot; trạng thái tiếng Việt có fallback.
- Tải khả năng sẵn sàng theo robot đang chọn và cho phép cập nhật trạng thái khi có `02.maintain_robot`.
- Nút theo đúng quyền trong router. UI chặn xác nhận/nghiệm thu khi nhận diện người thực hiện trùng user hiện tại; lỗi 403/409 được thông báo tiếng Việt.
- Thêm Vitest kiểm tra endpoint/body, quyền, maker/checker, khả năng robot và lỗi 403/409.

## Kiểm tra

- `npm test` — 140/140 test, 13/13 file.
- `npx tsc --noEmit` — đạt.
- `npm run build` — đạt.
- `git diff --check` — đạt.

## Follow-up contract

`EmployeeRead` không trả `user_id`, nên UI chỉ đối chiếu maker/checker được khi response có mapping user/employee hoặc hai ID bằng nhau. Đã thêm follow-up về mapping này và phép so sánh user/employee trong `accept_maintenance` vào `docs/FOLLOWUPS.md`; server vẫn là nguồn quyết định cuối.
