import { useEffect, useState, type FormEvent } from "react";

import { api } from "../api";
import { useAuth } from "../auth";

type Employee = { id: string; code: string; name: string; skills: string[]; state: string };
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

export default function Resources() {
  const { role } = useAuth();
  const canAssign = role === "QL";
  const canRecordRun = role === "VH";
  const canViewAssignments = canAssign || role === "VH" || role === "GS";
  const canViewRuns = canRecordRun || role === "GS";
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [robots, setRobots] = useState<Robot[]>([]);
  const [placements, setPlacements] = useState<Placement[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [employeeId, setEmployeeId] = useState("");
  const [robotId, setRobotId] = useState("");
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
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function reload() {
    setLoading(true);
    try {
      const [employeeRows, robotRows, placementRows, shiftRows] = await Promise.all([
        api<Employee[]>("/resources/employees"),
        api<Robot[]>("/resources/robots"),
        api<Placement[]>("/resources/placements"),
        api<Shift[]>("/resources/shifts"),
      ]);
      setEmployees(employeeRows);
      setRobots(robotRows);
      setPlacements(placementRows);
      setShifts(shiftRows);
      if (!employeeId && employeeRows.length) setEmployeeId(employeeRows[0].id);
      if (!robotId && robotRows.length) setRobotId(robotRows[0].id);
      if (!shiftId && shiftRows.length) setShiftId(shiftRows[0].id);
      if (!placementId && placementRows.length) setPlacementId(placementRows.find((row) => !row.removed_at)?.id ?? placementRows[0].id);
      const [assignmentRows, runRows] = await Promise.all([
        canViewAssignments ? api<Assignment[]>("/resources/assignments") : Promise.resolve([]),
        canViewRuns ? api<Run[]>("/resources/runs") : Promise.resolve([]),
      ]);
      setAssignments(assignmentRows);
      setRuns(runRows);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được dữ liệu nguồn lực.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void reload();
    // Load once for the authenticated role; mutations refresh this view explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
      setError(err instanceof Error ? err.message : "Không tạo được phân công.");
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
        ? `Đã ghi lượt ${created.external_run}; đang chờ đối chiếu.`
        : `Đã ghi lượt ${created.external_run}.`);
      setExternalRun("");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không ghi được lượt chạy.");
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
          <li key={employee.id}>{employee.code} · {employee.name} · {employee.state}</li>
        ))}</ul> : <p>Chưa có nhân viên trong phạm vi được cấp.</p>}
        <h3>Robot</h3>
        {robots.length ? <ul>{robots.map((robot) => (
          <li key={robot.id}>{robot.asset_code} · {robot.serial} · {robot.state}</li>
        ))}</ul> : <p>Chưa có robot tại cơ sở.</p>}
      </section>

      {canAssign && <section aria-labelledby="assignment-heading">
        <h2 id="assignment-heading">Phân công người và máy</h2>
        <form onSubmit={submitAssignment}>
          <label>Phần việc ID
            <input value={itemId} onChange={(event) => setItemId(event.target.value)} required />
          </label>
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
        </form>
        <h3>Phân công hiện tại</h3>
        {assignments.length ? <ul>{assignments.map((assignment) => (
          <li key={assignment.id}>{assignment.item_id} · {assignment.employee_id} · {assignment.robot_id ?? "người thực hiện"} · {assignment.state}</li>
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
          <label>Mã lượt
            <input value={externalRun} onChange={(event) => setExternalRun(event.target.value)} required />
          </label>
          <label>Phân công (không bắt buộc)
            <select aria-label="Phân công (không bắt buộc)" value={runAssignmentId} onChange={(event) => setRunAssignmentId(event.target.value)}>
              <option value="">Chờ đối chiếu</option>
              {assignments.map((assignment) => <option key={assignment.id} value={assignment.id}>{assignment.item_id}</option>)}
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
          <li key={run.id}>{run.external_run} · {run.status} · {run.area_m2 ?? "chưa có diện tích"} m²
            {run.needs_reconciliation ? " · chờ đối chiếu" : ""}
            {run.obligation_recorded ? " · đã ghi nhận nghĩa vụ" : ""}
          </li>
        ))}</ul>
        {!runs.length && <p>Chưa có lượt chạy.</p>}
      </section>}
    </main>
  );
}
