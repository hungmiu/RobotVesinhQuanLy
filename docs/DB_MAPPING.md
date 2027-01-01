# Ánh xạ domain ↔ PostgreSQL

## Inventory (UC 06.01–06.05)

| Domain | PostgreSQL | Ghi chú |
|---|---|---|
| `Material` | `stock.materials` | `compatible` là JSONB array; `org_id + code` là khóa nghiệp vụ. |
| `Conversion` | `stock.conversions` | `valid_from/valid_to` lưu trong `valid` dạng `[)`; hệ số phải vừa `numeric(18,4)`. |
| `Lot` | `stock.lots` | `material_id + code` là khóa nghiệp vụ. |
| `Warehouse` | `stock.warehouses` | Mọi truy vấn số dư/chứng từ được giới hạn `site_id`; khóa kho dùng cặp `(site_id,id)`. |
| `Balance` | `stock.balances` | `on_hand`, `reserved`, `minimum`, `ver`; CHECK chặn số âm và `reserved > on_hand`. Repo khóa `(site, warehouse, lot)` bằng advisory lock rồi `FOR UPDATE`, kể cả khi chưa có dòng số dư. |
| Mức tồn theo kho/vật tư | `stock.minimums` | Migration 0006 thêm bảng vì `stock.balances.minimum` theo lô không biểu diễn được một mức chung theo `(site, warehouse, material)`. Các mức legacy được backfill bằng giá trị lớn nhất theo nhóm kho/vật tư. |
| `StockDocument` | `stock.documents` | Lưu `site_id`, kho, mã, loại, trạng thái, tác nhân, người nhận/tổ/robot, thời điểm ghi sổ, điều chuyển; `machine_type` được thêm ở migration 0006. |
| `DocumentLine` | `stock.lines` | `quantity → qty`, `base_quantity → base_qty`, `original_id` giữ liên kết dòng cấp phát khi hoàn kho. |
| `Transfer` | `stock.transfers` | `from_warehouse_id/to_warehouse_id → from_wh_id/to_wh_id`. `sender_id`, `sender_confirmed_by_id`, `receiver_confirmed_by_id` được thêm ở migration 0006; từng lần nhận vẫn có chứng từ `stock.documents`. Cơ sở được xác định qua hai kho và repository từ chối kho khác cơ sở. |
| `Consumption` | `stock.consumptions` | `issue_id` trỏ `stock.lines.id`; `used → qty`, `held → held_qty`, `returned → returned_qty`, `status` lưu trực tiếp. `recorded_by → verified_by_id` là ánh xạ tạm, chờ chốt nghĩa nghiệp vụ trong `QUESTIONS.md`. |
| `Count` | `stock.counts` | `expected/actual`, người đếm, `state`, người duyệt, trước/sau điều chỉnh, lý do và `adjustment_id`. `balance_version → balance_ver`; cột `ver` của bảng vẫn là phiên bản hàng kiểm kê. Phiếu pending cũ được đánh stale vì không thể khôi phục chính xác snapshot ban đầu. |
| `Replenishment` | `stock.replenishments` | `quantity → qty`; đề nghị không làm thay đổi số dư. |

Repository dùng tham số `%s`, chuyển unique/FK/CHECK thành lỗi nghiệp vụ không kèm câu SQL. Service ghi sổ, nhận chuyển kho, hoàn kho, báo cáo tiêu hao và quyết định kiểm kê trong một transaction.
