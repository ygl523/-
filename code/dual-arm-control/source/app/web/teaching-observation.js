import {ArmViewer} from './control-viewer.js';
import {freshJoint,jointLabel} from './control-state.mjs';
import {acceptPerception,clearPerception,renderPerception} from './camera-perception.js';

const $=id=>document.getElementById(id),cameras=new Map();
const observation=$('observation-panel'),fullscreenButton=$('observation-fullscreen');
let expanded=false,fullscreenPending=false,previousOverflow='',outsideElements=[];
function setExpanded(value){
 if(expanded===value)return;
 expanded=value;observation.classList.toggle('observation-expanded',value);
 fullscreenButton.textContent=value?'↙ 退出全屏':'⛶ 全屏放大';
 fullscreenButton.setAttribute('aria-pressed',String(value));
 fullscreenButton.title=value?'退出全屏（Esc）':'全屏查看相机视野和机器人空间视图';
 $('observation-stop').hidden=!value||!$('stop');
 if(value){
  previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden';
  // Keep keyboard focus inside the expanded panel, including fallback mode.
  for(let child=observation;child.parentElement&&child!==document.body;child=child.parentElement){
   for(const sibling of child.parentElement.children)if(sibling!==child){outsideElements.push([sibling,sibling.inert]);sibling.inert=true;}
  }
  observation.scrollTop=0;
 }else{
  document.body.style.overflow=previousOverflow;
  for(const [element,inert] of outsideElements)element.inert=inert;
  outsideElements=[];
 }
 fullscreenButton.focus({preventScroll:true});
}
async function exitObservation(){
 if(document.fullscreenElement===observation)await document.exitFullscreen();
 setExpanded(false);
}
fullscreenButton.onclick=async()=>{
 if(fullscreenPending)return;
 fullscreenPending=true;
 try{
  if(expanded)await exitObservation();
  else{
   setExpanded(true);
   try{await observation.requestFullscreen?.();}catch{/* Keep the viewport-sized fallback when fullscreen is unavailable. */}
  }
 }finally{fullscreenPending=false;}
};
document.addEventListener('fullscreenchange',()=>setExpanded(document.fullscreenElement===observation));
document.addEventListener('keydown',e=>{
 if(!expanded)return;
 if(e.key==='Escape'){e.preventDefault();exitObservation().catch(()=>{});}
 if(e.key==='Tab'){
  const focusable=[...observation.querySelectorAll('button,a[href],select,input')].filter(el=>!el.disabled&&!el.hidden&&el.getClientRects().length);
  const first=focusable[0],last=focusable.at(-1);
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus();}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus();}
 }
});
$('observation-stop').onclick=()=>{$('stop')?.click();exitObservation().catch(()=>{});};
let arms=null,hands=null,received=0,selected='arm_right_R6_Joint';
const editable=!!$('pose-editor');
const viewer=new ArmViewer($('viewer'),selectJoint,{visibleOnly:true,frameInterval:editable?40:100,softwareFrameInterval:editable?180:750,pixelRatio:1,editPose:editable,onPoseDrag:detail=>window.dispatchEvent(new CustomEvent('teaching-pose-drag',{detail}))});
function selectJoint(name){
 selected=name;
 $('viewer-selected').textContent='已选'+jointLabel(name);
 for(const row of document.querySelectorAll('#arm-controls tr.selected-joint'))row.classList.remove('selected-joint');
 document.getElementById('target-'+name)?.closest('tr').classList.add('selected-joint');
 window.dispatchEvent(new CustomEvent('teaching-joint-selected',{detail:name}));
 renderModel();
}
$('focus-selected-joint').onclick=async()=>{await exitObservation();if(!$('arm-controls')){location.href='/teaching.html#live-panel';return;}const input=$('target-'+selected);input?.scrollIntoView({behavior:'smooth',block:'center'});input?.focus({preventScroll:true});};
for(const button of document.querySelectorAll('[data-view]'))button.onclick=()=>viewer.recenter(button.dataset.view);
$('recenter').onclick=()=>viewer.recenter();
$('arm-controls')?.addEventListener('focusin',e=>{if(e.target.id?.startsWith('target-arm_'))selectJoint(e.target.id.slice(7));});
window.addEventListener('teaching-select-joint',e=>selectJoint(e.detail));
window.addEventListener('teaching-pose-preview',e=>viewer.setPosePreview(e.detail));
window.addEventListener('teaching-feedback',e=>{
 const data=e.detail;arms=data?.arms?{...data.arms,timestamp_unix:data.sampled_at}:null;
 received=performance.now();renderModel();
});
function renderModel(){
 const elapsed=(performance.now()-received)/1000;
 const fresh=Object.values(arms?.joints||{}).filter(j=>freshJoint(j,arms,elapsed)).length;
 $('pose-badge').textContent=`${fresh} / 14 关节实测${fresh<14?' · 灰色部分为默认姿态':''}`;
 $('pose-badge').classList.toggle('good',fresh===14);
 const handValid=hands&&['live','partial'].includes(hands.status)&&(hands.age_s||0)+(performance.now()-hands.receivedAt)/1000<2;
 $('hand-quality').textContent=handValid?'手部为未标定近似映射':'手部反馈缺失 · 默认姿态';
 viewer.update(arms,hands,selected,null,elapsed);
}
async function json(path){const r=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(3000)});if(!r.ok)throw Error('观测服务暂不可用');return r.json();}
async function pollHands(){
 try{if(!document.hidden){hands={...await json('/api/joints'),receivedAt:performance.now()};}}
 catch{hands=null;}finally{setTimeout(pollHands,700);}
}
viewer.init().catch(e=>{$('model-progress').hidden=false;$('model-progress').textContent='三维模型暂不可用：'+e.message;});
setInterval(renderModel,200);pollHands();

function hideFrame(state,reason){
 const img=state.card.querySelector('img'),overlay=state.card.querySelector('.camera-overlay');
 img.classList.add('hidden');overlay.textContent=reason;overlay.classList.remove('hidden');
}
function createCamera(c){
 const card=document.createElement('article');card.className='teaching-camera';card.dataset.serial=c.serial;
 card.innerHTML='<div class="camera-title"><div><h3></h3><small></small></div><span class="badge">连接中</span></div><div class="camera-view"><img class="hidden" alt="相机画面"><div class="camera-overlay">等待新画面…</div><span class="mount-label"></span></div><div class="camera-controls"><select aria-label="画面类型"><option value="snapshot.jpg">彩色</option><option value="depth-preview.jpg">深度预览</option></select><div class="camera-links"><a target="_blank" rel="noopener">原始截图</a><a target="_blank" rel="noopener">深度 PNG</a><a target="_blank" rel="noopener">内参</a></div></div><p class="camera-stats"></p>';
 const base='/cameras/'+encodeURIComponent(c.serial)+'/';
 ['snapshot.jpg','depth.png','calibration.json'].forEach((endpoint,i)=>{card.querySelectorAll('a')[i].href=base+endpoint;});
 card.querySelector('h3').textContent=c.label;card.querySelector('small').textContent=c.serial;
 const state={card,base,select:card.querySelector('select'),mode:'snapshot.jpg',version:0,healthy:false,busy:false,objectURL:null,received:0};
 state.select.setAttribute('aria-label',c.label+'画面类型');
 state.select.onchange=()=>{state.mode=state.select.value;state.version++;hideFrame(state,'正在切换画面…');refreshImage(state);};
 card.querySelector('img').onerror=()=>hideFrame(state,'画面解码失败，等待新帧');
 $('teaching-cameras').append(card);cameras.set(c.serial,state);return state;
}
async function refreshImage(state){
 if(document.hidden)return;
 if(state.mode==='perception'){renderPerception(state);return;}
 if(!state.healthy||state.busy)return;
 state.busy=true;const version=state.version;
 try{
  const r=await fetch(state.base+state.mode,{cache:'no-store',signal:AbortSignal.timeout(2200)});
  if(!r.ok)throw Error('尚无新帧');const blob=await r.blob();
  if(version!==state.version||!state.healthy)return;
  const url=URL.createObjectURL(blob),img=state.card.querySelector('img');img.src=url;
  if(state.objectURL)URL.revokeObjectURL(state.objectURL);
  state.objectURL=url;state.received=performance.now();img.classList.remove('hidden');state.card.querySelector('.camera-overlay').classList.add('hidden');
 }catch{if(version===state.version)hideFrame(state,'画面不可用 · 等待新帧');}
 finally{state.busy=false;}
}
async function pollCameras(){
 try{
  if(document.hidden)return;
  const result=await json('/api/cameras');
  $('camera-count').textContent=`${result.healthy_count} / ${result.enabled_count??result.total} 在线`;
  if(!result.cameras.length&&!cameras.size)$('camera-count').textContent=result.simulated?'模拟环境 · 无真实相机':'未发现相机';
  const serials=new Set(result.cameras.map(c=>c.serial));
  for(const [serial,state] of cameras)if(!serials.has(serial)){state.healthy=false;state.version++;if(state.objectURL)URL.revokeObjectURL(state.objectURL);state.card.remove();cameras.delete(serial);}
  for(const c of result.cameras){
   const state=cameras.get(c.serial)||createCamera(c);state.healthy=!!c.healthy;
   const img=state.card.querySelector('img'),badge=state.card.querySelector('.badge');
   img.style.transform=c.preview_rotation_deg===180?'rotate(180deg)':'none';img.alt=c.label+'实时画面';
   state.card.querySelector('.mount-label').textContent=c.mount||'安装位置待确认';
   state.card.querySelector('h3').textContent=c.label;badge.textContent=c.healthy?'在线':'离线';badge.classList.toggle('good',!!c.healthy);
   state.card.querySelector('.camera-stats').textContent=c.healthy?`RGB ${c.size||'—'} · 深度 ${c.depth_size||'—'} · ${c.average_fps??'—'} fps · 帧龄 ${c.last_frame_age_s??'—'}s`:'无新帧 · '+(c.error||'采集启动中');
   if(!c.healthy){state.version++;hideFrame(state,'相机离线 · 不显示旧帧');}else refreshImage(state);
  }
 }catch{
  $('camera-count').textContent='相机连接中断';
  for(const state of cameras.values()){state.healthy=false;state.version++;state.card.querySelector('.badge').textContent='连接中断';hideFrame(state,'连接中断 · 不显示旧帧');}
 }finally{setTimeout(pollCameras,1500);}
}
async function pollPerception(){
 try{
  if(document.hidden)return;
  const data=await json('/cup-perception-v7-state.json');
  const age=Date.now()/1000-data.observed_at_unix;
  if(!data.available||!data.image_jpeg_base64||!Number.isFinite(age)||age<0||age>=3)throw Error(data.reason||'识别结果已过期');
  for(const [serial,state] of cameras){if(serial===data.source_camera_serial)acceptPerception(state,{...data,age_s:age});else if(state.perceptionOption)clearPerception(state,'当前识别来自另一相机');}
 }catch(e){for(const state of cameras.values())if(state.perceptionOption)clearPerception(state,e.message);}
 finally{setTimeout(pollPerception,1000);}
}
pollCameras();pollPerception();
setInterval(()=>{for(const state of cameras.values()){if(state.mode!=='perception'&&state.received&&performance.now()-state.received>3000)hideFrame(state,'画面已过期，等待新帧');refreshImage(state);}},250);
window.addEventListener('pagehide',()=>{for(const state of cameras.values())if(state.objectURL)URL.revokeObjectURL(state.objectURL);});

// Home observation reads feedback without starting tasks or taking ownership.
async function pollHomeArms(){
 if(document.body.dataset.page!=='home')return;
 try{if(!document.hidden){const data=await json('/api/teaching/live');arms={...data.arms,timestamp_unix:data.sampled_at};received=performance.now();}}
 catch{arms=null;received=0;}
 finally{renderModel();setTimeout(pollHomeArms,500);}
}
pollHomeArms();
