const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const clone = value => structuredClone(value);
const active = new Set(['perceiving','planning','running','paused']);
const statuses = {idle:'等待配置',perceiving:'感知中',planning:'解算中',running:'执行中',paused:'已暂停',stopped:'已停止',failed:'执行中止',completed:'已完成'};
function feedbackNote(p){const s=p?.feedback;if(!s)return '';const joint=(s.limiting_joint||'').replace(/^arm_(left|right)_/,'').replace(/_Joint$/,'');return s.waiting?` · 等待 ${joint} 跟随 · 误差 ${s.max_tracking_error_deg.toFixed(2)}°`:s.rate<.999?` · 反馈限速 ${(s.rate*100).toFixed(0)}%${joint?' · '+joint:''}`:'';}
const keyNames = {on_table:'① 上桌位',button_approach:'② 按钮靠近位',button_press:'③ 按钮按压位',button_retreat:'④ 按钮退让位',label_pickup:'⑤ 取标位',label_clearance:'⑥ 标签脱离位',label_apply:'⑦ 贴签位',label_smooth:'⑧ 贴签退让位'};
const legNames = {to_table:'01 · 初始 → 上桌',to_button:'02 · 上桌 → 靠近按钮',press:'03 · 靠近 → 按压',retreat:'04 · 按压 → 退让',to_label:'05 · 退让 → 取标',clearance:'06 · 取标 → 脱离',to_cup:'07 · 脱离 → 贴签',after_apply:'08 · 贴签 → 退让',return:'09 · 退让 → 初始'};
let state, draft, dirty = false, csrf, pending = false, lastEditorConfig, editorVersion = 0;
const teachContext = new URLSearchParams(typeof location==='undefined'?'':location.search);
let teachContextApplied=false;
let replaySelectionKey='';
function renderReplaySelection(s){
  const select=$('#replay-recording');if(!select||!s.replay_selection)return;
  const c=s.replay_selection,key=JSON.stringify([c,s.replay_library]);
  const blocked=pending||active.has(s.run.status)||s.worker_active;
  if(key!==replaySelectionKey&&!pending){
    select.innerHTML='<option value="">请选择完整示范</option>'+(s.replay_library||[]).filter(r=>r.frame_count>=2&&r.status!=='recording').map(r=>`<option value="${r.id}">${esc(r.name)} · ${r.duration_s.toFixed(1)}s</option>`).join('');
    select.value=c.recording_id||'';$('#replay-rate').value=c.rate;$('#replay-repeat').value=c.repeat_count;$('#replay-speed').value=c.speed_percent;replaySelectionKey=key;
  }
  for(const id of ['replay-recording','replay-rate','replay-repeat','replay-speed','choose-planned','choose-replay'])$('#'+id).disabled=blocked;
  $('#execution-mode-note').textContent=c.mode==='replay'?'当前：C类双臂连续示范回放；使用所选示范及独立手动作':'当前：B类视觉与运动规划';
  const eyebrow=document.querySelector('.page-heading .eyebrow');
  if(eyebrow)eyebrow.textContent=c.mode==='replay'?'TASK 03 · C · BIMANUAL REPLAY':'TASK 03 · B · RIGHT ARM + HAND';
}

async function api(path, payload, refreshSession=true) {
  if (payload !== undefined && !csrf) csrf = (await api('/api/session')).csrf;
  if(payload!==undefined && ['capture','reteach-pose','insert-pose','delete-poses','import-poses','capture-printer-reference'].includes(path.split('/').at(-1)))payload={...payload,expected_revision:JSON.parse(lastEditorConfig).revision};
  const response = await fetch('/api/task3'+path.slice(4), payload === undefined ? {cache:'no-store'} : {
    method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload)
  });
  const data = await response.json();
  if (!response.ok) {
    if(response.status===403){
      csrf=undefined;
      // A rejected session has not executed the operation. Refresh once;
      // never retry captures after network failures or application errors.
      if(payload!==undefined&&refreshSession)return api(path,payload,false);
    }
    throw Error(data.error || '请求失败');
  }
  return data;
}
function error(message) { $('#error').textContent = message; $('#error').hidden = !message; }
function markDirty() {
  dirty = true;
  $('#dirty').textContent = '有未保存修改'; $('#dirty').className = 'badge warn';
  updateControls();
}
function adopt(config) {
  editorVersion++;
  draft = clone(config); dirty = false; lastEditorConfig = JSON.stringify(config);
  $('#dirty').textContent = '已保存'; $('#dirty').className = 'badge';
  renderEditor(); updateControls();
}
function options(items, selected, empty='未配置') {
  return `<option value="">${esc(empty)}</option>` + Object.entries(items).map(([id,item]) => `<option value="${esc(id)}" ${selected===id?'selected':''}>${esc(item.name)}</option>`).join('');
}
function pathAttr(path) { return `data-path="${esc(JSON.stringify(path))}"`; }
function field(label, path, value, type='number', scale=1, extra='') {
  const display = value === null ? '' : Array.isArray(value) ? value.map(x=>Number((x*scale).toFixed(4))).join(' / ') : value*scale;
  return `<label ${extra}>${esc(label)}<input type="${type==='vector'?'text':type}" ${pathAttr(path)} data-type="${type}" data-scale="${scale}" value="${esc(display)}" ${type==='number'?'step="any"':''}></label>`;
}
function select(label, path, items, selected, empty) {
  return `<label>${esc(label)}<select ${pathAttr(path)} data-type="select">${options(items,selected,empty)}</select></label>`;
}
function vectorValues(value, scale) {
  const parts = value.trim().split(/[\s,，/]+/).filter(Boolean);
  return parts.length ? parts.map(x=>Number(x)/scale) : null;
}
function updatePath(input) {
  const path = JSON.parse(input.dataset.path);
  let obj = draft; for (const key of path.slice(0,-1)) obj = obj[key];
  let value;
  if (input.dataset.type === 'boolean') value = input.checked;
  else if (input.dataset.type === 'vector') value = vectorValues(input.value,Number(input.dataset.scale));
  else if (input.dataset.type === 'number') value = input.value.trim()==='' ? null : Number(input.value)/Number(input.dataset.scale);
  else value = input.value || null;
  obj[path.at(-1)] = value; markDirty();
}
function adjustmentEditor(key, point) {
  const path=['keypoints',key];
  const axes=(label,property,names,scale,unit)=>`<div class="adjustment-group"><span>${label}</span><div class="adjustment-axes">${names.map((axis,i)=>field(`${axis} · ${unit}`,[...path,property,i],point[property][i],'number',scale)).join('')}</div></div>`;
  return `<section class="pose-adjustment" aria-label="${esc(keyNames[key])}位姿微调"><div class="adjustment-heading"><h5>位姿微调量</h5><button type="button" data-reset-adjustment="${key}">微调归零</button></div>${axes('目标偏移 X / Y / Z · mm','offset_m',['X','Y','Z'],1000,'mm')}${axes('姿态微调 R / P / Y · °','orientation_offset_deg',['R','P','Y'],1,'°')}<label class="adjustment-toggle"><input type="checkbox" ${pathAttr([...path,'apply_adjustment_in_reference'])} data-type="boolean" ${point.apply_adjustment_in_reference?'checked':''}><span>固定参考轨迹模式下也生效</span></label><p class="footnote">平移沿肩心坐标系 XYZ；姿态相对参考末端旋转 R/P/Y。感知主流程始终应用微调；勾选后参考保底也应用，未勾选时保底使用原始录制角度。归零后需保存。</p></section>`;
}
function manualControls(location, row, intermediate=false) {
  const data=esc(JSON.stringify(location)),blocked=dirty||pending||Boolean(state&&(active.has(state.run.status)||state.worker_active));
  const axes=intermediate?`<div class="manual-offsets">${['X · mm','Y · mm','Z · mm','R · °','P · °','Y · °'].map((name,i)=>`<label>${name}<input type="number" step="any" value="0" data-manual-axis="${i}"></label>`).join('')}</div>`:'';
  return `<section class="manual-pose" aria-label="单步位姿调试">${axes}<div class="manual-actions"><button type="button" data-manual-kind="arm" data-manual-location="${data}" ${blocked?'disabled':''}>机械臂移动至该位置（带手动偏移量）</button><select data-manual-hand-slot aria-label="单独执行的手姿态"><option value="before_hand">到位前 · ${esc(draft.hand_actions[row.before_hand]?.name||'未配置')}</option><option value="after_hand" ${!row.before_hand&&row.after_hand?'selected':''}>到位后 · ${esc(draft.hand_actions[row.after_hand]?.name||'未配置')}</option></select><button type="button" data-manual-kind="hand" data-manual-location="${data}" ${blocked?'disabled':''}>灵巧手改变到该姿势</button></div><p class="footnote">${intermediate?'XYZ为肩心平移，RPY为参考末端姿态偏移；以上偏移仅用于本次单步调试，重新渲染后归零。':'使用已保存的参考位＋本位六轴微调，不受固定参考轨迹复选框限制。'}先保存编排；臂和手分别执行。可用页面上方停止按钮中止。</p></section>`;
}
async function moveManually(button) {
  if(dirty)throw Error('请先保存编排和关键位微调，再进行单步操作');
  const location=JSON.parse(button.dataset.manualLocation),box=button.closest('.manual-pose'),kind=button.dataset.manualKind;
  const values=[...box.querySelectorAll('[data-manual-axis]')].map(input=>input.value.trim()===''?NaN:Number(input.value));
  if(location.leg&&(values.length!==6||values.some(value=>!Number.isFinite(value))))throw Error('中间位偏移需要六个有限数值');
  await api('/api/manual-move',{kind,location,hand_slot:kind==='hand'?box.querySelector('[data-manual-hand-slot]').value:null,
    offset_m:location.leg?values.slice(0,3).map(value=>value/1000):null,
    orientation_offset_deg:location.leg?values.slice(3):null,expected_config:JSON.parse(lastEditorConfig)});
  renderState(await api('/api/state'));
}
function renderEditor() {
  const poses = draft.poses, hands = draft.hand_actions;
  $('#initial-pose').innerHTML = options(poses,draft.initial_pose);
  $('#pose-count').textContent = `位姿库 ${Object.keys(poses).length} 个右臂位姿 · 原始电机弧度记录`;
  $('#pose-library').innerHTML=Object.entries(poses).map(([id,pose])=>{
    const refs=[];
    if(draft.initial_pose===id)refs.push('初始位');
    for(const [key,point] of Object.entries(draft.keypoints))if(point.reference_pose===id)refs.push(keyNames[key]);
    for(const [leg,rows] of Object.entries(draft.routes))rows.forEach((row,index)=>{if(row.pose_id===id)refs.push(`${legNames[leg]} · ${index+1}`);});
    const angles=Object.values(pose.targets).map(x=>(x*180/Math.PI).toFixed(1)).join(' / ');
    return `<article class="pose-row"><label>位姿名称<input type="text" maxlength="80" ${pathAttr(['poses',id,'name'])} data-type="text" value="${esc(pose.name)}"></label><div class="pose-actions"><button type="button" class="compact" data-reteach-pose="${esc(id)}">用当前右臂重新示教</button><button type="button" class="danger compact" data-delete-pose="${esc(id)}">删除</button></div><small>右臂 R1–R7 · °：${esc(angles)}</small><small>${refs.length?'引用：'+esc(refs.join('；')):'尚未用于初始位、关键位或路线'}</small></article>`;
  }).join('')||'<p class="empty-route">位姿库为空，现场停稳后采集。</p>';
  $('#keypoints').innerHTML = Object.entries(draft.keypoints).map(([key,p]) => {
    const path = ['keypoints',key];
    const source = `<label>目标来源<input readonly value="${esc(key.startsWith('button_')?'右侧按钮 · 三维平移':key==='label_pickup'||key==='label_clearance'?'打印机 · 相对已标定基准':key==='on_table'?'固定上桌参考':'封口杯 · XY平移 / 参考高度')}"></label>`;
    return `<article class="key-card"><div class="key-title"><h4>${keyNames[key]}</h4><div class="key-actions"><button type="button" data-capture="keypoint" data-id="${key}">读取当前右臂为参考</button><button type="button" data-reteach-pose="${esc(p.reference_pose||'')}" ${p.reference_pose?'':'disabled'}>重新示教此参考位</button><button type="button" class="danger" data-delete-pose="${esc(p.reference_pose||'')}" ${p.reference_pose?'':'disabled'}>删除此参考位</button></div></div><div class="key-fields">${select('参考位姿',[...path,'reference_pose'],poses,p.reference_pose)}${source}${select('到关键位前手动作',[...path,'before_hand'],hands,p.before_hand,'不执行')}${select('到位后手动作',[...path,'after_hand'],hands,p.after_hand,'不执行')}</div>${adjustmentEditor(key,p)}${manualControls({key},p)}<p class="footnote">${key.startsWith('button_')?'按钮组先按同一观测修正整体平移，再叠加各位置微调；按压总行程仍受限。':'主流程按参考位叠加观测修正与本位微调；参考保底按勾选设置应用微调。'}</p></article>`;
  }).join('');
  $('#routes').innerHTML = Object.entries(draft.routes).map(([leg,rows]) => `<article class="route-card"><h4 class="route-title">${legNames[leg]}</h4>${rows.length?rows.map((r,i)=>{
    const path=['routes',leg,i];
    return `<div class="route-row-editor"><span class="row-index">${i+1}</span><div class="route-fields"><label class="pose-select">固定中间位<select ${pathAttr([...path,'pose_id'])} data-type="select">${options(poses,r.pose_id)}</select></label>${select('到位前手动作',[...path,'before_hand'],hands,r.before_hand,'不执行')}${select('到位后手动作',[...path,'after_hand'],hands,r.after_hand,'不执行')}${field('到位后停留 · s',[...path,'wait_s'],r.wait_s)}${manualControls({leg,index:i},r,true)}<div class="row-actions"><button type="button" data-row="up" data-leg="${leg}" data-index="${i}" ${i===0?'disabled':''}>↑ 上移</button><button type="button" data-row="down" data-leg="${leg}" data-index="${i}" ${i===rows.length-1?'disabled':''}>↓ 下移</button><button type="button" data-row="remove" data-leg="${leg}" data-index="${i}">删除</button></div></div></div>`;
  }).join(''):'<p class="empty-route">尚未添加中间位。先现场采集，再选择位姿。</p>'}<button type="button" data-row="add" data-leg="${leg}" ${!Object.keys(poses).length?'disabled':''}>＋ 添加中间位</button></article>`).join('');
  $('#hand-actions').innerHTML = Object.entries(hands).map(([id,item]) => `<article class="hand-row"><label>动作名称<input type="text" ${pathAttr(['hand_actions',id,'name'])} data-type="text" maxlength="80" value="${esc(item.name)}"></label>${select('到位条件',['hand_actions',id,'completion'],{target_reached:{name:'目标位置到位'}},item.completion,'请选择')}${field('六通道 raw（0–255）',['hand_actions',id,'raw'],item.raw,'vector',1,'class="raw-field"')}<button type="button" data-capture="hand" data-id="${esc(id)}">读取当前右手姿态</button></article>`).join('');
  const params = [
    ['指尖 TCP X / Y / Z · mm','press_tcp_in_flange_m','vector',1000],
    ['夹取 TCP X / Y / Z · mm','grasp_tcp_in_flange_m','vector',1000],
    ['打印机观测基准 X / Y / Z · mm','printer_reference_base_m','vector',1000],
    ['最大按压行程 · mm','max_press_distance_m','number',1000],
    ['七轴解算偏移上限 · °','joint_max_delta_deg','vector',1],
    ['解算参考区域半径 · mm','max_shift_m','number',1000],
    ['按压保持 · s','press_wait_s','number',1], ['出码等待 · s','print_wait_s','number',1],
    ['稳定感知等待上限 · s','perception_timeout_s','number',1],
    ['机械臂速度 · %','arm_speed_percent','number',1],
    ['机械臂加速度 · %','arm_acceleration_percent','number',1],
    ['右手速度 · %','hand_speed_percent','number',1],
    ['机械臂到位超时 · s','arm_timeout_s','number',1],
    ['右手动作超时 · s','hand_timeout_s','number',1]
  ];
  $('#parameters').innerHTML = params.map(([label,key,type,scale])=>field(label,[key],draft[key],type,scale)).join('');
  renderTeachTools();
  $('#editor').disabled = pending || Boolean(state && (active.has(state.run.status)||state.worker_active));
}
function routeEnds(leg,config=draft){
  const i=Object.keys(legNames).indexOf(leg),keys=Object.keys(keyNames);
  return [i===0?config.initial_pose:config.keypoints[keys[i-1]].reference_pose,
          i===keys.length?config.initial_pose:config.keypoints[keys[i]].reference_pose];
}
function renderTeachTools(){
  let pose=$('#reteach-pose').value,leg=$('#insert-leg').value||'to_table',gap=$('#insert-gap').value||'0';
  if(!teachContextApplied){pose=teachContext.get('teach_pose')||pose;leg=teachContext.get('insert_leg')||leg;gap=teachContext.get('insert_index')||gap;teachContextApplied=true;}
  $('#reteach-pose').innerHTML=options(draft.poses,pose,'请选择要更新的位姿');
  $('#reteach-pose').value=pose in draft.poses?pose:'';
  $('#insert-leg').innerHTML=Object.entries(legNames).map(([id,name])=>`<option value="${id}">${esc(name)}</option>`).join('');
  $('#insert-leg').value=leg in draft.routes?leg:'to_table';leg=$('#insert-leg').value;
  const [start,end]=routeEnds(leg),ids=[start,...draft.routes[leg].map(r=>r.pose_id),end];
  $('#insert-gap').innerHTML=ids.slice(0,-1).map((id,i)=>`<option value="${i}">${i+1}. ${esc(draft.poses[id]?.name||'未选位姿')} → ${esc(draft.poses[ids[i+1]]?.name||'未选位姿')}</option>`).join('');
  $('#insert-gap').value=Number.isInteger(Number(gap))&&Number(gap)>=0&&Number(gap)<ids.length-1?gap:'0';
  const chosen=draft.poses[$('#reteach-pose').value];
  $('#reteach-note').textContent=chosen?`将更新「${chosen.name}」的七轴记录；引用此编号的所有路线和关键位同步使用新姿态。`:'请选择原有位姿。';
  $('#reteach-save').disabled=!chosen;
}
function updateControls() {
  if(!state) return;
  const status=state.run.status, running=active.has(status), worker=state.worker_active;
  $('#start').disabled = pending||dirty||running||worker||!state.readiness.ready;
  $('#pause').disabled = pending||!running||status==='paused';
  $('#resume').disabled = pending||status!=='paused';
  $('#stop').disabled = pending||(!running&&status!=='failed'&&!worker);
  $('#editor').disabled = pending||running||worker;
  for(const button of document.querySelectorAll('[data-manual-kind]'))button.disabled=pending||dirty||running||worker;
  renderReplaySelection(state);
  $('#save-replay-pose').hidden=state.replay_selection?.mode!=='replay'||status!=='paused';
}
function renderState(s) {
  state = s;
  const run=s.run, done=new Set(run.completed), steps=s.steps;
  if (!draft || (!pending && !dirty && JSON.stringify(s.config)!==lastEditorConfig)) adopt(s.config);
  $('#connection').textContent = '任务服务已连接';
  $('#message').textContent = run.message+(dirty?' · 有未保存的编排修改':'');
  $('#run-badge').textContent = statuses[run.status]||run.status;
  $('#run-badge').className = `badge ${run.status==='completed'?'good':run.status==='failed'?'warn':''}`;
  const finish=run.finished_at||(['stopped','failed'].includes(run.status)?run.events.at(-1)?.at:null)||Date.now()/1000;
  const seconds=Math.max(0,Math.floor(run.started_at?finish-run.started_at:0));
  $('#elapsed').textContent = `${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`;
  const replayProgress=run.progress,activeProgress=['running','pausing','paused'].includes(run.status)&&replayProgress&&!done.has(replayProgress.step_id);
  $('#progress').max = Math.max(steps.length,1); $('#progress').value=done.size+(activeProgress?replayProgress.fraction:0);
  $('#progress-count').textContent=`${done.size} / ${steps.length}`;
  $('#progress-label').textContent = (run.step_index>=0?steps[run.step_index]?.name||run.message:'等待启动')+(replayProgress?' · 录制时间 '+replayProgress.source_time_s.toFixed(2)+' / '+replayProgress.source_end_s.toFixed(2)+'s · 名义剩余 '+replayProgress.remaining_s.toFixed(1)+'s':'')+feedbackNote(replayProgress);
  $('#timeline').innerHTML=steps.map((step,i)=>`<li data-number="${i+1}" class="${done.has(step.id)?'done':i===run.step_index?'current':''}">${esc(step.name)}${step.reference_fallback?'<small> · 参考位保底</small>':step.dynamic&&!step.reference_adjustment?'<small> · 感知解算</small>':''}${step.reference_adjustment?'<small> · 参考位微调</small>':''}</li>`).join('');
  $('#ready-badge').textContent=s.readiness.ready?'可以启动':'待配置 / 接入'; $('#ready-badge').className=`badge ${s.readiness.ready?'good':'warn'}`;
  $('#readiness').innerHTML=s.readiness.reasons.length?s.readiness.reasons.map(reason=>`<li>${esc(reason)}</li>`).join(''):s.replay_selection?.mode==='replay'?'<li>C类完整示范与所需实机反馈就绪；双臂按共同时间轴回放</li>':'<li>位姿、手动作与实机反馈就绪；感知或已知局部解算失败时走整组参考状态保底</li>';
  $('#run-id').textContent=run.id?run.id.slice(0,8):'本轮尚未启动';
  $('#events').innerHTML=run.events.length?run.events.slice(-15).reverse().map(e=>`<li><time>${new Date(e.at*1000).toLocaleTimeString('zh-CN')}</time> ${esc(e.message)}</li>`).join(''):'<li>等待任务事件</li>';
  const p=s.perception.printer||{},cup=s.perception.cup||{};
  const fresh=p.available&&p.same_source_frame&&Date.now()/1000-p.observed_at_unix>=0&&Date.now()/1000-p.observed_at_unix<2.5;
  if(fresh&&p.image_jpeg_base64){$('#camera').src='data:image/jpeg;base64,'+p.image_jpeg_base64;$('#camera').hidden=false;$('#camera-note').hidden=true;}
  else clearCamera(p.reason||'打印机 / 按钮识别发布器等待新帧；可采集参考状态并预览保底');
  $('#objects').innerHTML=[['printer','打印机',p,1],['button','两个按钮 → 右侧',p,2],['cup_coverd','封口杯',cup,1]].map(([label,name,envelope,count])=>{
    const obj=envelope.result?.objects?.[label],age=Date.now()/1000-(envelope.observed_at_unix||0);
    const text=!envelope.available||age<0||age>=2.5?'观测不可用':label==='button'&&envelope.right_button?.available?'打印机内双按钮已关联，右侧为目标':obj?.count===count?'候选数量符合，待同帧三维核验':'候选不足或不明确';
    return `<div><small>${esc(label)}</small><strong>${esc(name)}</strong><span class="muted">${text}</span></div>`;
  }).join('');
  const selected=p.right_button,depth=(p.observations?.objects||[]).find(o=>o.label==='button'&&JSON.stringify(o.bbox_xyxy_px)===JSON.stringify(selected?.bbox_xyxy_px));
  const thresholds=p.confidence_thresholds||{};
  $('#model-info').textContent=`${p.model_loaded?'模型已加载':'模型未就绪'} · ${p.algorithm_version||'任务三打印机 / 按钮'}\n阈值：打印机 ${thresholds.label_printer??'—'} / 按钮 ${thresholds.button??'—'} · 全图 + 局部细化\n${fresh&&selected?.available?`右侧按钮原图中心：${selected.center_uv.map(n=>Number(n).toFixed(1)).join(' / ')} px · ${depth?.stable?'三帧稳定深度':'等待有效稳定深度'}`:!fresh?p.reason||'观测不可用或已过期，等待同帧识别':selected?.reason||p.reason||'等待两个可区分的按钮'}${p.observations?.reason?' · 三维：'+p.observations.reason:''}`;
  $('#frame').textContent=`${p.source_camera_serial||'—'} · 来源帧 ${p.source_frame_id??'—'} · 原图未镜像 · 仅解算打印机上的右侧按钮`;
  const arm=s.arm, hand=s.hand;
  $('#arm-badge').textContent=arm?arm.moving?'运动中':arm.all_enabled?'已使能':'待使能':'未连接';
  $('#joints').innerHTML=Array.from({length:7},(_,i)=>{
    const name=`arm_right_R${i+1}_Joint`,j=arm?.joints?.[name];
    const target=j?.target_rad??arm?.motion?.targets?.[name]??arm?.last_move_result?.targets?.[name];
    return `<tr><td>R${i+1}</td><td>${j?.fresh?Number(j.position*180/Math.PI).toFixed(2):'—'}</td><td>${target===undefined?'—':Number(target*180/Math.PI).toFixed(2)}</td></tr>`;
  }).join('');
  $('#hand-badge').textContent=hand?.ready?hand.busy?'动作中':'就绪':'未就绪';
  const handAge=Date.now()/1000-(hand?.sample?.sample_unix||0);
  $('#hand-raw').textContent=handAge>=0&&handAge<=1?hand.sample.position_raw.join(' / '):'等待新鲜反馈';
  updateControls();
}
function clearCamera(reason){$('#camera').hidden=true;$('#camera').src='';$('#camera-note').hidden=false;$('#camera-note').textContent=reason;}
async function poll() {
  const version=editorVersion;
  try { const result=await api('/api/state');if(version===editorVersion)renderState(result); }
  catch(e) { if(version===editorVersion){clearCamera('任务服务连接中断，等待实时识别');$('#connection').textContent='任务服务连接中断'; $('#message').textContent=e.message; state=undefined; $('#editor').disabled=true; for(const id of ['start','pause','resume','stop']) $('#'+id).disabled=true;} }
  setTimeout(poll,1000);
}
async function transaction(work, library=false) {
  if(pending) return; pending=true;editorVersion++; error(''); updateControls();
  try { await work(); } catch(e) { error(e.message);if(library)libraryNotice(e.message,true); }
  finally { pending=false; updateControls(); }
}
function libraryNotice(text, failed=false){for(const id of ['library-notice','teach-notice']){$('#'+id).textContent=text;$('#'+id).className=failed?'footnote warn':'footnote';}}
function clearPoseReferences(config, ids){
  if(ids.includes(config.initial_pose))config.initial_pose=null;
  for(const point of Object.values(config.keypoints))if(ids.includes(point.reference_pose))point.reference_pose=null;
  for(const rows of Object.values(config.routes))for(const row of rows)if(ids.includes(row.pose_id))row.pose_id=null;
}
function mergeLibrary(saved, kind, id){
  if(!dirty){adopt(saved);return;}
  const local=clone(draft), previous=JSON.parse(lastEditorConfig);
  const deleted=Object.keys(previous.poses).filter(key=>!(key in saved.poses));
  for(const key of deleted)delete local.poses[key];
  clearPoseReferences(local,deleted);
  for(const [key,pose] of Object.entries(saved.poses)){
    if(JSON.stringify(pose)!==JSON.stringify(previous.poses[key]))local.poses[key]=kind==='reteach'&&key===id?{...local.poses[key],targets:clone(pose.targets)}:clone(pose);
  }
  if(kind==='initial')local.initial_pose=saved.initial_pose;
  if(kind==='keypoint')local.keypoints[id].reference_pose=saved.keypoints[id].reference_pose;
  if(kind==='hand')local.hand_actions[id].raw=clone(saved.hand_actions[id].raw);
  if(kind==='printer')local.printer_reference_base_m=clone(saved.printer_reference_base_m);
  if(kind==='insert')local.routes[id]=clone(saved.routes[id]);
  local.revision=saved.revision;adopt(saved);draft=local;
  if(JSON.stringify(draft)!==lastEditorConfig)markDirty();
  renderEditor();
}
async function saveDraft() {
  // Reject malformed vectors locally; the API validates ranges and references.
  for(const input of document.querySelectorAll('[data-type="vector"]')) {
    const path=JSON.parse(input.dataset.path); let value=draft; for(const key of path)value=value[key];
    const expected=path.at(-1)==='raw'?6:path.at(-1)==='joint_max_delta_deg'?7:3;
    if(value!==null&&(!Array.isArray(value)||value.length!==expected||value.some(x=>!Number.isFinite(x)))) throw Error(`${input.parentElement.textContent.trim()}需要 ${expected} 个数值`);
  }
  adopt(await api('/api/config',draft));
}
$('#editor').addEventListener('input',e=>{ if(e.target.dataset.path) updatePath(e.target); });
$('#editor').addEventListener('change',e=>{
  if(['reteach-pose','insert-leg'].includes(e.target.id)){if(e.target.id==='insert-leg')$('#insert-gap').value='0';renderTeachTools();}
  if(e.target.id==='initial-pose'){draft.initial_pose=e.target.value||null;markDirty();}
  if(e.target.dataset.path){updatePath(e.target); const path=JSON.parse(e.target.dataset.path); if(path.at(-1)==='source')renderEditor();}
});
$('#editor').addEventListener('click',e=>{
  const b=e.target.closest('button'); if(!b||b.disabled)return;
  if(pending||$('#editor').disabled)return;
  if(b.dataset.manualKind)return transaction(()=>moveManually(b));
  if(b.dataset.resetAdjustment){const p=draft.keypoints[b.dataset.resetAdjustment];p.offset_m=[0,0,0];p.orientation_offset_deg=[0,0,0];markDirty();renderEditor();return;}
  if(b.dataset.reteachPose||b.id==='reteach-save')return transaction(async()=>{
    const id=b.dataset.reteachPose||$('#reteach-pose').value,previous=JSON.parse(lastEditorConfig);
    if(!previous.poses[id])throw Error('请先保存新位姿后再重新示教');
    libraryNotice('正在读取右臂并更新原位姿…');
    const saved=await api('/api/reteach-pose',{pose_id:id,expected_targets:previous.poses[id].targets});
    mergeLibrary(saved,'reteach',id);$('#reteach-pose').value=id;renderTeachTools();
    libraryNotice(`已重新示教并保存：${draft.poses[id].name} · 原编号和所有引用已保留`);
  },true);
  if(b.id==='insert-save')return transaction(async()=>{
    const leg=$('#insert-leg').value,index=Number($('#insert-gap').value),name=$('#insert-name').value.trim(),previous=JSON.parse(lastEditorConfig);
    if(!name)throw Error('请填写新位姿名称');
    if(JSON.stringify(draft.routes[leg])!==JSON.stringify(previous.routes[leg])||JSON.stringify(routeEnds(leg))!==JSON.stringify(routeEnds(leg,previous)))throw Error('该段路线有未保存修改，请先保存编排再插入');
    libraryNotice('正在采集右臂并插入路线…');
    const saved=await api('/api/insert-pose',{leg,index,name,expected_route:previous.routes[leg],expected_endpoints:routeEnds(leg,previous)});
    mergeLibrary(saved,'insert',leg);$('#insert-name').value='';
    libraryNotice(`已采集并插入：${name} · ${legNames[leg]} 第${index+1}个中间位`);
  },true);
  if(b.dataset.capture)return transaction(async()=>{
    const kind=b.dataset.capture,id=b.dataset.id,name=kind==='via'?$('#new-pose-name').value.trim()||'中间位':undefined;
    libraryNotice('正在读取并保存反馈…');
    const saved=await api('/api/capture',{kind,id,name});
    mergeLibrary(saved,kind,id);
    libraryNotice(kind==='hand'?'右手姿态已采集并保存':`已采集并保存${name?'：'+name:''} · 位姿库 ${Object.keys(saved.poses).length} 个`);
    if(kind==='via')$('#new-pose-name').value='';
  },true);
  if(b.dataset.deletePose)return transaction(async()=>{
    const id=b.dataset.deletePose,name=draft.poses[id].name;
    const saved=await api('/api/delete-poses',{pose_ids:[id]});
    mergeLibrary(saved,'delete');
    libraryNotice(`已删除：${name} · 相关引用已清除，路线中的空位需重新选择`);
  },true);
  if(b.dataset.row){
    const rows=draft.routes[b.dataset.leg],i=Number(b.dataset.index);
    if(b.dataset.row==='add')rows.push({pose_id:Object.keys(draft.poses)[0],before_hand:null,after_hand:null,wait_s:0});
    else if(b.dataset.row==='remove')rows.splice(i,1);
    else{const j=i+(b.dataset.row==='up'?-1:1);[rows[i],rows[j]]=[rows[j],rows[i]];}
    markDirty();renderEditor();
  }
});
$('#save').addEventListener('click',()=>transaction(saveDraft));
$('#reload').addEventListener('click',()=>transaction(async()=>{const s=await api('/api/state');state=s;adopt(s.config);}));
$('#import-poses').addEventListener('click',()=>transaction(async()=>{mergeLibrary(await api('/api/import-poses',{}),'import');libraryNotice('右臂采集页位姿已导入并保存');},true));
$('#add-hand').addEventListener('click',()=>{draft.hand_actions['action_'+Date.now()]={name:'新手部动作',raw:null,completion:'target_reached'};markDirty();renderEditor();});
$('#preview').addEventListener('click',()=>transaction(async()=>{
  if(dirty)await saveDraft(); const p=await api('/api/preview',{});
  $('#preview-result').hidden=false;
  $('#preview-result').textContent=(p.issues.length?'待补充：\n'+p.issues.join('\n'):p.execution_mode==='continuous_replay'?'C类双臂连续示范回放预览':p.execution_mode==='reference_only'?'参考状态固定流程预览':'感知与IK预览')+'\n\n'+(p.fallbacks||[]).map(f=>'保底原因：'+f.reason).join('\n')+'\n\n'+p.steps.map((s,i)=>`${i+1}. ${s.name}${s.reference_fallback?' · 参考位保底':''}${s.reference_adjustment?' · 已应用微调':''}`).join('\n')+'\n\n关键位目标：\n'+JSON.stringify(p.solutions,null,2);
}));
$('#capture-printer-reference').addEventListener('click',()=>transaction(async()=>{
  const saved=await api('/api/capture-printer-reference',{});mergeLibrary(saved,'printer');
  draft.printer_reference_base_m=clone(saved.printer_reference_base_m);renderEditor();libraryNotice('打印机观测基准已记录；请确保对应当前示教工位');
},true));
$('#export').addEventListener('click',()=>{
  const blob=new Blob([JSON.stringify(draft,null,2)+'\n'],{type:'application/json'});
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='task3-control.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
for(const id of ['start','pause','resume','stop'])$('#'+id).addEventListener('click',()=>transaction(async()=>{await api('/api/'+id,{});renderState(await api('/api/state'));}));
for(const [id,mode] of [['choose-planned','planned'],['choose-replay','replay']])$('#'+id)?.addEventListener('click',()=>transaction(async()=>{
  if(dirty)throw Error('请先保存或放弃视觉编排草稿，再切换执行模式');
  const c=state.replay_selection;
  await api('/api/replay-config',{expected_revision:c.revision,mode,recording_id:$('#replay-recording').value||null,
    rate:Number($('#replay-rate').value),repeat_count:Number($('#replay-repeat').value),
    speed_percent:Number($('#replay-speed').value),acceleration_percent:Number($('#replay-speed').value)});
  renderState(await api('/api/state'));
}));
setInterval(()=>{
  const p=state?.perception?.printer,age=Date.now()/1000-(p?.observed_at_unix||0);
  if(!p?.available||age<0||age>=2.5)clearCamera('识别画面已过期，等待新帧');
},250);
poll();
