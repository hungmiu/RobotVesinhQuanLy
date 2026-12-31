# RobotVesinhQuanLy — quy tắc chung cho mọi agent (Codex đọc file này; Claude đọc CLAUDE.md trỏ về đây)

## Dự án
Phần mềm T10 quản lý vệ sinh (V-CLEAN 1): 7 phân hệ 01–07, 44 use case, 10 vai trò.
Stack đề xuất trong thiết kế: **FastAPI (Python) + PostgreSQL + React/TypeScript**, 96 bảng.
Nguồn sự thật: `docs/spec/` (văn bản trích từ 9 file DOCX). Đọc `T10_Thiet_ke_44UC_React_Python_PostgreSQL.txt` trước.
Ràng buộc quan trọng: người thực hiện không tự duyệt kết quả của mình; chức năng điều khiển robot chỉ bật khi có API hãng, mặc định dùng phiếu/tệp nhập.

## Cấu trúc mã
- `backend/app/modules/<cleaning|resources|operations|field|contracts|inventory|admin>/` gồm `router.py, schemas.py, service.py, domain.py, repository.py`
- Một mô-đun chỉ sửa dữ liệu mô-đun khác qua service của chủ sở hữu. `core/`, `adapters/`, `workers/` dùng chung.
- `frontend/` React + TypeScript. `db/migrations/` Alembic.

## Quy tắc làm việc
1. Đọc `docs/COLLABORATION.md` và `docs/TASKS.md` trước khi làm. Chỉ nhận task có trạng thái `todo`, đổi sang `doing (<agent>)` trong cùng commit đầu tiên.
2. Mỗi task = một nhánh `claude/<task-id>` hoặc `codex/<task-id>`, mở PR vào `main`. Không push thẳng `main`.
3. Không sửa file thuộc mô-đun do agent kia sở hữu (xem bảng sở hữu); cần thì ghi vào mục "Yêu cầu chéo" trong TASKS.md.
4. Mỗi PR phải có test và chạy xanh (`pytest`, `npm test`) trước khi đề nghị review. Không bỏ qua hook/test.
5. PR của agent này do agent kia review. Không tự merge PR của mình.
6. Không commit bí mật, `.env`, dữ liệu thật. Commit message theo Conventional Commits, tiếng Anh hoặc Việt đều được.
7. Không tự suy diễn khi spec mơ hồ: ghi câu hỏi vào `docs/QUESTIONS.md` và chọn phương án an toàn nhất, nêu rõ trong PR.
