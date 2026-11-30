import {PoseDraft,armNames,toDegrees,toRadians,interpolatePose,planSegments,previewRates,advancePreview} from './teaching-pose-state.mjs';
import {jointLabel} from './control-state.mjs';
const $=id=>document.getElementById(id);
const emit=(type,detail)=>window.dispatchEvent(new CustomEvent(type,{detail}));

export class TeachingPoseEditor {
 constructor(options){
  this.invalidTargets={};this.options=options;this.draft=new PoseDraft();this.selected='arm_right_R6_Joint';this.mode='live';this.context={locked:true};this.gesture=false;this.animation=null;this.saved=null;this.lastFrame=null;this.executing=false;
  this.previewRate=1;
  try{const saved=Number(localStorage.getItem('teaching-preview-rate'));if(previewRates.includes(saved))this.previewRate=saved;}catch{}
  $('pose-preview-rate').value=String(this.previewRate);
  $('pose-preview-rate').onchange=()=>{
   const rate=Number($('pose-preview-rate').value);if(!previewRates.includes(rate))return;
   if(this.animation)advancePreview(this.animation,performance.now(),this.previewRate,document.hidden);
   this.previewRate=rate;
   try{localStorage.setItem('teaching-preview-rate',String(rate));}catch{}
   if(this.animation)this.frame();
  };
  $('pose-selected').innerHTML=armNames.map(n=>`<option value="${n}">${jointLabel(n)}</option>`).join('');$('pose-selected').value=this.selected;
  $('pose-selected').onchange=()=>this.select($('pose-selected').value);
  $('pose-live').onclick=()=>this.show('live');$('pose-edit').onclick=()=>this.show('edit');
  $('pose-angle').onchange=()=>this.input(this.selected,$('pose-angle').value);
  $('pose-slider').oninput=()=>this.input(this.selected,$('pose-slider').value,true);
  $('pose-slider').onpointerdown=()=>this.beginGesture();
  $('pose-minus').onclick=()=>this.nudge(this.selected,-1);$('pose-plus').onclick=()=>this.nudge(this.selected,1);
  for(const b of document.querySelectorAll('[data-pose-step]'))b.onclick=()=>{$('jog-size').value=b.dataset.poseStep;this.render();};
  for(const id of ['manual-speed','manual-accel'])$(id).addEventListener('input',()=>{this.invalidate('速度或加速度已改变，请重新预览');this.render();});
  $('jog-size').addEventListener('input',()=>this.render());
  $('pose-reset').onclick=()=>this.reset();$('pose-undo').onclick=()=>{if(this.editable()){this.invalidTargets={};this.draft.undo();this.edited();}};
  $('pose-power').onclick=()=>this.options.enable(this.selected);
  $('pose-preview').onclick=()=>this.preview();
  $('pose-play-toggle').onclick=()=>{if(!this.animation)return;this.animation.playing=!this.animation.playing;this.animation.last=performance.now();if(this.animation.playing)this.animate();this.render();};
  $('pose-preview-exit').onclick=()=>this.show(Object.keys(this.draft.edits).length?'edit':'live');
  $('pose-timeline').oninput=()=>{if(!this.animation)return;this.animation.playing=false;this.animation.elapsed=this.animation.total*Number($('pose-timeline').value)/1000;this.frame();this.render();};
  $('pose-ack').onchange=()=>this.render();$('pose-execute').onclick=()=>this.execute();
  $('pose-stop').onclick=()=>$('stop').click();
  $('pose-saved-execute').onclick=()=>this.executeSaved();
  $('arm-controls').addEventListener('change',e=>{if(e.target.id.startsWith('target-arm_'))this.input(e.target.id.slice(7),e.target.value);});
  $('arm-controls').addEventListener('input',e=>{if(e.target.dataset.targetRange)this.input(e.target.dataset.targetRange,e.target.value,true);});
  $('arm-controls').addEventListener('pointerdown',e=>{if(e.target.dataset.targetRange)this.beginGesture();});
  window.addEventListener('pointerup',()=>this.gesture=false);
  window.addEventListener('teaching-joint-selected',e=>this.select(e.detail,false));
  window.addEventListener('teaching-pose-drag',e=>{const {joint,value,phase}=e.detail;if(phase==='start')this.beginGesture();else if(phase==='end')this.gesture=false;else this.input(joint,toDegrees(value),true);});
  this.render();
 }
 editable(){return !this.context.locked&&!this.context.armBusy&&this.draft.fresh()&&!['saved-preview','return-preview'].includes(this.mode);}
 beginGesture(){if(!this.editable())return;this.draft.remember();this.gesture=true;}
 select(name,notify=true){
  if(!armNames.includes(name))return;this.selected=name;$('pose-selected').value=name;
  if(notify)emit('teaching-select-joint',name);this.render();
 }
 input(name,text,clamp=false){
  if(!this.editable())return;
  try{if(String(text).trim()==='')throw Error('请填写目标角度');this.draft.set(name,toRadians(Number(text)),{clamp,remember:!this.gesture});delete this.invalidTargets[name];this.select(name);this.edited();}
  catch(e){this.invalidTargets[name]=String(text);this.invalidate('请修正标红的越界或无效目标');this.options.error(e);this.render();}
 }
 nudge(name,direction){
  try{const step=Number($('jog-size').value);if(!Number.isFinite(step)||step<.1||step>10)throw Error('微调步长需要为 0.1–10°');this.input(name,toDegrees(this.draft.values()[name])+direction*step,true);}
  catch(e){this.options.error(e);}
 }
 edited(){
  this.stopAnimation();this.saved=null;this.mode='edit';$('pose-ack').checked=false;this.options.onEdit();this.render();this.publish();
 }
 invalidate(reason){this.draft.invalidate(reason);$('pose-ack').checked=false;if(this.mode==='manual-preview'){this.stopAnimation();this.mode='edit';this.publish();}}
 reset(side=null){
  if(!this.editable())return;
  if(Object.keys(this.draft.edits).length&&!window.confirm('放弃相应的未执行目标，重新读入实测姿态？'))return;
  this.invalidTargets=side?Object.fromEntries(Object.entries(this.invalidTargets).filter(([n])=>!n.startsWith('arm_'+side+'_'))):{};this.draft.reset(side);this.edited();
 }
 loadFrame(frame){
  if(this.context.locked||!this.draft.fresh())return this.options.error(Error('请在设备停稳、反馈有效时载入目标'));
  try{
   if(Object.keys(this.draft.edits).length&&!window.confirm('用本步的双臂目标替换当前未执行目标？'))return;
   this.draft.load(Object.fromEntries(armNames.map(n=>[n,frame.joints[n].position])));this.invalidTargets={};this.edited();
   $('pose-play-label').textContent='已载入本步双臂目标 · 双手保持实测姿态';this.focus();
  }catch(e){this.options.error(e);}
 }
 show(mode){
  if(mode==='edit'&&(!this.draft.fresh()||this.context.armBusy||this.context.locked))return;
  this.stopAnimation();this.saved=null;this.mode=mode;this.lastFrame=null;$('pose-ack').checked=false;this.render();this.publish();
 }
 stopAnimation(){if(this.animation)this.animation.playing=false;cancelAnimationFrame(this.raf);this.animation=null;}
 focus(){$('viewer').scrollIntoView({behavior:'smooth',block:'center'});}
 refresh(context){
  this.context=context;const before=this.draft.review;this.draft.update(context.live);
  if(before&&!this.draft.review){$('pose-ack').checked=false;if(this.mode==='manual-preview'){this.stopAnimation();this.mode='edit';}}
  if(context.motionActive&&this.animation&&!(this.mode==='return-preview'&&context.state?.paused_return_available)){this.stopAnimation();this.saved=null;this.mode='live';}
  if(this.saved&&!this.saved.returnPlan&&(this.saved.revision!==context.clip?.revision||this.saved.id!==context.clip?.id)){this.saved=null;this.stopAnimation();this.mode='live';$('pose-ack').checked=false;}
  if(this.saved?.returnPlan&&(this.saved.returnPlan.paused_run_id!==(context.state?.run.status==='paused'?context.state.run.id:null)||this.saved.returnPlan.safety_revision!==context.live?.arms?.safety_revision)){this.stopLocal();}
  if(this.saved&&(!this.draft.fresh()||performance.now()>this.saved.deadline||armNames.some(n=>Math.abs(this.context.live.arms.joints[n].position-this.saved.starts[n])>toRadians(.5)))){
   this.saved=null;this.stopAnimation();this.mode='live';$('pose-ack').checked=false;this.invalidate('步骤预览的起始姿态已失效，请重新预览');
  }
  if(this.executing){const job=context.state?.manual?.arm;if(job?.preview_id===this.executing&&job.status!=='running'){
   this.executing=false;this.invalidate(job.status==='completed'?'目标已到位，请重新调整并预览':`执行未完成：${job.message||job.status}；请重新预览`);
   if(job.status==='completed'){this.draft.edits={};this.mode='live';}else this.mode='edit';
  }}
  this.render();if(!this.animation)this.publish();
 }
 render(){
  const editable=this.editable(),q=['saved-preview','return-preview'].includes(this.mode)&&this.lastFrame?this.lastFrame.targets:this.draft.values(),j=this.context.live?.arms?.joints?.[this.selected],v=q[this.selected];
  for(const id of ['manual-speed','manual-accel'])$(id).disabled=this.context.locked||['saved-preview','return-preview'].includes(this.mode);
  $('pose-motion-summary').textContent=this.mode==='return-preview'?'使用全局返回参数与当前电机限速':this.mode==='saved-preview'?'本步沿用序列中保存的速度':`运动参数 · 速度 ${$('manual-speed').value}% · 加速度 ${$('manual-accel').value}%`;
  $('pose-selected').value=this.selected;$('pose-actual').textContent=j&&this.draft.fresh()?toDegrees(j.position).toFixed(2)+'°':'—';
  $('pose-delta').textContent=j&&Number.isFinite(v)?(toDegrees(v-j.position)>=0?'+':'')+toDegrees(v-j.position).toFixed(2)+'°':'—';
  for(const id of ['pose-angle','pose-slider']){const el=$(id);el.disabled=!editable;if(document.activeElement!==el)el.value=this.invalidTargets[this.selected]??(Number.isFinite(v)?toDegrees(v).toFixed(3):'');if(j?.limits){el.min=toDegrees(j.limits[0]);el.max=toDegrees(j.limits[1]);}}
  $('pose-limits').textContent=j?.limits?`软限位 ${toDegrees(j.limits[0]).toFixed(2)}° ～ ${toDegrees(j.limits[1]).toFixed(2)}° · 电机角度`:'等待软限位';
  $('pose-joint-status').textContent=!this.draft.fresh()?'等待新鲜反馈':j?.fault?'关节故障':j?.enabled?'已使能 · 调节目标不会自动运动':'未使能 · 可编辑与预览';
  const count=Object.keys(this.draft.edits).length;$('pose-draft-count').textContent=this.mode==='return-preview'?'安全位轨迹预览':this.mode==='saved-preview'?'已保存步骤预览':count+' 轴已调整';
  for(const id of ['pose-minus','pose-plus','pose-reset'])$(id).disabled=!editable;
  $('pose-edit').disabled=this.context.locked||this.context.armBusy||!this.draft.fresh();$('pose-undo').disabled=!editable||!this.draft.history.length;
  $('pose-power').disabled=this.context.locked||this.context.armBusy||!this.draft.fresh()||!!j?.enabled;
  for(const b of document.querySelectorAll('[data-pose-step]')){b.disabled=!editable;b.setAttribute('aria-pressed',String(Number(b.dataset.poseStep)===Number($('jog-size').value)));}
  $('pose-preview').disabled=Object.keys(this.invalidTargets).length>0||this.context.locked||this.context.armBusy||!this.draft.fresh()||!count||!this.context.state?.manual_preview_available||['saved-preview','return-preview'].includes(this.mode);
  for(const n of armNames){const sample=this.context.live?.arms?.joints?.[n],value=this.draft.values()[n];
   for(const el of [$('target-'+n),$(`target-range-${n}`)])if(el){el.disabled=!editable;if(document.activeElement!==el)el.value=this.invalidTargets[n]??(sample?toDegrees(value).toFixed(3):'');if(sample?.limits){el.min=toDegrees(sample.limits[0]);el.max=toDegrees(sample.limits[1]);}}
   const delta=$('delta-'+n);if(delta)delta.textContent=sample?`${toDegrees(value-sample.position)>=0?'+':''}${toDegrees(value-sample.position).toFixed(2)}°`:'—';
   const row=$('target-'+n)?.closest('tr');row?.classList.toggle('target-edited',Object.hasOwn(this.draft.edits,n));
   for(const a of ['minus','plus','move'])if($(a+'-'+n))$(a+'-'+n).disabled=!editable;
  }
  $('pose-live').setAttribute('aria-pressed',String(this.mode==='live'));$('pose-edit').setAttribute('aria-pressed',String(this.mode==='edit'));
  $('pose-view-state').hidden=this.mode==='live';$('pose-view-state').textContent=this.mode==='edit'?'目标编辑 · 不发送动作':this.mode==='manual-preview'?'临时目标预览 · 不发送动作':this.mode==='return-preview'?'当前位置 → 安全位 · 不发送动作':'已保存步骤预览 · 不发送动作';
  $('pose-play-toggle').disabled=!this.animation;$('pose-play-toggle').textContent=this.animation?.playing?'暂停预览':'继续预览';$('pose-preview-exit').disabled=!this.animation&&this.mode==='live';$('pose-timeline').disabled=!this.animation;
  const savedMode=['saved-preview','return-preview'].includes(this.mode),returnMode=this.mode==='return-preview',reason=Object.keys(this.invalidTargets).length?'请修正标红的越界或无效目标':this.draft.executionReason({locked:this.context.locked});
  $('pose-ack').disabled=returnMode|| (savedMode?(!this.saved?.viewed||this.context.locked):!!reason);
  if($('pose-ack').disabled)$('pose-ack').checked=false;
  $('pose-execute').disabled=savedMode||!!reason||!$('pose-ack').checked;
  $('pose-execute').textContent=`执行当前目标${count?' · '+count+' 轴':''}`;
  $('pose-ready-reason').textContent=returnMode?'安全位轨迹预览；执行请使用空间视图的「直达安全位」。返回会结束原暂停任务。':savedMode?(this.saved?.viewed?'已查看步骤预览；执行会使能双臂，并沿用已保存的手势和速度。':'正在预览已保存步骤；调节目标暂不可编辑。'):reason||'预览有效 · 确认后执行冻结的目标与速度';
  $('pose-saved-execute').hidden=!this.saved?.frame;
  $('pose-saved-execute').disabled=!this.saved?.viewed||!$('pose-ack').checked||this.context.locked||this.context.armBusy||!this.context.live?.capture_ready||this.context.unsaved;
 }
 publish(frame=null){
  if(frame)this.lastFrame=frame;
  const pose=this.mode==='live'?null:frame||((this.animation&&this.lastFrame)||{targets:this.draft.values()});
  emit('teaching-pose-preview',pose?{...pose,returnPath:this.saved?.returnPlan?{id:this.saved.returnPlan.preview_id,starts:this.saved.starts,targets:this.saved.returnPlan.steps[0].targets}:null,editable:this.mode==='edit'&&this.editable(),mode:this.mode}:null);
 }
 preview(){
  if($('pose-preview').disabled)return;
  const revision=this.draft.revision,targets={...this.draft.edits};
  this.options.run(async()=>{
   const speed=Number($('manual-speed').value),accel=Number($('manual-accel').value);
   const plan=await this.options.api('/manual-preview',{targets,speed_percent:speed,acceleration_percent:accel});
   this.draft.accept(plan,revision);this.saved=null;this.mode='manual-preview';$('pose-ack').checked=false;
   const duration=Math.min(6,Math.max(1.5,plan.duration_s));
   this.play([{label:`当前调节目标 · ${Object.keys(plan.targets).length} 轴 · 几何过渡`,starts:plan.starts,targets:{...plan.starts,...plan.targets},duration}],()=>this.draft.markViewed());
  });
 }
 previewReturn(plan){
  if(!this.draft.fresh()||armNames.some(n=>Math.abs(this.context.live.arms.joints[n].position-plan.starts[n])>toRadians(.5)))throw Error('实测起点已变化，请停稳后重新预览');
  this.stopAnimation();this.mode='return-preview';$('pose-ack').checked=false;
  this.saved={returnPlan:plan,starts:plan.starts,viewed:false,deadline:performance.now()+plan.expires_in_s*1000};
  const hands=Object.fromEntries(['left','right'].filter(s=>this.context.live.hands?.[s]?.sample?.position_raw).map(s=>[s,this.context.live.hands[s].sample.position_raw]));
  this.play(planSegments(plan,plan.starts,hands),()=>{if(this.saved)this.saved.viewed=true;});this.focus();
 }
 previewSaved(plan,frame=null){
  if(!this.draft.fresh())throw Error('请等待完整、新鲜的实测姿态后预览');
  this.stopAnimation();this.mode='saved-preview';$('pose-ack').checked=false;
  const starts=Object.fromEntries(armNames.map(n=>[n,this.context.live.arms.joints[n].position]));
  this.saved={frame,revision:plan.recording_revision,id:plan.recording_id,viewed:false,starts,deadline:performance.now()+120000};
  const hands=Object.fromEntries(['left','right'].filter(s=>this.context.live.hands?.[s]?.sample?.position_raw).map(s=>[s,this.context.live.hands[s].sample.position_raw]));
  const segments=planSegments(plan,starts,hands);
  if(plan.repeat_count>1)segments.forEach(s=>s.label='首轮预览 · '+s.label);
  this.play(segments,()=>{if(this.saved)this.saved.viewed=true;});this.focus();
 }
 play(segments,onViewed){
  this.stopAnimation();this.animation={segments,total:segments.reduce((sum,s)=>sum+s.duration,0),elapsed:0,playing:true,last:performance.now(),onViewed};this.lastFrame=null;
  this.frame();this.animate();this.render();
 }
 animate(){
  cancelAnimationFrame(this.raf);
  const tick=t=>{const a=this.animation;if(!a||!a.playing)return;advancePreview(a,t,this.previewRate,document.hidden);this.frame();if(a.elapsed>=a.total){a.playing=false;this.render();}else this.raf=requestAnimationFrame(tick);};
  this.raf=requestAnimationFrame(tick);
 }
 frame(){
  const a=this.animation;if(!a)return;let elapsed=a.elapsed,s=a.segments.at(-1);
  for(const candidate of a.segments){s=candidate;if(elapsed<=s.duration)break;elapsed-=s.duration;}
  const t=Math.min(1,elapsed/s.duration),targets=interpolatePose(s.starts,s.targets,t),handRaw={};
  for(const side of ['left','right'])if(s.handsTo?.[side])handRaw[side]=s.handsTo[side].map((v,i)=>(s.handsFrom?.[side]?.[i]??v)+(v-(s.handsFrom?.[side]?.[i]??v))*t);
  this.publish({targets,handRaw});const progress=Math.min(1000,Math.round(a.elapsed/a.total*1000));$('pose-timeline').value=progress;$('pose-progress').textContent=Math.round(progress/10)+'%';$('pose-play-label').textContent=s.label+' · 预览节奏不等于实机耗时';
  if(progress===1000){a.onViewed();this.render();}
 }
 execute(){
  if($('pose-execute').disabled)return;
  const plan=this.draft.review;
  this.options.run(async()=>{
   const latest=await this.options.api('/live');this.draft.update(latest);
   const reason=this.draft.executionReason({locked:false});if(reason)throw Error(reason);
   await this.options.api('/manual',{action:'move_preview',preview_id:plan.preview_id,acknowledged:true});
   this.executing=plan.preview_id;this.stopAnimation();this.mode='live';this.invalidate('本次目标已提交，等待反馈');this.options.onExecuted();await this.options.poll();
  });
 }
 executeSaved(){
  if($('pose-saved-execute').disabled)return;
  const saved={...this.saved};
  this.options.run(async()=>{if(!this.leaveForSaved())return;await this.options.api('/execute-step',{id:saved.id,expected_revision:saved.revision,frame_id:saved.frame.id});this.options.onExecuted();await this.options.poll();});
 }
 leaveForSaved(){
  if(Object.keys(this.draft.edits).length&&!window.confirm('当前有未执行的临时关节目标。放弃这些目标并执行已保存的动作？'))return false;
  this.draft.edits={};this.invalidate('请重新调整并预览目标');this.show('live');return true;
 }
 stopLocal(){this.stopAnimation();this.saved=null;this.mode='live';this.invalidate('已停止，请重新预览目标');this.render();this.publish();}
}
