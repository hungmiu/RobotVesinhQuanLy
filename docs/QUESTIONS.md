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
- [P03] `T10_Use_case_chi_tiet_7_phan_he_V-CLEAN_1.txt` chỉ có UC 03.01–03.05; không có UC 03.06–03.10. Phần còn lại được triển khai theo lớp thiết kế và công thức BC01–BC08 trong `T10_Thiet_ke_44UC_React_Python_PostgreSQL.txt`. Cần xác nhận đây là nguồn đặc tả đầy đủ cho các UC còn thiếu.
- [P03/03.06, 03.09] Ma trận quyền hiện có `03.inspect`, `03.view_progress` và `03.view_report`, nhưng không có quyền riêng xem vị trí nhân viên hoặc xuất tệp. Vị trí hiện giới hạn QL/GS theo scope tầng/vùng; endpoint export yêu cầu `03.export_report` và vì vậy từ chối cho tới khi P07 thêm quyền cùng phân vai. Cần chốt quyền vị trí và quyền export cho từng vai trò, gồm KH/HD.
- [P03/03.08] Thiết kế liệt kê tám báo cáo BC01–BC08 và công thức, nhưng chưa có service nguồn sở hữu dữ liệu để tính facts, đơn vị, phiên bản công thức và dòng truy ngược. P03 hiện yêu cầu `ReportDataProvider` trả số liệu đã đối chiếu; không tự suy ra số từ repository của phân hệ khác.
- [P03/03.10] Ma trận quyền hiện không mô tả quyền tổng hợp liên cơ sở cho VH chỉ xem các robot được giao. P03 tạm chỉ tổng hợp cơ sở có quyền site-wide trong grant và phiên; cần quyền/resource contract để tổng hợp chính xác một tập robot qua nhiều cơ sở.

- [P03] Quyền xuất báo cáo `03.export_report` do Claude thêm: spec 03.09 chỉ nói "người xem có quyền xuất riêng" nên là quyền CÓ ĐIỀU KIỆN (cần dòng allow trong grant) cho KH, HD, QL; cần xác nhận vai trò nào được cấp. Ngưỡng độ mới của P03 chuyển sang `period_s + grace_s` (khớp iot.sources): cần xác nhận hạn = last_received + period + grace.

## P01 (cleaning) — câu hỏi mở
- 01.02: spec giao QL lập và phát hành; quy tắc người lập != người duyệt buộc phải có HAI tài khoản QL (lập và duyệt). Xác nhận đây là ý định, hay HĐ/QT mới là người duyệt.
- 01.03: KH "chỉ gửi phản hồi": hiện chưa có cổng KH gửi phản ánh; QL nhập thay. VH/VS/GS "gửi yêu cầu bổ sung" chưa có endpoint.
- 01.05: người nhận bàn giao được xác minh bằng grant 01.update_task còn hiệu lực tại vùng (kho xác thực), chưa có bảng ca thật; lý do hủy và lịch sử bàn giao/kiểm tra chưa được lưu (cần bảng lịch sử).
- KH chỉ thấy phiếu đã đóng (coi là "kết quả đã chia sẻ"); cần xác nhận cơ chế chia sẻ kết quả thực tế.
- Múi giờ cơ sở và lưu trữ PostgreSQL cho cleaning chưa có; `create_app()` mặc định chưa tạo CleaningService (503 đến khi nối repository thật).
- P01 vòng 2: thêm quyền `01.submit_complaint` cho KH (gửi phản ánh, 01.03). KH chưa xem được phiếu/kết quả vì Order chưa gắn khách hàng/hợp đồng (chờ P05) — hiện fail closed.
- P01 vòng 2: bàn giao 2 bước (QL đề xuất, người nhận xác nhận). Vẫn chưa có dữ liệu ca để kiểm tra "thuộc ca mới"; lịch sử làm lại/bàn giao chưa lưu.

- [P04] Ma trận `admin/domain.py` hiện chỉ có `04.upload_photo` (VH, VS) và `04.return_or_approve` (GS), trong khi use case còn nhận việc, xác nhận QR, đồng bộ offline và kiểm tra. Tạm dùng quyền worker `04.upload_photo` cho thao tác hiện trường và `04.return_or_approve` cho GS kiểm tra; P07 cần xác nhận hoặc cấp quyền riêng theo UC, giữ kiểm tra site + zone/resource.
- [P04] Schema `mobile.checkins` chưa có thiết bị; `mobile.evidence` chưa có khóa idempotency và chỉ tham chiếu `sys.files`; `clean.inspections` có attempt nhưng chưa có liên kết bảo toàn kết quả đầu tiên khi kiểm tra lại. Tạm giữ thiết bị trong access context đã xác thực, lưu metadata do server tính và yêu cầu P01 ghi kiểm tra qua service, bất biến attempt đầu tiên; Claude cần chốt cột/liên kết schema trước repository PostgreSQL.
- [P04/04.04] Schema chưa lưu biên nhận gói việc đã tải theo thiết bị/tài khoản và phiên bản. Tạm coi mỗi bản ghi tải trong gói là allowlist server-side có phiên bản; Claude cần chọn bảng/cột bền vững và transaction chung để ghi thao tác + `sync_ops` receipt, còn P01 cung cấp cập nhật phần việc có điều kiện theo cùng transaction.
- [P04/A2] Thời điểm thao tác `happened_at` do client khai; cần chốt cách xác thực đồng hồ thiết bị và mức lệch cho phép ngoài giới hạn tương lai hiện tại.
- [P04/A3] Hai thiết bị của cùng người gửi cùng loại thao tác lệch thứ tự có được chấp nhận không? Hiện thao tác có thời điểm cũ hơn thao tác đã ghi bị từ chối; cần chốt quy tắc gom thứ tự liên thiết bị.
- [P04/A4] Mọi HTTP 401 hiện làm trống hàng đợi ngoại tuyến. Cần xác nhận có áp dụng cho mọi 401 hay chỉ khi phiên đăng nhập hết hạn/không hợp lệ.
- [P04/A5] Có tải lại gói việc khi còn thao tác “Nhận việc” đang chờ gửi không? Cần chốt cách đối soát thao tác chờ với phiên bản/trạng thái mới trong gói.
- Nối router (main.py): `device_id` của Field chưa được xác minh phía máy chủ (chưa có bảng thiết bị đã đăng ký), nên context trường để `device_id=None`; cần quy trình đăng ký thiết bị trước khi tin header/thiết bị. `create_app()` mặc định chưa tạo service nào (503) cho tới khi có repository PostgreSQL và luồng đăng nhập cấp token.
- P05 quyền (tạm, chờ xác nhận): `05.approve_obligation` (PD duyệt nghĩa vụ/mở lại kỳ) nằm trong tập quyền QT và phải được cấp rõ; `05.confirm_provider` (CC xác nhận chốt kỳ) nằm trong tập quyền QL và phải cấp rõ; `05.respond_sign` của KH chuyển sang có điều kiện (spec đánh dấu *). HD giữ `05.manage_contract` + `05.make_settlement`.
- [P05] Từ điển không chốt `contracts.state` và `terms.state` ngoài draft/approved cho phụ lục. Tạm coi hợp đồng mới là `active`, chỉ công bố cho KH hợp đồng có phụ lục approved; cần xác nhận các trạng thái hợp đồng và cách biểu thị văn bản đã chia sẻ.
- [P05/05.03] Múi giờ cơ sở chưa có trong `org.sites`. Tạm yêu cầu timezone IANA từ provider máy chủ và trả 503 khi chưa có, không nhận timezone từ client.
- [P05/05.01] UC 05.01 nói phụ lục đã được hai bên thống nhất nhưng chưa nêu rõ tách người lập và người duyệt trong hệ thống. Tạm chặn maker tự duyệt (approved_by_id phải khác maker_id); cần xác nhận quy trình duyệt chính thức.
