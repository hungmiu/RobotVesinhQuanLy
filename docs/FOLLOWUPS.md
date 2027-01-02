# Ghi chú cần kiểm tra lại (FOLLOWUPS)

Các điểm đã chấp nhận tạm hoặc chưa làm trong lúc các agent tự chạy liên tục. Câu hỏi cần người dùng quyết định nằm ở `docs/QUESTIONS.md`; file này là danh sách việc kỹ thuật để kiểm lại.

## Tích hợp / hạ tầng
- [ ] Repository PostgreSQL cho module inventory đã có ở T3; các module nghiệp vụ còn lại chưa nối. `create_app()` vẫn cần nhận service của từng module khi Claude tích hợp `main.py`.
- [ ] Đăng nhập: đã có cấp/thu hồi phiên phía máy chủ (`core/sessions.py`, `/api/auth/login|logout`, PG thật) nhưng CHƯA có IdentityVerifier thật (OIDC/SSO; `iam.users` dùng issuer+subject, không lưu mật khẩu) nên `/api/auth/login` trả 503 mặc định. Chưa có API khóa tài khoản/grant (07.01, 07.03–07.06); `revoke_user_sessions` đã sẵn cho khóa tài khoản. Không có rate-limit/chống brute-force trên login (thuộc verifier/reverse proxy). Cần chọn IdP.
- [ ] `device_id` của Field lấy từ header `X-Device-Id` (UUID do client khai, đã kiểm định dạng) và CHỈ dùng tách hàng đợi/idempotency theo (cơ sở, người dùng, thiết bị); không bao giờ dùng để cấp quyền. Spec không có bảng đăng ký thiết bị (mobile.* chỉ 4 bảng); nếu cần chặn thiết bị thất lạc/thu hồi từng thiết bị thì phải thêm bảng + luồng đăng ký (cần quyết định).
- [ ] Múi giờ cơ sở (`site_timezone`) chưa nối `org.sites`.
- [ ] Dev Postgres (`pgserver`) thiếu `btree_gist`: `VCLEAN_SKIP_EXTENSIONS=1` chỉ dùng dev/test; ràng buộc EXCLUDE, RLS, partition telemetry theo tháng chưa làm. Staging/production phải bỏ cờ này.
- [ ] Worker ghi freshness; verifier năng lực robot (02.04); nguồn `machine_type` cho P06.

## P06 PostgreSQL repository
- [x] T3-inventory-pg: `PgInventoryRepository` lưu UC 06.01–06.05 trên schema `stock`; migration `0006` bổ sung xác nhận chuyển kho, trạng thái kiểm kê, snapshot `balance_ver`, dữ liệu tiêu hao và mức tồn theo kho/vật tư. Service dùng transaction `READ COMMITTED`; số dư và phiếu điều chuyển được khóa trước khi cập nhật.
- [ ] Khi Claude nối `main.py`, khởi tạo `connect = connect_from_dsn(settings.database_url)`, `inventory_repository = PgInventoryRepository(connect)`, `inventory_service = InventoryService(inventory_repository)` rồi truyền `inventory_service` vào `create_app(auth_repo, inventory_service, ...)`. Chi tiết cột xem `docs/DB_MAPPING.md`; dùng chung factory transaction giữa các repository.

## Nghiệp vụ chưa đầy đủ
- [ ] P01: lịch sử bàn giao/kiểm tra/làm lại chưa lưu; KH chưa xem được phiếu (Order chưa gắn khách hàng/hợp đồng, chờ P05); chưa có dữ liệu ca để kiểm "thuộc ca mới".
- [ ] P05: nối router/service vào `create_app()` qua provider IAM và các provider CleaningService; kịch bản e2e liên phân hệ và review bảo mật 10 vai trò chưa làm.
- [ ] Frontend P01 (giao diện cleaning) chưa làm; frontend P02/P03/P04/P06 do Codex, chưa e2e với backend thật.

## Rủi ro chấp nhận (P04 offline)
- Giờ thao tác (`happened_at`) do client khai, chỉ chặn trong cửa sổ hợp lệ; `received_at` là giờ máy chủ. Quản lý nên đối chiếu khi cần.
- Đồng bộ lệch thứ tự giữa hai thiết bị cùng loại thao tác có thể bị từ chối.
- Mọi 401/`access_revoked` xóa hàng đợi offline (thiết kế theo B3).

## Quy trình đã áp dụng (để kiểm)
- P01 merge vào `develop` sau 2 vòng review (không có vòng 3): kiểm lại các sửa vòng 2 (bàn giao 2 bước, KH complaint, độc lập người kiểm tra).
- P04 merge sau 3 vòng; các sửa vòng 3 (NEW1/NEW2/A1) chỉ được Claude kiểm bằng test, chưa có vòng review thứ 4.
- Quyền mới tự thêm vào ma trận (`admin/domain.py`): `03.export_report` (có điều kiện), `01.submit_complaint` (KH). Cần người dùng xác nhận.
- `develop` từng bị đẩy lên khi test đỏ một lần (đã sửa ở 9402e7b); luôn nối lệnh bằng `&&`.
- Merge `develop` vào `main` là quyết định của người dùng; chưa ai merge.
- [ ] P05: nối router qua P07 sau khi cung cấp context IAM; `PgContractsRepository` đã có nhưng chưa được khởi tạo trong app. Nối timezone cơ sở, phiên bản vùng qua `CleaningService`, phát occurrence hợp lệ sang UC 01.02, và kết quả order/inspection theo occurrence qua service chủ sở hữu. Tích hợp provider thiếu phải trả 503.
- [ ] P05/A3: P01 cần bổ sung unit vào projection `OrderResultProvider`; trước tích hợp, P05 chưa thể xác minh unit của kết quả phiếu khớp đơn vị obligation.
- [ ] P05/A11: thống nhất cách ánh xạ ngày hiệu lực hợp đồng sang ngày địa phương tại biên múi giờ; kỳ đối soát hiện kiểm ngày theo calendar của hợp đồng và mốc slot theo timezone site.
- [ ] P05/A13: slot giờ địa phương không tồn tại khi chuyển DST (ví dụ 02:30) hiện bị bỏ theo `cleaning.expand_cadence`; P01 cần xác nhận/quy định chính sách chung.

## Đăng nhập (review T2-login)
- [ ] Không có rate-limit/chống brute-force trên `/api/auth/login` (cần ở reverse proxy hoặc verifier).
- [ ] Đường dẫn API hiện `/api/<module>`; spec ghi `/api/v1`. Quyết định đổi tiền tố đồng loạt (tất cả router) khi chốt hợp đồng API.
- [ ] Trigger `trg_users_deactivate_revoke_sessions` (migration 0005) hủy phiên khi user rời `active`; phiên của grant bị thu hồi từng cơ sở được xử lý bằng cách suy cơ sở từ grant còn hiệu lực ở mỗi request.

## Cầu nối P05 <-> P01 (claude/T2-p05-p01)
- [ ] P01 chưa đo khối lượng thực tế từng phiếu: phiếu ĐÃ ĐÓNG (qua kiểm tra độc lập) được coi là đạt toàn bộ định mức của occurrence (`adapters/contracts_cleaning.py`). Cần trường khối lượng/đơn vị ở kết quả phiếu để đối soát m² chính xác (A3 của review P05).
- [ ] `CleaningSlotPublisher` tạo phiếu bằng tài khoản hệ thống (`system_actor`); cần định nghĩa tài khoản hệ thống thật khi nối vào `create_app`. Phiếu do hệ thống tạo không ràng buộc "người tạo không được kiểm tra".
- [ ] Publish/đối soát hiện chạy trong bộ nhớ; với PostgreSQL phải nằm trong cùng giao dịch hoặc dùng outbox để tránh lệch hợp đồng<->phiếu khi lỗi giữa chừng.
- [ ] `create_app` chưa khởi tạo các service thật và chưa nối CleaningService vào ContractsService (chỉ có trong test e2e).

## Kiểm toán bảo mật T2-2 (đã sửa 7 BLOCKING; còn lại)
- [ ] Một user QL được cấp rõ cả `05.approve_obligation` và `05.confirm_provider` có thể vừa duyệt nghĩa vụ vừa xác nhận chốt kỳ cho bên cung cấp. Cần luật ở luồng cấp quyền (07.03–07.06, chưa làm): cấm cấp đồng thời hai quyền này cho cùng người, hoặc kiểm tra thêm ở service + test.
- [ ] Lượt chạy `needs_reconciliation` chưa ghép chỉ VH được giao đối soát được; GS/QL bị 403. Cần quy trình cho giám sát đối soát lượt chưa ghép (câu hỏi cho người dùng).
- [ ] Lượt chạy chưa ghép (`assignment_id=None`) vẫn bị người giữ `02.record_run` khác ghi đè (chưa ảnh hưởng số đếm nghĩa vụ).
- [ ] `GET /api/resources/commands/{request_id}` cho mọi VH cùng cơ sở đọc lệnh của người khác (UUID khó đoán): ràng buộc theo người được giao.
- [ ] Chuyển kho: `db/schema/0001_initial.sql` bảng `stock.transfers` chưa có `sender_id`, `sender_confirmed_by_id`, `receiver_confirmed_by_id`; phải thêm cột + backfill khi làm migration. Transfer cũ không có sender bị từ chối nhận. `create_transfer`/`receive_transfer` chưa bọc giao dịch (tồn kho có thể lệch khi lỗi giữa chừng).
- [ ] Quyền đọc: QL (`05.view_targets`) thấy customer toàn org; HT/KT đọc dashboard vận hành rộng; `/balances` dùng quyền thao tác khác để đọc; `X-Device-Id` do client khai (xem QUESTIONS.md).
- [ ] P06/DB: transfer cũ không có `sender_id` vẫn giữ được lịch sử, nhưng không thể nhận tiếp qua service. Đối soát phiếu cũ theo câu hỏi P06/DB trong `QUESTIONS.md` trước khi cho phép nhận hoặc hủy.

## P02 PostgreSQL repository
- [x] `PgResourcesRepository` lưu UC 02.01–02.06 qua `fleet`, `iot` và `clean`; migration 0007 thêm các trường domain thiếu, bảng rework/đếm nghĩa vụ và thứ tự chèn. Repository dùng cùng `connect_from_dsn`/transaction factory như inventory; mỗi thao tác ghi chạy trong transaction hoặc SAVEPOINT.
- [ ] Khi Claude nối app factory, khởi tạo `connect = connect_from_dsn(settings.database_url)`, `resources_repository = PgResourcesRepository(connect)`, `resources_service = ResourcesService(resources_repository)` rồi truyền `resources_service` vào `create_app(...)`. Mặc định giữ `commands_enabled=False`; chỉ bật khi có API hãng đã xác minh và `command_capability_verifier`.
- [ ] Trước triển khai dữ liệu hiện hữu, kiểm tra các dòng `iot.staff_now`: migration 0007 yêu cầu `source_id` là đúng thiết bị đang bind và nhân viên thuộc tổ chức site. Các dòng không đạt sẽ làm migration dừng để đối soát; xem câu hỏi P02 trong `QUESTIONS.md`.
- [ ] Chốt ánh xạ ca với `fleet.shifts.team_id` và phạm vi tổ chức của danh mục model/robot trước khi mở quản lý đa tổ chức.

## P02 PostgreSQL repository follow-ups
- [ ] P02: finalize the mapping to `fleet.shifts.team_id`; the current adapter picks the first team by `(created_at,id)` and sets `code=str(shift.id)` because the domain has no `team_id`/`code`.
- [ ] P02: the unique constraint `(site_id,obligation_id)` is the backstop for one counted run per obligation; the advisory lock serializes application updates and status changes.

## P03 PostgreSQL operations repository
- [x] `PgOperationsRepository` persists freshness, rules/recipients, alerts/signals/receipts, incidents/actions, report jobs/facts/exports. Migration 0008 adds the missing domain columns, report site scope, stable insertion sequence and open-alert uniqueness; it backfills or marks unrecoverable legacy snapshots unavailable.
- [ ] When Claude connects `main.py`, create `connect = connect_from_dsn(settings.database_url)`, `operations_repository = PgOperationsRepository(connect)`, then `operations_service = OperationsService(operations_repository, work_summary=..., incident_assignees=..., report_data=..., resources=..., maps=..., inventory_summary=..., robot_summary=...)`. Pass `operations_service` and the server-owned `operations_access_context_provider` into `create_app(...)`. Required provider omissions must keep the existing 503 fail-closed behavior.
- [ ] Decide how the real BC01–BC08 definition/revision and multi-site job contract should extend `ReportJob`; the current `OPS_SNAPSHOT` definition stores one site snapshot supplied by `ReportDataProvider`.
- [ ] Confirm report/export retention policy. Until the domain carries an expiry field, repository writes use `as_of + 365 days` for jobs and `requested_at + 365 days` for exports.

## P04 PostgreSQL field repository
- [x] `PgFieldRepository` persists site-scoped mobile check-ins, evidence metadata, offline receipts, downloaded assignment versions, and operation times. Migration 0009 adds the missing columns/tables, stable insertion order, idempotency constraints and legacy backfills.
- [ ] When the app wiring is consolidated, construct `connect = connect_from_dsn(settings.database_url)`, `field_repository = PgFieldRepository(connect)`, and `field_service = FieldService(field_repository, work=cleaning_service, file_store=file_store)`, then pass `field_service` and the server-owned `field_access_context_provider` to `create_app(...)`. `work` must call the cleaning owner service; do not replace it with direct `clean` table access. Until P07 supplies a verified device ID in the access context, check-in/offline operations return 503.
- [ ] Migration 0009 intentionally stops when legacy `mobile.checkins` exist because those rows have no trustworthy performer/device attribution. Reconcile the historical rows before production upgrade; evidence metadata is backfilled from `sys.files` and checked against its site and assignment zone.
- [ ] Confirm the legacy-required `mobile.checkins.decision` mapping. Current domain only writes validated QR check-ins, so migration 0009 defaults the legacy column to `approved`; manual check-ins still require their own reason and independent reviewer flow.
- [ ] Review policy for registered mobile devices and replace the current server-verified `device_id` UUID with a composite FK once P07 publishes the authoritative device registration model.

## T3 operations/resources PG — advisories từ review (kiểm lại sau)
- operations `list_alerts`: thứ tự đổi từ last_at desc sang thứ tự chèn (cả hai backend); GET /alerts dựa vào thứ tự repo, chưa có test. Cần sort rõ (last_at desc) + test.
- operations `put_incident` Pg không chặn đổi `kind` (InMemory raise ValueError): thêm `and ops.incidents.kind=excluded.kind` vào WHERE của ON CONFLICT.
- operations migration 0008 pre-check quá chặt (rule chưa từng bắn, incident đóng thiếu closed_by/closed_at, job nhiều site làm abort nâng cấp DB có dữ liệu); chỉ pre-check alert có test. Cần runbook hoặc bước legacy-mark + test.
- `iot.sources.name` giữ DEFAULT '' vĩnh viễn (0008): cân nhắc CHECK + bỏ default sau khi các insert cũ được chuyển.
- core/pg.py chưa đặt `lock_timeout`/`statement_timeout`; ánh xạ 503 chỉ có tác dụng nếu server cấu hình timeout. Thêm `SET LOCAL lock_timeout` trong transaction. Chưa map InterfaceError/InternalError/ProgrammingError/InsufficientPrivilege; thiếu unit test `_raise_business_error` cho operations.
- operations `list_reports` và `list_alerts_for_user` N+1, chưa phân trang.
- Test operations: 4 test đồng thời chỉ chạy Pg; chưa test put_receipt đồng thời, put_signal trùng event_key khác payload, race report/export. Fixture dựa vào monkeypatch tên `InMemoryOperationsRepository`: test mới tự dựng repo sẽ chỉ chạy memory.
- resources: SQL 0007 dùng ADD CONSTRAINT không IF NOT EXISTS; lỗi psycopg khác (QueryCanceled…) vẫn 500; thông báo trùng serial/asset khác site kém cụ thể.

## T3 field PG — advisories từ review (kiểm lại sau)
- 0009: `mobile.checkins.decision` DEFAULT 'approved' không có CHECK và repository không set decision; writer tương lai (check-in thủ công/ngoại lệ) bỏ cột sẽ tự duyệt. Cần CHECK giá trị + ràng buộc approved↔method qr/reviewer, hoặc set tường minh. Migration abort nếu bảng checkins có dữ liệu cũ (cần đối soát thủ công).
- 0009: backfill `assignment_activity` lấy max(happened_at) từ cả sync_ops rejected/conflict → có thể chặn op hợp lệ sau này ("older than recorded"); thêm `WHERE state='accepted'`.
- evidence.file_id chỉ FK theo file_id (không composite site): chặn cross-site chỉ bằng service/file_store; cân nhắc UNIQUE(site_id,id) trên sys.files + FK kép.
- 0009 thiếu index FK (checkins.actor_user_id, evidence(site_id,zone_id), downloaded_assignments, assignment_activity.actor_id); index trùng ix_field_assignment_activity_lookup; downgrade chưa khôi phục hết (checkpoint_id nullable, decision default, sync_ops.result).
- `put_downloaded_assignment` Pg vi phạm CHECK first<=last khi generated_at lùi (clock skew) → 422, InMemory chấp nhận: clamp bằng greatest/least.
- Sync offline: `FieldRuleError` từ DB ở bước sau (set_last_happened_at) sau khi mutation trước đã thành công → vẫn commit cùng receipt "rejected"; cần savepoint quanh mỗi op offline.
- `put_sync_receipt` ON CONFLICT DO NOTHING không đích + advisory lock chỉ khi trong transaction; `submit_evidence` gọi file_store.put_file trong transaction DB (file mồ côi nếu rollback); field ghi trực tiếp clean.inspections (vi phạm sở hữu module, đã có từ Protocol cũ).
- core/pg.py: ProgrammingError→503 không retry che lỗi lập trình cho mọi module; `SET LOCAL lock_timeout` mỗi savepoint thêm round trip và biến chờ khóa dài của module khác thành 503 — xem lại.
- Test field: fixture PG seed clean.* bằng session_replication_role=replica + zone_ver_id ngẫu nhiên (chuỗi FK thật chỉ kiểm ở migration tests); chưa có test cho các advisory trên.

## T6 cross-module sources
- [ ] P03 dashboard nối `CleaningService`, `InventoryService` và `ResourcesService` qua `backend/app/adapters/operations_sources.py`. Phần việc đếm phiếu hợp lệ, chưa giao, quá hạn và đã đóng; ngày lọc dùng ngày địa phương của `Order.start_at`. Filter tầng/ca vẫn trả 503 vì các service chủ sở hữu chưa công bố quan hệ order→floor/shift. Robot lỗi chỉ tính trạng thái `offline`/`damaged` hoặc đang có maintenance; lọc tầng vẫn trả 503 vì ResourcesService không công bố robot→floor.
- [ ] P03 `IncidentAssigneeProvider` vẫn None: ResourcesService có tra hồ sơ theo `(org_id,user_id)` nhưng không có service tra `org_id` từ `site_id`; CleaningService và ResourcesService cũng chưa cung cấp phép xác minh đủ liên kết alert/order/placement theo cùng site. Incident creation tiếp tục 503.
- [ ] P03 `FloorMapReadProvider` vẫn None vì chưa có service chủ sở hữu trả floor/map/version/calibration theo site. `ReportDataProvider` vẫn None vì chưa có provider facts BC01–BC08 cùng comparison, units và coverage; tạo report tiếp tục 503.
- [ ] P04 `FieldService.work` vẫn None. CleaningService chưa trả ánh xạ người được giao từ `iam.users.id` sang employee ID, chưa có phản hồi nhận/từ chối theo `expected_ver`, và chỉ lưu inspection gần nhất trên Order (không có append-only attempt/checklist history). Không dựng FieldAssignment bằng cách gán giả user ID thành employee ID, không thay đổi flow qua repository; assignment/check-in/offline routes tiếp tục 503.
- [ ] P04 `file_store` vẫn None: chưa có service tệp nội bộ được cung cấp để nhận bytes và trả metadata tin cậy; upload ảnh tiếp tục 503.

## T3 contracts PG — advisories để theo dõi
- `contract.obligations.state` mặc định `draft`; `maker_id` nullable để tương thích writer P02 tạo obligation trực tiếp. Trước khi mở sửa obligation qua flow contracts, cần chuyển P02 sang owner service contracts hoặc gửi kèm maker đã xác thực; service hiện chặn duyệt obligation thiếu maker.
- Migration 0010 dừng khi `contract.settlements` có dữ liệu cũ vì schema không lưu `maker_id`; phải đối soát/bổ sung ánh xạ tác nhân trước khi nâng cấp DB đã có settlement.
- `contract.confirmations.mandate_id` bắt buộc nhưng access context hiện không cung cấp ID mandate/grant. Repository tạo marker tổng hợp `kind='contract_confirmation_self_asserted'`, `decision='self_asserted'` để giữ FK; đây không phải mandate đã duyệt. P07 cần cung cấp mandate đã xác minh và repository phải lưu tham chiếu đó trước khi dùng dữ liệu ký thật. Kiểm tra quyền xác nhận vẫn thuộc access context/router, chưa được suy ra từ marker.
- `ZoneVersionRef` vẫn phải đọc qua provider `CleaningService`; không dùng `PgContractsRepository.put_zone_version` để ghi bảng `org`.
- Kiểm tra lại CREATE APP wiring ở `docs/DB_MAPPING.md` khi Claude/P07 nối provider, đặc biệt provider timezone và `OrderResultProvider` theo site/occurrence.

## T3 cleaning PG — việc cần theo dõi
- [x] `PgCleaningRepository` lưu `clean.plans`, `clean.orders`, `clean.items`, `clean.order_people`, inspections và `org.zone_versions`; migration 0011 có pre-check, backfill, composite site FK, CHECK, FK index và downgrade pre-check.
- [x] `CleaningService` dùng transaction cho thao tác nhiều bước; ghi repository dùng SAVEPOINT; list trả theo `insert_seq`; lỗi ràng buộc trở thành `CleaningRuleError`, lỗi hạ tầng trở thành HTTP 503.
- [ ] P05 `CleaningZoneVersionProvider.get_zone_version(zone_version_id)` chưa nhận `site_id`. Adapter P05 nằm ngoài phạm vi sở hữu của task này, nên repository còn giữ exact-ID lookup không scope cho provider cũ. Đổi interface provider và mọi caller sang `(site_id, zone_version_id)` rồi xóa lookup không scope trước khi dùng provider này làm ranh giới tenant.
- [ ] `Item` chưa mang `service_id`, `qty`, `unit`; hiện repository ghi `NULL`, `1`, `'task'`. Thêm các trường domain/API trước khi cần lập phần việc theo dịch vụ và định mức.
- [ ] `Order` chưa mang complaint ID/customer; `source='complaint'` chỉ giữ trạng thái xác minh trên order. Chốt quan hệ khi UC 01.03 mở luồng khách hàng gửi phản ánh và xem kết quả.
- [ ] `Order` chưa mang checklist kiểm tra; hiện inspection lưu checklist JSON rỗng. Thêm checklist và dữ liệu lịch sử bàn giao/kiểm tra khi P01 chốt yêu cầu audit.
- [ ] Khi Claude nối `main.py`, khởi tạo `connect = connect_from_dsn(settings.database_url)`, `cleaning_repository = PgCleaningRepository(connect)`, `cleaning_service = CleaningService(cleaning_repository, site_timezone_provider)` rồi truyền `cleaning_service` vào `create_app(auth_repo, cleaning_service=cleaning_service)`. Provider timezone phải lấy cấu hình server-side của site.

## Migration downgrade round-trip review
- PostgreSQL sạch: `alembic downgrade 0005` từ head chạy xong, nhưng `alembic upgrade head` sau đó dừng ở 0007 vì index `fleet.uq_resources_one_open_placement_per_robot` vẫn còn (`DuplicateTable`). Downgrade 0007 dùng `DROP INDEX` không schema-qualified nên không xóa index trong schema `fleet`. Migration 0007 đã merge; chỉ sửa trong task resources sở hữu migration.

## T3 contracts PG — advisories còn lại từ review
- Marker xác nhận nay là `contract_confirmation_self_asserted`/`self_asserted` (không phải mandate đã duyệt); thay bằng mandate thật khi P07 cấp mandate ID.
- 0010: toàn bộ upgrade dừng nếu đã có hàng `contract.settlements` (cần đối soát thủ công); `term_sites` chỉ được điền lúc put_term, thêm site vào hợp đồng sau này sẽ không có term_sites cho term cũ.
- InMemory `put_contract`/`put_obligation` im lặng trả về khi sai scope còn Pg raise ContractsRuleError — chưa có test ghim hành vi in-memory.
- Downgrade 0005 chạy được nhưng nâng lại lên head dừng ở 0007: index `fleet.uq_resources_one_open_placement_per_robot` còn sót (migration đã merge, cần sửa bằng migration mới hoặc DROP INDEX IF EXISTS trong downgrade 0007).

## T3 cleaning PG — advisories từ review
- [ĐÃ XỬ LÝ ở T8] A1 `find_zone_version_any_site`/`zone_version_by_id` tra theo UUID không scope site (adapters/contracts_cleaning.py:23, contracts/service.py:169). Rủi ro thấp (caller từ chối khi site lệch, trả cùng lỗi NotFound) nhưng là oracle đoán UUID. Sửa: Protocol contracts `get_zone_version(site_id, zone_version_id)` + `CleaningService.zone_version(site_id,id)` dùng `find_zone_version` có scope; xóa hàm any_site; cập nhật fake + e2e.
- [x] T8-zone-version-scope hoàn tất: provider contracts, CleaningService, publisher và bootstrap tra phiên bản vùng theo `site_id`; tham chiếu khác cơ sở trả cùng lỗi không tìm thấy.
- A2 `clean.orders.start_at DEFAULT now()` (0011): writer cũ chỉ gửi due_at nhận start_at bịa; nên bỏ default/đổi writer.
- A3 downgrade 0011 bị chặn khi đã có dữ liệu repository (items.service_id NULL, order_people, evidence); test round-trip chỉ chạy DB rỗng — thêm test "downgrade bị chặn khi có dữ liệu".
- A4 Lệch InMemory/Pg: put_order đổi zone (InMemory từ chối, Pg bỏ qua); insert_order_for_occurrence dedupe toàn cục (InMemory) vs theo (site, occurrence) (Pg); insert_order_for_slot Pg kiểm version hợp lệ tại start_at; insert_order_unplanned khóa theo zone_id (InMemory) vs zone_ver_id (Pg); list_orders_for_occurrences InMemory chưa sort rõ.
- A5 ánh xạ lỗi: ProgrammingError/InternalError/InsufficientPrivilege → 503 không retry che lỗi lập trình; Integrity/DataError → 409 che bug ràng buộc; cần log SQLSTATE.
- A6 `clean.order_people.user_id` chỉ FK iam.users (không kiểm tổ chức ở DB); phụ thuộc service/router.
- A7 `put_plan` upsert không ép đơn điệu chuyển trạng thái trong SQL (published→draft nếu service lỗi).

## Frontend T4 — việc tiếp nối
- [ ] Thêm `GET /api/auth/me` để UI hiển thị người dùng, vai trò và quyền do server xác thực; giữ nguyên kiểm tra quyền tại API.
- [ ] Bổ sung API danh sách khu vực, kế hoạch và phân trang/lọc phiếu P01; hiện UI phải nhập UUID, chỉ giữ kế hoạch vừa lập trong phiên trang và phân trang dữ liệu đã nhận.
- [ ] Bổ sung luồng tải tệp và danh mục dịch vụ cho P05; hiện người dùng phải có sẵn file ID, service ID và zone version ID.
- [ ] Bổ sung tài khoản HD thứ hai trong dữ liệu dev hoặc chốt vai trò được phép duyệt phụ lục để kiểm thử maker khác checker end-to-end.
- [ ] Thêm endpoint cấp quyền CONDITIONAL có kiểm soát cho `05.approve_obligation` và `05.confirm_provider`; trước đó, e2e bỏ qua bước duyệt nghĩa vụ khi server trả 403.

## T4 frontend advisories (review chéo)
- [x] T11 resolved the earlier self-approval UI gap: `/api/auth/me` supplies the caller ID and the UI hides approval actions when the caller is the maker/owner. The API still checks every action.
- Backend chưa có endpoint liệt kê kế hoạch vệ sinh nên trạng thái kế hoạch mất khi tải lại trang / kế hoạch của người khác không duyệt được từ UI.
- Token nằm ở sessionStorage (rủi ro XSS là đánh đổi thông thường, hiện không có sink); `expires_at` chỉ kiểm tra khi đọc, hết hạn giữa phiên chỉ phát hiện qua 401.
- e2e `contracts-cleaning.test.ts` gọi API trực tiếp, chưa lái UI; cần E2E_ZONE_ID/SERVICE_ID/FILE_ID, tài khoản HD thứ hai và quyền 05.approve_obligation (chờ API cấp grant, bước 2).
- [x] T11: UI gates actions from `/api/auth/me` site-wide `permissions` and resource-specific `scoped_permissions` through `can(permission, resource?)`. Maker/owner/receiver checks still apply, and the API checks every action.
- [x] T11: `/admin` has grant list/filter, request, detail, decision, apply and revoke flows. Its explicit picker shows grantable conditional permissions included in the selected role's `ROLE_PERMISSIONS` set; the API remains authoritative.

## T5 grant admin (07.02/07.06)
- Loại trừ `05.approve_obligation` ↔ `05.confirm_provider` áp THEO CƠ SỞ (cùng người, cùng cơ sở, mọi grant pending/active còn hạn) ở 3 lớp: lập yêu cầu, duyệt (kiểm lại), và `is_allowed` (fail closed cả hai quyền nếu dữ liệu cũ vi phạm). Cần xác nhận với người dùng: có muốn áp xuyên cơ sở không? (QUESTIONS.md)
- Khởi tạo lần đầu: chưa có cách tạo QT đầu tiên + người có `07.approve_grant` ngoài seed dev (cần script/CLI bootstrap quản trị, đi qua quy trình kiểm soát).
- `iam.permissions` không có danh mục gieo sẵn: repo upsert theo mã khi cấp; không kiểm mã quyền deny có tồn tại thật (deny mã lạ vô hại nhưng chưa bị từ chối).
- Chưa có: sửa grant (chỉ thu hồi + lập mới), gia hạn, 07.03–07.06 còn lại (mất kết nối, sao lưu, vận hành máy chủ).
- Thu hồi chỉ đổi trạng thái grant; phiên đang mở mất cơ sở ngay (auth_pg lấy cơ sở từ grant còn hiệu lực), không cần hủy phiên.
- Phạm vi tài nguyên (zone/robot/contract...): id lạ bị FK từ chối (422, có test, hoàn tác trọn vẹn); CHƯA có test dương cho phạm vi tài nguyên thật (cần fixture hợp đồng/khu vực).
- Luồng 3 bước theo spec: QT lập -> PD duyệt (state approved, chưa hiệu lực) -> QT áp dụng (`/apply`, người hưởng không tự áp dụng); mọi bước ghi sys.audit_log (actor, action grant.request/decide/apply/revoke).
- Thẩm quyền PD theo từng loại grant: hiện chỉ cần 07.approve_grant tại cơ sở; spec nói "PD duyệt theo thẩm quyền" nhưng chưa định nghĩa thẩm quyền theo vai trò/quyền/phạm vi (QUESTIONS.md). Rủi ro còn lại: một PD bất kỳ duyệt được cả grant trao 07.approve_grant.
- Mặc định an toàn tạm thời: API từ chối cấp `07.approve_grant` (422) cho đến khi spec định nghĩa thẩm quyền PD; tư cách PD chỉ tạo qua khởi tạo ngoài API (seed dev-pd / script bootstrap chưa có). Codex round 2 vẫn nêu thẩm quyền duyệt theo loại grant là BLOCKING về mặt spec: chờ quyết định người dùng (QUESTIONS.md).

## Thử nghiệm giao diện thật (chạy tay trên trình duyệt) — các điểm chưa tiện
- Người dùng phải dán UUID cho khu vực, người dùng, dịch vụ: chưa có API/màn hình danh mục (tòa nhà/tầng/khu vực/dịch vụ) và ô chọn; `tools/seed_dev.py` nay seed sẵn tòa A, tầng T1, khu vực SANH/HANHLANG, dịch vụ LAU_SAN và in mã + mã người dùng. Cần catalog API + dropdown (cleaning, contracts, admin).
- Nút không ẩn theo quyền ở phân hệ 01: VS vẫn thấy "Phân công", "Thêm hạng mục", "Ghi kết quả kiểm tra" (server từ chối 403). Gating mới mới phủ các nút duyệt/tự duyệt, chưa phủ các nút này.
- Màn Hợp đồng hiện khung đỏ "không tìm thấy tài nguyên trong phạm vi được cấp" khi mở lần đầu (danh sách lịch công bố/đối soát trả 404 khi chưa chọn hợp đồng hoặc thiếu quyền xem): nên tải theo hợp đồng đã chọn và bỏ qua 404 của danh sách phụ.
- Trạng thái hiển thị nguyên văn tiếng Anh (new, assigned, closed...): cần nhãn tiếng Việt.
- Ngay sau đăng nhập thoáng hiện "Không có phân hệ phù hợp…" trong lúc nạp /me: nên hiện trạng thái đang tải.
- Luồng hợp đồng (tạo khách hàng → hợp đồng → phụ lục → nghĩa vụ → công bố → đối soát) và luồng phiếu không đạt (rework) chưa được chạy tay từ đầu đến cuối trên giao diện.
