# Hàng đợi review chéo
Quy tắc: nhánh của Claude do Codex review (`scripts\codex_review.ps1 -Branch <nhánh>`), nhánh của Codex do Claude review (subagent `cross-reviewer`). BLOCKING phải sửa trước khi merge; tối đa 3 vòng.

| Nhánh | Tác giả | Người review | Trạng thái |
|---|---|---|---|
| claude/T0-1-2 | claude | codex | vòng 1 xong: đã thêm UC_LIST.md (44 UC), làm rõ auth thuộc P07, script dừng khi fetch lỗi; chờ Codex xác nhận |
| claude/T0-4 | claude | codex | vòng 1 xong: bỏ nhận xét sai (đếm 97 bảng, test thực tế đạt 96); đã thêm CHECK người lập khác người duyệt (0002); RLS còn trong DB_TODO |
| claude/P07-iam | claude | codex | vòng 1 xong: 3 BLOCKING (phạm vi grant, thẩm quyền người duyệt, thu hồi phiên theo cơ sở) đã sửa; chờ Codex xác nhận |
| codex/T0-3 | claude (làm thay codex) | codex | vòng 1 xong: không có BLOCKING; ADVISORY là giới hạn đã biết của shell giả lập |
| codex/P06 | codex | claude | vòng 1: 4 BLOCKING (held cộng dồn, undetermined dính, tồn thấp không bật, kiểm kê stale kẹt) đã sửa và xác minh lại bằng script tái hiện; gộp vào develop |

Khi Codex hoạt động lại: chạy lần lượt từng dòng "chờ" ở trên, sửa BLOCKING, ghi kết quả vào cột Trạng thái.
