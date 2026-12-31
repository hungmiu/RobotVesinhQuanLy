# Câu hỏi mở về spec

- [T0-4] Từ điển 96 bảng không liệt kê giá trị hợp lệ của các cột `state/kind/decision/...`; hiện lưu `text` không CHECK. Cần danh sách giá trị từ khách/đối tác.

- [P02/P06] Loại máy (machine_type) không có trong từ điển fleet.models. Tạm thêm cột text null ở migration 0003 để kiểm tương thích vật tư/phân công. Cần xác nhận với đối tác: giá trị hợp lệ và có nằm trong capabilities hay không.
