import {TeachingPoseEditor} from '/teaching-pose.mjs';
import {stepProgress,syncStepSelect,highlightStepCards} from '/teaching-step-progress.mjs';
const $=id=>document.getElementById(id);
// Reuse the existing guarded return handlers in the global device toolbar.
const returnToolbar=document.querySelector('.workspace-device-controls');
if(returnToolbar)for(const id of ['return-zero','return-safe']){const button=$(id);button.classList.add('workspace-return');returnToolbar.append(button);}
const sides=['left','right'], sideLabel=s=>s==='left'?'左':'右';
const channels=['拇指屈伸','拇指侧摆','食指','中指','无名指','小指'];
const jointName=(side,i)=>`arm_${side}_${side==='left'?'L':'R'}${i}_Joint`;
const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let csrf,state,clip=null,draft=null,pending=false,checked='',live=null,gestures=[],stepModules=[],taskModules=[],motionDirty=false,lastLibrary='',stepDirty=null;
let poseEditor=null;
let stepRunKey='',stepRunSeen='',stepRunIndex=0;
const handInitialized={left:false,right:false};
async function api(path,payload){
 if(payload!==undefined&&(['/start','/execute-step','/return-pose','/return-first','/resume'].includes(path)||(path==='/manual'&&/^(enable_|move_)/.test(payload.action||'')))&&!live?.arms?.safety_revision)throw Error('旧版机械臂服务尚未载入保护，请完成现场停机后重新启动。');
 if(payload!==undefined&&!csrf)csrf=(await api('/session')).csrf;
 const r=await fetch('/api/teaching'+path,payload===undefined?{cache:'no-store',signal:AbortSignal.timeout(4000)}:{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload)});
 const d=await r.json();if(!r.ok)throw Error(d.error||'请求失败');return d;
}
function error(e){$('error').textContent=e.message||String(e);$('error').hidden=false;}
function notice(text){$('saved').hidden=false;$('saved').textContent=text;}
const active=()=>!state||!!state.recording||state.worker_active||['running','paused','pausing'].includes(state.run.status);
const busy=()=>pending||active()||state?.manual_active;
const options=()=>({id:clip?.id,expected_revision:clip?.revision,rate:clip?.capture_mode==='steps'?1:.5,repeat_count:clip?.motion_settings?.repeat_count??1,speed_percent:clip?.motion_settings?.speed_percent??10,acceleration_percent:clip?.motion_settings?.acceleration_percent??3});
function fresh(j){const stamp=j?.position_timestamp_unix??j?.timestamp_unix;return !!live&&j?.fresh&&Number.isFinite(stamp)&&Date.now()/1000-stamp>=0&&Date.now()/1000-stamp<=.5;}
function handFresh(side){const sample=live?.hands[side]?.sample;return !!sample&&Date.now()/1000-sample.sample_unix>=0&&Date.now()/1000-sample.sample_unix<=1;}
function controls(){
 const locked=busy();
 renderStepRun();
 for(const id of ['new','library','name','step-name','gesture-left','gesture-right','gesture-save','gesture-copy','step-module','insert-position'])$(id).disabled=locked||stepDirty!==null;
 for(const el of document.querySelectorAll('#global-speed,#global-accel,#smooth-time,#parallel-hands,#task-repeat,#task-auto-return'))el.disabled=locked||stepDirty!==null||clip?.capture_mode!=='steps';
 for(const el of document.querySelectorAll('#steps button,#steps select,#steps input,#gesture-cards button'))el.disabled=locked||motionDirty||(stepDirty!==null&&(el.closest('.step-card')?.dataset.frame!==String(stepDirty)||(el.tagName==='BUTTON'&&!['gestures','cancel-edit','read-targets'].includes(el.dataset.op))));
 for(const el of document.querySelectorAll('[data-op="cancel-edit"]'))el.hidden=Number(el.dataset.frame)!==stepDirty;
 const armReturnReady=!!live&&!live.errors.arms&&live.arms?.safety_revision&&live.arms?.all_enabled&&!live.arms.safety_latched&&!live.arms.enable_settling?.length&&Object.values(live.arms?.joints||{}).length===14&&Object.values(live.arms.joints).every(j=>fresh(j)&&!j.fault)&&!live.arms.moving&&!live.arms.lease_active;
 const pausedReturn=!!state?.paused_return_available;
 const safeReturnLocked=pending||(!pausedReturn&&active())||state?.manual_active||motionDirty||stepDirty!==null||!armReturnReady;
 const returnLocked=locked||motionDirty||stepDirty!==null||!armReturnReady;
 $('return-zero').disabled=returnLocked||!live?.arms?.return_pose_available?.zero;
 $('return-safe').disabled=safeReturnLocked||!live?.arms?.return_pose_available?.safe;
 $('space-return-safe').disabled=$('return-safe').disabled;
 const previewReady=live&&!live.errors.arms&&Object.values(live.arms?.joints||{}).length===14&&Object.values(live.arms.joints).every(j=>fresh(j)&&!j.fault)&&!live.arms.moving&&!live.arms.lease_active;
 $('safe-space-preview').disabled=pending||(!pausedReturn&&active())||state?.manual_active||!state?.return_preview_available||!previewReady||!live?.arms?.return_pose_available?.safe;
 $('safe-return-note').textContent=state?.run.status==='paused'?'任务已暂停；待停止动作收尾后可预览或直达安全位。直达将结束原任务，双手保持当前手势。':state?.run.status==='running'?'任务执行中，请先点击暂停并等待停稳，再预览或直达安全位。':'预览从当前实测姿态出发；直达使用设置安全位，双手保持当前手势。';
 for(const key of ['zero','safe'])$('return-'+key).title=!live?.arms?.return_pose_available?.[key]?'请在设置中配置位置，停机保存并重新启动硬件':(key==='safe'?safeReturnLocked:returnLocked)?'请先暂停任务并等待稳定、无占用的双臂使能反馈':'返回设置中保存的位置；双手保持当前手势';
 
 for(const el of document.querySelectorAll('[data-op="execute"]'))el.disabled=el.disabled||stepDirty!==null||!live?.capture_ready;
 $('save-motion').disabled=locked||stepDirty!==null||clip?.capture_mode!=='steps';
 $('read').disabled=locked||stepDirty!==null||!live||!!live.errors.arms||Object.values(live.arms?.joints||{}).some(j=>!fresh(j))||sides.some(side=>!$('gesture-'+side).value&&(!!live.errors[side]||!handFresh(side)));
 $('confirm').disabled=locked||!draft;$('save').disabled=locked||stepDirty!==null||!draft||!$('confirm').checked;
 $('insert-step').disabled=locked||motionDirty||stepDirty!==null||!$('step-module').value||(clip&&clip.capture_mode!=='steps');
 $('preview').disabled=locked||motionDirty||stepDirty!==null||!clip||clip.frames.length<2;$('play').disabled=locked||motionDirty||stepDirty!==null||!clip||checked!==JSON.stringify(options());
 $('return-first').disabled=locked||stepDirty!==null||motionDirty||state?.run.plan?.recording_revision!==clip?.revision||!clip||!state?.run.plan?.return_groups?.length||state.run.plan.recording_id!==clip.id||state.run.step_index<0||!['stopped','failed','completed'].includes(state.run.status);
 $('pause').disabled=pending||state?.run.status!=='running';$('resume').disabled=pending||state?.run.status!=='paused';
 for(const [top,source] of [['task-save-settings','save-motion'],['task-preview','preview'],['task-start','play']])$(top).disabled=$(source).disabled;
 const receipt=state?.completed_tasks?.[clip?.id],verified=receipt?.revision===clip?.revision&&!!clip;
 const moduleLocked=locked||motionDirty||stepDirty!==null,archiveReady=clip?.capture_mode==='steps'&&clip.frames.length>0;
 $('task-module').disabled=moduleLocked;$('task-module-name').disabled=moduleLocked;
 $('task-module-confirm').disabled=moduleLocked||!archiveReady;
 if(!archiveReady)$('task-module-confirm').checked=false;
 $('task-module-save').disabled=moduleLocked||!archiveReady||!$('task-module-confirm').checked||!$('task-module-name').value.trim();
 $('task-module-load').disabled=moduleLocked||!$('task-module').value;
 $('task-verification-note').textContent=!archiveReady?'请先选择示教序列并保存至少一个步骤。':(motionDirty||stepDirty!==null)?'还有未保存修改，请先保存步骤与参数，再存档。':verified?'已完整执行验证 · 当前保存版本有成功执行记录，可命名存档到「全部任务」。':'待实机验证 · 当前版本尚无完整成功执行记录，仍可命名存档；载入后需核对并单独启动。';
 const manualLocked=pending||active()||!live;
 for(const side of sides){
  const armBusy=manualLocked||live?.arms?.moving||live?.arms?.lease_active||state?.manual?.arm?.status==='running'||!live?.arms?.individual_joint_control;
  const group=Array.from({length:7},(_,i)=>live?.arms?.joints?.[jointName(side,i+1)]),groupFresh=group.every(j=>fresh(j)&&!j.fault);
  $(`enable-arm-${side}`).disabled=!live?.arms?.safety_revision||armBusy||!live?.arms?.single_arm_enable_control||!groupFresh||group.every(j=>j.enabled===true);
  $(`disable-arm-${side}`).disabled=armBusy||!live?.arms?.single_arm_enable_control||!groupFresh||!group.some(j=>j.enabled===true)||!$(`supported-${side}`).checked;
  for(let i=1;i<=7;i++){
   const n=jointName(side,i),j=live?.arms?.joints?.[n],valid=fresh(j)&&!j.fault&&!live?.arms?.error;
   $(`enable-${n}`).disabled=!live?.arms?.safety_revision||armBusy||!valid||j.enabled===true;
   $(`disable-${n}`).disabled=armBusy||!valid||j.enabled!==true||!$(`supported-${side}`).checked;
   // Target edits are gated together by the pose editor, independently of enable.
  }
  const hand=live?.hands[side],handBusy=manualLocked||!handFresh(side)||!!live?.errors[side]||hand?.lease_active||hand?.busy||state?.manual?.[side]?.status==='running';
  $(`hand-apply-${side}`).disabled=handBusy;$(`hand-copy-${side}`).disabled=manualLocked||!handFresh(side);
  $(`hand-preset-${side}`).disabled=handBusy||!$('gesture-'+side).value;
 }
 poseEditor?.refresh({live,state,clip,locked:pending||active()||state?.manual_active,armBusy:!!(live?.arms?.moving||live?.arms?.lease_active),motionActive:active()||state?.manual_active,unsaved:motionDirty||stepDirty!==null});
 $('task-space-preview').disabled=locked||motionDirty||stepDirty!==null||!clip||clip.frames.length<2;
 $('step-space-preview').disabled=locked||motionDirty||stepDirty!==null||!clip?.frames?.[stepRunIndex];
}
function renderStepRun(){
 const valid=clip?.capture_mode==='steps'&&clip.frames.length>0,key=valid?`${clip.id}:${clip.revision}`:'';
 const select=$('step-run-select'),button=$('step-run-next');
 if(key!==stepRunKey){stepRunKey=key;stepRunSeen='';stepRunIndex=0;}
 const zero=state?.run.plan?.execution_mode==='zero_return',safe=state?.run.plan?.execution_mode==='safe_return';
 const taskPhase=state?.run.plan?.steps?.[state.run.step_index]?.task_phase;
 const progress=stepProgress(clip,state?.run),signature=progress?`${state.run.id}:${state.run.status}:${state.run.step_index}`:'';
 if(progress&&signature!==stepRunSeen){stepRunSeen=signature;if(progress)stepRunIndex=progress.nextIndex;}
 const count=valid?clip.frames.length:0,next=valid?clip.frames[stepRunIndex]:null;
 for(const el of [select,$('space-step-select')])syncStepSelect(el,clip,stepRunIndex);
 const editing=motionDirty||stepDirty!==null;
 select.disabled=busy()||editing||!valid;
 $('space-step-select').disabled=select.disabled;
 $('step-space-preview').disabled=busy()||editing||!next;
 $('step-space-preview').title=next?`预览第 ${stepRunIndex+1} 步 · ${next.name||'未命名'}`:'请选择待预览步骤';
 button.disabled=busy()||editing||!next||!live?.capture_ready;
 button.textContent=next?`执行第 ${stepRunIndex+1} 步`:valid?'全部步骤已完成':'执行下一步';
 $('step-run-pause').disabled=pending||state?.run.status!=='running';
 $('step-run-resume').disabled=pending||state?.run.status!=='paused';
 $('step-run-position').textContent=safe?'设置安全位 · '+(state?.run?.message||''):zero?`${state.run.status==='completed'?'已回零位':state.run.status==='running'?'正在回零位':state.run.status==='pausing'?'回零暂停中':state.run.status==='paused'?'回零已暂停':state.run.status==='failed'?'回零失败':'回零已停止'} · 双臂14关节`:progress?`${progress.label} · 第 ${progress.index+1} / ${count} 步 · ${progress.name}`:valid?`待执行 · 第 ${stepRunIndex+1} / ${count} 步 · ${next?.name||''}`:'请先选择示教序列';
 $('step-run-detail').textContent=!state?'反馈连接中断，等待重新确认执行状态':(zero||safe)?state.run.message:progress?`${progress.arrived?'双臂已到位':'双臂尚未确认到位'} · ${progress.status==='completed'?(safe?'双手保持当前手势':'本步双手及延时已完成'):progress.status==='running'?progress.phase:state.run.message}`:'每次点击执行一步，完成后保持。';
 if(taskPhase&&progress){
  const done=state.run.status==='completed';
  $('step-run-position').textContent=done?'整套任务完成 · 已回安全位':state.run.status==='failed'?'任务失败 · 自动返回已停止':state.run.status==='stopped'?'任务已停止':state.run.status==='paused'?'任务已暂停':taskPhase==='return_wait'?'本轮任务完成 · 等待回安全位':'本轮任务完成 · 正在回安全位';
  $('step-run-detail').textContent=!done&&taskPhase==='return_wait'?`剩余 ${Math.ceil(state.run.progress?.remaining_s??10)} 秒 · ${state.run.status==='paused'?'已暂停':'等待中'}`:state.run.message;
 }
 $('task-cycle-status').textContent=state?.run.plan?.execution_mode==='continuous_replay'?`第 ${state.run.cycle||1} / ${state.run.plan.repeat_count||1} 轮`:'等待启动';
 $('step-run-note').textContent=editing?'修改尚未保存，请先保存或取消。':!valid?'在下方选择已保存序列。':!next?'已到序列末尾；如需重新执行，可在待执行步骤中选择第一步。':`下次执行：第 ${stepRunIndex+1} 步 · ${next.name||'未命名'}。选择步骤不会发送动作。`;
 $('return-pose-note').textContent='顶部运行／停止旁的返回按钮使用设置中保存的零位与安全位，与所选序列无关。需先使能双臂并等待稳定；双手保持当前手势，直达不自动避障。';
 highlightStepCards($('steps'),zero||safe||taskPhase?null:progress,next?.id);
}
function clearDraft(){draft=null;$('confirm').checked=false;$('snapshot').textContent='摆好姿态并停稳后点击读取。';controls();}
function gestureOptions(side,selected=''){return '<option value="">保持本步已保存手势</option>'+gestures.filter(g=>g.side===side).map(g=>`<option value="${escape(g.id)}" ${g.id===selected?'selected':''}>${escape(g.name)}</option>`).join('');}
function stepEditor(f,actions){
 return `<div class="step-editor"><p class="footnote">四个目标区独立填写，单位分别为角度与手部原始值。修改后统一「保存本步设置」；保存不驱动设备。</p><div class="control-bar"><button data-op="read-targets" data-group="all" data-frame="${f.id}">一键读取当前双臂双手</button><span class="footnote">覆盖本步四组目标 · 读取后需保存本步设置 · 不驱动设备</span></div><div class="step-target-boxes">${sides.flatMap(side=>[
 `<fieldset class="step-target-box arm-target-box"><legend>${sideLabel(side)}臂目标 <span>J1–J7 · 度 °</span></legend><button data-op="read-targets" data-group="arm-${side}" data-frame="${f.id}">只读入${sideLabel(side)}臂实测</button><div class="step-target-grid">${Array.from({length:7},(_,k)=>{const n=jointName(side,k+1),v=(f.joints[n].position*180/Math.PI).toFixed(5);return `<label>J${k+1}<input type="number" step="any" data-step-joint="${n}" data-original="${v}" value="${v}" aria-label="${sideLabel(side)}臂 J${k+1} 本步目标角度"><small class="step-limit-note"></small></label>`;}).join('')}</div></fieldset>`,
 `<fieldset class="step-target-box hand-target-box"><legend>${sideLabel(side)}手目标 <span>6 通道 · 0–255</span></legend><button data-op="read-targets" data-group="hand-${side}" data-frame="${f.id}">只读入${sideLabel(side)}手实测</button><div class="step-target-grid">${channels.map((label,k)=>{const v=actions.find(a=>a.side===side)?.raw[k]??'';return `<label>${label}<input type="number" min="0" max="255" step="1" data-step-raw="${side}" data-channel="${k}" data-original="${v}" value="${v}" aria-label="${sideLabel(side)}手${label}本步目标"></label>`;}).join('')}</div></fieldset>`]).join('')}</div></div>`;
}
function changedStep(card){card.querySelector('.step-fold').open=true;card.querySelector('.step-fold>summary .badge').textContent='未保存';stepDirty=Number(card.dataset.frame);checked='';notice('本步修改尚未保存，请点击「保存本步设置」或「取消修改」。');controls();}
function inputNumber(el,min=-Infinity,max=Infinity){const v=Number(el.value);if(!el.value.trim()||!Number.isFinite(v)||v<min||v>max)throw Error('请填写有效的'+(el.getAttribute('aria-label')||el.closest('label')?.textContent||'数值'));return v;}
function renderClip(){
 motionDirty=false;stepDirty=null;const m=clip?.motion_settings||{};
 $('task-repeat').value=m.repeat_count??1;$('task-auto-return').checked=!!m.auto_return_safe;$('task-module-confirm').checked=false;$('task-module-name').value=clip?.name||'';$('task-archive-link').hidden=true;
 $('global-speed').value=m.speed_percent??10;$('global-accel').value=m.acceleration_percent??3;$('smooth-time').value=m.smooth_transition_s??.8;$('parallel-hands').checked=!!m.parallel_hands;
 $('name').value=clip?.name||'';$('name').readOnly=!!clip;$('step-name').value=`步骤${(clip?.frames.length||0)+1}`;
 $('step-count').textContent=`${clip?.frames.length||0} 步`;
 $('steps').innerHTML=clip?.frames.length?clip.frames.map((f,i)=>{
  const actions=clip.hand_actions.filter(a=>a.frame_id===f.id);
  return `<li class="step-card" data-frame="${f.id}"><details class="step-fold"><summary><span class="step-number">${String(i+1).padStart(2,'0')}</span><strong>${escape(f.name||'步骤'+(i+1))}</strong><span class="badge">${i===0?'起始位 · ':''}已保存</span><span class="step-summary-meta">双臂 + 双手 · 延时 ${escape(f.delay_s??0)} 秒</span><span class="step-expand-label">展开编辑与操作</span></summary><div class="step-content"><div class="step-title"><span class="step-number">${String(i+1).padStart(2,'0')}</span>${i===0?'<span class="badge safe-pose-badge">起始位</span>':''}<label>步骤名称<input data-step-name="${f.id}" value="${escape(f.name||'步骤'+(i+1))}" maxlength="80"></label></div><p class="footnote">${sides.map(s=>`${sideLabel(s)}臂 °：${Object.entries(f.joints).filter(([n])=>n.startsWith('arm_'+s)).map(([,j])=>(j.position*180/Math.PI).toFixed(1)).join(' / ')}`).join('<br>')}</p><div class="settings-grid">${sides.map(s=>{const a=actions.find(a=>a.side===s);return `<label>${sideLabel(s)}手 · ${escape(a?.raw.join(' / ')||'未配置')}<select data-step-hand="${s}" data-frame="${f.id}">${gestureOptions(s,a?.gesture_id)}</select></label><label>${sideLabel(s)}手完成方式<select data-step-completion="${s}" data-frame="${f.id}"><option value="target_reached" ${a?.completion_condition!=='stable_hold'?'selected':''}>精确到位</option><option value="stable_hold" ${a?.completion_condition==='stable_hold'?'selected':''}>位置稳定后保持（抓取）</option></select></label>`;}).join('')}</div>${stepEditor(f,actions)}<div class="step-tools"><label>本步速度上限 · %<input type="number" min="1" max="100" placeholder="跟随整体" data-step-speed="${f.id}" value="${escape(m.step_speeds?.[String(f.id)]??'')}"></label><label>本步完成后延时 · 秒<input type="number" min="0" max="120" step="0.1" data-step-delay="${f.id}" value="${escape(f.delay_s??0)}"></label><button data-op="gestures" data-frame="${f.id}">保存本步设置</button><button data-op="cancel-edit" data-frame="${f.id}" hidden>取消修改</button><button data-op="export" data-frame="${f.id}">存为模块</button><button data-op="spatial" data-frame="${f.id}">空间预览</button><button data-op="load-target" data-frame="${f.id}">载入双臂调节目标</button><button data-op="execute" data-frame="${f.id}" class="primary">单步执行</button></div><div class="control-bar"><button data-op="up" data-frame="${f.id}" ${i===0?'hidden':''}>↑ 上移</button><button data-op="down" data-frame="${f.id}" ${i===clip.frames.length-1?'hidden':''}>↓ 下移</button><button data-op="duplicate" data-frame="${f.id}">复制一步</button><button data-op="delete" data-frame="${f.id}" class="text-danger">删除</button></div></div></details></li>`;
 }).join(''):'<li class="empty-state">还没有步骤。读取并保存姿态，或从模块库插入。</li>';
 $('insert-position').innerHTML=(clip?.frames||[]).map((f,i)=>`<option value="${i}">第 ${i+1} 步之前 · ${escape(f.name)}</option>`).join('')+`<option value="${clip?.frames.length||0}" selected>序列末尾</option>`;
 checked='';clearDraft();
}
function buildManual(){
 $('arm-controls').innerHTML=sides.map(side=>`<section class="device-card joint-workbench"><div class="panel-heading"><h3>${sideLabel(side)}臂 · 7 关节</h3><button data-copy-arm="${side}">实测值填入目标</button></div><div class="arm-power-actions"><button id="enable-arm-${side}" data-arm-power="enable_arm" data-side="${side}" class="primary">${sideLabel(side)}臂一键使能</button><button id="disable-arm-${side}" data-arm-power="disable_arm" data-side="${side}">${sideLabel(side)}臂一键下使能</button><span class="footnote">编辑不运动 · 统一预览后执行</span></div><div class="table-scroll"><table class="joint-table"><thead><tr><th>关节 / 实测 °</th><th>目标调节 · °</th><th>目标变化</th><th>使能与定位</th></tr></thead><tbody>${Array.from({length:7},(_,k)=>{const n=jointName(side,k+1);return `<tr><td><button class="joint-select" data-joint="${n}" data-action="move">J${k+1}</button><output id="actual-${n}">—</output><small id="status-${n}">未知</small></td><td class="joint-target-cell"><div class="joint-target-line"><button id="minus-${n}" data-joint="${n}" data-action="minus" aria-label="${sideLabel(side)}臂 J${k+1} 目标减少">−</button><input id="target-${n}" type="number" step="0.1" aria-label="${sideLabel(side)}臂 J${k+1} 目标角度" placeholder="等待反馈"><button id="plus-${n}" data-joint="${n}" data-action="plus" aria-label="${sideLabel(side)}臂 J${k+1} 目标增加">＋</button></div><input id="target-range-${n}" data-target-range="${n}" type="range" step="0.1" aria-label="${sideLabel(side)}臂 J${k+1} 目标滑块"></td><td><output class="joint-delta" id="delta-${n}">—</output></td><td><div class="joint-actions"><button id="move-${n}" data-joint="${n}" data-action="move">定位预览</button><button id="enable-${n}" data-joint="${n}" data-action="enable_joint">使能</button><button id="disable-${n}" data-joint="${n}" data-action="disable_joint" data-side="${side}">下使能</button></div></td></tr>`;}).join('')}</tbody></table></div><label class="check-label"><input id="supported-${side}" type="checkbox">已承托${sideLabel(side)}臂，允许该臂下使能</label></section>`).join('');
 $('hand-controls').innerHTML=sides.map(side=>`<section class="device-card"><div class="panel-heading"><h3>${sideLabel(side)}手 · 6 通道</h3><span id="hand-badge-${side}" class="badge">等待反馈</span></div><div class="hand-channels">${channels.map((label,i)=>`<div class="hand-channel"><label for="hand-${side}-${i}">${label}<output id="hand-actual-${side}-${i}">—</output></label><input type="range" id="range-${side}-${i}" min="0" max="255" value="254" aria-label="${sideLabel(side)}手${label}滑块"><input type="number" id="hand-${side}-${i}" min="0" max="255" placeholder="目标" aria-label="${sideLabel(side)}手${label}目标"></div>`).join('')}</div><label>手部速度 · %<input id="hand-speed-${side}" type="number" min="1" max="100" value="30"></label><div class="control-bar"><button id="hand-copy-${side}">填入实测值</button><button id="hand-apply-${side}" class="primary">执行${sideLabel(side)}手目标</button><button id="hand-preset-${side}">执行所选预设</button></div></section>`).join('');
 for(const side of sides){
  $(`supported-${side}`).onchange=controls;
  for(let i=0;i<6;i++){
   $(`hand-${side}-${i}`).oninput=()=>{handInitialized[side]=true;$(`range-${side}-${i}`).value=$(`hand-${side}-${i}`).value;};
   $(`range-${side}-${i}`).oninput=()=>{handInitialized[side]=true;$(`hand-${side}-${i}`).value=$(`range-${side}-${i}`).value;};
  }
  $(`hand-copy-${side}`).onclick=()=>run(async()=>{const latest=await api('/live');if(latest.errors[side])throw Error(latest.errors[side]);fillHand(side,latest.hands[side].sample.position_raw);});
  $(`hand-apply-${side}`).onclick=()=>manual({action:'hand',side,raw:channels.map((_,i)=>numeric(`hand-${side}-${i}`,0,255,true)),speed_percent:numeric(`hand-speed-${side}`,1,100)});
  $(`hand-preset-${side}`).onclick=()=>manual({action:'hand',side,gesture_id:$('gesture-'+side).value,speed_percent:numeric(`hand-speed-${side}`,1,100)});
 }
}
function numeric(id,min,max,integer=false){const text=$(id).value,v=Number(text);if(text.trim()===''||!Number.isFinite(v)||v<min||v>max||(integer&&!Number.isInteger(v)))throw Error(`${$(id).getAttribute('aria-label')||'输入值'}应为 ${min}–${max}${integer?' 的整数':''}`);return v;}
function fillHand(side,raw){handInitialized[side]=true;raw.forEach((v,i)=>{$(`hand-${side}-${i}`).value=v;$(`range-${side}-${i}`).value=v;});}
function renderLive(){
 for(const side of sides){
  for(let i=1;i<=7;i++){
   const n=jointName(side,i),j=live.arms?.joints?.[n],valid=fresh(j);
   $(`actual-${n}`).textContent=valid?(j.position*180/Math.PI).toFixed(2):'—';
   $(`status-${n}`).textContent=!valid?'反馈失效':j.fault?'故障':j.enabled===true?'已使能':j.enabled===false?'未使能':'未知';
   $(`status-${n}`).className=valid&&j.enabled?'enabled-text':'';
   if(j?.limits){$(`target-${n}`).min=(j.limits[0]*180/Math.PI).toFixed(2);$(`target-${n}`).max=(j.limits[1]*180/Math.PI).toFixed(2);}
  }
  if(!handInitialized[side]&&handFresh(side)&&live.hands[side].sample.position_raw?.length===6)fillHand(side,live.hands[side].sample.position_raw);
  channels.forEach((_,i)=>{$(`hand-actual-${side}-${i}`).textContent=handFresh(side)?live.hands[side].sample.position_raw?.[i]??'—':'—';});
  $(`hand-badge-${side}`).textContent=live.hands[side]?.busy?'动作中':live.errors[side]?'等待反馈':'反馈就绪';
 }
 $('arm-health').textContent=live.errors.arms||`${live.arms?.moving?'运动中':'未执行运动'} · ${live.arms?.lease_active?'控制权已被接管':'控制权空闲'}`;
 $('hand-health').textContent=sides.map(side=>`${sideLabel(side)}手：${live.errors[side]||'反馈正常'} · 故障 ${(live.hands[side]?.sample?.fault_raw||[]).join('/')||'未知'}`).join('；');
 $('live-status').textContent=live.capture_ready?'反馈完整':'等待停稳 / 有效反馈';
 $('live-note').textContent=!live.arms?.safety_revision?'旧版机械臂服务尚未载入本次保护；请完成现场停机后重新启动，再执行使能或运动。':live.arms.enable_settling?.length?'使能后正在检查稳定反馈，请等待确认。':!live.arms?.individual_joint_control?'当前机械臂服务尚未加载单关节控制接口；可读取反馈，调节按钮等待服务更新。':live.capture_ready?'反馈可读取。使能、移动和手势执行均由对应按钮触发。':Object.values(live.errors).join('；');
 const jobs=Object.entries(state.manual||{});$('manual-status').textContent=jobs.length?jobs.map(([key,j])=>`${key==='arm'?(j.side?sideLabel(j.side)+'臂':'双臂'):sideLabel(key)+'手'}：${j.message}${j.status==='running'?' · 执行中':''}`).join('\n'):'尚未执行手动调节';
}
async function poll(){[state,live]=await Promise.all([api('/state'),api('/live')]);renderLive();window.dispatchEvent(new CustomEvent('teaching-feedback',{detail:live}));$('connection').textContent='已连接';
 const signature=JSON.stringify(state.library);if(signature!==lastLibrary){lastLibrary=signature;$('library').innerHTML='<option value="">新序列</option>'+state.library.map(c=>`<option value="${escape(c.id)}">${escape(c.name)} · ${c.frame_count}步</option>`).join('');}if($('library').value!==(clip?.id||''))$('library').value=clip?.id||'';
 $('run').textContent=state.recording?'连续录制仍在运行，请先结束录制。':state.run.message;controls();}
async function run(work){if(pending)return;pending=true;$('error').hidden=true;controls();try{await work();}catch(e){error(e);}finally{pending=false;controls();}}
async function manual(payload){return run(async()=>{clearDraft();checked='';await api('/manual',payload);await poll();});}
function gestureSelection(){return Object.fromEntries(sides.filter(s=>$('gesture-'+s).value).map(s=>[s,$('gesture-'+s).value]));}
async function loadGestures(){gestures=(await api('/gestures')).presets;for(const side of sides){const el=$('gesture-'+side),selected=el.value;el.innerHTML='<option value="">读取实测手姿</option>'+gestures.filter(g=>g.side===side).map(g=>`<option value="${escape(g.id)}">${escape(g.name)}</option>`).join('');el.value=selected;}
 $('gesture-cards').innerHTML=gestures.length?gestures.map(g=>`<button class="gesture-card" data-gesture="${escape(g.id)}"><span class="badge">${sideLabel(g.side)}手</span><strong>${escape(g.name)}</strong><small>${g.raw.join(' / ')}</small><span>用于当前步骤 →</span></button>`).join(''):'<p class="empty-state">还没有手势模块，展开下方区域保存一个。</p>';controls();}
async function loadStepModules(){stepModules=(await api('/step-library')).modules;const selected=$('step-module').value;$('step-module').innerHTML='<option value="">请选择步骤模块</option>'+stepModules.map(m=>`<option value="${escape(m.id)}">${escape(m.name)} · 来自 ${escape(m.source.name)}</option>`).join('');$('step-module').value=selected;controls();}
function dirty(){motionDirty=true;checked='';$('preview-note').textContent='设置尚未保存，请先保存整体及各步设置。';controls();}
function mayLeave(){return !motionDirty||window.confirm('尚有未保存的速度设置，放弃这些设置？');}
buildManual();renderClip();
poseEditor=new TeachingPoseEditor({api,run,poll,error,onEdit:()=>{checked='';clearDraft();},onExecuted:()=>{checked='';clearDraft();},enable:joint=>manual({action:'enable_joint',joint})});
$('arm-controls').onclick=e=>{
 const copy=e.target.closest('[data-copy-arm]');if(copy){poseEditor.reset(copy.dataset.copyArm);return;}
 const power=e.target.closest('[data-arm-power]');if(power){manual({action:power.dataset.armPower,side:power.dataset.side,supported:$(`supported-${power.dataset.side}`).checked});return;}
 const b=e.target.closest('[data-joint]');if(!b)return;const {joint,action,side}=b.dataset;
 if(action==='minus'||action==='plus'){poseEditor.nudge(joint,action==='minus'?-1:1);return;}
 if(action==='move'){poseEditor.select(joint);poseEditor.show('edit');poseEditor.focus();return;}
 const payload={action,joint};if(action==='disable_joint')payload.supported=$(`supported-${side}`).checked;manual(payload);
};
// Numeric errors from hand controls are shown locally without sending a request.
for(const side of sides)for(const id of [`hand-apply-${side}`,`hand-preset-${side}`]){const action=$(id).onclick;$(id).onclick=()=>{try{action();}catch(e){error(e);}};}
$('new').onclick=()=>{if(!mayLeave())return;clip=null;$('library').value='';$('saved').hidden=true;renderClip();};
$('library').onchange=()=>{if(!mayLeave()){$('library').value=clip?.id||'';return;}run(async()=>{clip=$('library').value?await api('/recording?id='+encodeURIComponent($('library').value)):null;renderClip();});};
$('read').onclick=()=>run(async()=>{clearDraft();if(clip&&clip.capture_mode!=='steps')throw Error('请新建单步序列，已有连续录制保留不变。');draft=await api('/read-step',{gestures:gestureSelection()});$('snapshot').textContent='已读取并检查停稳 · '+new Date(draft.captured_at*1000).toLocaleTimeString()+'\n'+sides.map(side=>`${sideLabel(side)}臂（度）：${draft.arms[side].map(v=>(v*180/Math.PI).toFixed(2)).join(', ')}\n${sideLabel(side)}手（${draft.hand_sources?.[side]||'实测'}）：${draft.hands[side].join(', ')}`).join('\n');});
$('confirm').onchange=controls;
$('save').onclick=()=>run(async()=>{if(motionDirty)throw Error('请先保存速度设置');clip=await api('/capture-step',{name:$('name').value,step_name:$('step-name').value,confirmed:$('confirm').checked,snapshot_token:draft.token,interval_s:3,...(clip?{id:clip.id,expected_revision:clip.revision}:{})});renderClip();notice(`已保存「${clip.name}」第${clip.frames.length}步；可在下方存为独立模块。`);await poll();});
for(const side of sides)$('gesture-'+side).onchange=()=>{const g=gestures.find(g=>g.id===$('gesture-'+side).value);if(g)fillHand(side,g.raw);clearDraft();};
$('gesture-cards').onclick=e=>{const b=e.target.closest('[data-gesture]');if(!b)return;const g=gestures.find(g=>g.id===b.dataset.gesture);$('gesture-'+g.side).value=g.id;fillHand(g.side,g.raw);clearDraft();notice(`已选择${sideLabel(g.side)}手「${g.name}」。如需立即调整，请点击对应手的“执行所选预设”。`);};
$('gesture-copy').onclick=()=>run(async()=>{const side=$('gesture-side').value,latest=await api('/live');if(latest.errors[side])throw Error(latest.errors[side]);$('gesture-raw').value=latest.hands[side].sample.position_raw.join(', ');});
$('gesture-save').onclick=()=>run(async()=>{const parts=$('gesture-raw').value.trim().split(/[,，\s]+/);if(parts.length!==6||parts.some(v=>!/^\d+$/.test(v)||Number(v)>255))throw Error('请填写六个0–255整数');const g=await api('/save-gesture',{side:$('gesture-side').value,name:$('gesture-name').value,raw:parts.map(Number)});await loadGestures();$('gesture-'+g.side).value=g.id;fillHand(g.side,g.raw);clearDraft();notice(`已保存手势模块「${g.name}」。`);});
$('step-module').onchange=()=>{const m=stepModules.find(m=>m.id===$('step-module').value);$('step-module-note').textContent=m?`${m.name} · 双臂14轴、双手12通道，插入后可独立编辑，不改变源模块。`:'请选择模块';controls();};
$('insert-step').onclick=()=>run(async()=>{clip=await api('/edit-steps',{operation:'insert',module_id:$('step-module').value,index:Number($('insert-position').value),name:$('name').value,...(clip?{id:clip.id,expected_revision:clip.revision}:{})});renderClip();notice('步骤模块已插入；请重新检查顺序和演示路线。');await poll();});
$('steps').onclick=e=>{const b=e.target.closest('[data-op]');if(!b)return;if(b.dataset.op==='load-target'){poseEditor.loadFrame(clip.frames.find(f=>f.id===Number(b.dataset.frame)));return;}const fid=Number(b.dataset.frame),op=b.dataset.op;if(op==='delete'&&!window.confirm('删除当前序列中的这一步？已存入模块库的副本会保留。'))return;run(async()=>{const base={id:clip.id,expected_revision:clip.revision,frame_id:fid};
 if(op==='cancel-edit'){renderClip();notice('已取消本步修改。');return;}
 if(op==='spatial'){await previewSpace(clip.frames.find(f=>f.id===fid));return;}
 if(op==='safe'){await returnPose('safe');return;}
 if(op==='execute'){if(!poseEditor.leaveForSaved())return;await api('/execute-step',base);checked='';notice('正在单步执行；完成本步动作和延时后保持。');await poll();return;}
 if(op==='read-targets'){
  const read=await api('/read-step',{}),card=b.closest('.step-card'),all=b.dataset.group==='all';
  const groups=all?sides.flatMap(side=>[['arm',side],['hand',side]]):[b.dataset.group.split('-')];
  for(const [kind,side] of groups){
   if(kind==='arm'){for(let i=0;i<7;i++)card.querySelector(`[data-step-joint="${jointName(side,i+1)}"]`).value=(read.arms[side][i]*180/Math.PI).toFixed(5);}
   else{for(let i=0;i<6;i++)card.querySelector(`[data-step-raw="${side}"][data-channel="${i}"]`).value=read.hands[side][i];card.querySelector(`[data-step-hand="${side}"]`).value='';}
  }
  changedStep(card);
  notice(all?'已读取当前双臂14轴、双手12通道，填入本步四组目标。尚未保存，请核对后点击「保存本步设置」。':`只填入了${sideLabel(groups[0][1])}${groups[0][0]==='arm'?'臂':'手'}实测值，其他目标保持不变。核对后保存。`);return;}
 if(op==='export'){const name=document.querySelector(`[data-step-name="${fid}"]`).value;await api('/export-step',{...base,name});await loadStepModules();notice(`已将「${name}」保存到步骤模块库，可在其他序列插入。`);return;}
 if(op==='gestures'){
  const card=b.closest('.step-card'),selection=Object.fromEntries([...card.querySelectorAll('[data-step-hand]')].filter(el=>el.value).map(el=>[el.dataset.stepHand,el.value]));
  const completion_modes=Object.fromEntries([...card.querySelectorAll('[data-step-completion]')].map(el=>[el.dataset.stepCompletion,el.value]));
  for(const el of card.querySelectorAll('[data-step-joint]')){const limits=live.arms?.joints?.[el.dataset.stepJoint]?.limits;if(!limits)throw Error('请等待关节限位信息');const value=inputNumber(el)*Math.PI/180;if(value<limits[0]-1e-7||value>limits[1]+1e-7)throw Error(el.getAttribute('aria-label')+'超出软限位');}
  const joint_positions=Object.fromEntries([...card.querySelectorAll('[data-step-joint]')].filter(el=>el.value!==el.dataset.original).map(el=>[el.dataset.stepJoint,inputNumber(el)*Math.PI/180]));
  const hand_raw={};for(const side of sides){const inputs=[...card.querySelectorAll(`[data-step-raw="${side}"]`)];if(!selection[side]&&inputs.some(el=>el.value!==el.dataset.original)){hand_raw[side]=inputs.map(el=>inputNumber(el,0,255));if(hand_raw[side].some(v=>!Number.isInteger(v)))throw Error('手部目标须为0–255整数');}}
  const speed=card.querySelector('[data-step-speed]');
  clip=await api('/update-step',{...base,step_name:card.querySelector('[data-step-name]').value,gestures:selection,completion_modes,joint_positions,hand_raw,delay_s:inputNumber(card.querySelector('[data-step-delay]'),0,120),speed_percent:speed.value.trim()?inputNumber(speed,1,100):null});
 }
 else{let payload={...base,operation:op};if(op==='rename')payload.step_name=document.querySelector(`[data-step-name="${fid}"]`).value;if(op==='up'||op==='down'){const order=clip.frames.map(f=>f.id),i=order.indexOf(fid),j=i+(op==='up'?-1:1);[order[i],order[j]]=[order[j],order[i]];payload={...base,operation:'reorder',order};}clip=await api('/edit-steps',payload);}
 renderClip();notice('步骤已更新，原版本已备份。请重新检查演示。');await poll();});};
$('steps').addEventListener('input',e=>{
 const el=e.target,card=el.closest('.step-card');if(!card||!el.matches('input,select'))return;
 if(el.matches('[data-step-raw]'))card.querySelector(`[data-step-hand="${el.dataset.stepRaw}"]`).value='';
 if(el.matches('[data-step-hand]')){const side=el.dataset.stepHand,g=gestures.find(g=>g.id===el.value),a=clip.hand_actions.find(a=>a.frame_id===Number(card.dataset.frame)&&a.side===side);(g?.raw||a.raw).forEach((v,i)=>{card.querySelector(`[data-step-raw="${side}"][data-channel="${i}"]`).value=v;});}
 changedStep(card);
});
for(const id of ['global-speed','global-accel','smooth-time','parallel-hands','task-repeat','task-auto-return'])$(id).oninput=dirty;
$('save-motion').onclick=()=>run(async()=>{const step_speeds=Object.fromEntries([...document.querySelectorAll('[data-step-speed]')].filter(el=>el.value!=='').map(el=>[el.dataset.stepSpeed,Number(el.value)]));clip=await api('/motion-settings',{id:clip.id,expected_revision:clip.revision,speed_percent:numeric('global-speed',1,100),acceleration_percent:numeric('global-accel',1,100),smooth_transition_s:numeric('smooth-time',.2,10),parallel_hands:$('parallel-hands').checked,repeat_count:inputNumber($('task-repeat'),1,100),auto_return_safe:$('task-auto-return').checked,step_speeds});renderClip();notice('运动设置已保存，请重新检查演示。');await poll();});
$('preview').onclick=()=>run(async()=>{const p=await api('/preview',options());checked=JSON.stringify(options());$('preview-note').textContent=`检查通过，共${p.steps.length}个执行环节。整体速度${p.options.speed_percent}%，加速度${p.options.acceleration_percent}%；双手${p.parallel_hands?'可同时执行':'依次执行'}。共 ${p.repeat_count} 轮；${p.auto_return_safe?'每轮结束等待10秒，双臂回安全位后继续下一轮，末轮返回后保持':'未开启自动回安全位'}。请核对起点与连接路线。`;});
async function previewSpace(frame=null){
 if(motionDirty||stepDirty!==null)throw Error('请先保存或取消步骤与速度修改');
 const plan=await api('/spatial-preview',{...options(),...(frame?{frame_id:frame.id}:{})});poseEditor.previewSaved(plan,frame);
}
$('task-space-preview').onclick=()=>run(()=>previewSpace());
$('step-space-preview').onclick=()=>run(()=>previewSpace(clip?.frames[stepRunIndex]));
for(const [top,source] of [['task-save-settings','save-motion'],['task-preview','preview'],['task-start','play']])$(top).onclick=()=>$(source).click();
async function loadTaskModules(){taskModules=(await api('/task-library')).modules;const selected=$('task-module').value;$('task-module').innerHTML='<option value="">请选择任务存档</option>'+taskModules.map(m=>`<option value="${escape(m.id)}">${escape(m.name)} · ${m.frame_count}步 · ${m.verification?'已验证':'待验证'}</option>`).join('');$('task-module').value=selected;controls();}
$('task-module').onchange=controls;$('task-module-confirm').onchange=controls;$('task-module-name').oninput=controls;
$('task-module-save').onclick=()=>run(async()=>{const item=await api('/archive-task',{id:clip.id,expected_revision:clip.revision,confirmed:$('task-module-confirm').checked,name:$('task-module-name').value});$('task-module-confirm').checked=false;await loadTaskModules();$('task-module').value=item.id;const link=$('task-archive-link');link.href='/tasks.html?archive='+encodeURIComponent(item.id)+'#saved-tasks';link.hidden=false;notice(`已将「${item.name}」存档到主导航「全部任务」· ${item.verification?'已完整执行验证':'待实机验证'}。`);});
$('task-module-load').onclick=()=>run(async()=>{clip=await api('/load-task',{module_id:$('task-module').value});renderClip();await poll();notice('任务模块副本已载入，可独立编辑；检查任务后再启动。');});
$('play').onclick=()=>run(async()=>{if(!poseEditor.leaveForSaved())return;$('task-module-confirm').checked=false;await api('/start',options());checked='';await poll();});
async function returnPose(destination){
 if(!poseEditor.leaveForSaved())return;
 await api('/return-pose',{destination,...(state?.run.status==='paused'?{run_id:state.run.id}:{})});checked='';clearDraft();await poll();
}
$('return-zero').onclick=()=>run(()=>returnPose('zero'));
$('return-safe').onclick=()=>run(()=>returnPose('safe'));
$('space-return-safe').onclick=()=>$('return-safe').click();
$('safe-space-preview').onclick=()=>run(async()=>{const plan=await api('/return-preview',{});poseEditor.previewReturn(plan);});
for(const id of ['step-run-select','space-step-select'])$(id).onchange=()=>{stepRunIndex=Number($(id).value);renderStepRun();};
$('step-run-next').onclick=()=>run(async()=>{const frame=clip?.frames[stepRunIndex];if(!frame||motionDirty||stepDirty!==null)throw Error('请先选择步骤并保存修改');if(!poseEditor.leaveForSaved())return;await api('/execute-step',{id:clip.id,expected_revision:clip.revision,frame_id:frame.id});checked='';await poll();});
for(const [id,action] of [['step-run-pause','pause'],['step-run-resume','resume']])$(id).onclick=()=>run(async()=>{await api('/'+action,{});await poll();});
for(const a of ['pause','resume'])$(a).onclick=()=>run(async()=>{await api('/'+a,{});await poll();});
for(const [id,path] of [['stop','/stop']])$(id).onclick=async()=>{poseEditor.stopLocal();try{await api(path,{});checked='';clearDraft();await poll();}catch(e){error(e);}};
$('return-first').onclick=()=>run(async()=>{if(!poseEditor.leaveForSaved())return;await api('/return-first',{id:clip.id,expected_revision:clip.revision,run_id:state.run.id});checked='';await poll();});
async function tick(){if(!pending)try{await poll();}catch(e){state=null;live=null;checked='';window.dispatchEvent(new CustomEvent('teaching-feedback',{detail:null}));$('live-status').textContent='反馈连接中断';$('live-note').textContent='最后读数已失效，请等待连接恢复。';$('connection').textContent='连接中断';error(e);controls();}setTimeout(tick,300);}
setInterval(controls,250);
async function initializeTeaching(){try{await Promise.all([loadGestures(),loadStepModules(),loadTaskModules()]);const id=new URLSearchParams(location.search).get('recording');if(id){clip=await api('/recording?id='+encodeURIComponent(id));renderClip();notice('任务存档副本已载入，可核对与编辑；尚未启动任何动作。');}}catch(e){error(e);}finally{tick();}}
initializeTeaching();
