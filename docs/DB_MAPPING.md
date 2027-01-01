# Ánh xạ domain ↔ PostgreSQL

## Inventory (UC 06.01–06.05)

| Domain | PostgreSQL | Ghi chú |
|---|---|---|
| `Material` | `stock.materials` | `compatible` là JSONB array; `org_id + code` là khóa nghiệp vụ. |
| `Conversion` | `stock.conversions` | `valid_from/valid_to` lưu trong `valid` dạng `[)`; hệ số phải vừa `numeric(18,4)`. |
| `Lot` | `stock.lots` | `material_id + code` là khóa nghiệp vụ. |
| `Warehouse` | `stock.warehouses` | Mọi truy vấn số dư/chứng từ được giới hạn `site_id`; khóa kho dùng cặp `(site_id,id)`. `get_warehouse` yêu cầu site và không cho đổi site khi upsert. |
| `Balance` | `stock.balances` | `on_hand`, `reserved`, `minimum`, `ver`; CHECK chặn số âm và `reserved > on_hand`. Chỉ `get_balance_for_update` khóa advisory `(site, warehouse, lot)` rồi `FOR UPDATE`, kể cả khi chưa có dòng số dư; `get_balance` là truy vấn đọc thường. |
| Mức tồn theo kho/vật tư | `stock.minimums` | Migration 0006 thêm bảng vì `stock.balances.minimum` theo lô không biểu diễn được một mức chung theo `(site, warehouse, material)`. Các mức legacy được backfill bằng giá trị lớn nhất theo nhóm kho/vật tư. |
| `StockDocument` | `stock.documents` | Lưu `site_id`, kho, mã, loại, trạng thái, tác nhân, người nhận/tổ/robot, thời điểm ghi sổ, điều chuyển; `machine_type` và `insert_seq` được thêm ở migration 0006. `insert_seq` giữ thứ tự chèn khi nhiều dòng có cùng `created_at`. |
| `DocumentLine` | `stock.lines` | `quantity → qty`, `base_quantity → base_qty`, `original_id` giữ liên kết dòng cấp phát khi hoàn kho. `insert_seq` trong migration 0006 giữ thứ tự dòng được chèn trong cùng giao dịch. |
| `Transfer` | `stock.transfers` | `from_warehouse_id/to_warehouse_id → from_wh_id/to_wh_id`. `site_id` được backfill từ kho gửi, đặt NOT NULL và ghép khóa ngoại với cả hai kho. `sender_id`, `sender_confirmed_by_id`, `receiver_confirmed_by_id` được thêm ở migration 0006; từng lần nhận vẫn có chứng từ `stock.documents`. Transfer cũ không khôi phục được sender sẽ bị từ chối nhận cho đến khi được đối soát. |
| `Consumption` | `stock.consumptions` | `site_id + issue_id` lọc mọi lượt đọc; ghi yêu cầu dòng issue tồn tại trong cùng site. `used → qty`, `held → held_qty`, `returned → returned_qty`, `status` lưu trực tiếp. `recorded_by → verified_by_id` là ánh xạ tạm, chờ chốt nghĩa nghiệp vụ trong `QUESTIONS.md`. |
| `Count` | `stock.counts` | `expected/actual`, người đếm, `state`, người duyệt, trước/sau điều chỉnh, lý do và `adjustment_id`. `balance_version → balance_ver`; cột `ver` của bảng vẫn là phiên bản hàng kiểm kê. Phiếu pending cũ được đánh stale vì không thể khôi phục chính xác snapshot ban đầu. |
| `Replenishment` | `stock.replenishments` | `quantity → qty`; đề nghị không làm thay đổi số dư. |

Repository dùng tham số `%s`, chuyển unique/FK/CHECK, NOT NULL, lỗi dữ liệu và lỗi chuyển đổi thành lỗi nghiệp vụ không kèm câu SQL. Deadlock và serialization failure có thể được thử lại một lần trong thao tác transaction; lỗi kết nối trả 503 kèm `Retry-After` và không thử lại tự động.

### Khác biệt giữa InMemory và PostgreSQL

- Ở ranh giới repository, cả hai adapter từ chối lượng vượt giới hạn `numeric(18,4)` hoặc có hơn bốn chữ số thập phân. Cột PostgreSQL `numeric(18,4)` có thể làm tròn đầu vào SQL thô trước khi lưu; lệnh ghi ngoài repository cần tự kiểm tra scale nếu phải giữ cùng quy tắc.
- `InMemoryInventoryRepository.transaction()` chỉ giữ chung giao diện, không rollback khi có lỗi. Giao dịch PostgreSQL rollback toàn bộ khi lỗi chưa được xử lý; mỗi lần gọi ghi trong repository dùng SAVEPOINT để caller có thể bắt `InventoryConflictError` rồi tiếp tục giao dịch.
- CHECK nằm trong PostgreSQL và bảo vệ cả lệnh ghi ngoài repository. InMemory mô phỏng các kiểm tra cơ bản về số không âm, trạng thái và xác nhận chuyển kho khi gọi adapter, nhưng không thay thế được constraint của database.
- `stock.documents.insert_seq` và `stock.lines.insert_seq` là identity để hai adapter trả danh sách chứng từ/dòng theo thứ tự chèn, kể cả khi `created_at` trùng nhau.
- Migration 0006 kiểm tra dữ liệu balances, transfers, counts, consumptions và khóa site của transfers trước khi thêm CHECK/khóa ngoại. Nếu dữ liệu cũ vi phạm, migration dừng bằng thông báo nêu rõ bảng và constraint cần xử lý. Bộ tách SQL của migration giữ nguyên các khối `DO $$ ... $$` và chỉ tách ở dấu chấm phẩy cấp cao nhất.

## Resources (UC 02.01–02.06)

| Domain | PostgreSQL | Ghi chú |
|---|---|---|
| `Employee` | `fleet.employees` | `org_id + code` là khóa nghiệp vụ; đọc theo cơ sở kiểm tra tổ chức của `org.sites`. |
| `RobotModel` | `fleet.models` | `vendor_id`, `code`, `machine_type`, `capabilities`; catalog model dùng chung toàn fleet, `get_model`/`list_models` không phụ thuộc robot đã từng được bố trí ở site nào. |
| `Robot` | `fleet.robots` | Sê-ri, mã tài sản và model là khóa bất biến; truy vấn robot nhận `site_id` bắt buộc và giới hạn tới robot đã bố trí tại site đó. Robot chưa bố trí là catalog toàn fleet; ghi mới vẫn dựa vào khóa unique DB. |
| `Placement` | `fleet.placements` | `placed_at/removed_at → valid` `[)`; migration 0007 thêm CHECK và unique index chỉ cho một bố trí đang mở trên mỗi robot. Khóa và truy vấn theo `(site_id,id)`. |
| `Shift` | `fleet.shifts` | `start_at/end_at → window`; do domain chưa có `team_id`, tạm chọn tổ đầu tiên của cơ sở theo `(created_at,id)`. `code` được tạo từ UUID ca. |
| `Roster` | `fleet.rosters` | `start_at/end_at → window`; `mode` đặt `scheduled` vì domain không có trường này. Khóa site, nhân viên và ca không đổi khi upsert. |
| `Assignment` | `clean.assignments` | `employee_id -> owner_id`; migration 0007 adds `required_skill`, `required_capability`, `obligation_id` and composite FK `(site_id,obligation_id)`. Repository checks item, employee, shift and (when set) robot placement against the assignment site and time window. |
| `Run` | `fleet.runs` | Migration 0007 adds `needs_reconciliation` and `obligation_recorded`. Existing runs get `needs_reconciliation = (assignment_id IS NULL)`; `obligation_recorded` defaults false because there is no reliable history. The idempotency key is `(placement_id,source_id,external_run)`, guarded by an advisory lock. A completed run is saved before its obligation counter because the counter has a foreign key to the run; changing a counted run away from a completed state removes its counter. |
| `Rework` | `fleet.reworks` | Bảng mới ở migration 0007; trạng thái và liên kết phân công/nhân viên được CHECK/FK bảo vệ. Người tạo là IAM user, người xử lý/hoàn tất/review là nhân viên. |
| `Maintenance` | `fleet.maintenance` | `technician_id` và `accepted_by_id` là nhân viên; hồ sơ đang mở được khóa theo site và placement. |
| `WearableDevice` | `iot.devices` | Danh mục theo `org_id`; mọi lần đọc service-facing truyền tổ chức. |
| `Binding` | `iot.bindings` | `start_at/end_at → window`; chỉ một liên kết active bị chồng theo thiết bị hoặc nhân viên trong site. Ghi khóa hai tài nguyên theo thứ tự ổn định. |
| `Position` | `iot.staff_now` | Stores floor/zone/map only, never coordinates. `calibrated` defaults false; `source_id` references the wearable device. Updates preserve original list order; deletion removes the order row. |
| `RobotCommand` | `fleet.commands`, `fleet.leases`, `fleet.command_events` | `request_id` is site-scoped and idempotent; matching replay keeps the stored command ID, while changed payload conflicts. Active lease duration is 5 seconds and is issued under a robot lock. Every state change adds an event. `get_command_for_update` requires a repository transaction. |
| List ordering | `fleet.resource_order` | Migration backfills by `(created_at,id)` then both adapters preserve insertion order, including upserts. `resource_order.insert_seq` is the sole sequence source; domain tables have no unused `insert_seq` columns. |

Migration 0007 kiểm tra trước window, số liệu âm và dữ liệu vị trí cũ; nếu `staff_now` không khớp thiết bị được bind, nhân viên và tổ chức cơ sở thì dừng với thông báo cần đối soát. CHECK giới hạn thời gian/khoảng; giá trị `numeric(18,4)` được kiểm ở repository để không bị PostgreSQL làm tròn trước khi so sánh. Lỗi unique/FK/CHECK/NOT NULL/data được chuyển thành lỗi nghiệp vụ; deadlock, serialization và lỗi kết nối thành unavailable (503).

Open spec assumptions are listed in `QUESTIONS.md`: mapping `Shift.team_id`/`code` and `staff_now.source_id`. Model catalog is fleet-wide; robot reads require `site_id` and return robots placed at that site.

## Field (UC 04.01–04.05)

| Domain / repository data | PostgreSQL | Ghi chú |
|---|---|---|
| `Checkpoint` | `mobile.checkpoints` | `valid_from/valid_to → valid` dạng `[)`. `insert_seq` giữ thứ tự tạo; mọi lần đọc đều lọc `site_id`. |
| `FieldCheckin` | `mobile.checkins` | Lưu assignment, checkpoint, `actor_user_id`, thiết bị đã xác thực, phương thức, thời điểm thao tác/nhận và `ver`. Cột schema cũ `decision` không có trong domain; migration đặt mặc định `approved` vì service hiện chỉ ghi check-in QR đã kiểm tra. Unique `(site_id,assignment_id,checkpoint_id)` làm check-in QR trả cùng bản ghi khi gửi trùng. |
| `FieldEvidence` | `mobile.evidence` + `sys.files` | Bảng mobile giữ zone, metadata do server tính, `idempotency_key`, actor và state; repository không đọc bytes hay đường dẫn tệp. Khóa idempotency là `(site_id,uploaded_by_id,idempotency_key)`, khóa cùng tệp giữ theo `(assignment_id,file_id,kind)`. Metadata cũ backfill từ `sys.files`; zone đi theo `assignment → item → order → zone_version`. |
| `FieldInspection` | `clean.inspections` | Protocol có thao tác đọc/ghi tương thích, nhưng luồng UC 04.05 gọi `WorkProvider`/`CleaningService` để giữ ownership của phân hệ clean, lưu append-only theo attempt và giữ kết quả lần đầu. |
| `SyncReceipt` | `mobile.sync_ops` | Receipt và kết quả JSON object được lưu cùng thao tác. Khóa nguyên tử `(site_id,actor_id,client_id,op_id)`; đọc receipt trong transaction lấy advisory lock để request đồng thời chỉ áp dụng một lần. Replay vẫn xác minh quyền hiện tại qua service trước khi trả receipt. |
| Tải gói ngoại tuyến | `mobile.downloaded_assignments` | Lưu version, thiết bị, actor, assignment và thời điểm tải đầu/cuối; khóa `(site,actor,client,assignment)`. FK composite ngăn dùng assignment từ cơ sở khác. |
| Thứ tự thao tác theo loại | `mobile.assignment_activity` | Giữ `last_happened_at` theo site, assignment, actor và kind; activity lock nối tiếp các sync cùng luồng thời gian. Backfill từ `mobile.sync_ops`. |

Migration 0009 kiểm tra trước các cửa sổ QR, metadata file/zone, và receipt sync cũ (kể cả `result` phải là JSON object). Check-in cũ không có actor/thiết bị xác thực không thể gán an toàn; nếu có dòng như vậy migration dừng và yêu cầu đối soát trước khi nâng cấp. Backfill evidence dùng metadata file sẵn có, đặt idempotency key legacy bằng ID evidence, và giữ thứ tự cũ theo `(created_at,id)`. `insert_seq` là nguồn thứ tự cho danh sách checkpoint/check-in/evidence/receipt mới. Mọi truy vấn hiện trường mang `site_id`; mọi upsert giữ nguyên scope và khóa quan hệ.

Unique/FK/CHECK/NOT NULL/data errors được chuyển thành lỗi nghiệp vụ gọn; deadlock, serialization, lock timeout, query cancellation và lỗi driver/permission trở thành dependency unavailable (HTTP 503). `PgConnectionFactory.transaction()` đặt `lock_timeout` cục bộ 5 giây. Mỗi lời gọi repository dùng SAVEPOINT; transaction service có thể rollback toàn bộ nhóm thao tác khi có lỗi.

## Operations (UC 03.03–03.05, 03.08–03.10)

| Domain | PostgreSQL | Ghi chú |
|---|---|---|
| `FreshnessSource` | `iot.sources` | `site_id + id` là khóa đọc. `name`, `alert_rule_id` và ba mốc `last_*_at` được bổ sung ở migration 0008; `kind` và `endpoint_id` ánh xạ trực tiếp. Tạo nguồn chưa gắn endpoint cho phép `endpoint_id = NULL`; nguồn mới mặc định `state='active'`. Upsert không đổi site, endpoint hoặc rule. |
| `FreshnessCheck` | `iot.fresh_checks` | Lưu `expected_at`, `last_measure`, `result`, `alert_suppressed` và `suppression_reason`. Khóa idempotency là `(site_id,source_id,expected_at)`. Danh sách dùng `insert_seq`. |
| `AlertRule` | `ops.rules` + `ops.rule_recipients` | `threshold` giữ JSONB; người nhận được lưu ở bảng con có site và khóa ngoại composite. `ack_seconds → ack_s`. Thay danh sách người nhận không đổi khóa rule. |
| `Alert` | `ops.alerts` | Giữ `rule_id`, fingerprint, số lần, trạng thái, chủ trì và hạn nhận. Unique index một cảnh báo `open/acknowledged` cho `(site_id,rule_id,fingerprint)`. Chỉ luồng phát tín hiệu khóa fingerprint và hàng cảnh báo; đọc thường không khóa. |
| `Signal` | `ops.signals` | `event_key` duy nhất theo site. `source_id` và `alert_id` có FK composite site. Advisory lock theo `(site,event_key)` rồi `(site,rule,fingerprint)` giúp cùng sự kiện trả lại cảnh báo cũ và các sự kiện khác nhau gom vào cùng cảnh báo. |
| `Receipt` | `ops.notifications` + `ops.receipts` | Repository tạo một notification `purpose='alert'`, `channel='in_app'` cho mỗi alert. `ops.receipts.alert_id` được thêm để đọc trực tiếp theo `(site,alert,recipient)`; `state` giữ trạng thái nhận và `read_at → received_at`. Unique index ngăn biên nhận lặp cho cùng người nhận/cảnh báo. |
| `Incident` | `ops.incidents` | Thêm `requires_confirmation`, `confirmed_by_id`, `confirmed_at`. Migration suy ra yêu cầu xác nhận từ `kind in ('cleaning','hygiene')`; đóng sự cố cần người đóng và thời điểm. FK alert/order/placement ghép với `site_id`. Thao tác chuyển trạng thái dùng `get_incident_for_update` trong transaction. |
| `IncidentAction` | `ops.actions` | Append-only theo domain; `incident_id` được kiểm tra composite site. |
| `ReportJob` | `report.jobs` + `report.job_sites` + `report.facts` | Thêm `site_id` và `insert_seq` vào jobs. Bộ lọc JSONB chứa `from_day`, `to_day`, `scope_kind`, `scope_id`. Một job operations tạo ba fact dimension `actual`, `comparison`, `units`, cùng `source_type='operations_snapshot'`, `source_id=job.id`; chênh lệch được tính lại khi đọc. Definition `OPS_SNAPSHOT` revision 1 là adapter nội bộ cho dữ liệu tổng hợp do `ReportDataProvider` sở hữu. |
| `ReportExport` | `report.exports` | Thêm `site_id`, `content`, `insert_seq`; nội dung CSV do service tạo được lưu trong DB. `expires_at` hiện đặt bằng `requested_at + 365 ngày`. Các đọc/list export bắt buộc nhận `site_id` và join tới job cùng site. |

Migration 0008 backfill `iot.sources.name` từ `code`, người nhận rule từ các biên nhận alert cũ, và site job/export từ `report.job_sites`/`report.facts` khi chỉ có một site. Nó dừng trước khi thêm constraint nếu có alert mở trùng, state/count alert không hợp lệ, sự cố không thể khôi phục độc lập, rule bật không có người nhận suy ra được, hoặc report cũ trải nhiều site. Job cũ không có đủ ba snapshot facts và export cũ không có nội dung được giữ lại với `legacy_unavailable`, không trả như kết quả hợp lệ.

Các cột `insert_seq` dùng identity cho thứ tự ghi mới; dữ liệu cũ được xếp ổn định theo `(created_at,id)`. Adapter InMemory giữ cùng thứ tự chèn, kể cả khi upsert. `numeric(18,4)` không áp dụng cho domain operations hiện tại; các số liệu báo cáo được provider cấp dưới dạng JSON number.

Mỗi lời gọi ghi của PostgreSQL repository chạy trong SAVEPOINT. Unique/FK/CHECK/NOT NULL/data/integrity lỗi trả `OperationsConflictError` hoặc `OperationsRuleError` để router phản hồi 409; deadlock, serialization, lock timeout, query cancellation và lỗi kết nối trả `OperationsDependencyUnavailable` để router phản hồi 503. Ghi lỗi giữa transaction được rollback; InMemory mô phỏng rollback cho hợp đồng service.
