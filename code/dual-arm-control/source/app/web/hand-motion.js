// Pure preview planner. No transport, device access, or control commands.
const ORDER = ['thumb_flex', 'thumb_abd', 'index', 'middle', 'ring', 'pinky'];
function requireCondition(ok, message) { if (!ok) throw new Error(message); }
function vector(raw, holds = false) {
  requireCondition(Array.isArray(raw) && raw.length === 6, '必须提供六个原始位置');
  raw.forEach(v => requireCondition((holds && v === null) || (Number.isInteger(v) && v >= 0 && v <= 255), '原始位置必须是 0–255 整数'));
}
function target(raw, limits) {
  vector(raw, true);
  requireCondition(raw[1] === null, '本版侧摆必须保持起点值');
  raw.forEach((v, i) => requireCondition(i === 1 || (v !== null && v >= limits.target_min && v <= limits.target_max), '目标超出本版预设范围'));
}
export function validateCatalog(c) {
  requireCondition(c && typeof c === 'object', '姿势库必须是对象');
  requireCondition(c.schema_version === 1 && c.model === 'O6' && c.mode === 'preview_only' && c.hardware_verified === false, '仅支持未实机验证的 O6 预览库');
  requireCondition(JSON.stringify(c.finger_order) === JSON.stringify(ORDER), '通道顺序不匹配');
  requireCondition(Array.isArray(c.finger_labels) && c.finger_labels.length === 6, '缺少通道名称');
  const l = c.limits;
  requireCondition(l && Number.isInteger(l.target_min) && Number.isInteger(l.target_max) && l.target_min >= 135 && l.target_max <= 245 && l.target_min <= l.target_max, '目标边界无效');
  for (const [k, max] of Object.entries({max_rate_raw_s:20, max_accel_raw_s2:30, min_transition_s:60})) {
    requireCondition(Number.isFinite(l[k]) && l[k] > 0 && l[k] <= max, `轨迹参数无效：${k}`);
  }
  vector(c.demo_start_raw);
  requireCondition(Array.isArray(c.poses) && c.poses.length > 0 && Array.isArray(c.actions) && c.actions.length > 0, '姿势或动作为空');
  const ids = new Set();
  for (const p of c.poses) {
    requireCondition(typeof p.id === 'string' && /^[a-z][a-z0-9_]*$/.test(p.id) && !ids.has(p.id), '姿势 ID 无效或重复');
    ids.add(p.id); target(p.raw, l);
  }
  const actionIds = new Set();
  for (const a of c.actions) {
    requireCondition(typeof a.id === 'string' && /^[a-z][a-z0-9_]*$/.test(a.id) && !actionIds.has(a.id), '动作 ID 无效或重复');
    actionIds.add(a.id);
    requireCondition(Array.isArray(a.steps) && a.steps.length > 0 && a.steps.length <= 30, '动作必须是有限序列');
    for (const s of a.steps) {
      requireCondition(Number.isFinite(s.hold_s) && s.hold_s >= 0 && s.hold_s <= 10, '停留时间无效');
      requireCondition((s.pose !== undefined) !== (s.raw !== undefined), '阶段必须且只能选择姿势或直接目标');
      if (s.pose !== undefined) requireCondition(ids.has(s.pose), '未知阶段姿势');
      else target(s.raw, l);
    }
  }
  return c;
}
export function buildPlan(c, kind, id, startRaw) {
  validateCatalog(c); vector(startRaw);
  requireCondition(kind === 'pose' || kind === 'action', '未知预览类型');
  const item = (kind === 'pose' ? c.poses : c.actions).find(x => x.id === id);
  requireCondition(item, `未知预览：${id}`);
  const steps = kind === 'pose' ? [{pose:id, hold_s:1}] : item.steps;
  let from = [...startRaw], cursor = 0;
  const segments = steps.map((step, index) => {
    const pose = step.pose ? c.poses.find(p => p.id === step.pose) : step;
    const to = pose.raw.map((v, i) => v === null ? startRaw[i] : v);
    const delta = Math.max(...to.map((v, i) => Math.abs(v - from[i])));
    // Cubic smoothstep has peak speed 1.5*d/T and peak acceleration 6*d/T².
    const duration = Math.max(c.limits.min_transition_s, 1.5 * delta / c.limits.max_rate_raw_s, Math.sqrt(6 * delta / c.limits.max_accel_raw_s2));
    const segment = {index, name:pose.name, from, to, start_s:cursor, move_s:duration, hold_s:step.hold_s, end_s:cursor + duration + step.hold_s};
    cursor = segment.end_s; from = [...to]; return segment;
  });
  requireCondition(Number.isFinite(cursor) && cursor <= 600, '预览总时长必须不超过 600 秒');
  return {schema_version:1, mode:'preview_only', hardware_verified:false, units:'raw_0_255', interpolation:'cubic_smoothstep', finger_order:[...c.finger_order], limits:{...c.limits}, id, kind, name:item.name, start_raw:[...startRaw], total_s:cursor, segments};
}
export function samplePlan(plan, seconds) {
  requireCondition(Number.isFinite(seconds), '预览时间无效');
  const t = Math.max(0, Math.min(plan.total_s, seconds));
  const s = plan.segments.find(s => t < s.end_s) || plan.segments.at(-1);
  const u = Math.max(0, Math.min(1, (t - s.start_s) / s.move_s));
  const eased = u * u * (3 - 2 * u);
  return {raw:s.from.map((v, i) => v + (s.to[i] - v) * eased), segment:s.index, name:s.name, holding:t >= s.start_s + s.move_s, done:t >= plan.total_s};
}
