import assert from 'node:assert/strict';
import {test} from 'node:test';
import {stepProgress} from '../web/teaching-step-progress.mjs';
const clip={id:'a',revision:4,capture_mode:'steps',frames:[{id:8,name:'准备'},{id:2,name:'抓取'},{id:14,name:'放置'}]};
function run(status='running'){
 return {id:'r',status,step_index:1,completed:['approach'],plan:{recording_id:'a',recording_revision:4,execution_mode:'single_step',selected_frame_id:2,
 steps:[{id:'approach',kind:'arm',frame_id:2},{id:'left',kind:'hand',frame_id:2},{id:'wait',kind:'wait',frame_id:2}]}};
}
test('stable frame id maps to sequence position, not the execution substep index',()=>{
 assert.deepEqual(stepProgress(clip,run()),{index:1,frameId:2,name:'抓取',status:'running',arrived:true,phase:'双手动作',nextIndex:1,label:'正在执行'});
});
for(const status of ['running','paused','pausing','failed','stopped'])test(`${status} never advances`,()=>assert.equal(stepProgress(clip,run(status)).nextIndex,1));
test('confirmed completion advances and reaches the end without wrapping',()=>{
 assert.equal(stepProgress(clip,run('completed')).nextIndex,2);
 const r=run('completed');r.plan.selected_frame_id=14;r.plan.steps.forEach(s=>s.frame_id=14);
 assert.equal(stepProgress(clip,r).nextIndex,3);
});
test('pending arm arrival is not reported as arrived',()=>{
 const r=run();r.step_index=0;r.completed=[];
 assert.equal(stepProgress(clip,r).arrived,false);
 assert.equal(stepProgress(clip,r).phase,'双臂移动');
});
test('delay remains part of the current step',()=>{
 const r=run();r.step_index=2;
 assert.equal(stepProgress(clip,r).phase,'延时等待');assert.equal(stepProgress(clip,r).nextIndex,1);
});
test('full replay also reports physical waypoint rather than action count',()=>{
 const r=run();r.plan.execution_mode='continuous_replay';delete r.plan.selected_frame_id;
 assert.equal(stepProgress(clip,r).index,1);
});
test('stale versions, different sequences, missing feedback and unknown frames are ignored',()=>{
 assert.equal(stepProgress({...clip,revision:5},run('completed')),null);
 assert.equal(stepProgress({...clip,id:'b'},run()),null);
 assert.equal(stepProgress(clip,null),null);
 const r=run();r.plan.selected_frame_id=99;assert.equal(stepProgress(clip,r),null);
});
test('returning to safety keeps next-step cursor at the first step, without claiming hand completion',()=>{
 const r=run('completed');r.plan.execution_mode='safe_return';r.plan.selected_frame_id=8;r.plan.steps=[{id:'return_safe',kind:'arm',frame_id:8}];r.step_index=0;r.completed=['return_safe'];
 const p=stepProgress(clip,r);assert.equal(p.index,0);assert.equal(p.nextIndex,0);assert.equal(p.label,'已到安全位');assert.equal(p.arrived,true);
});
test('zero return is separate from sequence completion',()=>{
 const r=run('completed');r.plan.execution_mode='zero_return';r.plan.steps=[{id:'return_zero',kind:'arm'}];r.step_index=0;
 assert.equal(stepProgress(clip,r),null);
});
