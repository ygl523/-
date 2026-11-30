// Native motor radians are the only editable/command coordinate system.
export const armNames=['left','right'].flatMap(s=>Array.from({length:7},(_,i)=>`arm_${s}_${s==='left'?'L':'R'}${i+1}_Joint`));
export const toDegrees=v=>v*180/Math.PI;
export const toRadians=v=>v*Math.PI/180;
export const blend=t=>{t=Math.max(0,Math.min(1,t));return t*t*t*(10+t*(-15+6*t));};
export function interpolatePose(starts,targets,t){const p=blend(t);return Object.fromEntries(armNames.map(n=>[n,starts[n]+((targets[n]??starts[n])-starts[n])*p]));}

export class PoseDraft {
 constructor(){this.live=null;this.edits={};this.history=[];this.revision=0;this.review=null;this.reviewReason='请先预览目标';}
 update(live){
  this.live=live;
  if(this.review){
   if(!this.fresh())this.invalidate('实测反馈失效，请恢复反馈后重新预览');
   else if(armNames.some(n=>Math.abs(live.arms.joints[n].position-this.review.starts[n])>toRadians(.5)))this.invalidate('实机姿态已变化，请重新预览');
   else if(performance.now()>this.review.deadline)this.invalidate('预览超过两分钟，请重新预览');
  }
 }
 fresh(){return armNames.every(n=>{const j=this.live?.arms?.joints?.[n],stamp=j?.position_timestamp_unix??j?.timestamp_unix;return j?.fresh&&!j.fault&&Number.isFinite(j.position)&&Array.isArray(j.limits)&&Date.now()/1000-stamp>=-.05&&Date.now()/1000-stamp<=.5;});}
 values(){return Object.fromEntries(armNames.map(n=>[n,this.edits[n]??this.live?.arms?.joints?.[n]?.position??0]));}
 remember(){this.history.push({...this.edits});if(this.history.length>50)this.history.shift();}
 invalidate(reason='目标已改变，请重新预览'){this.review=null;this.reviewReason=reason;}
 set(name,value,{clamp=false,remember=true}={}){
  const j=this.live?.arms?.joints?.[name];
  if(!j||!armNames.includes(name)||!Number.isFinite(value))throw Error('关节目标需要有效数字和设备限位');
  const [lo,hi]=j.limits;if(clamp)value=Math.min(hi,Math.max(lo,value));
  if(value<lo||value>hi)throw Error(`目标超出限位 ${toDegrees(lo).toFixed(2)}° 至 ${toDegrees(hi).toFixed(2)}°`);
  if(remember)this.remember();
  if(Math.abs(value-j.position)<toRadians(.001))delete this.edits[name];else this.edits[name]=value;
  this.revision++;this.invalidate();return value;
 }
 load(targets){
  for(const [n,v] of Object.entries(targets)){const j=this.live?.arms?.joints?.[n];if(!j||!Number.isFinite(v)||v<j.limits[0]||v>j.limits[1])throw Error('步骤目标超出当前设备限位：'+n);}
  this.remember();this.edits={};for(const [n,v] of Object.entries(targets))this.set(n,v,{remember:false});
 }
 reset(side=null){this.remember();this.edits=side?Object.fromEntries(Object.entries(this.edits).filter(([n])=>!n.startsWith('arm_'+side+'_'))):{};this.revision++;this.invalidate('已读入实测姿态，请调整目标');}
 undo(){if(!this.history.length)return;this.edits=this.history.pop();this.revision++;this.invalidate();}
 accept(plan,revision){if(revision!==this.revision)throw Error('预览期间目标发生变化，请重新预览');this.review={...plan,revision,deadline:performance.now()+plan.expires_in_s*1000,viewed:false};this.reviewReason='请查看过渡，并确认目标';}
 markViewed(){if(this.review)this.review.viewed=true;}
 executionReason(context={}){
  const review=this.review;
  if(context.locked)return '其他调节、录制或任务正在运行';
  if(!this.fresh())return '等待完整、新鲜的双臂反馈';
  if(this.live.arms.error)return this.live.arms.error;
  if(this.live.arms.moving||this.live.arms.lease_active)return '双臂正在运动或被其他工作台占用';
  if(!review||review.revision!==this.revision)return this.reviewReason;
  if(performance.now()>review.deadline)return '预览超过两分钟，请重新预览';
  if(armNames.some(n=>Math.abs(this.live.arms.joints[n].position-review.starts[n])>toRadians(.5)))return '实机姿态已变化，请重新预览';
  if(!review.viewed)return '请先查看完整过渡或拖动进度到终点';
  if(review.requires_all_enabled&&!this.live.arms.all_enabled)return '多关节同步执行前，请使能双臂全部 14 轴';
  if(Object.keys(review.targets).some(n=>!this.live.arms.joints[n].enabled))return '请先使能目标关节';
  return null;
 }
}

// One cycle of the saved step plan. Waits and hands remain explicit phases.
export function planSegments(plan,starts,initialHands={}){
 let q={...starts},hands=structuredClone(initialHands);const segments=[];
 for(let i=0;i<plan.steps.length;i++){
  let step=plan.steps[i];
  // The executor only combines adjacent hand actions at the same waypoint.
  const nextStep=plan.steps[i+1];
  if(plan.parallel_hands&&step.kind==='hand'&&nextStep?.kind==='hand'&&step.side!==nextStep.side&&step.frame_id===nextStep.frame_id){step={...step,kind:'hands',name:step.name+' / '+nextStep.name,actions:[step,nextStep]};i++;}
  if(step.kind==='trajectory')throw Error('连续轨迹请使用高级编排预览');
  const next={...q,...(step.targets||{})},nextHands=structuredClone(hands);
  if(step.kind==='hand')nextHands[step.side]=step.raw.slice();
  if(step.kind==='hands')for(const action of step.actions||[])nextHands[action.side]=action.raw.slice();
  if(armNames.some(n=>!Number.isFinite(next[n])))throw Error('缺少完整预览姿态');
  segments.push({label:step.name||'步骤',starts:q,targets:next,handsFrom:hands,handsTo:nextHands,
   duration:step.kind==='wait'?Math.min(2,Math.max(.3,step.seconds)):step.kind==='arm'?1.6:.7,kind:step.kind});
  q=next;hands=nextHands;
 }
 if(!segments.length)throw Error('序列没有可预览的步骤');
 return segments;
}
export const previewRates=[.25,.5,1,1.5,2,4];
export function advancePreview(animation,now,rate,hidden=false){
 const delta=Math.min(.1,Math.max(0,(now-animation.last)/1000));
 animation.last=now;
 if(animation.playing&&!hidden)animation.elapsed=Math.min(animation.total,animation.elapsed+delta*rate);
}

