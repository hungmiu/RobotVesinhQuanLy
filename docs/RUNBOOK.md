# Chạy thử V-CLEAN trên máy phát triển

Cách **dùng** phần mềm (đăng nhập, vai trò, từng phân hệ): xem `docs/HUONG_DAN_SU_DUNG.md`.

Tài liệu này chỉ cho **môi trường dev**. Đăng nhập dev KHÔNG được bật ở môi trường thật (xem mục Bảo mật).

## 1. Chạy bộ test
```powershell
cd backend
python -m pytest -q            # ~8 phút; gồm Postgres thật qua pgserver
cd ..\frontend; npm install; npm test; npx tsc --noEmit
```

## 2. Chạy API với PostgreSQL
```powershell
docker compose up -d db                                   # Postgres 16 (vclean/vclean@localhost:5432)
$env:VCLEAN_DATABASE_URL = "postgresql+psycopg://vclean:vclean@localhost:5432/vclean"
alembic upgrade head                                       # migration 0001 → head (cần extension btree_gist trên Postgres thật)
$env:VCLEAN_ENV = "dev"                                     # seed từ chối chạy nếu không phải dev
python tools/seed_dev.py                                   # tạo 1 cơ sở + 10 tài khoản dev-vh, dev-ql, ... (chạy lại an toàn)
```
`seed_dev.py` in ra `site_id` và `VCLEAN_SYSTEM_ACTOR_ID`. Rồi chạy:
```powershell
$env:VCLEAN_ENV = "dev"
$env:VCLEAN_DEV_LOGIN_SECRET = "doi-chuoi-nay-8-ky-tu-tro-len"
$env:VCLEAN_SYSTEM_ACTOR_ID = "<giá trị seed_dev in ra>"   # cho phép hợp đồng công bố lịch sang phiếu vệ sinh
cd backend
python -m uvicorn app.main:app --reload
```
Swagger: http://localhost:8000/docs

## 3. Đăng nhập thử
```powershell
$r = Invoke-RestMethod -Method Post http://localhost:8000/api/auth/login -ContentType application/json `
  -Body (@{credential = "$($env:VCLEAN_DEV_LOGIN_SECRET):dev-ql"} | ConvertTo-Json)
# dùng: Authorization: Bearer <token>, X-Site-Id: <site_id seed in ra>
```
Tài khoản: `dev-vh dev-vs dev-ql dev-gs dev-kh dev-hd dev-kt dev-tk dev-qt dev-ht`. Quyền theo đúng ma trận vai trò; quyền CONDITIONAL
(02.run_robot, 03.view_report, 03.export_report, 05.approve_obligation, 05.confirm_provider, 05.respond_sign, 06.approve_diff,
07.approve_grant) **không** được cấp sẵn.

## 3b. Cấp quyền có điều kiện (API /api/admin/grants)
`dev-qt` (QT) lập yêu cầu `POST /api/admin/grants` (`user_id`, `role`, `scopes:[{kind:"site"}]`, `explicit_permissions:[...]`);
`dev-pd` duyệt `POST /api/admin/grants/{id}/decision` `{decision:"approved"}`; thu hồi `POST .../revoke` (có hiệu lực ngay).
Không cấp đồng thời `05.approve_obligation` và `05.confirm_provider` cho cùng một người tại cùng cơ sở (422). Migration 0012 gieo 10 vai trò.
Lần đầu trên môi trường thật cần một QT và một người có `07.approve_grant` được tạo ngoài API (chưa có quy trình khởi tạo: xem FOLLOWUPS).

## 4. Việc còn thiếu (các route liên quan trả 503, có chủ đích)
- Nhà cung cấp định danh thật (OIDC/SSO): chưa chọn; `/api/auth/login` chỉ chạy với verifier dev.
- `operations`: chưa nối nguồn tổng hợp (work/inventory/robot/report); `field`: chưa có adapter P01→P04 nên check-in/offline 503.
- Frontend chỉ có khung; màn hình P01/P05 chưa làm.
- Lệnh robot tắt (`commands_enabled=False`) cho đến khi có API hãng.

## Bảo mật
- Đăng nhập dev chỉ bật khi đồng thời `VCLEAN_ENV=dev` và có `VCLEAN_DEV_LOGIN_SECRET`; thiếu một trong hai thì login trả 503.
- Không đặt secret dev ở môi trường chung/thật. Mọi phân quyền, phiên máy chủ và cách ly cơ sở vẫn áp dụng cho tài khoản dev.

## Frontend
```powershell
cd frontend
npm install
npm test
npx tsc --noEmit
npm run build
npm run dev
```
Mặc định trang dùng `/api/auth/login` với credential chung; trình duyệt lưu token, hạn phiên và danh sách cơ sở trong `sessionStorage`. Nếu có nhiều cơ sở, chọn một cơ sở trước khi thao tác. API tự gửi `Authorization: Bearer ...` và `X-Site-Id`; không gửi vai trò do trình duyệt khai báo. `VITE_MOCK_LOGIN=1` chỉ bật màn hình giả lập cũ để kiểm thử giao diện cục bộ; không dùng cho kiểm thử backend.

Sau đăng nhập và mỗi lần đổi cơ sở, giao diện tải `/api/auth/me` để hiển thị user/role và gate module/action bằng quyền hiệu lực toàn cơ sở. Request ghi nhận 403 sẽ làm mới quyền; 401 xóa phiên. API vẫn kiểm tra mọi thao tác. `/admin` dùng `/api/admin/grants` cho luồng yêu cầu → duyệt → áp dụng; chỉ người có `07.manage_grants` lập/áp dụng/thu hồi và người có `07.approve_grant` duyệt. Picker không cho cấp `07.approve_grant`; các thông báo lỗi nghiệp vụ hiển thị theo phản hồi server.

### E2E backend P01/P05
```powershell
$env:E2E_BASE_URL = "http://localhost:8000"
$env:E2E_CREDENTIAL_PREFIX = $env:VCLEAN_DEV_LOGIN_SECRET
$env:E2E_ZONE_ID = "<UUID khu vực dev>"
$env:E2E_SERVICE_ID = "<UUID dịch vụ dev>"
$env:E2E_FILE_ID = "<UUID tệp đã đăng ký tại site>"
$env:E2E_TERM_APPROVER_CREDENTIAL = "<credential của tài khoản HD thứ hai>"
cd frontend
npm run test:e2e
```
Test tự bỏ qua khi thiếu `E2E_BASE_URL` hoặc `E2E_CREDENTIAL_PREFIX`. Các ID còn lại phải là dữ liệu dev hợp lệ vì backend hiện chưa có API danh mục khu vực/dịch vụ hoặc tải tệp. `E2E_TERM_APPROVER_CREDENTIAL` phải thuộc một HD khác `dev-hd` để duyệt phụ lục. `dev-ql` cần được cấp rõ `05.approve_obligation`; `05.confirm_provider` cần cấp rõ nếu kiểm thử xác nhận phía nhà cung cấp. `seed_dev.py` không cấp hai quyền CONDITIONAL này và backend hiện chưa có endpoint cấp grant, nên e2e bỏ qua đoạn duyệt nghĩa vụ khi server trả 403; xem câu hỏi Frontend T4 trong `docs/QUESTIONS.md`.
