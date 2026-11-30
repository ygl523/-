import {validateCatalog} from './hand-motion.js';
// Draft editing is local. Only an explicit Execute click submits a final target.
const $ = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
const embedded = query.get('embed') === '1';
const handSide = query.get('side') || 'right';
const validSide = ['right','left'].includes(handSide);
const handLabel = handSide === 'left' ? '左手' : '右手';
const handId = handSide === 'left' ? 40 : 39;
const scopedPaths = new Set(['/api/state','/api/claim','/api/move','/api/command','/api/heartbeat','/api/stop']);
const handPath = path => handSide==='left' && scopedPaths.has(path) ? path.replace('/api/','/api/left/') : path;
let hands = {}, availableHands = [];
document.body.classList.toggle('left-hand',handSide==='left');
document.body.classList.toggle('embedded', embedded);
const labels = ['拇指屈伸', '拇指侧摆', '食指', '中指', '无名指', '小指'];
const codes = ['TH / FLEX', 'TH / ABD', 'INDEX', 'MIDDLE', 'RING', 'PINKY'];
const demonstration = [254,255,254,254,254,254];
let csrf = null, token = null, sequence = 0, state = null;
let busy = false, connected = false, lastResponse = -Infinity, hidden = document.hidden, generation = 0;
let draft = [...demonstration], draftEdited = false, initialized = false, scope = 'live', selectedPreset = null;
let animation = null, previewRaw = null;
let displayModel = 'o6';
document.addEventListener('hand-model-selected',event=>{displayModel=event.detail.model;endPreview();render();});
function rememberControl(){try{sessionStorage.setItem('o6-task-'+handSide,JSON.stringify({csrf,token,sequence}));}catch{}}
try{const saved=JSON.parse(sessionStorage.getItem('o6-task-'+handSide));if(saved)({csrf,token,sequence}=saved);}catch{}
let directSpeed = 50;
const rows = [], presets = [], cameraRows = new Map();
async function api(path, payload) {
  if (!validSide && scopedPaths.has(path)) throw Error('控制手选择无效，请重新选择左右手');
  const options = {cache:'no-store', signal:AbortSignal.timeout(1200)};
  if (payload !== undefined) Object.assign(options, {method:'POST', headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf}, body:JSON.stringify(payload)});
  const response = await fetch(handPath(path), options);
  const data = await response.json();
  if (!response.ok) {if (response.status === 403) csrf = null; throw Error(data.error || '实机服务不可用');}
  return data;
}
async function readSelectedState() {
  const value=await api('/api/state');
  if (value.side!==handSide || value.identity?.can_id!==handId) throw Error('反馈设备与所选手不一致，控制已禁用');
  return value;
}
function fresh() {return connected && performance.now() - lastResponse < 1000;}
function setAction(message) {$('live-action').textContent = message;}
function endPreview() {
  if (animation !== null) cancelAnimationFrame(animation);
  animation = null; previewRaw = null;
  $('draft-preview').textContent = '▷ 预览过渡';
}
function stage(raw, name='自定义目标', preset=null) {
  endPreview(); draft = [...raw]; draftEdited = true; selectedPreset = preset;
  rows.forEach((row,i) => {row.number.value = draft[i]; row.slider.value = draft[i]; row.invalid = false;});
  $('draft-name').textContent = name;
  setAction('目标已载入；编辑与预览不会发送实机动作。');
  render();
}
function setValue(i, value, source) {
  const row = rows[i];
  row.invalid = value === '' || !Number.isInteger(Number(value)) || Number(value) < 0 || Number(value) > 255;
  if (!row.invalid) {
    endPreview(); draft[i] = Number(value); draftEdited = true; selectedPreset = null;
    if (source !== row.number) row.number.value = draft[i];
    row.slider.value = draft[i]; $('draft-name').textContent = '自定义目标';
  }
  render();
}
function limits() {return state?.profile?.channel_limits;}
function transitionSeconds() {return 1.8;}
function setSpeed(percent) {
  if (busy || !Number.isInteger(percent) || percent<1 || percent>100) return;
  endPreview();directSpeed=percent;render();
}
function targetText(raw, start) {
  return raw.map((v,i)=>!start || v!==start[i] ? `${labels[i]} ${start ? start[i]+' → ' : ''}${v}` : null).filter(Boolean).join('、');
}
function assess() {
  if (rows.some(row => row.invalid)) return {ok:false, reason:'请输入 0–255 的整数位置值。'};
  if (!state?.sample) return {ok:false, reason:'目标已保留；连接实机后检查可执行范围。'};
  if (!state.profile?.target_execution || !Array.isArray(limits()) || limits().length!==6) return {ok:false, reason:'等待六通道控制服务；编排和预览可用。'};
  const outside=draft.map((v,i)=>v<limits()[i].min_raw || v>limits()[i].max_raw ? `${labels[i]} ${v}（允许 ${limits()[i].min_raw}–${limits()[i].max_raw}）` : null).filter(Boolean);
  if (outside.length) return {ok:false,reason:`目标超出设备 raw 范围：${outside.join('、')}。`};
  const steps=Math.max(...draft.map((v,i)=>Math.abs(v-state.sample.position_raw[i])));
  if (!state.profile?.direct_control?.available) return {ok:false,reason:'驱动直达服务尚未就绪'};
  return {ok:true,reason:steps ? `${targetText(draft,state.sample.position_raw)} raw · 驱动速度 ${directSpeed}%。` : '目标与当前反馈相同。'};
}

function drawHand(prefix, raw) {
  for (const [i,x,y,lengths,angle] of [[0,126,236,[42,33,26],-1.1],[2,146,190,[46,37,27],0],[3,199,183,[54,42,30],0],[4,253,188,[47,37,27],0],[5,303,200,[40,31,23],0]]) {
    const bend = (255 - raw[i]) / 255 * 2.6;
    const abd = i === 0 ? (255 - raw[1]) / 255 * .7 : 0;
    let px=x,py=y,path=`M ${px} ${py}`;
    lengths.forEach((length,j) => {const a=angle+bend*[.3,.9,1.7][j]+abd;px+=Math.sin(a)*length;py-=Math.cos(a)*length;path+=` L ${px.toFixed(2)} ${py.toFixed(2)}`;});
    $(`${prefix}-${i}`).setAttribute('d',path);
  }
}
function releaseLocal(message) {token = null;rememberControl(); setAction(message); render();}
function render() {
  for (const [side,label] of [['right','R · 右手'],['left','L · 左手']]) {
    const button=$(`select-${side}`),summary=fresh()?hands[side]:null;
    const status=!summary ? '待连接' : summary.direct_halt_required ? '停止未确认' : !summary.ready ? '未就绪' : summary.busy ? '执行中' : summary.lease_active ? '已接管' : '在线';
    button.textContent=`${label} · ${status}`;
    button.classList.toggle('selected',handSide===side);button.classList.toggle('bad',!!summary?.direct_halt_required);
    button.setAttribute('aria-pressed',String(handSide===side));
    button.disabled=side===handSide || busy || !fresh() || !availableHands.includes(side);
    button.title='切换控制页面；当前手的任务继续执行，左右手控制独立。';
  }
  $('selected-hand-title').textContent=displayModel==='o6'?`O6 / ${handSide==='left'?'LEFT':'RIGHT'} · ${handLabel}`:`L20 / MODEL · ${$('hand-model-side').value==='left'?'左手':'右手'}预览`;
  $('preset-target-note').textContent=`点击载入目标 · 接管后执行到${handLabel}`;
  $('live-claim').textContent=`接管${handLabel}`;
  $('live-stop').textContent=`■ 停止${handLabel}`;
  const isDirect=true;
  $('mode-note').textContent='标准执行模式：驱动直达，一次发送六通道最终位置。';
  const speedLocked=!state?.profile?.direct_control?.available || busy;
  $('motion-speed').min=1;$('motion-speed').max=100;$('motion-speed').value=directSpeed;$('motion-speed').disabled=speedLocked;
  $('speed-label').textContent='驱动速度';$('speed-subtitle').textContent='1–100%，由驱动执行';$('speed-output').textContent=directSpeed+'%';
  for (const [id,percent,label] of [['speed-slow',20,'慢速'],['speed-default',50,'默认'],['speed-fast',100,'快速']]) {
    $(id).textContent=`${percent}% ${label}`;$(id).disabled=speedLocked;$(id).classList.toggle('selected',directSpeed===percent);
  }
  $('speed-note').textContent='调节速度后执行目标，也可用新目标替换当前目标。';
  const live = fresh(), ready = live && state?.ready === true && !hidden;
  const owned = ready && !!token && state?.lease_active;
  const verdict = assess(), current = state?.sample?.position_raw;
  $('live-claim').disabled = !ready || busy || !!token || !!state?.lease_active;
  $('live-execute').disabled = !owned || busy || !verdict.ok;
  let executeHint;
  if (!live) executeHint = '实时连接不可用，暂时不能执行。';
  else if (!state.ready) executeHint = state.blocked_reason || '实机状态尚未就绪。';
  else if (hidden) executeHint = '任务继续执行，返回页面后可继续操作。';
  else if (!verdict.ok) executeHint = `${verdict.reason} 可先取当前值，再切到“实机范围”调整各通道。`;
  else if (state.lease_active && !token) executeHint = '其他页面已接管，请先在该页面停止控制。';
  else if (!owned) executeHint = `当前没有控制权；请点击“接管${handLabel}”。接管不会发送动作。`;
  else if (busy) executeHint = '当前请求或目标尚未结束，请等待反馈；停止按钮始终可用。';
  else if (state.cooldown_s > 0) executeHint = '等待目标发送间隔结束后即可执行。';
  else executeHint = isDirect ? `可直达当前目标，驱动速度 ${directSpeed}%；发送后持续核对反馈。` : '可执行驱动直达目标。';
  $('execute-hint').textContent = executeHint;
  $('live-execute').title = executeHint;
  $('live-current').disabled = !live || !current;
  $('draft-preview').disabled = rows.some(row=>row.invalid) || state?.busy === true;
  $('target-verdict').textContent = verdict.ok ? '目标在实机开放范围内' : '编排预览';
  $('target-verdict').classList.toggle('good',verdict.ok);
  $('target-verdict').classList.toggle('bad',!verdict.ok);
  $('target-reason').textContent = verdict.reason;
  $('live-badge').textContent = !live ? '离线' : token ? '控制权已接管' : state?.lease_active ? '其他页面控制中' : '实时连接 · 未接管';
  $('live-badge').classList.toggle('good',live && state?.ready === true);
  $('live-mode').textContent = live ? '● 实机在线' : '○ 实机未连接';
  $('live-status').textContent = !live ? '连接不可用，执行已禁用' : state.blocked_reason || (state.busy ? '正在执行最终目标' : state.error) || '反馈正常';
  rows.forEach((row,i) => {
    const bounds=limits()?.[i];
    const allowed = !!bounds && state?.profile?.editable_channels?.includes(i) === true;
    const narrow = scope === 'live';
    row.slider.disabled = narrow && !allowed;
    row.number.disabled = narrow && !allowed;
    const minimum = narrow && allowed ? bounds.min_raw : 0;
    const maximum = narrow && allowed ? bounds.max_raw : 255;
    row.slider.min = minimum; row.slider.max = maximum;
    row.slider.value = draft[i];
    row.number.setAttribute('aria-invalid',String(row.invalid));
    row.card.classList.toggle('changed',!!current && draft[i] !== current[i]);
    row.current.textContent = current ? `${live ? '实测' : '末值'} ${current[i]}` : '实测 —';
    const delta = current ? draft[i] - current[i] : null;
    row.delta.textContent = row.invalid ? '输入无效' : delta === null ? 'Δ —' : `Δ ${delta>0?'+':''}${delta}`;
    row.marker.hidden = !live || !current || current[i] < minimum || current[i] > maximum;
    row.marker.style.left = `${current ? Math.max(0,Math.min(100,(current[i]-minimum)/(maximum-minimum)*100)) : 0}%`;
    row.capability.textContent = allowed ? `可控 · ${bounds.min_raw}–${bounds.max_raw} raw` : '等待通道范围';
    if (narrow && allowed && (draft[i] < minimum || draft[i] > maximum)) row.capability.textContent += ' · 目标超出';
    row.capability.classList.toggle('allowed',allowed);
  });
  $('scope-full').classList.toggle('selected',scope==='full'); $('scope-full').setAttribute('aria-pressed',String(scope==='full'));
  $('scope-live').classList.toggle('selected',scope==='live'); $('scope-live').setAttribute('aria-pressed',String(scope==='live'));
  $('scope-note').textContent = scope==='full' ? '六通道原始位置 0–255；预设和自定义目标均可执行。编辑不会自动运动。' : '六通道均已开放 0–255 raw；选择预设或直接输入目标，接管后执行。';
  $('preset-save').disabled=displayModel!=='o6'||rows.some(row=>row.invalid);
  for (const {button,id} of presets) {button.disabled=displayModel!=='o6';button.classList.toggle('selected',selectedPreset===id);button.setAttribute('aria-pressed',String(selectedPreset===id));}
  const modelState={side:handSide,current:live && current ? [...current] : null,target:[...(previewRaw || draft)],fresh:live};
  window.handModelState=modelState;
  document.dispatchEvent(new CustomEvent('hand-model-state',{detail:modelState}));
  if(displayModel!=='o6'){
    $('live-claim').disabled=true;$('live-execute').disabled=true;
    $('execute-hint').textContent='L20 仅为模型预览；当前 O6 控制已禁用，停止按钮仍可使用。';
    rows.forEach(row=>{row.slider.disabled=true;row.number.disabled=true;});
  }
  $('changed-count').textContent = current ? `${draft.filter((v,i)=>v!==current[i]).length} / 6` : '— / 6';
  $('max-delta').textContent = current ? `${Math.max(...draft.map((v,i)=>Math.abs(v-current[i])))} raw` : '— raw';
  const motion = state?.motion;
  $('motion-progress-fill').style.width = motion ? `${motion.completed_steps / motion.total_steps * 100}%` : state?.last_result?.status === 'target_reached' ? '100%' : '0%';
  if (motion && live) setAction(`驱动直达：${motion.speed_percent}% · ${motion.target_sent?'等待到位反馈':'等待发送目标'}。`);
  if (live && state.direct_halt_required) setAction(state.hold_pending ? '保持目标已发送，正在核对反馈；当前停止尚未确认。' : '远程停止未确认。可点击停止尝试保持；紧急情况使用现场急停。');
  if (state?.sample) {
    const s = state.sample;
    $('live-health').textContent = `${Math.max(...s.temperature_c)} °C · ${s.fault_raw.some(Boolean) ? '设备故障' : '故障码 0'}`;
    $('live-values').textContent = labels.map((label,i)=>`${label.padEnd(5,'　')} ${s.position_raw[i]} raw   ${s.temperature_c[i]} °C   故障 ${s.fault_raw[i]}`).join('\n')+`\n${live?'采样延迟':'最后读数已失效'} ${Math.max(0,(state.timestamp_unix-s.sample_unix)*1000).toFixed(0)} ms · 位置帧 ${state.write_count}`;
    $('live-identity').textContent = `${state.identity.serial} · ${state.identity.channel} / ID ${state.identity.can_id} · FW ${state.identity.firmware.join('.')}`;
    $('capability-note').textContent = `${state.profile?.name || '控制范围待获取'}。标准驱动直达模式，驱动速度 1–100%，默认 50%；一次发送最终目标。任务持续执行至反馈到位或主动停止。直达停止采用新鲜位置保持，不等同失能或物理急停。当前控制${handLabel}；切手后需重新接管，目标不会跨手沿用。`;
  }
}
labels.forEach((label,i)=>{
  const card=document.createElement('div');card.className='target-card';
  const top=document.createElement('div');top.className='channel-card-top';
  const name=document.createElement('label');name.textContent=label;name.setAttribute('for',`channel-number-${i}`);
  const code=document.createElement('span');code.className='channel-code';code.textContent=codes[i];top.append(name,code);
  const numberLine=document.createElement('div');numberLine.className='number-line';
  const number=document.createElement('input');number.id=`channel-number-${i}`;number.type='number';number.min=0;number.max=255;number.step=1;number.value=draft[i];number.setAttribute('aria-label',`${label}目标 raw`);
  const unit=document.createElement('span');unit.textContent='raw';numberLine.append(number,unit);
  const rail=document.createElement('div');rail.className='target-rail';
  const marker=document.createElement('span');marker.className='live-marker';marker.hidden=true;
  const slider=document.createElement('input');slider.type='range';slider.min=0;slider.max=255;slider.step=1;slider.value=draft[i];slider.setAttribute('aria-label',`${label}目标滑杆`);rail.append(marker,slider);
  const feedback=document.createElement('div');feedback.className='channel-feedback';
  const current=document.createElement('strong'),delta=document.createElement('span');feedback.append(current,delta);
  const capability=document.createElement('p');capability.className='channel-capability';
  card.append(top,numberLine,rail,feedback,capability);$('target-channels').append(card);
  rows.push({card,number,slider,current,delta,marker,capability,invalid:false});
  number.addEventListener('input',()=>setValue(i,number.value,number));
  slider.addEventListener('input',()=>setValue(i,slider.value,slider));
});
const presetStorageKey='o6-custom-presets-v1-'+handSide;
let customPresets=[];
try {
 const saved=JSON.parse(localStorage.getItem(presetStorageKey)||'[]');
 if(Array.isArray(saved))customPresets=saved.filter(p=>p&&typeof p.id==='string'&&typeof p.name==='string'&&Array.isArray(p.raw)&&p.raw.length===6&&p.raw.every(v=>Number.isInteger(v)&&v>=0&&v<=255)).slice(0,32);
} catch { $('preset-note').textContent='本地手势读取失败，仍可使用基础手势。'; }
function persistPresets(next){
 try{localStorage.setItem(presetStorageKey,JSON.stringify(next));customPresets=next;renderCustomPresets();return true;}
 catch{$('preset-note').textContent='保存失败：浏览器本地存储不可用。';return false;}
}
function renderCustomPresets(){
 for(let i=presets.length-1;i>=0;i--)if(presets[i].custom)presets.splice(i,1);
 $('custom-preset-grid').replaceChildren();
 for(const pose of customPresets){
  const card=document.createElement('div');card.className='custom-preset';
  const button=document.createElement('button');button.type='button';button.className='preset-card';
  const title=document.createElement('b');title.textContent=pose.name;
  const note=document.createElement('small');note.textContent=handLabel+' · 我的手势';button.append(title,note);
  button.onclick=()=>{if(displayModel!=='o6')return;scope='full';stage(pose.raw,pose.name,pose.id);$('preset-note').textContent='已载入保存的六通道目标；点击执行才控制实机。';};
  const remove=document.createElement('button');remove.type='button';remove.className='preset-remove';remove.textContent='删除';remove.setAttribute('aria-label','删除手势 '+pose.name);
  remove.onclick=()=>{if(persistPresets(customPresets.filter(p=>p.id!==pose.id))){if(selectedPreset===pose.id)selectedPreset=null;$('preset-note').textContent='已删除手势，当前目标保持不变。';render();}};
  card.append(button,remove);$('custom-preset-grid').append(card);presets.push({button,id:pose.id,custom:true});
 }
 render();
}
$('preset-save').onclick=()=>{
 const name=$('preset-name').value.trim();
 if(displayModel!=='o6'||rows.some(row=>row.invalid))return;
 if(!name){$('preset-note').textContent='请先输入手势名称。';$('preset-name').focus();return;}
 if(customPresets.some(p=>p.name===name)){$('preset-note').textContent='已有同名手势，请使用其他名称。';return;}
 if(customPresets.length>=32){$('preset-note').textContent='最多保存 32 个手势，请先删除不需要的手势。';return;}
 if(persistPresets([...customPresets,{id:'custom-'+crypto.randomUUID(),name,raw:[...draft]}])){$('preset-name').value='';$('preset-note').textContent='已保存 '+name+'（'+handLabel+'），刷新后仍可使用。';}
};
renderCustomPresets();
async function loadPresets() {
  try {
    const response=await fetch('/hand-presets.json',{cache:'no-store'});
    if (!response.ok) throw Error('姿势库读取失败');
    const catalog=validateCatalog(await response.json());
    for (const pose of catalog.poses) {
      const button=document.createElement('button');button.className='preset-card';button.type='button';button.setAttribute('aria-label',`载入${pose.name}，仅修改目标`);
      const icon=document.createElement('span');icon.className='preset-icon';icon.setAttribute('aria-hidden','true');
      for (const i of [0,2,3,4,5]) {const bar=document.createElement('i');bar.style.height=`${8+(pose.raw[i]/255)*25}px`;icon.append(bar);}
      const title=document.createElement('b');title.textContent=pose.name;
      const note=document.createElement('small');note.textContent='载入后可执行';button.append(icon,title,note);
      button.addEventListener('click',()=>{if(displayModel!=='o6')return;scope='full';stage(pose.raw.map((v,i)=>v===null?draft[i]:v),pose.name,pose.id);$('preset-note').textContent=pose.note+' 侧摆保持当前草稿值。';});
      $('preset-grid').append(button);presets.push({button,id:pose.id});
    }
    render();
  } catch (error) {$('preset-note').textContent=`${error.message}；六通道编辑仍可使用。`;}
}
function cameras() {
  const cameras=state?.system?.cameras || [];
  $('live-camera-count').textContent=`${cameras.filter(c=>c.healthy).length} / 3 在线`;
  if (embedded) return;
  for (const camera of cameras) {
    if (!cameraRows.has(camera.serial)) {
      const box=document.createElement('figure'),button=document.createElement('button'),img=document.createElement('img'),caption=document.createElement('figcaption');
      img.alt=`${camera.label} 实时画面`;button.setAttribute('aria-label',`放大或恢复${camera.label}画面`);button.setAttribute('aria-expanded','false');
      let expanded=false;button.addEventListener('click',()=>{expanded=!expanded;box.classList.toggle('expanded',expanded);button.setAttribute('aria-expanded',String(expanded));});
      button.append(img);box.append(button,caption);$('live-camera-grid').append(box);cameraRows.set(camera.serial,{img,caption,loading:false});
    }
    const row=cameraRows.get(camera.serial);
    row.caption.textContent=`${camera.label} · ${camera.serial} · ${camera.healthy?'实时':'离线'}`;row.img.hidden=!camera.healthy;
    if (camera.healthy && !row.loading) {
      row.loading=true;row.img.onload=()=>{row.loading=false;};
      row.img.onerror=()=>{row.loading=false;row.img.hidden=true;row.caption.textContent=`${camera.serial} · 画面加载失败`;};
      row.img.src=`/cameras/${encodeURIComponent(camera.serial)}/snapshot.jpg?t=${Date.now()}`;
    }
  }
}
async function stop(reason='正在请求停止并释放控制权') {
  generation+=1;endPreview();releaseLocal(reason);
  if (csrf) {
    try {
      const result=await api('/api/stop',{});
      setAction(result.hold_status==='sent_waiting_feedback' ? '保持目标已发送，等待停止反馈确认。' : result.hold_status==='unconfirmed' ? '远程停止未确认；请检查现场或使用物理急停。' : '控制权已释放，后续目标已取消。');
      return result;
    }
    catch {setAction('停止请求未确认；CAN 或主机断开时无法保证远程停止。紧急情况使用物理急停。');}
    return null;
  }
}
for (const side of ['right','left']) $(`select-${side}`).addEventListener('click',async()=>{
  if (side===handSide || $(`select-${side}`).disabled) return;
  busy=true;render();
  try {
    rememberControl();
    const destination=new URLSearchParams();if (embedded) destination.set('embed','1');destination.set('side',side);
    location.assign(`/hand-poses.html?${destination}`);
  } finally {busy=false;render();}
});
$('live-stop-all').addEventListener('click',async()=>{
  generation+=1;endPreview();releaseLocal('正在请求双手停止');
  if (!csrf) {setAction('双手停止请求未发送：连接不可用，请检查现场。');return;}
  try {
    const result=await api('/api/stop-all',{});
    setAction(Object.entries(result.hands).map(([side,value])=>`${side==='left'?'左手':'右手'}：${value.hold_status==='unconfirmed'?'停止未确认':value.hold_status==='sent_waiting_feedback'?'保持已发送，等待反馈':'控制权已释放'}`).join('；'));
  } catch {setAction('双手停止请求未确认；紧急情况使用现场物理急停。');}
});
$('scope-full').addEventListener('click',()=>{scope='full';render();});
$('scope-live').addEventListener('click',()=>{scope='live';render();});
$('motion-speed').addEventListener('input',()=>setSpeed(Number($('motion-speed').value)));
for (const [id,percent] of [['speed-slow',20],['speed-default',50],['speed-fast',100]]) $(id).addEventListener('click',()=>setSpeed(percent));
$('draft-preview').addEventListener('click',()=>{
  if (animation!==null) {endPreview();render();return;}
  const start=performance.now(),from=[...(state?.sample?.position_raw || demonstration)],to=[...draft];
  const duration=Math.max(.12,transitionSeconds(from,to))*1000;
  $('draft-preview').textContent='Ⅱ 停止预览';setAction('正在播放本地过渡示意 · 实机未执行');
  function frame(now) {
    const t=Math.min(1,(now-start)/duration),ease=t*t*(3-2*t);
    previewRaw=from.map((v,i)=>v+(to[i]-v)*ease);render();
    if (t<1) animation=requestAnimationFrame(frame);
    else {endPreview();setAction('预览结束 · 点击“执行目标”才会控制实机');render();}
  }
  animation=requestAnimationFrame(frame);
});
$('live-claim').addEventListener('click',async()=>{
  if (busy || $('live-claim').disabled) return;
  const requestedGeneration=generation;busy=true;render();
  try {
    const result=await api('/api/claim',{});
    if (generation!==requestedGeneration) {await stop();return;}
    token=result.token;sequence=result.sequence;rememberControl();
    state=await readSelectedState();connected=true;lastResponse=performance.now();
    if (generation!==requestedGeneration) {await stop();return;}
    rememberControl();setAction(`已接管${handLabel}。目标保持不变，点击执行才发送。`);
  } catch (error) {setAction(error.message);}
  finally {busy=false;render();}
});
$('live-execute').addEventListener('click',async()=>{
  if (busy || !token || $('live-execute').disabled) return;
  const requestedGeneration=generation,raw=[...draft],percent=directSpeed;busy=true;endPreview();render();
  try {
    ++sequence;rememberControl();
    const result=await api('/api/move',{token,sequence,target_raw:raw,execution_mode:'direct',speed_percent:percent});
    if (generation!==requestedGeneration) return;
    // Prevent a second click before the next poll reports server-side motion.
    if (result.steps) state.busy=true;
    setAction(result.steps ? `六通道目标 [${raw.join(', ')}] 已接受，等待发送及到位反馈。` : '六通道目标与当前读数相同，未发送位置帧。');
  } catch (error) {if (generation===requestedGeneration) setAction(`执行未确认：${error.message}。`);}
  finally {busy=false;render();}
});
async function poll() {
  try {
    if (!connected) {const session=await api('/api/session');if (session.mode!=='hardware') throw Error('当前不是实机服务');if(csrf!==session.csrf)releaseLocal('控制服务已重启，请重新接管');csrf=session.csrf;availableHands=session.hands || ['right'];}
    state=await readSelectedState();hands=(await api('/api/hands')).hands;connected=true;lastResponse=performance.now();
    if (!initialized && state.sample) {
      initialized=true;
      if (!draftEdited) {draft=[...state.sample.position_raw];rows.forEach((row,i)=>{row.number.value=draft[i];row.slider.value=draft[i];});$('draft-name').textContent='实机当前值';}
    }
    if (token && !state.lease_active) releaseLocal(state.last_result?.reason || '服务端已释放控制权');
    sequence=Math.max(sequence,state.sequence||0);rememberControl();
    if (token && !busy && ['target_reached','already_at_target'].includes(state.last_result?.status)) setAction(`六通道目标 [${state.last_result.target_raw.join(', ')}]，反馈 [${state.last_result.feedback_raw.join(', ')}]。${state.last_result.status==='already_at_target'?'未发送位置帧。':'反馈已到位；物理动作仍需现场确认。'}`);
    if (!token && state.last_result?.hold_status==='feedback_confirmed') setAction('保持目标反馈已到位，控制权已释放；不是电机失能或物理急停。');
    $('live-notice').textContent=`当前控制${handLabel}，六通道 0–255 raw。统一使用驱动直达；两只手的控制权、目标与停止状态独立，直达停止以保持反馈为准。`;
    cameras();
  } catch (error) {
    connected=false;
    setAction(`页面连接中断：${error.message}；已提交任务由服务端继续执行。`);
    $('live-notice').textContent='实机连接不可用，执行已禁用；目标草稿和本地预览仍可使用。';
    for (const row of cameraRows.values()) {row.img.hidden=true;row.caption.textContent='连接中断，画面已隐藏';}
  } finally {render();setTimeout(poll,hidden?1000:250);}
}
document.addEventListener('visibilitychange',()=>{hidden=document.hidden;if(hidden)endPreview();render();});

setInterval(render,200);
render();void loadPresets();void poll();
