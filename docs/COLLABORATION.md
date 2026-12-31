# Giao thức Claude ⇄ Codex

## Vai trò
| Agent | Vai trò chính | Sở hữu |
|---|---|---|
| Claude | Kiến trúc, `core/`, schema DB + migration, API contract, tích hợp, review PR của Codex | `backend/app/core`, `adapters`, `workers`, `db/`, `modules/{admin,contracts,cleaning}`, `docs/` |
| Codex | Triển khai nhanh theo contract, giao diện React, test, review PR của Claude | `frontend/`, `modules/{resources,operations,field,inventory}`, `tests/e2e` |
Người dùng (hungmiu) là người quyết định cuối và merge vào `main`.

## Vòng lặp mỗi task
1. **Plan** (Claude): chia task nhỏ trong `docs/TASKS.md`, ghi tiêu chí nghiệm thu, contract API ở `docs/contracts/`.
2. **Claim**: agent đổi trạng thái `doing (claude|codex)`, tạo nhánh `<agent>/<task-id>` từ `main` mới nhất, push.
3. **Implement** theo TDD (Codex làm trong clone riêng `D:/Works/QuanlyRobotVesinh/codex`, Claude trong `D:/Works/QuanlyRobotVesinh/repo`; `scripts/codex_task.ps1` điều khiển).
4. **PR** vào `main`, mô tả: UC đã phủ, test, câu hỏi mở.
5. **Cross-review**: agent còn lại chạy review (`scripts/codex_review.ps1 <PR-branch>` hoặc subagent `cross-reviewer`), ghi nhận xét vào PR. Lỗi blocking phải sửa, tối đa 3 vòng; quá thì báo người dùng.
6. **Merge** bởi người dùng (hoặc agent nếu được ủy quyền rõ), rồi task chuyển `done`.

## Chống xung đột
- Mỗi task chạm tối đa một mô-đun. Thay đổi schema DB chỉ Claude làm (migration tuần tự, đánh số).
- `git pull --rebase origin main` trước khi mở PR. Không force-push nhánh của agent khác.
- Contract (OpenAPI/Pydantic schema) đổi trước, code sau; bên kia được thông báo qua mục "Yêu cầu chéo" trong TASKS.md.
