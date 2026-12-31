# Bảng nhiệm vụ
Trạng thái: `todo` | `doing (agent)` | `review` | `done`. Cập nhật cùng commit.

## Giai đoạn 0 — Nền tảng
| ID | Việc | Chủ | Trạng thái |
|---|---|---|---|
| T0-1 | Đọc spec, viết `docs/ARCHITECTURE.md` + quyết định stack, danh sách UC theo phân hệ | claude | review |
| T0-2 | Khung backend FastAPI (core, DB session, health). Auth/kiểm quyền API chuyển sang P07 + pytest + Docker Compose Postgres | claude | review |
| T0-3 | Khung frontend Vite React TS, điều hướng theo phân hệ, auth shell | codex | review (Claude làm thay vì Codex hết credit; Codex review lại) |
| T0-4 | Migration 96 bảng theo từ điển dữ liệu (chia theo schema org/iam/clean/fleet/…) | claude | review |

## Giai đoạn 1 — Theo phân hệ (mỗi UC là một task `P<phân hệ>-<UC>`)
| ID | Phân hệ | Chủ | Trạng thái |
|---|---|---|---|
| P07 | Máy chủ nội bộ + IAM/phân quyền (07.01–07.06) | claude | doing (claude): domain phân quyền, auth phiên, kho phiên/grants trên PostgreSQL (đã chạy trên DB thật) xong; còn phát token/đăng nhập, quản lý tài khoản/grant (API), 07.01/03-06, đăng ký router resources/operations trong main.py |
| P01 | Dịch vụ vệ sinh (01.01–01.05) | claude | todo |
| P05 | Hợp đồng (05.01–05.05) | claude | todo |
| P02 | Robot & nhân viên (02.01–02.08) | codex | done trên develop (review chéo + sửa vòng 1); chưa có: đăng ký router main.py, 02.05 ảnh bằng chứng, 02.06 telemetry, 02.08 xóa TTL nền |
| P03 | Giám sát tập trung (03.01–03.10) | codex | todo |
| P04 | Ứng dụng di động / offline (04.01–04.05) | codex | todo |
| P06 | Vật tư (06.01–06.05) | codex | done trên develop (review chéo vòng 1 đã sửa; còn chờ tích hợp main.py + repository PostgreSQL) |

## Giai đoạn 2 — Liên thông & nghiệm thu
| ID | Việc | Chủ | Trạng thái |
|---|---|---|---|
| T2-1 | Kịch bản e2e liên phân hệ (ca mẫu trang 11 trong Yêu cầu) | codex | todo |
| T2-2 | Review bảo mật + phân quyền 10 vai trò | claude | todo |

## Yêu cầu chéo
- P06: Claude/P07 cần đăng ký `backend/app/modules/inventory/router.py` trong `main.py`, cấp context IAM gồm user/site/org/grants (`inventory_access_context_provider`) và cung cấp repository PostgreSQL có ghi sổ giao dịch nguyên tử theo các bảng `stock` hiện có. Router hiện fail-closed (503) nếu chưa cấu hình provider hoặc service; Codex không sửa `main.py`/`db/` theo bảng sở hữu.
- P06/A4: Claude/resources cần cung cấp service tra loại máy có thẩm quyền theo `robot_id`; đến khi có nguồn này, inventory từ chối `machine_type` do client gửi và cấp vật tư ràng buộc loại máy sẽ fail closed khi ghi sổ.
- P06/A1 (P02): resources cần cung cấp truy vấn có thẩm quyền cho thành viên thuộc tổ và kỹ thuật viên đang được gắn với robot, để inventory xác minh người khai tiêu hao với `team_id`/`robot_id` của phiếu cấp. Hiện inventory so khớp phiếu cấp với grant scope IAM; không tin ID phân công do client tự gửi.
- P06/A4 (P07): giao dịch PostgreSQL cần khóa hàng hoặc mức cô lập `SERIALIZABLE` cho `set_minimum`, `record_usage`, `return_to_stock` và `decide_count`. Dùng `SELECT ... FOR UPDATE` trên các số dư/dòng cấp liên quan, xử lý khóa cho cặp kho-vật tư khi chưa có dòng, và giữ toàn bộ kiểm tra cùng ghi kết quả trong một giao dịch; xác định thứ tự khóa thống nhất để tránh deadlock.
- P02/A4: Claude/P07 cần cung cấp capability verifier cho `resources` theo site, model, chức năng được phân công và action. Nguồn phải xác nhận capability đang enabled, có `verified_at` và endpoint đã được duyệt trong `sys.capabilities`/`sys.endpoints`; cho tới lúc tích hợp, cấu hình constructor không đủ để bật lệnh robot.
- P02/A5a: cần xác nhận TTL tối đa theo nguồn/site cho vị trí. Tạm thời `resources` giới hạn `expires_at` ở 5 phút tính từ lúc nhận.
