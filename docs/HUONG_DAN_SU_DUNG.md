# Hướng dẫn sử dụng V-CLEAN 1

Tài liệu dành cho người dùng và người quản trị. Cách **cài đặt và chạy máy chủ** nằm ở `docs/RUNBOOK.md`; cách **vận hành sự cố kỹ thuật** nằm ở `docs/FOLLOWUPS.md`.

> **Trạng thái hiện tại (bản phát triển).** Phần mềm đang ở giai đoạn thử nghiệm nội bộ. Đăng nhập dùng tài khoản dev (chưa nối nhà cung cấp định danh thật). Một số chức năng chưa hoạt động và được ghi rõ ở mục 9.

---

## 1. Tổng quan

V-CLEAN 1 quản lý dịch vụ vệ sinh công nghiệp với 7 phân hệ, 10 vai trò:

| Mã | Phân hệ | Đường dẫn | Dùng để |
|---|---|---|---|
| 01 | Dịch vụ vệ sinh | `/cleaning` | Phiếu công việc, kế hoạch, kiểm tra, bàn giao, phản ánh của khách, khu vực |
| 02 | Robot và nhân viên | `/resources` | Hồ sơ robot, nhân sự, phân công người và máy, lượt chạy |
| 03 | Giám sát tập trung | `/operations` | Tổng quan vận hành, cảnh báo |
| 04 | Ứng dụng di động | `/field` | "Việc của tôi" cho nhân viên hiện trường, đồng bộ ngoại tuyến |
| 05 | Hợp đồng dịch vụ | `/contracts` | Khách hàng, hợp đồng, phụ lục, nghĩa vụ, lịch, đối soát khối lượng |
| 06 | Vật tư | `/inventory` | Tồn kho, nhập/cấp phát, kiểm kê, cảnh báo tồn thấp |
| 07 | Máy chủ nội bộ | `/admin` | Quản lý quyền (grant) |

**Nguyên tắc xuyên suốt**
- **Mỗi người chỉ thấy phân hệ phù hợp vai trò**, nhưng *máy chủ mới là nơi quyết định thật*. Nút bị ẩn chỉ để tiện dùng; nếu bạn vẫn gọi được một thao tác mà không có quyền, máy chủ sẽ từ chối và hiện thông báo.
- **Người làm không tự duyệt kết quả của chính mình** (người lập ≠ người duyệt ≠ người hưởng).
- **Mọi thao tác thuộc một cơ sở.** Dữ liệu của cơ sở khác không bao giờ hiện ra.

---

## 2. Đăng nhập và chọn cơ sở

1. Mở địa chỉ giao diện (bản thử: `http://localhost:5173`).
2. Nhập **thông tin xác thực** vào ô đăng nhập rồi bấm đăng nhập.
   - Bản phát triển: `<mã-bí-mật-dev>:<tài khoản>`, ví dụ `dev-secret-12345:dev-ql`. Mã bí mật do người cài đặt đặt (`VCLEAN_DEV_LOGIN_SECRET`).
   - Tài khoản mẫu: `dev-vh`, `dev-vs`, `dev-ql`, `dev-gs`, `dev-kh`, `dev-hd`, `dev-kt`, `dev-tk`, `dev-qt`, `dev-ht`, và `dev-pd` (người duyệt quyền).
   - Sai thông tin sẽ báo *"Sai thông tin đăng nhập hoặc tài khoản chưa được cấp quyền"*. Đăng nhập sai **không** làm mất dữ liệu ngoại tuyến của bạn.
3. Nếu bạn được cấp quyền ở **nhiều cơ sở**, màn *"Chọn cơ sở làm việc"* hiện ra. Chọn một cơ sở. Về sau đổi cơ sở bằng ô **Cơ sở** ở đầu trang; các quyền được nạp lại theo cơ sở mới.
4. Bấm **Đăng xuất** để kết thúc phiên. Phiên tự hết hạn sau 8 giờ; khi đó bạn được đưa về màn đăng nhập.

Nếu thấy *"Không thể tải quyền"*, bấm **Thử lại**. Nếu vẫn lỗi, báo người quản trị (thường là lỗi kết nối máy chủ).

---

## 3. Vai trò và phân hệ nhìn thấy

| Vai trò | Tên | Phân hệ thấy |
|---|---|---|
| VH | Vận hành robot | 01, 02, 03, 04, 06 |
| VS | Nhân viên vệ sinh | 01, 02, 03, 04, 06 |
| QL | Quản lý vận hành | 01, 02, 03, 05, 06 |
| GS | Giám sát vận hành | 01, 02, 03, 04, 05 |
| KH | Đại diện khách hàng | 01, 03, 05 |
| HD | Cán bộ hợp đồng | 01, 03, 05 |
| KT | Kỹ thuật viên bảo trì | 02, 03, 06 |
| TK | Thủ kho | 06 |
| QT | Quản trị nghiệp vụ | 01, 02, 03, 06, 07 |
| HT | Quản trị hệ thống | 03, 07 |

Một số quyền là **quyền có điều kiện**: dù vai trò thuộc nhóm có quyền đó, người dùng chỉ dùng được khi được **cấp rõ ràng** (mục 7 và 8): chạy robot (VH), xem/xuất báo cáo (KH), duyệt chênh lệch (QL), duyệt nghĩa vụ và xác nhận chốt kỳ thay bên cung cấp (QL), ký xác nhận của khách (KH), duyệt quyền (QT).

---

## 4. Phân hệ 01 — Dịch vụ vệ sinh (`/cleaning`)

**Phiếu công việc** (mỗi lần vệ sinh một khu vực là một phiếu)
1. **Tạo phiếu** cho một khu vực, chọn ngày giờ. Phiếu có thể được tạo tự động từ lịch hợp đồng (mục 6).
2. Mở một phiếu để xem **Chi tiết phiếu**: thêm hạng mục (**Thêm hạng mục**), phân công người làm (**Lưu phân công**).
3. Người làm cập nhật tiến độ (**Lưu tiến độ**) rồi gửi kiểm tra (**Gửi phiếu chờ kiểm tra**).
4. **Giám sát (GS) ghi kết quả kiểm tra** (đạt / không đạt). *Người đã làm phiếu không được tự kiểm tra phiếu đó.*
5. **Bàn giao giữa ca**: người giao bấm **Đề xuất bàn giao**; **chỉ người nhận được chỉ định** mới thấy và bấm được nút xác nhận nhận bàn giao.

**Kế hoạch vệ sinh**: **Tạo kế hoạch** cho khu vực; người có quyền `01.approve_schedule` (QL) duyệt rồi công bố. *Người lập kế hoạch không tự duyệt kế hoạch của mình* (nút bị ẩn).

**Phản ánh của khách hàng**: đại diện khách hàng bấm **Gửi phản ánh**; nhân viên có quyền **Xác minh hợp lệ** hoặc **không hợp lệ**.

**Khu vực và phiên bản** (QT): tạo khu vực và **phiên bản khu vực** (diện tích, bề mặt, thời hạn hiệu lực). Hợp đồng và phiếu tham chiếu tới phiên bản này.

---

## 5. Phân hệ 02, 03, 04, 06

**02 — Robot và nhân viên** (`/resources`): xem hồ sơ robot và nhân sự; **Phân công người và máy**; xem **Lượt chạy**. *Lệnh điều khiển robot đang tắt* (chưa có API của hãng) — dùng phiếu/tệp nhập như thiết kế.

**03 — Giám sát tập trung** (`/operations`): **Tổng quan vận hành** (số việc đến hạn, quá hạn, chưa giao, tồn thấp, robot lỗi) và **Cảnh báo**. Một số thẻ/bộ lọc chưa có nguồn dữ liệu sẽ báo *"tạm thời không khả dụng"* (xem mục 9). Lọc theo tầng hoặc ca hiện cũng chưa hỗ trợ.

**04 — Ứng dụng di động** (`/field`): **Việc của tôi** liệt kê công việc được giao; **Trạng thái đồng bộ** cho biết dữ liệu ngoại tuyến đã gửi chưa. *Điểm danh (check-in) và đồng bộ ngoại tuyến chưa bật* (mục 9).

**06 — Vật tư** (`/inventory`):
- **Tồn kho theo điểm**: xem tồn theo kho và vật tư. Thủ kho, kỹ thuật, quản lý xem được; khách hàng không.
- **Nhập và cấp phát**: lập phiếu nhập/cấp/chuyển kho.
- **Kiểm kê và bổ sung**: lập **Phiếu kiểm kê**; chênh lệch cần người có quyền duyệt (`06.approve_diff`, QL, được cấp rõ).
- **Đặt mức tồn tối thiểu** và xem **Cảnh báo tồn thấp theo kho và vật tư**.

---

## 6. Phân hệ 05 — Hợp đồng dịch vụ (`/contracts`)

Luồng đi từ hợp đồng đến phiếu và thanh toán theo khối lượng:

1. **Khách hàng** → **Tạo khách hàng**; **Tạo hợp đồng** (mã, thời hạn, các cơ sở áp dụng).
2. **Phụ lục hợp đồng**: cán bộ hợp đồng (HD) thêm phụ lục kèm tệp; **người khác HD duyệt** (người lập không tự duyệt).
3. **Nghĩa vụ dịch vụ**: **Khai báo nghĩa vụ** (khu vực/phiên bản, dịch vụ, khối lượng, lịch lặp, tiêu chí). QL có quyền `05.approve_obligation` duyệt (người lập không tự duyệt).
4. **Lịch dự kiến và công bố**: xem trước lịch rồi **công bố** → hệ thống tạo phiếu vệ sinh ở phân hệ 01. Chạy lại không tạo phiếu trùng. Nếu nghĩa vụ trỏ tới khu vực không thuộc cơ sở, việc công bố bị từ chối và **không** tạo gì.
5. **Đối soát khối lượng**: **Tạo kỳ đối soát**; hệ thống đếm khối lượng đạt dựa trên kết quả kiểm tra phiếu (phiếu hủy không làm giảm định mức). HD có thể chỉnh từng dòng kèm lý do, rồi **trình**.
6. **Xác nhận hai bên**: khách (KH có `05.respond_sign`) và bên cung cấp (QL có `05.confirm_provider`) lần lượt xác nhận; *người trình không tự xác nhận*. Đủ hai bên thì kỳ được chốt; có thể **mở lại** kèm lý do.

> **Lưu ý quyền QL:** `05.approve_obligation` và `05.confirm_provider` **không thể cấp cho cùng một người tại cùng một cơ sở** (tách nhiệm).

---

## 7. Phân hệ 07 — Quản lý quyền (`/admin`)

Dành cho **QT** (lập, áp dụng, thu hồi) và **PD** (người có quyền phê duyệt). Luồng **ba bước**:

1. **QT — Lập yêu cầu grant**: chọn người hưởng, vai trò, **Phạm vi** (toàn cơ sở, hoặc một tầng/khu vực/robot/kho/hợp đồng — các loại này cần mã), hạn hiệu lực, và **Quyền conditional cấp tường minh** (chỉ hiện các quyền có điều kiện mà vai trò đó có). Bấm **Gửi yêu cầu**.
2. **PD — Duyệt grant** (hoặc **từ chối**, bắt buộc có lý do). PD không được là người lập, cũng không được là người hưởng. Lúc này quyền **chưa có hiệu lực** (trạng thái "đã duyệt").
3. **QT — Áp dụng**: grant chuyển sang **đang hiệu lực**. Người hưởng không tự áp dụng.

Sau đó có thể **Thu hồi grant** bất kỳ lúc nào; quyền mất ngay ở các phiên đang mở. Danh sách có bộ lọc theo trạng thái và người dùng. Mọi bước đều được ghi vào nhật ký (ai, làm gì, khi nào).

**Giới hạn hiện tại:** giao diện/API **không cấp quyền phê duyệt (`07.approve_grant`)**; quyền này chỉ tạo qua khởi tạo hệ thống (seed dev có `dev-pd`). Hệ thống cũng từ chối cặp quyền loại trừ ở mục 6.

---

## 8. Quyền có điều kiện — tóm tắt

| Quyền | Vai trò | Ý nghĩa |
|---|---|---|
| `02.run_robot` | VH | Chạy robot |
| `03.view_report` / `03.export_report` | KH (xuất: cả QL, HD) | Xem / xuất báo cáo |
| `06.approve_diff` | QL | Duyệt chênh lệch kiểm kê |
| `05.approve_obligation` | QL | Duyệt nghĩa vụ, mở lại kỳ |
| `05.confirm_provider` | QL | Xác nhận chốt kỳ thay bên cung cấp |
| `05.respond_sign` | KH | Ký xác nhận của khách |
| `07.approve_grant` | QT | Phê duyệt grant (không cấp qua API) |

Chỉ hiệu lực khi vai trò có quyền đó **và** đã được cấp rõ ở mục 7. Quyền **từ chối (deny)** luôn thắng quyền cho phép.

---

## 9. Chức năng chưa sẵn sàng (báo *"không khả dụng"* / lỗi 503 có chủ đích)

- **Check-in và đồng bộ ngoại tuyến của ứng dụng di động (04)** — chưa nối nguồn giao việc.
- **Bản đồ tầng**, **báo cáo tổng hợp** và **phân công xử lý sự cố** (03) — chưa có nguồn dữ liệu; lọc theo tầng/ca chưa hỗ trợ.
- **Lệnh điều khiển robot** — tắt cho tới khi có API hãng.
- **Đăng nhập thật (OIDC/SSO)** — chưa chọn nhà cung cấp; hiện chỉ đăng nhập dev.
- **Sửa/gia hạn grant** — hiện chỉ thu hồi rồi lập mới.

---

## 10. Thông báo lỗi thường gặp

| Thông báo / hiện tượng | Nguyên nhân và cách xử lý |
|---|---|
| "Phiên đăng nhập đã hết hạn…" | Đăng nhập lại. |
| "Bạn không có quyền thực hiện thao tác này" (403) | Vai trò hoặc grant chưa đủ; nhờ QT lập yêu cầu cấp quyền. |
| Không thấy nút Duyệt | Bạn là người lập/người hưởng, hoặc thiếu quyền có điều kiện. |
| 409 "Dữ liệu đã thay đổi…" | Người khác vừa sửa; bấm tải lại rồi làm lại. |
| 422 "không được cấp đồng thời…" | Vi phạm cặp quyền loại trừ (mục 6). |
| 503 / "tạm thời không khả dụng" | Máy chủ hoặc cơ sở dữ liệu đang bận, hoặc chức năng chưa nối (mục 9). Thử lại sau vài giây. |
| "Không có phân hệ phù hợp với quyền hiện tại" | Tài khoản chưa có grant ở cơ sở này. |

---

## 11. Bảo mật và lưu ý khi dùng

- Không chia sẻ token/thông tin đăng nhập; đăng xuất khi dùng máy chung.
- Quyền đổi theo cơ sở: đổi cơ sở là đổi bộ quyền.
- Người quản trị: không bật đăng nhập dev (`VCLEAN_ENV=dev`) ở môi trường thật; chỉ chạy `seed_dev.py` ở máy phát triển.
