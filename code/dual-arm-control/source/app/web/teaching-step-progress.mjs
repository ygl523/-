// Keep native option nodes stable while feedback refreshes in the background.
// Comparing innerHTML is unreliable: browsers serialize disabled as disabled="".
const selectKeys=new WeakMap();
export function highlightStepCards(container,progress,nextFrameId){
 for(const card of container.querySelectorAll('.step-card')){
  const current=!!progress&&Number(card.dataset.frame)===progress.frameId;
  card.classList.toggle('step-current',current);
  card.dataset.nextStep=String(Number(card.dataset.frame)===nextFrameId);
  if(current){card.setAttribute('aria-current','step');card.dataset.executionStatus=progress.status;}
  else{card.removeAttribute('aria-current');delete card.dataset.executionStatus;}
  let badge=card.querySelector('.step-execution-badge');
  if(!badge){badge=document.createElement('span');badge.className='step-execution-badge';card.querySelector('.step-fold>summary strong').after(badge);}
  badge.hidden=!current;
  const label=current?`${progress.label}${progress.status==='running'?' · '+progress.phase:''}`:'';
  if(badge.textContent!==label)badge.textContent=label;
 }
}

export function syncStepSelect(select,clip,index){
 const frames=clip?.capture_mode==='steps'?clip.frames:[],count=frames?.length||0;
 const key=JSON.stringify([clip?.id,clip?.revision,(frames||[]).map(f=>[f.id,f.name])]);
 if(selectKeys.get(select)!==key){
  const fragment=document.createDocumentFragment();
  if(count){
   frames.forEach((f,i)=>fragment.append(new Option(`第 ${i+1} / ${count} 步 · ${i===0?'起始位 · ':''}${f.name||'步骤'+(i+1)}`,String(i))));
   const end=new Option('全部步骤已完成',String(count));end.disabled=true;fragment.append(end);
  }else fragment.append(new Option('请选择示教序列',''));
  select.replaceChildren(fragment);selectKeys.set(select,key);
 }
 const value=count?String(index):'';
 if(select.value!==value)select.value=value;
}

// Only confirmed completion advances the next-step cursor. Frame IDs are stable
// across ordering changes; the recording revision guards against stale progress.
export function stepProgress(clip,run){
 if(!clip?.frames?.length||clip.capture_mode!=='steps'||!run?.plan||run.plan.recording_id!==clip.id||run.plan.recording_revision!==clip.revision)return null;
 const plan=run.plan,step=plan.steps?.[run.step_index];
 const fid=['single_step','safe_return'].includes(plan.execution_mode)?plan.selected_frame_id:step?.frame_id;
 const index=clip.frames.findIndex(f=>f.id===fid);
 if(index<0)return null;
 const status=run.status,completed=status==='completed';
 const arm=plan.steps.find(s=>s.kind==='arm'&&s.frame_id===fid);
 const arrived=!!arm&&!!run.completed?.includes(arm.id);
 const phase=step?.kind==='wait'?'延时等待':step?.kind==='hand'?'双手动作':step?.kind==='arm'?'双臂移动':'准备执行';
 return {index,frameId:fid,name:clip.frames[index].name||`步骤${index+1}`,status,arrived,phase,
  nextIndex:plan.execution_mode==='safe_return'||completed&&plan.auto_return_safe?0:completed?index+1:index,
  label:completed?(plan.execution_mode==='safe_return'?'已到安全位':'已完成'):status==='paused'?'已暂停':status==='pausing'?'暂停中':status==='failed'?'执行失败':status==='stopped'?'已停止':plan.execution_mode==='safe_return'?'正在返回安全位':'正在执行'};
}
