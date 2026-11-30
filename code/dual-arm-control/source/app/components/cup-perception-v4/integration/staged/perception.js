const byId = id => document.getElementById(id);
const image = byId('perception-image');
const reasons = {
  insufficient_feature_matches: '特征匹配不足',
  no_geometric_consensus: '几何匹配未通过',
  weak_geometric_consensus: '几何匹配不足',
  viewpoint_outside_validated_range: '当前视角超出已验证范围',
  object_out_of_frame: '目标超出画面',
  matches_too_localized: '匹配点分布不足',
  appearance_or_geometry_mismatch: '外观或几何未通过验证',
  cup_displaced_relative_to_dispenser: '杯子与杯筒相对位置改变',
  lower_rim_occluded_or_changed: '杯底边缘遮挡或外观改变',
  wrong_camera_serial: '相机身份与参考图不同',
  unexpected_image_resolution: '图像分辨率与参考图不同',
  confirmed_cup_patch_missing_or_changed: '红框杯子区域未匹配，可能缺失或被遮挡',
  confirmed_cup_edge_mismatch: '杯子边缘未通过验证',
  confirmed_cup_rim_missing_or_occluded: '杯底缺失或被遮挡',
  dispenser_not_localized: '杯筒上下文未定位',
  cup_reference_rejected_by_user: '杯子参考已作废',
  cup_reference_identity_not_confirmed: '杯子目标尚未确认',
  cup_reference_review_image_mismatch: '杯子参考图与确认记录不同',
  cup_reference_review_region_mismatch: '杯子区域与用户确认记录不同'
};
let expiresAt = 0, generation = 0, lastFrameKey = null, lastFrameDeadline = 0;

function clear(reason) {
  generation++;
  expiresAt = 0;
  image.classList.add('hidden');
  image.removeAttribute('src');
  byId('perception-overlay').textContent = reason;
  byId('perception-overlay').classList.remove('hidden');
  byId('perception-badge').textContent = '暂无新鲜结果';
  byId('perception-badge').className = 'pill warning';
  for (const key of ['coarse', 'dispenser', 'cup', 'point']) byId(`perception-${key}`).textContent = '—';
  byId('perception-reason').textContent = reason;
  byId('perception-meta').textContent = '识别恢复后自动更新';
  window.dispatchEvent(new CustomEvent('cup-perception', {detail: {available: false, reason}}));
}

function objectText(object) {
  return object?.detected ? '已验证' : reasons[object?.reason] || '未通过验证';
}

async function poll() {
  try {
    const response = await fetch('/cup-perception-v4-state.json', {cache: 'no-store', signal: AbortSignal.timeout(2200)});
    if (!response.ok) throw new Error('识别服务连接中断');
    const data = await response.json();
    if (!data.available) { clear(data.reason || '识别等待中'); return; }
    // Static publication must NOT reuse its saved age_s indefinitely. The HTTP
    // Date comes from the VM, avoiding dependence on the viewer computer clock.
    // Its one-second rounding is accounted for conservatively.
    const serverTime = Date.parse(response.headers.get('Date')) / 1000;
    const sourceTime = data.observed_at_unix;
    if (data.algorithm_version !== 'v4-user-confirmed' || !Number.isFinite(serverTime)
        || !Number.isFinite(sourceTime) || sourceTime > serverTime+1
        || !Number.isInteger(data.source_frame_id) || data.source_frame_id <= 0
        || data.source_camera_serial !== 'CP2L863000KV' || typeof data.run_id !== 'string') {
      clear('识别来源或时间信息无效'); return;
    }
    data.age_s = Math.max(0, serverTime+1-sourceTime);
    if (data.age_s >= 3 || !data.image_jpeg_base64) {
      clear('识别结果过期，等待新帧'); return;
    }
    const current = ++generation;
    const frameKey = `${data.run_id}:${data.source_camera_serial}:${data.source_frame_id}`;
    let deadline = performance.now() + Math.max(0, 3-data.age_s)*1000;
    if (frameKey === lastFrameKey) deadline = Math.min(deadline, lastFrameDeadline);
    lastFrameKey = frameKey;
    lastFrameDeadline = deadline;
    if (performance.now() >= deadline) { clear('源帧未更新，不显示旧候选点'); return; }
    const next = new Image();
    next.src = `data:image/jpeg;base64,${data.image_jpeg_base64}`;
    await next.decode();
    if (current !== generation || performance.now() >= deadline) return;
    expiresAt = deadline;
    window.dispatchEvent(new CustomEvent('cup-perception', {detail: {...data, age_s: 3-Math.max(0, deadline-performance.now())/1000}}));
    image.src = next.src;
    image.classList.remove('hidden');
    byId('perception-overlay').classList.add('hidden');
    const v2 = data.result || {}, objects = v2.objects || {};
    byId('perception-coarse').textContent = 'v4 · 用户红框目标';
    byId('perception-dispenser').textContent = objectText(objects.dispenser);
    byId('perception-cup').textContent = objectText(objects.exposed_cup);
    const point = v2.visible_lower_rim_uv;
    byId('perception-point').textContent = v2.candidate_valid_2d && Array.isArray(point)
      ? `(${point.map(v => v.toFixed(1)).join(', ')}) · ${v2.stable_2d ? '连续帧稳定' : '待稳定'}` : '未生成';
    const badge = byId('perception-badge');
    badge.textContent = v2.stable_2d ? '二维候选点稳定'
      : v2.candidate_valid_2d ? '候选点待稳定' : '未确认杯子 · 不输出坐标';
    badge.className = `pill ${v2.stable_2d ? 'good' : 'warning'}`;
    const specific = [...(v2.reasons || []), objects.exposed_cup?.reason, objects.dispenser?.reason]
      .map(key => reasons[key]).filter(Boolean);
    byId('perception-reason').textContent = v2.stable_2d
      ? '连续新帧中的候选点稳定；稳定性不代表绝对定位精度。'
      : specific.length ? specific.join('；') : v2.candidate_valid_2d
        ? '等待连续三个新帧通过稳定性检查。'
        : '杯筒、露出杯子和可见底边需同时通过验证，才显示候选点。';
    byId('perception-meta').textContent = `${data.source_camera_serial} · 帧 ${data.source_frame_id} · 帧龄 ${data.age_s.toFixed(2)} s · 处理 ${data.processing_ms} ms`;
  } catch (error) {
    clear('识别连接中断或画面不可用，等待恢复');
  } finally {
    setTimeout(poll, 1000);
  }
}

setInterval(() => {
  if (expiresAt && performance.now() > expiresAt) clear('识别画面已过期，不显示旧候选点');
}, 250);
poll();
