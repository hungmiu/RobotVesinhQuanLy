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
- [P04/DB] Schema cũ không ghi người thao tác hoặc thiết bị cho `mobile.checkins`; migration 0009 dừng nếu gặp check-in lịch sử thay vì suy đoán danh tính. Cần đối soát hoặc lưu trữ riêng các dòng cũ trước khi nâng cấp. Thiết bị mới chỉ được nhận từ access context đã xác thực; cần chốt bảng đăng ký thiết bị để thêm FK.
- [P04/DB] `mobile.checkins.decision` bắt buộc trong schema 0001 nhưng `FieldCheckin` không mang trường này. Tạm đặt mặc định `approved` cho các check-in QR đã qua kiểm tra; xác nhận trạng thái này có đúng nghĩa vụ hay cần đưa `decision` vào domain. UC xác nhận thủ công vẫn cần lý do và người duyệt độc lập, nên không được ghi bằng mặc định QR.
- Nối router (main.py): `device_id` của Field chưa được xác minh phía máy chủ (chưa có bảng thiết bị đã đăng ký), nên context trường để `device_id=None`; cần quy trình đăng ký thiết bị trước khi tin header/thiết bị. `create_app()` mặc định chưa tạo service nào (503) cho tới khi có repository PostgreSQL và luồng đăng nhập cấp token.
- P05 quyền (tạm, chờ xác nhận): `05.approve_obligation` (PD duyệt nghĩa vụ/mở lại kỳ) nằm trong tập quyền QT và phải được cấp rõ; `05.confirm_provider` (CC xác nhận chốt kỳ) nằm trong tập quyền QL và phải cấp rõ; `05.respond_sign` của KH chuyển sang có điều kiện (spec đánh dấu *). HD giữ `05.manage_contract` + `05.make_settlement`.
- [P05] Từ điển không chốt `contracts.state` và `terms.state` ngoài draft/approved cho phụ lục. Tạm coi hợp đồng mới là `active`, chỉ công bố cho KH hợp đồng có phụ lục approved; cần xác nhận các trạng thái hợp đồng và cách biểu thị văn bản đã chia sẻ.
- [P05/05.03] Múi giờ cơ sở chưa có trong `org.sites`. Tạm yêu cầu timezone IANA từ provider máy chủ và trả 503 khi chưa có, không nhận timezone từ client.
- [P05/05.01] UC 05.01 nói phụ lục đã được hai bên thống nhất nhưng chưa nêu rõ tách người lập và người duyệt trong hệ thống. Tạm chặn maker tự duyệt (approved_by_id phải khác maker_id); cần xác nhận quy trình duyệt chính thức.
- [P05/DB] `contract.confirmations.mandate_id` tham chiếu `iam.approvals`, nhưng `ContractsAccessContext`/`Grant` chưa mang ID mandate đã xác minh. Repository tạm tạo marker approval `pending` chỉ để bảo toàn FK; cần P07 cung cấp mandate thật và chốt liên kết trước khi lưu xác nhận production.
- [P05/DB] Schema settlement cũ không lưu `maker_id`, nên migration 0010 dừng nếu có settlement legacy thay vì gán người tạo suy đoán. Cần quy trình đối soát/bổ sung actor cho DB đã có dữ liệu.
- [P02/02.08] Nguồn vị trí hiện được kiểm tra khớp thiết bị của phiên gán đang hoạt động và tài khoản gửi phải là chủ hồ sơ nhân viên; hệ thống chưa có thông tin xác thực riêng cho chính thiết bị. Cần xác nhận ràng buộc phiên người dùng + thiết bị đã gán có đủ để tin nguồn vị trí hay cần đăng ký/xác thực thiết bị riêng. QT không được gửi hoặc xem vị trí.
- [P06/security] VH/VS/KT hiện có thể đọc số dư và cảnh báo tồn thấp theo grant kho của `06.report_usage`/`06.record_replacement`. Cần chốt cách nối người dùng với phiếu cấp, tổ/máy được giao để chỉ lộ kho/lô liên quan; hiện chưa có service nguồn đủ để dựng phạm vi này an toàn.
- [P06/DB] `stock.consumptions.verified_by_id` là cột duy nhất đang chứa người gửi báo cáo sử dụng; repository ánh xạ `Consumption.recorded_by` vào đây. Cần xác nhận đây là người nhập/ghi nhận hay người kiểm chứng độc lập; tạm coi là người ghi nhận báo cáo, không cấp ngữ nghĩa duyệt riêng.
- [P03/security] Cần chốt HT và KT có được đọc `/dashboard`, `/alerts`, `/signals` không và phạm vi theo cơ sở/thiết bị nào. Tạm chưa đổi các route khi chưa có quy tắc scope rõ.
- [T6/P04] CleaningService cần cung cấp hợp đồng nào để resolve mỗi assignee/worker UUID sang `employee_id` và `iam.users.id`, phản hồi accepted/rejected theo `expected_ver`, và lưu lịch sử inspection append-only gồm attempt/verdict/checklist? Cho tới khi chốt và có owner service tương ứng, P04 giữ `work=None`.
- [P06/DB] Transfer cũ không lưu sender. Migration 0006 để `sender_id` rỗng khi không suy ra được từ dữ liệu và service từ chối nhận các phiếu này; cần quyết định quy trình đối soát người gửi, hủy phiếu hoặc nhập lại.

## P03 (operations PostgreSQL) — câu hỏi mở
- [P03/DB] `FreshnessSource` trước đây không mang `endpoint_id` hoặc `kind`, trong khi `iot.sources.endpoint_id` bắt buộc. Domain nay có `endpoint_id` tùy chọn và `kind` mặc định `operations`; migration 0008 cho phép nguồn chưa gắn endpoint để tương thích contract service. Cần chốt nguồn nào được phép thiếu endpoint và danh mục `kind` hợp lệ.
- [P03/DB] `ReportJob` chỉ mang một site cùng actual/comparison/units, còn thiết kế `report.jobs/job_sites/facts` cho phạm vi có thể gồm nhiều cơ sở và definition BC01–BC08 theo revision. Repository hiện dùng definition nội bộ `OPS_SNAPSHOT` và ba fact snapshot từ `ReportDataProvider`; cần chốt API/domain mang definition code/revision, coverage đa cơ sở và facts truy ngược.
- [P03/DB] Domain `ReportJob`/`ReportExport` không có `expires_at`. Tạm đặt hạn lưu 365 ngày từ mốc chốt job/yêu cầu export; cần chốt thời hạn và hành vi tải sau hạn.
- [P03/DB] Báo cáo cũ không thể khôi phục actual/comparison/units nếu không có ba snapshot facts theo contract operations; export cũ không lưu content trong `report.exports`. Migration giữ nguyên dữ liệu và đánh dấu `legacy_unavailable`; cần quy trình tái lập hoặc dọn các bản ghi này.
# P02 — PostgreSQL resources (T3-resources-pg)

- `fleet.shifts.team_id` là bắt buộc nhưng `Shift` chưa có `team_id`. Tạm chọn tổ đầu tiên của cơ sở theo `(created_at,id)` để dữ liệu ổn định. Cần xác nhận ca thuộc một tổ cụ thể hay cần thêm `team_id` vào domain/API.
- `iot.staff_now.source_id` đang có FK cũ tới `iot.sources`, trong khi `ResourcesService.ingest_position` yêu cầu `source_id == binding.device_id`. Migration 0007 chuyển FK sang `iot.devices` và dừng nếu dữ liệu cũ không khớp thiết bị đã bind, nhân viên và tổ chức site. Cần xác nhận nguồn vị trí là ID thiết bị hay ID nguồn IoT; nếu là nguồn IoT, domain cần lưu thêm device ID riêng.
- `fleet.models`, `fleet.robots` và `fleet.vendors` không có `site_id`/`org_id`; service quản lý chúng như danh mục fleet dùng chung. Site-facing list lọc model/robot theo robot đã bố trí tại site, nhưng thao tác tạo và kiểm tra sê-ri/mã tài sản vẫn dùng danh mục toàn cục. Cần chốt danh mục theo toàn hệ thống, tổ chức hay cơ sở trước khi mở quản lý đa tổ chức.
- `fleet.rosters.mode` không có trong `Roster`; hiện ghi `scheduled`. Cần xác nhận có cần biểu diễn điều động, nghỉ phép hoặc chế độ roster khác trong UC 02.
- `fleet.runs.obligation_recorded` không thể backfill đáng tin cậy vì schema cũ không lưu nghĩa vụ đã được tính. Migration đặt false; lượt đã hoàn tất cần đối soát nếu phải tái tạo lịch sử tính nghĩa vụ.

- [P02/T3 resolved] Repository treats `fleet.models` as a shared fleet catalog; model reads are global. Robot lookup/list calls require `site_id` and only expose robots placed at that site. This resolves the T3 catalog scope choice; the older question above remains as historical spec follow-up for multi-organization write policy.

## P01/T3 (cleaning PostgreSQL) — câu hỏi còn mở
- `Item` chưa mang `service_id`, `qty`, `unit`, còn `clean.items` yêu cầu dữ liệu này. Tạm ghi `service_id=NULL`, `qty=1`, `unit='task'`; cần chốt nếu phần việc phải gắn dịch vụ/định mức.
- `Order` biểu diễn khiếu nại bằng `source='complaint'` và `pending_verification`, nhưng chưa có complaint ID, khách hàng hay nội dung phản ánh. Tạm giữ trạng thái trên order; cần chốt entity/liên kết trước khi mở luồng KH.
- `Order` không mang checklist kiểm tra hoặc lịch sử bàn giao. Tạm lưu verdict/inspector/attempt cho inspection và trạng thái người nhận đang chờ trên order; cần xác nhận trường audit bắt buộc.
- `CleaningZoneVersionProvider` của P05 chỉ truyền `zone_version_id`, không truyền `site_id`. Adapter ngoài phạm vi task này nên lookup tương thích vẫn dùng exact UUID toàn cục; cần đổi provider/caller sang lookup có site trước khi xem đây là ranh giới tenant.

## Frontend T4 — câu hỏi cần chốt
- [auth] Frontend không có endpoint nhận diện phiên sau đăng nhập. Đề xuất `GET /api/auth/me` trả `user_id`, `site_ids`, roles và permissions từ session server; UI hiện không suy vai trò, luôn để server trả 403 quyết định.
- [P01/API] Chưa có `GET /cleaning/zones` hoặc `GET /cleaning/plans`, và `GET /cleaning/orders` chưa hỗ trợ lọc/phân trang server-side. UI hiện nhập UUID khu vực/người thực hiện, giữ kế hoạch vừa tạo trong bộ nhớ trang và phân trang danh sách đã tải; cần API danh mục/kế hoạch và phân trang để thao tác được sau tải lại với dữ liệu lớn.
- [P05/API] Chưa có API tải tệp hoặc danh mục dịch vụ/khu vực. UI nhận `file_id`, `service_id`, `zone_version_id` từ người dùng; e2e cần các biến môi trường `E2E_FILE_ID`, `E2E_SERVICE_ID`, `E2E_ZONE_ID` trỏ tới dữ liệu dev hợp lệ.
- [P05/approval] `approve_term` yêu cầu người duyệt khác người lập và quyền `05.manage_contract`; seed chỉ tạo một `dev-hd`, còn `dev-ql` không có `05.manage_contract`. Cần tài khoản HD thứ hai hoặc chốt vai trò được phép duyệt phụ lục.
- [P05/conditional] `05.approve_obligation` và `05.confirm_provider` là quyền CONDITIONAL, `seed_dev.py` không cấp và hiện chưa có API grant quyền tường minh. Cần xác nhận endpoint/quy trình cấp quyền dev; e2e bỏ qua đoạn duyệt nghĩa vụ khi server trả 403.

## T11 frontend — lựa chọn an toàn đang áp dụng
- `/auth/me` chỉ liệt kê quyền hiệu lực toàn cơ sở. UI gate theo quyền đó và danh tính maker/receiver/beneficiary; quyền gắn với scope tài nguyên cụ thể tiếp tục được xác minh ở API, và 403 làm mới `/auth/me`. Cần chốt sau này nếu UI cần endpoint tra quyền cho từng tài nguyên để hiển thị hành động theo scope chính xác hơn.
- P07 grant UI không cho cấp `07.approve_grant`; bước duyệt vẫn cần PD được bootstrap ngoài API. Reviewer không được là maker hoặc beneficiary, và beneficiary không thể áp dụng grant. Server giữ quyền quyết định cuối cùng cho các lỗi 403/409/422.

- [T5] Loại trừ 05.approve_obligation/05.confirm_provider đang áp theo từng cơ sở (mặc định an toàn nhưng cho phép cùng người giữ hai quyền ở hai cơ sở khác nhau). Có cần cấm xuyên toàn tổ chức không?
- [T5] "PD duyệt theo thẩm quyền" (UC 07.02): thẩm quyền của từng PD gắn với vai trò/quyền/phạm vi nào? Hiện mọi người có 07.approve_grant tại cơ sở duyệt được mọi grant (trừ của chính mình/người lập). Đề xuất: chỉ PD cấp cao mới duyệt grant trao 07.approve_grant hoặc vai trò QT.
