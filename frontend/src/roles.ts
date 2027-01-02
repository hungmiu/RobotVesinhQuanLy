export type RoleCode = "VH" | "VS" | "QL" | "GS" | "KH" | "HD" | "KT" | "TK" | "QT" | "HT";

export const ROLES: { code: RoleCode; name: string }[] = [
  { code: "VH", name: "Vận hành robot" },
  { code: "VS", name: "Nhân viên vệ sinh" },
  { code: "QL", name: "Quản lý vận hành" },
  { code: "GS", name: "Giám sát vận hành" },
  { code: "KH", name: "Đại diện khách hàng" },
  { code: "HD", name: "Cán bộ hợp đồng" },
  { code: "KT", name: "Kỹ thuật viên bảo trì" },
  { code: "TK", name: "Thủ kho" },
  { code: "QT", name: "Quản trị nghiệp vụ" },
  { code: "HT", name: "Quản trị hệ thống" },
];

// Phan he moi vai tro thay (tu ma tran quyen). Dong bo voi backend/app/modules/admin/domain.py:
// ROLE_PERMISSIONS. Server van la noi kiem quyen that.
export const ROLE_MODULES: Record<RoleCode, string[]> = {
  VH: ["01", "02", "03", "04", "06"],
  VS: ["01", "02", "03", "04", "06"],
  QL: ["01", "02", "03", "05", "06"],
  GS: ["01", "02", "03", "04", "05"],
  KH: ["01", "03", "05"],
  HD: ["01", "03", "05"],
  KT: ["02", "03", "06"],
  TK: ["06"],
  QT: ["01", "02", "03", "06", "07"],
  HT: ["03", "07"],
};

// Mirrors backend/app/modules/admin/domain.py: ROLE_PERMISSIONS. The server remains authoritative.
export const ROLE_PERMISSIONS: Record<RoleCode, readonly string[]> = {
  VH: ["01.update_task", "02.record_run", "02.run_robot", "03.report_fault", "04.upload_photo", "06.report_usage"],
  VS: ["01.update_task", "02.accept_part", "03.report_blocker", "04.upload_photo", "06.report_usage"],
  QL: ["01.approve_schedule", "02.assign", "03.dispatch", "03.view_progress", "03.export_report",
    "05.view_targets", "05.approve_obligation", "05.confirm_provider", "06.approve_diff"],
  GS: ["01.confirm_task", "02.view_runs", "03.inspect", "04.return_or_approve", "05.reconcile"],
  KH: ["01.view_result", "01.submit_complaint", "03.view_report", "03.export_report", "05.respond_sign"],
  HD: ["01.view_schedule", "03.view_summary", "03.export_report", "05.make_settlement", "05.manage_contract"],
  KT: ["02.maintain_robot", "03.handle_fault", "06.record_replacement"],
  TK: ["06.post_ledger"],
  QT: ["01.configure_zone", "02.catalog", "03.configure", "06.catalog", "07.manage_grants", "07.approve_grant"],
  HT: ["03.monitor_connection", "07.operate_server"],
};
