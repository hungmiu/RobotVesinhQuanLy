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
| `Assignment` | `clean.assignments` | `employee_id → owner_id`; migration 0007 thêm `required_skill`, `required_capability`, `obligation_id`, `insert_seq` và composite FK `(site_id,obligation_id)`. |
| `Run` | `fleet.runs` | Migration 0007 thêm `needs_reconciliation`, `obligation_recorded` và `insert_seq`. Lượt cũ được backfill `needs_reconciliation = (assignment_id IS NULL)`; `obligation_recorded` mặc định false vì không có bằng chứng lịch sử đủ tin cậy. Khóa idempotency là `(placement_id,source_id,external_run)`, thao tác ghi khóa advisory trước khi lưu. |
| `Rework` | `fleet.reworks` | Bảng mới ở migration 0007; trạng thái và liên kết phân công/nhân viên được CHECK/FK bảo vệ. Người tạo là IAM user, người xử lý/hoàn tất/review là nhân viên. |
| `Maintenance` | `fleet.maintenance` | `technician_id` và `accepted_by_id` là nhân viên; hồ sơ đang mở được khóa theo site và placement. |
| `WearableDevice` | `iot.devices` | Danh mục theo `org_id`; mọi lần đọc service-facing truyền tổ chức. |
| `Binding` | `iot.bindings` | `start_at/end_at → window`; chỉ một liên kết active bị chồng theo thiết bị hoặc nhân viên trong site. Ghi khóa hai tài nguyên theo thứ tự ổn định. |
| `Position` | `iot.staff_now` | Chỉ lưu vị trí theo tầng/vùng/bản đồ, không lưu tọa độ. `calibrated` mới mặc định false; `source_id` được ràng buộc sang thiết bị đeo theo hợp đồng hiện tại của service. |
| `RobotCommand` | `fleet.commands`, `fleet.leases`, `fleet.command_events` | `request_id` là khóa idempotency theo site; cùng request trả bản cũ nếu payload khớp, payload khác trả conflict. Lease active 5 giây được cấp dưới khóa robot; mỗi đổi trạng thái có event. Domain không nhận lease ID nên ID này chỉ lưu nội bộ. |
| Thứ tự danh sách | `fleet.resource_order` | Migration backfill theo `(created_at,id)` rồi ghi thứ tự insert cho bản ghi mới; cả InMemory và PostgreSQL giữ thứ tự chèn ổn định. |

Migration 0007 kiểm tra trước window, số liệu âm và dữ liệu vị trí cũ; nếu `staff_now` không khớp thiết bị được bind, nhân viên và tổ chức cơ sở thì dừng với thông báo cần đối soát. CHECK giới hạn thời gian/khoảng; giá trị `numeric(18,4)` được kiểm ở repository để không bị PostgreSQL làm tròn trước khi so sánh. Lỗi unique/FK/CHECK/NOT NULL/data được chuyển thành lỗi nghiệp vụ; deadlock, serialization và lỗi kết nối thành unavailable (503).

Các giả định chưa được spec chốt nằm trong `QUESTIONS.md`: ánh xạ `Shift.team_id`, `staff_now.source_id`, và phạm vi tổ chức của danh mục model/robot.
