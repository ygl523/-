const byId = id => document.getElementById(id);
const image = byId('perception-image');
const algorithms = {
  'v7-direct-exposed-cup-yolo11n-20261008': 'v7',
  'v9-supplement-direct-exposed-cup-20261009': 'v9'
};
const reasons = {
  no_exposed_cup_detected: '未检出露出的待取杯子',
  multiple_cup_candidates: '存在多个杯子候选，显示各检测框',
  invalid_bgr_uint8_image: '输入图像无效',
  station_not_verified: '工位特征未匹配',
  station_or_actual_cup_not_verified: '工位或露出杯子未匹配',
  cup_patch_or_rim_not_verified: '杯子局部或下沿未匹配',
  cup_out_of_frame: '杯子超出画面',
  unexpected_image_format: '图像格式或尺寸不匹配',
  references_disagree_on_cup_location: '多个参考图对杯子位置的判断不一致',
  insufficient_feature_matches: '特征匹配不足',
  no_geometric_consensus: '几何匹配未通过',
  weak_geometric_consensus: '几何匹配不足',
  viewpoint_outside_validated_range: '当前视角超出已验证范围',
  object_out_of_frame: '目标超出画面',
  matches_too_localized: '匹配点分布不足',
  appearance_or_geometry_mismatch: '外观或几何未通过验证',
  cup_displaced_relative_to_dispenser: '杯子与杯筒相对位置改变',
  lower_rim_occluded_or_changed: '杯底边缘遮挡或外观改变',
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
  // Expiring the displayed frame must not cancel a different, fresh frame
  // being decoded. Each incoming image already checks its own deadline.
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
    const response = await fetch('/cup-perception-v7-state.json', {cache: 'no-store', signal: AbortSignal.timeout(2200)});
    if (!response.ok) throw new Error('识别服务连接中断');
    const data = await response.json();
    if (!data.available) { clear(data.reason || '识别等待中'); return; }
    // Static publication must NOT reuse its saved age_s indefinitely. The HTTP
    // Date comes from the local server, independent of the viewer clock.
    // Its one-second rounding is accounted for conservatively.
    const serverTime = Date.parse(response.headers.get('Date')) / 1000;
    const sourceTime = data.observed_at_unix;
    if (!Object.hasOwn(algorithms, data.algorithm_version) || !Number.isFinite(serverTime)
        || !Number.isFinite(sourceTime) || sourceTime > serverTime+1
        || !Number.isInteger(data.source_frame_id) || data.source_frame_id <= 0
        || typeof data.run_id !== 'string') {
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
    const result = data.result || {}, objects = result.objects || {};
    byId('perception-coarse').textContent = `${algorithms[data.algorithm_version]} · YOLO11n 直接检测`;
    byId('perception-dispenser').textContent = Array.isArray(result.cup_bbox_xyxy_px)
      ? result.cup_bbox_xyxy_px.map(v => v.toFixed(1)).join(' / ') : '未生成唯一检测框';
    byId('perception-cup').textContent = objects.exposed_cup?.detected
      ? `${(objects.exposed_cup.confidence*100).toFixed(1)}%` : '未检出唯一杯子';
    const point = result.cup_center_uv;
    byId('perception-point').textContent = result.candidate_valid_2d && Array.isArray(point)
      ? `(${point.map(v => v.toFixed(1)).join(', ')}) · ${result.stable_2d ? '连续帧稳定' : '待稳定'}` : '未生成';
    const badge = byId('perception-badge');
    badge.textContent = result.stable_2d ? '二维候选点稳定'
      : result.candidate_valid_2d ? '候选点待稳定' : '未确认杯子 · 不输出坐标';
    badge.className = `pill ${result.stable_2d ? 'good' : 'warning'}`;
    const specific = [...(result.reasons || []), objects.exposed_cup?.reason, objects.station?.reason]
      .map(key => reasons[key]).filter(Boolean);
    byId('perception-reason').textContent = result.stable_2d
      ? '连续新帧中的检测框中心稳定；当前输出为二维框中心。'
      : specific.length ? specific.join('；') : result.candidate_valid_2d
        ? '等待连续三个新帧通过稳定性检查。'
        : '等待 YOLO 检出唯一露出的待取杯子。';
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
