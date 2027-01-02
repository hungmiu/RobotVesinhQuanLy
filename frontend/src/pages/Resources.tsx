import { useEffect, useState, type FormEvent } from "react";

import { api, apiErrorMessage, ApiError } from "../api";
import { useAuth } from "../auth";

type Employee = { id: string; user_id?: string | null; code: string; name: string; skills: string[]; state: string };
type RobotModel = { id: string; vendor_id: string; code: string; machine_type: string; capabilities: string[] };
type Robot = { id: string; model_id: string; serial: string; asset_code: string; state: string };
type Placement = { id: string; robot_id: string; local_code: string; vendor_ref: string; placed_at: string; removed_at: string | null };
type Shift = { id: string; start_at: string; end_at: string };
type Assignment = {
  id: string; item_id: string; employee_id: string; robot_id: string | null; shift_id: string;
  start_at: string; end_at: string; state: string;
};
type Run = {
  id: string; placement_id: string; external_run: string; start_at: string; end_at: string | null;
  status: string; area_m2: string | null; assignment_id: string | null; needs_reconciliation: boolean;
  obligation_recorded: boolean;
};
type Rework = {
  id: string; assignment_id: string; location: string; reason: string; created_by: string; state: string;
  handler_id: string | null; completed_by: string | null; reviewer_id: string | null;
};
type Maintenance = {
  id: string; placement_id: string; reason: string; technician_id: string; state: string;
  test_result: string | null; returned_at: string | null; accepted_by: string | null;
};
type RobotAvailability = {
  robot_id: string; state: string; available: boolean; blocked_reason: string | null; maintenance_id: string | null;
};
type Device = { id: string; serial: string; kind: string; state: string };
type Binding = {
  id: string; device_id: string; employee_id: string; shift_id: string; start_at: string; end_at: string;
  state: string; returned_at: string | null;
};
type Position = {
  id: string; binding_id: string; employee_id: string; floor_id: string; zone_id: string | null;
  calibrated: boolean; precision: string; measured_at: string; expires_at: string; state?: string;
};

const DEFAULT_ITEM = "00000000-0000-0000-0000-000000000001";
const DEFAULT_SOURCE = "00000000-0000-0000-0000-000000000002";
const localDateTime = (date: Date) => {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
};

const STATE_LABELS: Record<string, string> = {
  active: "Đang hoạt động",
  inactive: "Ngừng hoạt động",
  suspended: "Tạm khóa",
  ready: "Sẵn sàng",
  available: "Sẵn sàng",
  offline: "Ngoại tuyến",
  damaged: "Hỏng",
  retired: "Ngừng sử dụng",
  returned: "Đã trả",
  lost: "Đã mất",
  assigned: "Đã phân công",
  handed_over: "Đã bàn giao",
  complete: "Hoàn tất",
  completed: "Hoàn tất",
  success: "Thành công",
  succeeded: "Thành công",
  partial: "Một phần",
  failed: "Thất bại",
  running: "Đang chạy",
  started: "Đang chạy",
  stopped: "Đã dừng",
  cancelled: "Đã hủy",
  canceled: "Đã hủy",
  open: "Đang mở",
  waiting_review: "Chờ xác nhận",
  verified: "Đã xác nhận",
  tested: "Đã chạy thử",
  closed: "Đã đóng",
  pass: "Đạt",
  fail: "Không đạt",
};

function stateLabel(state: string): string {
  return STATE_LABELS[state.toLowerCase()] ?? state;
}

function messageFor(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.status === 409) {
    return "Dữ liệu đã thay đổi hoặc thao tác không phù hợp trạng thái hiện tại. Hãy tải lại danh sách rồi thử lại.";
  }
  return apiErrorMessage(error, fallback);
}

export default function Resources() {
  const { can, userId } = useAuth();
  const canCatalog = can("02.catalog");
  const canAssign = can("02.assign");
  const canAcceptPart = can("02.accept_part");
  const canReadBindings = canAssign || canAcceptPart;
  const canReturnDevice = canReadBindings;
  const canViewEmployeePosition = canAssign || can("02.view_runs");
  const canRecordRun = can("02.record_run");
  const canReadEmployees = ["02.catalog", "02.assign", "02.record_run", "02.accept_part", "02.view_runs", "02.maintain_robot"]
    .some((permission) => can(permission));
  const canReadResourceLists = ["02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"]
    .some((permission) => can(permission));
  const canViewAssignments = ["02.assign", "02.record_run", "02.view_runs"].some((permission) => can(permission));
  const canViewRuns = canRecordRun || can("02.view_runs");
  const canCreateRework = canRecordRun || can("02.view_runs");
  const canCompleteRework = can("02.accept_part") || canRecordRun;
  const canVerifyRework = can("02.view_runs");
  const canMaintainRobot = can("02.maintain_robot");
  const canReadReworks = canCreateRework || canAssign || can("02.accept_part");
  const canReadMaintenance = canMaintainRobot || canAssign || can("02.view_runs");
  const canReadAvailability = canCatalog || canAssign || can("02.view_runs") || canMaintainRobot;
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [models, setModels] = useState<RobotModel[]>([]);
  const [robots, setRobots] = useState<Robot[]>([]);
  const [placements, setPlacements] = useState<Placement[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [reworks, setReworks] = useState<Rework[]>([]);
  const [maintenance, setMaintenance] = useState<Maintenance[]>([]);
  const [availability, setAvailability] = useState<RobotAvailability | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [bindings, setBindings] = useState<Binding[]>([]);
  const [position, setPosition] = useState<Position | null | undefined>(undefined);
  const [employeeId, setEmployeeId] = useState("");
  const [positionEmployeeId, setPositionEmployeeId] = useState("");
  const [bindingDeviceId, setBindingDeviceId] = useState("");
  const [bindingEmployeeId, setBindingEmployeeId] = useState("");
  const [bindingShiftId, setBindingShiftId] = useState("");
  const [bindingStart, setBindingStart] = useState(localDateTime(new Date()));
  const [bindingEnd, setBindingEnd] = useState(localDateTime(new Date(Date.now() + 60 * 60_000)));
  const [deviceSerial, setDeviceSerial] = useState("");
  const [deviceKind, setDeviceKind] = useState("wristband");
  const [lostDevice, setLostDevice] = useState(false);
  const [robotId, setRobotId] = useState("");
  const [modelId, setModelId] = useState("");
  const [shiftId, setShiftId] = useState("");
  const [itemId, setItemId] = useState(DEFAULT_ITEM);
  const [requiredSkill, setRequiredSkill] = useState("cleaning");
  const [requiredCapability, setRequiredCapability] = useState("wet_scrub");
  const [assignmentStart, setAssignmentStart] = useState(localDateTime(new Date()));
  const [assignmentEnd, setAssignmentEnd] = useState(localDateTime(new Date(Date.now() + 60 * 60_000)));
  const [placementId, setPlacementId] = useState("");
  const [sourceId, setSourceId] = useState(DEFAULT_SOURCE);
  const [externalRun, setExternalRun] = useState("");
  const [runStatus, setRunStatus] = useState("complete");
  const [area, setArea] = useState("");
  const [runStart, setRunStart] = useState(localDateTime(new Date()));
  const [runEnd, setRunEnd] = useState(localDateTime(new Date(Date.now() + 30 * 60_000)));
  const [runAssignmentId, setRunAssignmentId] = useState("");
  const [assignmentEmployeeIds, setAssignmentEmployeeIds] = useState<Record<string, string>>({});
  const [reconcileAssignmentIds, setReconcileAssignmentIds] = useState<Record<string, string>>({});
  const [reworkHandlerIds, setReworkHandlerIds] = useState<Record<string, string>>({});
  const [reworkLocation, setReworkLocation] = useState("");
  const [reworkReason, setReworkReason] = useState("");
  const [reworkAssignmentId, setReworkAssignmentId] = useState("");
  const [maintenanceReason, setMaintenanceReason] = useState("");
  const [maintenanceTestResults, setMaintenanceTestResults] = useState<Record<string, string>>({});
  const [robotNextState, setRobotNextState] = useState("ready");
  const [employeeCode, setEmployeeCode] = useState("");
  const [employeeName, setEmployeeName] = useState("");
  const [employeeSkills, setEmployeeSkills] = useState("");
  const [vendorId, setVendorId] = useState("");
  const [modelCode, setModelCode] = useState("");
  const [machineType, setMachineType] = useState("");
  const [modelCapabilities, setModelCapabilities] = useState("");
  const [robotSerial, setRobotSerial] = useState("");
  const [robotAssetCode, setRobotAssetCode] = useState("");
  const [placementLocalCode, setPlacementLocalCode] = useState("");
  const [placementVendorRef, setPlacementVendorRef] = useState("");
  const [placedAt, setPlacedAt] = useState(localDateTime(new Date()));
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function reload() {
    setLoading(true);
    try {
      const [employeeRows, modelRows, robotRows, placementRows, shiftRows, reworkRows, maintenanceRows, bindingRows] = await Promise.all([
        canReadEmployees ? api<Employee[]>("/resources/employees") : Promise.resolve([]),
        canReadResourceLists ? api<RobotModel[]>("/resources/models") : Promise.resolve([]),
        canReadResourceLists ? api<Robot[]>("/resources/robots") : Promise.resolve([]),
        canReadResourceLists ? api<Placement[]>("/resources/placements") : Promise.resolve([]),
        canReadResourceLists ? api<Shift[]>("/resources/shifts") : Promise.resolve([]),
        canReadReworks ? api<Rework[]>("/resources/reworks") : Promise.resolve([]),
        canReadMaintenance ? api<Maintenance[]>("/resources/maintenance") : Promise.resolve([]),
        canReadBindings ? api<Binding[]>("/resources/bindings") : Promise.resolve([]),
      ]);
      setEmployees(employeeRows);
      setModels(modelRows);
      setRobots(robotRows);
      setPlacements(placementRows);
      setShifts(shiftRows);
      setReworks(reworkRows);
      setMaintenance(maintenanceRows);
      setBindings(bindingRows);
      if (!employeeId && employeeRows.length) setEmployeeId(employeeRows[0].id);
      if (!positionEmployeeId && employeeRows.length) setPositionEmployeeId(employeeRows[0].id);
      if (!bindingEmployeeId && employeeRows.length) setBindingEmployeeId(employeeRows[0].id);
      if (!robotId && robotRows.length) setRobotId(robotRows[0].id);
      if (!modelId && modelRows.length) setModelId(modelRows[0].id);
      if (!shiftId && shiftRows.length) setShiftId(shiftRows[0].id);
      if (!bindingShiftId && shiftRows.length) setBindingShiftId(shiftRows[0].id);
      if (!bindingDeviceId && bindingRows.length) setBindingDeviceId(bindingRows[0].device_id);
      if (!placementId && placementRows.length) setPlacementId(placementRows.find((row) => !row.removed_at)?.id ?? "");
      const [assignmentRows, runRows] = await Promise.all([
        canViewAssignments ? api<Assignment[]>("/resources/assignments") : Promise.resolve([]),
        canViewRuns ? api<Run[]>("/resources/runs") : Promise.resolve([]),
      ]);
      setAssignments(assignmentRows);
      setRuns(runRows);
      if (!reworkAssignmentId && assignmentRows.length) setReworkAssignmentId(assignmentRows[0].id);
      setReworkHandlerIds((previous) => Object.fromEntries(reworkRows.map((rework) => [
        rework.id,
        previous[rework.id] ?? employeeRows.find((employee) => employee.id !== rework.handler_id)?.id ?? "",
      ])));
      setMaintenanceTestResults((previous) => Object.fromEntries(maintenanceRows.map((row) => [
        row.id, previous[row.id] ?? "pass",
      ])));
      if (!runAssignmentId && assignmentRows.length) setRunAssignmentId(assignmentRows[0].id);
      setAssignmentEmployeeIds((previous) => Object.fromEntries(assignmentRows.map((assignment) => [
        assignment.id,
        previous[assignment.id] ?? employeeRows.find((employee) => employee.id !== assignment.employee_id)?.id ?? "",
      ])));
      setReconcileAssignmentIds((previous) => Object.fromEntries(runRows.map((run) => [
        run.id,
        previous[run.id] ?? run.assignment_id ?? assignmentRows[0]?.id ?? "",
      ])));
      setError("");
    } catch (err) {
      setError(messageFor(err, "Không tải được dữ liệu nguồn lực."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void reload();
    // Load once for the authenticated permissions; mutations refresh this view explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!canReadAvailability || !robotId) {
      setAvailability(null);
      return;
    }
    let current = true;
    setAvailability(null);
    void api<RobotAvailability>(`/resources/robots/${robotId}/availability`)
      .then((row) => { if (current) setAvailability(row); })
      .catch((err: unknown) => { if (current) setError(messageFor(err, "Không tải được khả năng sẵn sàng của robot.")); });
    return () => { current = false; };
  }, [robotId, canReadAvailability]);

  useEffect(() => {
    const selectedRobot = robots.find((robot) => robot.id === robotId);
    if (selectedRobot) setRobotNextState(selectedRobot.state);
  }, [robotId, robots]);

  function isCurrentUserEmployee(employeeId: string | null): boolean {
    if (!employeeId || !userId) return false;
    const employee = employees.find((row) => row.id === employeeId);
    return employeeId === userId || employee?.user_id === userId;
  }

  async function submitEmployee(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Employee>("/resources/employees", {
        method: "POST",
        body: JSON.stringify({
          code: employeeCode,
          name: employeeName,
          skills: employeeSkills.split(",").map((value) => value.trim()).filter(Boolean),
        }),
      });
      setMessage(`Đã thêm nhân viên ${created.code}.`);
      setEmployeeCode("");
      setEmployeeName("");
      setEmployeeSkills("");
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không thêm được nhân viên."));
    } finally {
      setBusy(false);
    }
  }

  async function submitModel(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<RobotModel>("/resources/models", {
        method: "POST",
        body: JSON.stringify({
          vendor_id: vendorId,
          code: modelCode,
          machine_type: machineType,
          capabilities: modelCapabilities.split(",").map((value) => value.trim()).filter(Boolean),
        }),
      });
      setMessage(`Đã thêm mẫu robot ${created.code}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không thêm được mẫu robot."));
    } finally {
      setBusy(false);
    }
  }

  async function submitRobot(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Robot>("/resources/robots", {
        method: "POST",
        body: JSON.stringify({ model_id: modelId, serial: robotSerial, asset_code: robotAssetCode }),
      });
      setMessage(`Đã thêm robot ${created.asset_code}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không thêm được robot."));
    } finally {
      setBusy(false);
    }
  }

  async function submitPlacement(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Placement>("/resources/placements", {
        method: "POST",
        body: JSON.stringify({
          robot_id: robotId,
          local_code: placementLocalCode,
          vendor_ref: placementVendorRef,
          placed_at: new Date(placedAt).toISOString(),
        }),
      });
      setMessage(`Đã đặt robot ${created.local_code} tại cơ sở.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không đặt được robot."));
    } finally {
      setBusy(false);
    }
  }

  async function withdrawPlacement(placement: Placement) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Placement>(`/resources/placements/${placement.id}/withdraw`, {
        method: "POST",
        body: JSON.stringify({ removed_at: new Date().toISOString() }),
      });
      setMessage(`Đã rút robot ${placement.local_code} khỏi cơ sở.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không rút được robot."));
    } finally {
      setBusy(false);
    }
  }

  async function submitAssignment(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Assignment>("/resources/assignments", {
        method: "POST",
        body: JSON.stringify({
          item_id: itemId,
          employee_id: employeeId,
          robot_id: robotId || null,
          shift_id: shiftId,
          start_at: new Date(assignmentStart).toISOString(),
          end_at: new Date(assignmentEnd).toISOString(),
          required_skill: requiredSkill || null,
          required_capability: requiredCapability || null,
        }),
      });
      setMessage(`Đã tạo phân công ${created.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không tạo được phân công."));
    } finally {
      setBusy(false);
    }
  }

  async function reassign(assignment: Assignment, nextEmployeeId: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Assignment>(`/resources/assignments/${assignment.id}/reassign`, {
        method: "POST",
        body: JSON.stringify({ employee_id: nextEmployeeId, robot_id: assignment.robot_id }),
      });
      setMessage(`Đã đổi người cho phân công ${created.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không đổi được người phụ trách."));
    } finally {
      setBusy(false);
    }
  }

  async function submitRun(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Run>("/resources/runs", {
        method: "POST",
        body: JSON.stringify({
          placement_id: placementId,
          source_id: sourceId,
          external_run: externalRun,
          start_at: new Date(runStart).toISOString(),
          end_at: new Date(runEnd).toISOString(),
          status: runStatus,
          area_m2: area || null,
          warning: false,
          assignment_id: runAssignmentId || null,
        }),
      });
      setMessage(created.needs_reconciliation
        ? `Đã ghi lượt ${created.external_run}; đang chờ đối soát.`
        : `Đã ghi lượt ${created.external_run}.`);
      setExternalRun("");
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không ghi được lượt chạy."));
    } finally {
      setBusy(false);
    }
  }

  async function reconcileRun(run: Run) {
    const selectedAssignmentId = reconcileAssignmentIds[run.id] ?? "";
    if (!selectedAssignmentId) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Run>(`/resources/runs/${run.id}/reconcile`, {
        method: "POST",
        body: JSON.stringify({ assignment_id: selectedAssignmentId }),
      });
      setMessage(`Đã đối soát lượt ${run.external_run}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không đối soát được lượt chạy."));
    } finally {
      setBusy(false);
    }
  }

  async function submitRework(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Rework>("/resources/reworks", {
        method: "POST",
        body: JSON.stringify({ assignment_id: reworkAssignmentId, location: reworkLocation, reason: reworkReason }),
      });
      setMessage(`Đã tạo phiếu làm lại ${created.id}.`);
      setReworkLocation("");
      setReworkReason("");
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không tạo được phiếu làm lại."));
    } finally {
      setBusy(false);
    }
  }

  async function assignRework(rework: Rework) {
    const handlerId = reworkHandlerIds[rework.id] ?? "";
    if (!handlerId) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Rework>(`/resources/reworks/${rework.id}/assign`, {
        method: "POST",
        body: JSON.stringify({ handler_id: handlerId }),
      });
      setMessage(`Đã giao phiếu làm lại ${rework.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không giao được phiếu làm lại."));
    } finally {
      setBusy(false);
    }
  }

  async function completeRework(rework: Rework) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Rework>(`/resources/reworks/${rework.id}/complete`, { method: "POST" });
      setMessage(`Đã báo hoàn tất phiếu làm lại ${rework.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không báo hoàn tất được phiếu làm lại."));
    } finally {
      setBusy(false);
    }
  }

  async function verifyRework(rework: Rework) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Rework>(`/resources/reworks/${rework.id}/verify`, {
        method: "POST",
        body: JSON.stringify({ passed: true }),
      });
      setMessage(`Đã xác nhận phiếu làm lại ${rework.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không xác nhận được phiếu làm lại."));
    } finally {
      setBusy(false);
    }
  }

  async function submitMaintenance(event: FormEvent) {
    event.preventDefault();
    const selectedPlacementId = placements.find((row) => row.robot_id === robotId && !row.removed_at)?.id ?? "";
    if (!selectedPlacementId) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Maintenance>("/resources/maintenance", {
        method: "POST",
        body: JSON.stringify({ placement_id: selectedPlacementId, reason: maintenanceReason }),
      });
      setMessage(`Đã tạo hồ sơ bảo trì ${created.id}.`);
      setMaintenanceReason("");
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không tạo được hồ sơ bảo trì."));
    } finally {
      setBusy(false);
    }
  }

  async function testMaintenance(row: Maintenance) {
    const result = maintenanceTestResults[row.id] ?? "pass";
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Maintenance>(`/resources/maintenance/${row.id}/test`, {
        method: "POST",
        body: JSON.stringify({ result }),
      });
      setMessage(`Đã ghi kết quả chạy thử hồ sơ ${row.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không ghi được kết quả chạy thử."));
    } finally {
      setBusy(false);
    }
  }

  async function acceptMaintenance(row: Maintenance) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Maintenance>(`/resources/maintenance/${row.id}/accept`, { method: "POST" });
      setMessage(`Đã nghiệm thu hồ sơ bảo trì ${row.id}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không nghiệm thu được hồ sơ bảo trì."));
    } finally {
      setBusy(false);
    }
  }

  async function updateRobotState() {
    if (!robotId) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Robot>(`/resources/robots/${robotId}/state`, {
        method: "PATCH",
        body: JSON.stringify({ state: robotNextState }),
      });
      setMessage("Đã cập nhật trạng thái robot.");
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không cập nhật được trạng thái robot."));
    } finally {
      setBusy(false);
    }
  }

  async function submitDevice(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Device>("/resources/devices", {
        method: "POST",
        body: JSON.stringify({ serial: deviceSerial, kind: deviceKind }),
      });
      setDevices((previous) => [created, ...previous.filter((row) => row.id !== created.id)]);
      setBindingDeviceId(created.id);
      setDeviceSerial("");
      setMessage(`Đã thêm thiết bị ${created.serial}.`);
    } catch (err) {
      setError(messageFor(err, "Không thêm được thiết bị."));
    } finally {
      setBusy(false);
    }
  }

  async function submitBinding(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await api<Binding>("/resources/bindings", {
        method: "POST",
        body: JSON.stringify({
          device_id: bindingDeviceId,
          employee_id: bindingEmployeeId,
          shift_id: bindingShiftId,
          start_at: new Date(bindingStart).toISOString(),
          end_at: new Date(bindingEnd).toISOString(),
        }),
      });
      setMessage(`Đã gắn thiết bị cho ${employeeLabel(employees, created.employee_id)}.`);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không gắn được thiết bị."));
    } finally {
      setBusy(false);
    }
  }

  async function returnBinding(binding: Binding) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Binding>(`/resources/bindings/${binding.id}/return`, {
        method: "POST",
        body: JSON.stringify({ returned_at: new Date().toISOString(), lost: lostDevice }),
      });
      setMessage(lostDevice ? "Đã ghi nhận thiết bị bị mất." : "Đã ghi nhận trả thiết bị.");
      setLostDevice(false);
      await reload();
    } catch (err) {
      setError(messageFor(err, "Không ghi nhận được trả thiết bị."));
    } finally {
      setBusy(false);
    }
  }

  async function viewEmployeePosition() {
    if (!positionEmployeeId) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const found = await api<Position | null>(`/resources/positions/${positionEmployeeId}`);
      setPosition(found);
    } catch (err) {
      setPosition(undefined);
      setError(messageFor(err, "Không xem được vị trí nhân viên."));
    } finally {
      setBusy(false);
    }
  }

  const availableDeviceIds = [...new Set([...devices.map((row) => row.id), ...bindings.map((row) => row.device_id)])];

  return (
    <main>
      <h1>02. Robot và nhân viên</h1>
      {loading && <p>Đang tải nguồn lực…</p>}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}

      <section aria-labelledby="resources-heading">
        <h2 id="resources-heading">Hồ sơ nguồn lực</h2>
        <h3>Nhân sự</h3>
        {employees.length ? <ul>{employees.map((employee) => (
          <li key={employee.id}>{employee.code} · {employee.name} · {stateLabel(employee.state)}</li>
        ))}</ul> : <p>Chưa có nhân viên trong phạm vi được cấp.</p>}
        <h3>Robot</h3>
        {robots.length ? <ul>{robots.map((robot) => (
          <li key={robot.id}>{robot.asset_code} · {robot.serial} · {stateLabel(robot.state)}</li>
        ))}</ul> : <p>Chưa có robot tại cơ sở.</p>}

        {canCatalog && <div>
          <h3>Thêm nhân viên</h3>
          <form onSubmit={submitEmployee}>
            <label>Mã nhân viên
              <input value={employeeCode} onChange={(event) => setEmployeeCode(event.target.value)} required />
            </label>
            <label>Tên nhân viên
              <input value={employeeName} onChange={(event) => setEmployeeName(event.target.value)} required />
            </label>
            <label>Kỹ năng (phân cách bằng dấu phẩy)
              <input value={employeeSkills} onChange={(event) => setEmployeeSkills(event.target.value)} />
            </label>
            <button disabled={busy}>Thêm nhân viên</button>
          </form>

          <h3>Thêm mẫu robot</h3>
          <p>API hiện chưa có danh sách nhà cung cấp; nhập UUID nhà cung cấp.</p>
          <form onSubmit={submitModel}>
            <label>Mã nhà cung cấp
              <input value={vendorId} onChange={(event) => setVendorId(event.target.value)} required />
            </label>
            <label>Mã mẫu robot
              <input value={modelCode} onChange={(event) => setModelCode(event.target.value)} required />
            </label>
            <label>Loại máy
              <input value={machineType} onChange={(event) => setMachineType(event.target.value)} required />
            </label>
            <label>Chức năng (phân cách bằng dấu phẩy)
              <input value={modelCapabilities} onChange={(event) => setModelCapabilities(event.target.value)} />
            </label>
            <button disabled={busy}>Thêm mẫu robot</button>
          </form>

          <h3>Thêm robot</h3>
          <form onSubmit={submitRobot}>
            <label>Mẫu robot
              <select aria-label="Mẫu robot" value={modelId} onChange={(event) => setModelId(event.target.value)} required>
                {models.map((model) => <option key={model.id} value={model.id}>{model.code} · {model.machine_type}</option>)}
              </select>
            </label>
            <label>Số sê-ri
              <input value={robotSerial} onChange={(event) => setRobotSerial(event.target.value)} required />
            </label>
            <label>Mã tài sản robot
              <input value={robotAssetCode} onChange={(event) => setRobotAssetCode(event.target.value)} required />
            </label>
            <button disabled={busy || !models.length}>Thêm robot</button>
          </form>
        </div>}
      </section>

      {(canCatalog || canReadBindings || canViewEmployeePosition) && <section aria-labelledby="devices-bindings-heading">
        <h2 id="devices-bindings-heading">Thiết bị, gắn/trả và vị trí nhân viên</h2>
        {canCatalog && <>
          <h3>Thêm thiết bị</h3>
          <form onSubmit={submitDevice}>
            <label>Số sê-ri thiết bị
              <input value={deviceSerial} onChange={(event) => setDeviceSerial(event.target.value)} required />
            </label>
            <label>Loại thiết bị
              <input value={deviceKind} onChange={(event) => setDeviceKind(event.target.value)} required />
            </label>
            <button disabled={busy}>Thêm thiết bị</button>
          </form>
        </>}

        {canAssign && <>
          <h3>Gắn thiết bị</h3>
          <form onSubmit={submitBinding}>
            <label>Thiết bị
              <select aria-label="Thiết bị để gắn" value={bindingDeviceId} onChange={(event) => setBindingDeviceId(event.target.value)} required>
                <option value="">Chọn thiết bị</option>
                {availableDeviceIds.map((id) => <option key={id} value={id}>{deviceLabel(devices, id)}</option>)}
              </select>
            </label>
            <label>Nhân viên nhận thiết bị
              <select aria-label="Nhân viên nhận thiết bị" value={bindingEmployeeId} onChange={(event) => setBindingEmployeeId(event.target.value)} required>
                <option value="">Chọn nhân viên</option>
                {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.code} · {employee.name}</option>)}
              </select>
            </label>
            <label>Ca nhận thiết bị
              <select aria-label="Ca nhận thiết bị" value={bindingShiftId} onChange={(event) => setBindingShiftId(event.target.value)} required>
                <option value="">Chọn ca</option>
                {shifts.map((shift) => <option key={shift.id} value={shift.id}>{shiftLabel(shift)}</option>)}
              </select>
            </label>
            <label>Bắt đầu gắn
              <input aria-label="Bắt đầu gắn" type="datetime-local" value={bindingStart} onChange={(event) => setBindingStart(event.target.value)} required />
            </label>
            <label>Kết thúc gắn
              <input aria-label="Kết thúc gắn" type="datetime-local" value={bindingEnd} onChange={(event) => setBindingEnd(event.target.value)} required />
            </label>
            <button disabled={busy || !availableDeviceIds.length || !employees.length || !shifts.length}>Gắn thiết bị</button>
          </form>
        </>}

        {canReadBindings && <>
          <h3>Danh sách gắn thiết bị</h3>
          {bindings.length ? <ul>{bindings.map((binding) => (
            <li key={binding.id}>
              {deviceLabel(devices, binding.device_id)} · {employeeLabel(employees, binding.employee_id)} · {shiftLabel(shifts.find((row) => row.id === binding.shift_id))} · {stateLabel(binding.state)}
              {binding.returned_at && ` · trả lúc ${new Date(binding.returned_at).toLocaleString("vi-VN")}`}
              {canReturnDevice && binding.state === "active" && <button type="button" disabled={busy} onClick={() => void returnBinding(binding)}>Trả thiết bị</button>}
            </li>
          ))}</ul> : <p>Chưa có lượt gắn thiết bị trong phạm vi được cấp.</p>}
          {bindings.some((binding) => binding.state === "active") && canReturnDevice && <label>
            <input type="checkbox" checked={lostDevice} onChange={(event) => setLostDevice(event.target.checked)} />
            Làm mất thiết bị
          </label>}
        </>}

        {canViewEmployeePosition && <>
          <h3>Vị trí nhân viên</h3>
          <label>Nhân viên xem vị trí
            <select aria-label="Nhân viên xem vị trí" value={positionEmployeeId} onChange={(event) => { setPositionEmployeeId(event.target.value); setPosition(undefined); }} required>
              <option value="">Chọn nhân viên</option>
              {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.code} · {employee.name}</option>)}
            </select>
          </label>
          <button type="button" disabled={busy || !positionEmployeeId} onClick={() => void viewEmployeePosition()}>Xem vị trí</button>
          {position === null && <p>Chưa có vị trí.</p>}
          {position && <p>
            Vị trí thô từ thiết bị: tầng {position.floor_id} · {position.zone_id ? `khu vực ${position.zone_id}` : "chưa có khu vực"} · độ chính xác {position.precision} · {position.calibrated ? "đã hiệu chuẩn" : "chưa hiệu chuẩn"} · {stateLabel(position.state ?? "open")} · đo lúc {new Date(position.measured_at).toLocaleString("vi-VN")}
          </p>}
        </>}
      </section>}

      {canReadAvailability && <section aria-labelledby="robot-availability-heading">
        <h2 id="robot-availability-heading">Khả năng sẵn sàng của robot</h2>
        <label>Robot cần kiểm tra
          <select aria-label="Robot cần kiểm tra" value={robotId} onChange={(event) => setRobotId(event.target.value)}>
            {robots.map((robot) => <option key={robot.id} value={robot.id}>{robot.asset_code} · {robot.serial}</option>)}
          </select>
        </label>
        {availability && <p>
          {availability.available ? "Có thể nhận việc" : "Chưa thể nhận việc"} · {stateLabel(availability.state)}
          {availability.blocked_reason ? ` · ${availability.blocked_reason}` : ""}
        </p>}
        {!availability && robotId && <p>Đang tải khả năng sẵn sàng…</p>}
        {canMaintainRobot && <div>
          <label>Trạng thái robot
            <select aria-label="Trạng thái robot" value={robotNextState} onChange={(event) => setRobotNextState(event.target.value)}>
              <option value="ready">Sẵn sàng</option>
              <option value="available">Sẵn sàng nhận việc</option>
              <option value="active">Đang hoạt động</option>
              <option value="offline">Ngoại tuyến</option>
              <option value="damaged">Hỏng</option>
              <option value="retired">Ngừng sử dụng</option>
            </select>
          </label>
          <button type="button" disabled={busy || !robotId} onClick={() => void updateRobotState()}>Cập nhật trạng thái robot</button>
        </div>}
      </section>}

      {canCatalog && <section aria-labelledby="placement-heading">
        <h2 id="placement-heading">Đặt robot tại cơ sở</h2>
        <form onSubmit={submitPlacement}>
          <label>Robot
            <select aria-label="Robot để đặt" value={robotId} onChange={(event) => setRobotId(event.target.value)} required>
              {robots.map((robot) => <option key={robot.id} value={robot.id}>{robot.asset_code} · {robot.serial}</option>)}
            </select>
          </label>
          <label>Mã robot tại cơ sở
            <input value={placementLocalCode} onChange={(event) => setPlacementLocalCode(event.target.value)} required />
          </label>
          <label>Mã tham chiếu hãng
            <input value={placementVendorRef} onChange={(event) => setPlacementVendorRef(event.target.value)} required />
          </label>
          <label>Thời điểm đặt
            <input type="datetime-local" value={placedAt} onChange={(event) => setPlacedAt(event.target.value)} required />
          </label>
          <button disabled={busy || !robots.length}>Đặt robot</button>
        </form>
        <h3>Robot tại cơ sở</h3>
        {placements.length ? <ul>{placements.map((placement) => (
          <li key={placement.id}>
            {placement.local_code} · {robotLabel(robots, placement.robot_id)} · {placement.removed_at ? "Đã rút" : "Đang đặt"}
            {!placement.removed_at && <button type="button" disabled={busy} onClick={() => void withdrawPlacement(placement)}>
              Rút {placement.local_code}
            </button>}
          </li>
        ))}</ul> : <p>Chưa có robot được đặt tại cơ sở.</p>}
      </section>}

      {canViewAssignments && <section aria-labelledby="assignment-heading">
        <h2 id="assignment-heading">Phân công người và máy</h2>
        {canAssign && <form onSubmit={submitAssignment}>
          <label>Phần việc ID
            <input value={itemId} onChange={(event) => setItemId(event.target.value)} required />
          </label>
          <p>API chưa có danh sách phần việc; nhập mã phần việc vào ô này.</p>
          <label>Nhân viên
            <select aria-label="Nhân viên" value={employeeId} onChange={(event) => setEmployeeId(event.target.value)} required>
              {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.code} · {employee.name}</option>)}
            </select>
          </label>
          <label>Robot
            <select aria-label="Robot" value={robotId} onChange={(event) => setRobotId(event.target.value)}>
              <option value="">Không dùng robot</option>
              {robots.map((robot) => <option key={robot.id} value={robot.id}>{robot.asset_code} · {robot.serial}</option>)}
            </select>
          </label>
          <label>Ca
            <select aria-label="Ca" value={shiftId} onChange={(event) => setShiftId(event.target.value)} required>
              {shifts.map((shift) => <option key={shift.id} value={shift.id}>{shift.id}</option>)}
            </select>
          </label>
          <label>Kỹ năng yêu cầu
            <input value={requiredSkill} onChange={(event) => setRequiredSkill(event.target.value)} />
          </label>
          <label>Chức năng máy yêu cầu
            <input value={requiredCapability} onChange={(event) => setRequiredCapability(event.target.value)} />
          </label>
          <label>Bắt đầu
            <input type="datetime-local" value={assignmentStart} onChange={(event) => setAssignmentStart(event.target.value)} required />
          </label>
          <label>Kết thúc
            <input type="datetime-local" value={assignmentEnd} onChange={(event) => setAssignmentEnd(event.target.value)} required />
          </label>
          <button disabled={busy || !employees.length || !shifts.length}>Tạo phân công</button>
        </form>}
        <h3>Phân công hiện tại</h3>
        {assignments.length ? <ul>{assignments.map((assignment) => (
          <li key={assignment.id}>
            Phần việc {assignment.item_id} · {employeeLabel(employees, assignment.employee_id)} · {robotLabel(robots, assignment.robot_id)} · {stateLabel(assignment.state)}
            {canAssign && employees.length > 0 && <span>
              <label htmlFor={`reassign-${assignment.id}`}>Người nhận mới</label>
              <select
                id={`reassign-${assignment.id}`}
                aria-label={`Người nhận mới ${assignment.id}`}
                value={assignmentEmployeeIds[assignment.id] ?? ""}
                onChange={(event) => setAssignmentEmployeeIds((previous) => ({ ...previous, [assignment.id]: event.target.value }))}
                disabled={busy || employees.every((employee) => employee.id === assignment.employee_id)}
              >
                {employees.filter((employee) => employee.id !== assignment.employee_id).map((employee) => (
                  <option key={employee.id} value={employee.id}>{employee.code} · {employee.name}</option>
                ))}
              </select>
              <button
                type="button"
                disabled={busy || !assignmentEmployeeIds[assignment.id]}
                onClick={() => void reassign(assignment, assignmentEmployeeIds[assignment.id] ?? "")}
              >Đổi người</button>
            </span>}
          </li>
        ))}</ul> : <p>Chưa có phân công.</p>}
      </section>}

      {canViewRuns && <section aria-labelledby="runs-heading">
        <h2 id="runs-heading">Lượt chạy</h2>
        {canRecordRun && <form onSubmit={submitRun}>
          <label>Robot tại cơ sở
            <select aria-label="Robot tại cơ sở" value={placementId} onChange={(event) => setPlacementId(event.target.value)} required>
              {placements.filter((placement) => !placement.removed_at).map((placement) => (
                <option key={placement.id} value={placement.id}>{placement.local_code} · {placement.vendor_ref}</option>
              ))}
            </select>
          </label>
          <label>Nguồn dữ liệu ID
            <input value={sourceId} onChange={(event) => setSourceId(event.target.value)} required />
          </label>
          <p>API chưa có danh sách nguồn dữ liệu; nhập UUID nguồn.</p>
          <label>Mã lượt
            <input value={externalRun} onChange={(event) => setExternalRun(event.target.value)} required />
          </label>
          <label>Phân công (không bắt buộc)
            <select aria-label="Phân công (không bắt buộc)" value={runAssignmentId} onChange={(event) => setRunAssignmentId(event.target.value)}>
              <option value="">Chờ đối soát</option>
              {assignments.map((assignment) => (
                <option key={assignment.id} value={assignment.id}>
                  {assignment.item_id} · {employeeLabel(employees, assignment.employee_id)} · {robotLabel(robots, assignment.robot_id)}
                </option>
              ))}
            </select>
          </label>
          <label>Kết quả lượt
            <select aria-label="Kết quả lượt" value={runStatus} onChange={(event) => setRunStatus(event.target.value)}>
              <option value="complete">Hoàn tất</option>
              <option value="partial">Một phần</option>
              <option value="failed">Thất bại</option>
              <option value="running">Đang chạy</option>
            </select>
          </label>
          <label>Diện tích (m²)
            <input type="number" min="0" step="0.01" value={area} onChange={(event) => setArea(event.target.value)} />
          </label>
          <label>Bắt đầu lượt
            <input type="datetime-local" value={runStart} onChange={(event) => setRunStart(event.target.value)} required />
          </label>
          <label>Kết thúc lượt
            <input type="datetime-local" value={runEnd} onChange={(event) => setRunEnd(event.target.value)} />
          </label>
          <button disabled={busy || !placements.some((placement) => !placement.removed_at)}>Ghi lượt chạy</button>
        </form>}
        <ul>{runs.map((run) => (
          <li key={run.id}>
            {run.external_run} · {stateLabel(run.status)} · {run.area_m2 ?? "chưa có diện tích"} m²
            {run.needs_reconciliation ? " · chờ đối soát" : ""}
            {run.obligation_recorded ? " · đã ghi nhận nghĩa vụ" : ""}
            {run.needs_reconciliation && canRecordRun && <span>
              <label htmlFor={`reconcile-${run.id}`}>Phân công đối soát</label>
              <select
                id={`reconcile-${run.id}`}
                aria-label={`Phân công đối soát ${run.external_run}`}
                value={reconcileAssignmentIds[run.id] ?? ""}
                onChange={(event) => setReconcileAssignmentIds((previous) => ({ ...previous, [run.id]: event.target.value }))}
                disabled={busy || !assignments.length}
              >
                <option value="">Chọn phân công</option>
                {assignments.map((assignment) => (
                  <option key={assignment.id} value={assignment.id}>
                    {assignment.item_id} · {employeeLabel(employees, assignment.employee_id)} · {robotLabel(robots, assignment.robot_id)}
                  </option>
                ))}
              </select>
              <button type="button" disabled={busy || !reconcileAssignmentIds[run.id]} onClick={() => void reconcileRun(run)}>
                Đối soát
              </button>
            </span>}
          </li>
        ))}</ul>
        {!runs.length && <p>Chưa có lượt chạy.</p>}
      </section>}

      {canReadReworks && <section aria-labelledby="reworks-heading">
        <h2 id="reworks-heading">Phiếu làm lại</h2>
        {canCreateRework && <form onSubmit={submitRework}>
          <label>Phân công liên quan
            <select aria-label="Phân công cho phiếu làm lại" value={reworkAssignmentId} onChange={(event) => setReworkAssignmentId(event.target.value)} required>
              {assignments.map((assignment) => <option key={assignment.id} value={assignment.id}>
                {assignment.item_id} · {employeeLabel(employees, assignment.employee_id)}
              </option>)}
            </select>
          </label>
          <label>Vị trí cần làm lại
            <input value={reworkLocation} onChange={(event) => setReworkLocation(event.target.value)} required />
          </label>
          <label>Lý do làm lại
            <input value={reworkReason} onChange={(event) => setReworkReason(event.target.value)} required />
          </label>
          <button disabled={busy || !assignments.length}>Tạo phiếu làm lại</button>
        </form>}
        {reworks.length ? <ul>{reworks.map((rework) => (
          <li key={rework.id}>
            {rework.location} · {rework.reason} · {stateLabel(rework.state)}
            {rework.handler_id ? ` · người nhận: ${employeeLabel(employees, rework.handler_id)}` : ""}
            {canAssign && (rework.state === "open" || rework.state === "assigned") && employees.length > 0 && <span>
              <label htmlFor={`rework-handler-${rework.id}`}>Nhân viên nhận làm lại</label>
              <select
                id={`rework-handler-${rework.id}`}
                aria-label={`Nhân viên nhận làm lại ${rework.id}`}
                value={reworkHandlerIds[rework.id] ?? ""}
                onChange={(event) => setReworkHandlerIds((previous) => ({ ...previous, [rework.id]: event.target.value }))}
              >
                <option value="">Chọn nhân viên</option>
                {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.code} · {employee.name}</option>)}
              </select>
              <button type="button" disabled={busy || !reworkHandlerIds[rework.id]} onClick={() => void assignRework(rework)}>Giao làm lại</button>
            </span>}
            {canCompleteRework && rework.state === "assigned" && <button type="button" disabled={busy} onClick={() => void completeRework(rework)}>Báo làm lại hoàn tất</button>}
            {canVerifyRework && rework.state === "waiting_review" && !isCurrentUserEmployee(rework.completed_by) && <button type="button" disabled={busy} onClick={() => void verifyRework(rework)}>Xác nhận làm lại đạt</button>}
            {canVerifyRework && rework.state === "waiting_review" && isCurrentUserEmployee(rework.completed_by) && <span>Người thực hiện không thể tự xác nhận.</span>}
          </li>
        ))}</ul> : <p>Chưa có phiếu làm lại.</p>}
      </section>}

      {canReadMaintenance && <section aria-labelledby="maintenance-heading">
        <h2 id="maintenance-heading">Bảo trì robot</h2>
        {canMaintainRobot && <form onSubmit={submitMaintenance}>
          <label>Robot cần bảo trì
            <select aria-label="Robot cần bảo trì" value={robotId} onChange={(event) => setRobotId(event.target.value)} required>
              {robots.map((robot) => <option key={robot.id} value={robot.id}>{robot.asset_code} · {robot.serial}</option>)}
            </select>
          </label>
          <label>Lý do bảo trì
            <input value={maintenanceReason} onChange={(event) => setMaintenanceReason(event.target.value)} required />
          </label>
          <button disabled={busy || !placements.some((placement) => placement.robot_id === robotId && !placement.removed_at)}>Tạo hồ sơ bảo trì</button>
        </form>}
        {maintenance.length ? <ul>{maintenance.map((row) => (
          <li key={row.id}>
            {robotLabel(robots, placements.find((placement) => placement.id === row.placement_id)?.robot_id ?? null)} · {row.reason} · {stateLabel(row.state)}
            {row.test_result ? ` · chạy thử: ${stateLabel(row.test_result)}` : ""}
            {canMaintainRobot && row.state === "open" && <span>
              <label htmlFor={`maintenance-test-${row.id}`}>Kết quả chạy thử</label>
              <select
                id={`maintenance-test-${row.id}`}
                aria-label={`Kết quả chạy thử ${row.id}`}
                value={maintenanceTestResults[row.id] ?? "pass"}
                onChange={(event) => setMaintenanceTestResults((previous) => ({ ...previous, [row.id]: event.target.value }))}
              >
                <option value="pass">Đạt</option>
                <option value="fail">Không đạt</option>
              </select>
              <button type="button" disabled={busy} onClick={() => void testMaintenance(row)}>Ghi chạy thử</button>
            </span>}
            {canAssign && row.state === "tested" && row.test_result === "pass" && !isCurrentUserEmployee(row.technician_id) && <button type="button" disabled={busy} onClick={() => void acceptMaintenance(row)}>Nghiệm thu bảo trì</button>}
            {canAssign && row.state === "tested" && row.test_result === "pass" && isCurrentUserEmployee(row.technician_id) && <span>Người chạy thử không thể tự nghiệm thu.</span>}
          </li>
        ))}</ul> : <p>Chưa có hồ sơ bảo trì.</p>}
      </section>}
    </main>
  );
}

function employeeLabel(employees: Employee[], id: string): string {
  const employee = employees.find((row) => row.id === id);
  return employee ? `${employee.code} · ${employee.name}` : id;
}

function deviceLabel(devices: Device[], id: string): string {
  const device = devices.find((row) => row.id === id);
  return device ? `${device.serial} · ${device.kind} · ${stateLabel(device.state)}` : `Thiết bị · ${id}`;
}

function shiftLabel(shift: Shift | undefined): string {
  if (!shift) return "ca không còn trong danh sách";
  return `${new Date(shift.start_at).toLocaleString("vi-VN")} – ${new Date(shift.end_at).toLocaleString("vi-VN")}`;
}

function robotLabel(robots: Robot[], id: string | null): string {
  if (!id) return "người thực hiện";
  const robot = robots.find((row) => row.id === id);
  return robot ? `${robot.asset_code} · ${robot.serial}` : id;
}
