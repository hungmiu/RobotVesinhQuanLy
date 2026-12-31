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
