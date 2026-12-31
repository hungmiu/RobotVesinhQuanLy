# Câu hỏi mở về spec

- [T0-4] Từ điển 96 bảng không liệt kê giá trị hợp lệ của các cột `state/kind/decision/...`; hiện lưu `text` không CHECK. Cần danh sách giá trị từ khách/đối tác.

- [P02/P06] Loại máy (machine_type) không có trong từ điển fleet.models. Tạm thêm cột text null ở migration 0003 để kiểm tương thích vật tư/phân công. Cần xác nhận với đối tác: giá trị hợp lệ và có nằm trong capabilities hay không.
- [P06/A5] Quyền đặt mức tồn tối thiểu chưa thống nhất: UC 06.01 trong thiết kế ghi QT cấu hình, TK đề xuất và đối chiếu; đặc tả use case chi tiết lại ghi TK khai báo mức tồn. Danh sách quyền hiện chỉ cấp `06.catalog` cho QT. Vai trò nào được tạo/cập nhật mức tối thiểu? Tạm thời API chỉ cho QT cập nhật qua `06.catalog`.
- [P06/A5] Chưa rõ cách gộp đề nghị bổ sung: đặc tả nói báo cáo tồn thấp cùng kho và mã vật tư được gộp đến khi đủ hàng; từ điển dữ liệu chỉ nêu một yêu cầu mở theo kho-vật tư. Gửi lại đề nghị mở có cộng số lượng vào yêu cầu cũ không, và sự kiện nào đóng yêu cầu khi hàng đủ? Tạm thời không tự gộp hoặc tự đóng đề nghị.
