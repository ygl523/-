import test from 'node:test';
import assert from 'node:assert/strict';
import {PoseDraft,armNames,toRadians,interpolatePose,planSegments,previewRates,advancePreview} from '../web/teaching-pose-state.mjs';
const n=armNames[0];
test('preview speed changes preserve progress and scale only elapsed animation time',()=>{
 const a={playing:true,last:1000,total:10,elapsed:2};
 advancePreview(a,1100,.25);assert.equal(a.elapsed,2.025);
 advancePreview(a,1200,4);assert.equal(a.elapsed,2.425);
 assert.deepEqual(previewRates,[.25,.5,1,1.5,2,4]);
});
test('paused or hidden preview does not advance; resume never catches up hidden time',()=>{
 const a={playing:false,last:0,total:1,elapsed:.25};
 advancePreview(a,3000,4);assert.equal(a.elapsed,.25);
 a.playing=true;advancePreview(a,8000,4,true);assert.equal(a.elapsed,.25);
 advancePreview(a,8050,1);assert.equal(a.elapsed,.3);
 advancePreview(a,18050,4);assert.equal(a.elapsed,.7);
 advancePreview(a,18150,4);assert.equal(a.elapsed,1);
});
const live=()=>({arms:{joints:Object.fromEntries(armNames.map(n=>[n,{position:0,fresh:true,limits:[-1,1],enabled:true,position_timestamp_unix:Date.now()/1000}])),all_enabled:true}});
const prepared=()=>{const d=new PoseDraft();d.update(live());d.set(n,.1);d.accept({preview_id:'one',targets:{[n]:.1},starts:Object.fromEntries(armNames.map(n=>[n,0])),expires_in_s:120},d.revision);return d;};
test('polling preserves edited targets; clamp, undo, reset share state',()=>{const d=prepared();d.update(live());assert.equal(d.values()[n],.1);d.set(n,2,{clamp:true});assert.equal(d.values()[n],1);assert.equal(d.review,null);d.undo();assert.equal(d.values()[n],.1);assert.throws(()=>d.set(n,NaN));assert.throws(()=>d.set(n,2));d.reset();assert.equal(d.values()[n],0);});
test('execution requires review, viewing, fresh baseline and enables',()=>{let d=prepared();assert.match(d.executionReason(),/查看/);d.markViewed();assert.equal(d.executionReason(),null);d.live.arms.joints[n].enabled=false;assert.match(d.executionReason(),/使能/);d=prepared();d.markViewed();d.review.requires_all_enabled=true;d.live.arms.all_enabled=false;assert.match(d.executionReason(),/14/);d=prepared();d.markViewed();const v=live();v.arms.joints[armNames[10]].position=toRadians(.6);d.update(v);assert.equal(d.review,null);assert.match(d.executionReason(),/变化/);});
test('stale feedback, expiry and edits invalidate frozen review',()=>{let d=prepared();d.review.deadline=-1;d.update(live());assert.equal(d.review,null);d=prepared();const s=live();s.arms.joints[n].position_timestamp_unix-=1;d.update(s);assert.equal(d.review,null);d=prepared();const revision=d.revision;d.set(n,.2);assert.throws(()=>d.accept({},revision));});
test('native radians interpolate continuously with all unedited joints retained',()=>{const a=Object.fromEntries(armNames.map(n=>[n,.2]));assert.equal(interpolatePose(a,{[n]:.6},0)[n],.2);assert.equal(interpolatePose(a,{[n]:.6},.5)[n],.4);assert.equal(interpolatePose(a,{[n]:.6},1)[armNames[1]],.2);});
test('saved plan retains arm, hand, explicit wait and parallel hand semantics',()=>{const starts=Object.fromEntries(armNames.map(n=>[n,0]));const steps=[{kind:'arm',name:'到位',targets:{[n]:.2}},{kind:'hand',name:'左手',side:'left',frame_id:1,raw:[10,20,30,40,50,60]},{kind:'hand',name:'右手',side:'right',frame_id:1,raw:[20,30,40,50,60,70]},{kind:'wait',name:'等待',seconds:10}];const parallel=planSegments({steps,parallel_hands:true},starts);assert.equal(parallel.length,3);assert.equal(parallel[1].kind,'hands');assert.equal(parallel[1].handsTo.left[0],10);assert.equal(parallel[1].handsTo.right[0],20);assert.equal(parallel[2].targets[n],.2);assert.equal(planSegments({steps},starts).length,4);assert.throws(()=>planSegments({steps:[]},starts));});
