# Hàng đợi review chéo
Quy tắc: nhánh của Claude do Codex review (`scripts\codex_review.ps1 -Branch <nhánh>`), nhánh của Codex do Claude review (subagent `cross-reviewer`). BLOCKING phải sửa trước khi merge; tối đa 3 vòng.

| Nhánh | Tác giả | Người review | Trạng thái |
|---|---|---|---|
| claude/T0-1-2 | claude | codex | chờ credit Codex |
| claude/T0-4 | claude | codex | chờ credit Codex |
| claude/P07-iam | claude | codex | vòng 1 xong: 3 BLOCKING (phạm vi grant, thẩm quyền người duyệt, thu hồi phiên theo cơ sở) đã sửa; chờ Codex xác nhận |
| codex/T0-3 | claude (làm thay codex) | codex | chờ credit Codex |

Khi Codex hoạt động lại: chạy lần lượt từng dòng "chờ" ở trên, sửa BLOCKING, ghi kết quả vào cột Trạng thái.
