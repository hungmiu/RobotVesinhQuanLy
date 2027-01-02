import { useEffect, useState, type FormEvent } from "react";

import { api, apiErrorMessage, ApiError } from "../api";
import { useAuth } from "../auth";

type Employee = { id: string; code: string; name: string; skills: string[]; state: string };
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
};

function stateLabel(state: string): string {
  return STATE_LABELS[state.toLowerCase()] ?? state;
}

function resourceErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.status === 409) {
    return "Dữ liệu đang xung đột hoặc đã thay đổi. Hãy tải lại danh sách rồi thử lại.";
  }
  return apiErrorMessage(error, fallback);
}

export default function Resources() {
  const { can } = useAuth();
  const canCatalog = can("02.catalog");
  const canAssign = can("02.assign");
  const canRecordRun = can("02.record_run");
  const canReadEmployees = ["02.catalog", "02.assign", "02.record_run", "02.accept_part", "02.view_runs", "02.maintain_robot"]
    .some((permission) => can(permission));
  const canReadResourceLists = ["02.catalog", "02.assign", "02.record_run", "02.view_runs", "02.maintain_robot"]
    .some((permission) => can(permission));
  const canViewAssignments = ["02.assign", "02.record_run", "02.view_runs"].some((permission) => can(permission));
  const canViewRuns = canRecordRun || can("02.view_runs");
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [models, setModels] = useState<RobotModel[]>([]);
  const [robots, setRobots] = useState<Robot[]>([]);
  const [placements, setPlacements] = useState<Placement[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [employeeId, setEmployeeId] = useState("");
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
      const [employeeRows, modelRows, robotRows, placementRows, shiftRows] = await Promise.all([
        canReadEmployees ? api<Employee[]>("/resources/employees") : Promise.resolve([]),
        canReadResourceLists ? api<RobotModel[]>("/resources/models") : Promise.resolve([]),
        canReadResourceLists ? api<Robot[]>("/resources/robots") : Promise.resolve([]),
        canReadResourceLists ? api<Placement[]>("/resources/placements") : Promise.resolve([]),
        canReadResourceLists ? api<Shift[]>("/resources/shifts") : Promise.resolve([]),
      ]);
      setEmployees(employeeRows);
      setModels(modelRows);
      setRobots(robotRows);
      setPlacements(placementRows);
      setShifts(shiftRows);
      if (!employeeId && employeeRows.length) setEmployeeId(employeeRows[0].id);
      if (!robotId && robotRows.length) setRobotId(robotRows[0].id);
      if (!modelId && modelRows.length) setModelId(modelRows[0].id);
      if (!shiftId && shiftRows.length) setShiftId(shiftRows[0].id);
      if (!placementId && placementRows.length) setPlacementId(placementRows.find((row) => !row.removed_at)?.id ?? "");
      const [assignmentRows, runRows] = await Promise.all([
        canViewAssignments ? api<Assignment[]>("/resources/assignments") : Promise.resolve([]),
        canViewRuns ? api<Run[]>("/resources/runs") : Promise.resolve([]),
      ]);
      setAssignments(assignmentRows);
      setRuns(runRows);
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
      setError(resourceErrorMessage(err, "Không tải được dữ liệu nguồn lực."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void reload();
    // Load once for the authenticated permissions; mutations refresh this view explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
      setError(resourceErrorMessage(err, "Không thêm được nhân viên."));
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
      setError(resourceErrorMessage(err, "Không thêm được mẫu robot."));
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
      setError(resourceErrorMessage(err, "Không thêm được robot."));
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
      setError(resourceErrorMessage(err, "Không đặt được robot."));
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
      setError(resourceErrorMessage(err, "Không rút được robot."));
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
      setError(resourceErrorMessage(err, "Không tạo được phân công."));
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
      setError(resourceErrorMessage(err, "Không đổi được người phụ trách."));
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
      setError(resourceErrorMessage(err, "Không ghi được lượt chạy."));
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
      setError(resourceErrorMessage(err, "Không đối soát được lượt chạy."));
    } finally {
      setBusy(false);
    }
  }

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
    </main>
  );
}

function employeeLabel(employees: Employee[], id: string): string {
  const employee = employees.find((row) => row.id === id);
  return employee ? `${employee.code} · ${employee.name}` : id;
}

function robotLabel(robots: Robot[], id: string | null): string {
  if (!id) return "người thực hiện";
  const robot = robots.find((row) => row.id === id);
  return robot ? `${robot.asset_code} · ${robot.serial}` : id;
}
