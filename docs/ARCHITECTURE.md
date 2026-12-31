# Kiến trúc T10 V-CLEAN

Nguồn: `docs/spec/T10_Thiet_ke_44UC_React_Python_PostgreSQL.txt` (chỉ có trên máy, không commit).

## Quyết định stack
- Backend: FastAPI + SQLAlchemy 2 + Alembic, PostgreSQL 16, một ứng dụng chia 7 mô-đun nghiệp vụ + `core/`, `adapters/`, `workers/`.
- Frontend: Vite + React + TypeScript, gọi `/api` (proxy tới `localhost:8000`).
- Mọi bảng: `id uuid` PK, `created_at timestamptz`, `ver bigint default 1` (trừ ngoại lệ ghi trong thiết kế). 11 schema PostgreSQL, 96 bảng.

## Mô-đun ↔ phân hệ ↔ schema DB
| Mô-đun | Phân hệ | Schema chính |
|---|---|---|
| cleaning | 01 | clean, org |
| resources | 02 | fleet, iot |
| operations | 03 | ops, report, iot |
| field | 04 | mobile |
| contracts | 05 | contract |
| inventory | 06 | stock |
| admin | 07 | iam, sys, org |

## Quy tắc
- Mỗi mô-đun: `router.py, schemas.py, service.py, domain.py, repository.py`. Sửa dữ liệu mô-đun khác chỉ qua service của chủ sở hữu.
- Robot: không suy đoán trạng thái khi mất nguồn; điều khiển chỉ bật khi có API hãng (`adapters/`).
- Người làm không tự duyệt kết quả của mình (kiểm tra ở `domain.py`).

## Chạy cục bộ
`docker compose up -d db`; `cd backend && pip install -e .[dev] && pytest && uvicorn app.main:app --reload`.

Danh sách 44 UC theo mô-đun: `docs/UC_LIST.md`. Vai trò: 10 vai trò cơ sở; PD và CC là tư cách ủy quyền theo giao dịch, không tính là vai trò.
Xác thực và kiểm quyền API: thực hiện ở P07 (`modules/admin`), không nằm trong khung T0-2.
