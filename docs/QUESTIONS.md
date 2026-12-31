# Câu hỏi mở về spec

- [T0-4] Từ điển 96 bảng không liệt kê giá trị hợp lệ của các cột `state/kind/decision/...`; hiện lưu `text` không CHECK. Cần danh sách giá trị từ khách/đối tác.
- [P02/A1 → P05] `obligation_recorded` được P05 tiêu thụ như điều kiện chốt nghĩa vụ hay chỉ là tín hiệu tham khảo? Khi một lượt đã đếm đổi sang failed, P02 thu hồi cờ; cần thống nhất cách P05 xử lý bản đối soát đã lập.
- [P02/A1] Ai nhập và ai duyệt diện tích được chấp nhận (ví dụ GS xác nhận 80 m² khi các lượt thô 60 + 25 m² chồng lấn)? Chưa tự cộng số đo robot.
- [P02/A5a] TTL tối đa của vị trí có cấu hình chung hay theo từng nguồn/cơ sở? Hiện đặt trần an toàn tạm thời 5 phút từ lúc nhận.
- [P02/A4] Hãng/API robot hỗ trợ action nào và mapping từng action ra sao? Tạm thời chỉ nhận `start`, `pause`, `resume`, `stop` và yêu cầu verifier xác nhận trước khi gọi adapter.
