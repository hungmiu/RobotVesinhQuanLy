export interface ModuleDef {
  code: string;
  name: string;
  path: string;
}

// 7 phan he theo tai lieu thiet ke T10 (01-07).
export const MODULES: ModuleDef[] = [
  { code: "01", name: "Dịch vụ vệ sinh", path: "/cleaning" },
  { code: "02", name: "Robot và nhân viên", path: "/resources" },
  { code: "03", name: "Giám sát tập trung", path: "/operations" },
  { code: "04", name: "Ứng dụng di động", path: "/field" },
  { code: "05", name: "Hợp đồng dịch vụ", path: "/contracts" },
  { code: "06", name: "Vật tư", path: "/inventory" },
  { code: "07", name: "Máy chủ nội bộ", path: "/admin" },
];
