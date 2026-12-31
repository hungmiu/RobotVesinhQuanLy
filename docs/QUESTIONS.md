# Câu hỏi mở về spec

- [T0-4] Từ điển 96 bảng không liệt kê giá trị hợp lệ của các cột `state/kind/decision/...`; hiện lưu `text` không CHECK. Cần danh sách giá trị từ khách/đối tác.

- [P02/P06] Loại máy (machine_type) không có trong từ điển fleet.models. Tạm thêm cột text null ở migration 0003 để kiểm tương thích vật tư/phân công. Cần xác nhận với đối tác: giá trị hợp lệ và có nằm trong capabilities hay không.
- [P06/A5] Quyền đặt mức tồn tối thiểu chưa thống nhất: UC 06.01 trong thiết kế ghi QT cấu hình, TK đề xuất và đối chiếu; đặc tả use case chi tiết lại ghi TK khai báo mức tồn. Danh sách quyền hiện chỉ cấp `06.catalog` cho QT. Vai trò nào được tạo/cập nhật mức tối thiểu? Tạm thời API chỉ cho QT cập nhật qua `06.catalog`.
- [P06/A5] Chưa rõ cách gộp đề nghị bổ sung: đặc tả nói báo cáo tồn thấp cùng kho và mã vật tư được gộp đến khi đủ hàng; từ điển dữ liệu chỉ nêu một yêu cầu mở theo kho-vật tư. Gửi lại đề nghị mở có cộng số lượng vào yêu cầu cũ không, và sự kiện nào đóng yêu cầu khi hàng đủ? Tạm thời không tự gộp hoặc tự đóng đề nghị.
- [P02/A1 → P05] `obligation_recorded` được P05 tiêu thụ như điều kiện chốt nghĩa vụ hay chỉ là tín hiệu tham khảo? Khi một lượt đã đếm đổi sang failed, P02 thu hồi cờ; cần thống nhất cách P05 xử lý bản đối soát đã lập.
- [P02/A1] Ai nhập và ai duyệt diện tích được chấp nhận (ví dụ GS xác nhận 80 m² khi các lượt thô 60 + 25 m² chồng lấn)? Chưa tự cộng số đo robot.
- [P02/A5a] TTL tối đa của vị trí có cấu hình chung hay theo từng nguồn/cơ sở? Hiện đặt trần an toàn tạm thời 5 phút từ lúc nhận.
- [P02/A4] Hãng/API robot hỗ trợ action nào và mapping từng action ra sao? Tạm thời chỉ nhận `start`, `pause`, `resume`, `stop` và yêu cầu verifier xác nhận trước khi gọi adapter.

- [P07/PostgreSQL] `iam.sessions` trong từ điển không có cột nhận diện phiên. Đã thêm `token_hash` (SHA-256 của token, không lưu token thô) bằng migration 0004. Cơ sở hợp lệ của phiên suy ra từ grants đang hiệu lực (thu hồi grant có hiệu lực ngay trên phiên mở). `org_id` tra qua `org.sites.group_id -> site_groups.org_id` vì phiên/người dùng không có org. Cần xác nhận mô hình này, và cách phát token (đăng nhập, OIDC) chưa làm.
- [P07/dev] Postgres đóng gói trong `pgserver` không có contrib `btree_gist`. Migration 0001 có công tắc `VCLEAN_SKIP_EXTENSIONS=1` chỉ cho dev/test; staging và production phải có `btree_gist` (cần cho các ràng buộc EXCLUDE chống trùng lịch, chưa thêm).

- [P07/auth, Codex review] (1) Khóa tài khoản: phiên bị từ chối khi `iam.users.state <> 'active'` (không cần thu hồi từng phiên); cần chốt giá trị state ngoài 'active'. (2) Context xác thực được nạp bằng các kết nối riêng ở đầu request: grant/phiên bị thu hồi GIỮA lúc request đang chạy vẫn dùng context cũ đến hết request đó (giới hạn đã biết; nếu cần chặt hơn thì kiểm lại ở thao tác ghi). (3) Chưa có luồng phát token: khi làm phải dùng `secrets.token_urlsafe(32)` trở lên (>=256 bit), chỉ lưu SHA-256.
