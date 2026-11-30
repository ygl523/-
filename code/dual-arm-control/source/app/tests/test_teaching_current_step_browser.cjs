// Run only against the isolated teaching_simulator.py fixture, never hardware.
const fs=require('fs'),assert=require('node:assert/strict');
const ws=new WebSocket(process.env.CCF_BIDI_WEBSOCKET||'ws://127.0.0.1:9227/session');let seq=0;const pending=new Map(),errors=[];
ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(!p)return;pending.delete(m.id);m.type==='error'?p.reject(Error(m.error+': '+m.message)):p.resolve(m.result);}else if(m.method==='log.entryAdded'&&m.params.level==='error')errors.push(m.params);};
const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{await new Promise((r,j)=>{ws.onopen=r;ws.onerror=j;});let started=false;
try{await call('session.new',{capabilities:{alwaysMatch:{}}});started=true;await call('session.subscribe',{events:['log.entryAdded']});const tree=await call('browsingContext.getTree'),context=tree.contexts[0].context;
const evaluate=async expression=>{const r=await call('script.evaluate',{expression,target:{context},awaitPromise:true});if(r.type==='exception')throw Error(JSON.stringify(r.exceptionDetails));return r.result?.value;};
const state=async expression=>JSON.parse(await evaluate('(async()=>JSON.stringify('+expression+'))()'));
const until=async(expression,ms=12000)=>{const end=Date.now()+ms;while(Date.now()<end){if(await evaluate(expression))return;await wait(150);}throw Error('Timed out '+expression);};
const shot=async path=>{const s=await call('browsingContext.captureScreenshot',{context,origin:'viewport',format:{type:'image/png'}});fs.writeFileSync(path,Buffer.from(s.data,'base64'));};
const report='app/reports/teaching-current-step-20261106/';
const fill=async(id,value)=>evaluate(`(()=>{const e=document.getElementById(${JSON.stringify(id)});e.value=${JSON.stringify(String(value))};e.dispatchEvent(new Event('change',{bubbles:true}));})()`);
await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1000},devicePixelRatio:1});
await call('browsingContext.navigate',{context,url:'http://127.0.0.1:18865/teaching.html',wait:'complete'});
await until('document.getElementById("connection").textContent==="已连接"');
await evaluate(`(async()=>{
 const csrf=(await(await fetch('/api/teaching/session')).json()).csrf;
 const post=async(path,p)=>{const r=await fetch('/api/teaching/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(p)});const d=await r.json();if(!r.ok)throw Error(d.error);return d;};
 let c;
 for(let i=0;i<30;i++){const snap=await post('read-step',{});c=await post('capture-step',{...(c?{id:c.id,expected_revision:c.revision}:{}),name:'30步定位验收',step_name:'工序 '+(i+1),snapshot_token:snap.token,confirmed:true});}
 window.fixtureClip=c;window.testRun=null;window.testPosts=[];
 const original=window.fetch;
 window.fetch=async(u,o)=>{if(o?.method==='POST')testPosts.push(String(u));const r=await original(u,o);if(String(u)==='/api/teaching/state'&&testRun){const data=await r.json();data.run={...data.run,...testRun};return new Response(JSON.stringify(data),{status:r.status,headers:r.headers});}return r;};
 window.setExecution=(index,status='running',substep=0)=>{const f=fixtureClip.frames[index];testRun={id:'ui-progress-test',status,step_index:substep,message:'模拟执行反馈',completed:substep>0?['arm']:[],plan:{recording_id:fixtureClip.id,recording_revision:fixtureClip.revision,execution_mode:'continuous_replay',steps:[{id:'arm',kind:'arm',frame_id:f.id},{id:'hand',kind:'hand',frame_id:f.id},{id:'wait',kind:'wait',frame_id:f.id}]}};};
})()`);
await until('[...document.getElementById("library").options].some(o=>o.value===fixtureClip.id)');
await fill('library',await evaluate('fixtureClip.id'));
await until('document.querySelectorAll(".step-card").length===30');
await fill('step-run-select',21);
const jump=async()=>{await evaluate(`document.querySelector('a[href="#sequence-panel"]').click()`);await wait(950);};
const visible=async index=>{const rect=await state(`(()=>{const c=document.querySelectorAll('.step-card')[${index}];return {top:c.getBoundingClientRect().top,bottom:c.querySelector('summary').getBoundingClientRect().bottom,nav:document.querySelector('.teaching-topbar').getBoundingClientRect().bottom,viewport:innerHeight,focused:document.activeElement===c.querySelector('summary')};})()`);assert(rect.top>=rect.nav&&rect.bottom<rect.viewport,JSON.stringify(rect));assert(rect.focused);};
await jump();await visible(21);
assert.equal(await evaluate('document.querySelectorAll(".step-current").length'),0);
await evaluate(`setExecution(21);window.scrollTo({top:0,behavior:'instant'});`);
await until(`document.querySelector('.step-current')?.dataset.frame===String(fixtureClip.frames[21].id)`);
assert.equal(await evaluate('scrollY'),0,'Execution updates must not move the page automatically');
assert.equal(await evaluate(`document.querySelector('.step-execution-badge:not([hidden])').textContent`),'正在执行 · 双臂移动');
await jump();await visible(21);
assert.equal(await evaluate('document.querySelectorAll(".step-fold[open]").length'),0);
await shot(report+'executing-desktop.png');
for(const [substep,label] of [[1,'双手动作'],[2,'延时等待']]){
 await evaluate(`setExecution(21,'running',${substep})`);
 await until(`document.querySelector('.step-execution-badge:not([hidden])')?.textContent==='正在执行 · ${label}'`);
 assert.equal(await evaluate('document.querySelectorAll(".step-current").length'),1);
}
await evaluate('setExecution(22)');
await until(`document.querySelector('.step-current')?.dataset.frame===String(fixtureClip.frames[22].id)`);
assert.equal(await evaluate(`document.querySelectorAll('.step-card')[21].hasAttribute('aria-current')`),false);
await jump();await visible(22);
for(const [status,label] of [['paused','已暂停'],['failed','执行失败'],['stopped','已停止'],['completed','已完成']]){
 await evaluate(`setExecution(22,'${status}')`);
 await until(`document.querySelector('.step-execution-badge:not([hidden])')?.textContent==='${label}'`);
 assert.equal(await evaluate(`document.querySelector('.step-current').dataset.executionStatus`),status);
}
// Completed actual step wins over a separately selected next-step cursor.
await fill('step-run-select',3);await jump();await visible(22);
await evaluate(`setExecution(22,'paused');document.documentElement.dataset.theme='light'`);
await until(`document.querySelector('.step-current')?.dataset.executionStatus==='paused'`);
await jump();await shot(report+'paused-light.png');
await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});await wait(400);
await jump();await visible(22);
assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'));
await shot(report+'paused-mobile.png');
// Old revision, global zero return and lost feedback do not claim a sequence step.
await evaluate(`testRun.plan.recording_revision='stale'`);
await until('document.querySelectorAll(".step-current").length===0');
await evaluate(`setExecution(22);testRun.plan.execution_mode='zero_return';testRun.plan.steps=[{id:'zero',kind:'arm'}]`);
await wait(600);assert.equal(await evaluate('document.querySelectorAll(".step-current").length'),0);
await evaluate(`testRun=null`);await wait(600);
await fill('step-run-select',5);await jump();await visible(5);
assert.equal(await evaluate('testPosts.length'),0,'Highlights and navigation never send control requests');
assert.deepEqual(errors.filter(e=>e.type==='javascript'),[]);
fs.writeFileSync(report+'browser.json',JSON.stringify({passed:true,steps:30,checks:['selected step fallback','executing step highlight','arm/hand/wait labels','advance clears old marker','paused/failed/stopped/completed labels','actual step wins over selection','navigation below sticky toolbar','keyboard focus','no automatic scrolling','collapsed steps preserved','old revision ignored','global return not a sequence step','dark/light/mobile','no control requests'],errors},null,2));
console.log('Current step highlighting and navigation passed');
}finally{if(started)await call('session.end');ws.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
