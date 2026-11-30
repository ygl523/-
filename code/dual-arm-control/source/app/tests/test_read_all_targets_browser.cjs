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
const report='app/reports/read-all-targets-20261106/';
const click=async selector=>{await until(`!document.querySelector(${JSON.stringify(selector)}).disabled`);await evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);};
await call('browsingContext.setViewport',{context,viewport:{width:1600,height:1100},devicePixelRatio:1});
await call('browsingContext.navigate',{context,url:'http://127.0.0.1:18865/teaching.html',wait:'complete'});
await until('document.getElementById("connection").textContent==="已连接"');
await evaluate(`(async()=>{
 const csrf=(await(await fetch('/api/teaching/session')).json()).csrf;
 const post=async(path,p)=>{const r=await fetch('/api/teaching/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(p)});const d=await r.json();if(!r.ok)throw Error(d.error);return d;};
 let c;for(let i=0;i<2;i++){const snap=await post('read-step',{});c=await post('capture-step',{...(c?{id:c.id,expected_revision:c.revision}:{}),name:'一键读取验收',step_name:'原步骤'+i,snapshot_token:snap.token,confirmed:true});}
 c=await post('update-step',{id:c.id,expected_revision:c.revision,frame_id:c.frames[0].id,joint_positions:{arm_left_L1_Joint:.05,arm_right_R1_Joint:-.04},hand_raw:{left:[180,181,182,183,184,185],right:[190,191,192,193,194,195]}});
 window.fixtureClip=c;window.posts=[];window.failRead=false;
 const original=fetch;window.fetch=(u,o)=>{if(o?.method==='POST'){posts.push({url:String(u),body:JSON.parse(o.body)});if(failRead&&String(u).endsWith('/read-step'))return Promise.resolve(new Response(JSON.stringify({error:'测试：手部反馈失效'}),{status:400,headers:{'Content-Type':'application/json'}}));}return original(u,o);};
})()`);
await until('[...document.getElementById("library").options].some(o=>o.value===fixtureClip.id)');
await evaluate(`const el=document.getElementById('library');el.value=fixtureClip.id;el.dispatchEvent(new Event('change'));`);
await until('document.querySelectorAll(".step-card").length===2');
await evaluate(`window.card=document.querySelector('.step-card');card.querySelector('details').open=true;window.values=()=>[...card.querySelectorAll('[data-step-joint],[data-step-raw]')].map(e=>e.value);window.oldValues=values();window.otherValues=[...document.querySelectorAll('.step-card')[1].querySelectorAll('input,select')].map(e=>e.value);`);
await evaluate(`for(const [selector,value] of [['[data-step-name]','保留我的名称'],['[data-step-delay]','2.5'],['[data-step-speed]','7']]){const e=card.querySelector(selector);e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));}for(const e of card.querySelectorAll('[data-step-hand]')){e.selectedIndex=1;e.dispatchEvent(new Event('input',{bubbles:true}));}`);
await click('[data-group="all"]');
await until(`!document.querySelector('[data-group="all"]').disabled&&document.getElementById('saved').textContent.includes('双臂14轴')`);
assert(await evaluate(`[...card.querySelectorAll('[data-step-joint]')].length===14&&[...card.querySelectorAll('[data-step-joint]')].every(e=>Number(e.value)===0)`));
assert(await evaluate(`[...card.querySelectorAll('[data-step-raw]')].length===12&&[...card.querySelectorAll('[data-step-raw]')].every(e=>Number(e.value)===254)`));
assert(await evaluate(`[...card.querySelectorAll('[data-step-hand]')].every(e=>e.value==='')`));
assert(await evaluate(`card.querySelector('[data-step-name]').value==='保留我的名称'&&card.querySelector('[data-step-delay]').value==='2.5'&&card.querySelector('[data-step-speed]').value==='7'`));
assert(await evaluate(`JSON.stringify(otherValues)===JSON.stringify([...document.querySelectorAll('.step-card')[1].querySelectorAll('input,select')].map(e=>e.value))`));
assert(await evaluate(`posts.length===1&&posts[0].url.endsWith('/read-step')`));
assert.equal(await evaluate(`(async()=>{const c=await(await fetch('/api/teaching/recording?id='+fixtureClip.id)).json();return c.revision;})()`),await evaluate('fixtureClip.revision'));
await evaluate(`card.querySelector('.step-editor').scrollIntoView({block:'center'})`);await wait(300);await shot(report+'read-all-desktop.png');
// A failed acquisition must retain every edited input.
await evaluate(`const e=card.querySelector('[data-step-raw="left"]');e.value='210';e.dispatchEvent(new Event('input',{bubbles:true}));window.beforeFailure=values();window.failRead=true;`);
await click('[data-group="all"]');await until(`!document.getElementById('error').hidden`);
assert(await evaluate(`JSON.stringify(beforeFailure)===JSON.stringify(values())`));
await evaluate('window.failRead=false');
// Existing group read still changes only the requested group.
await click('[data-group="arm-left"]');await until(`!document.querySelector('[data-group="all"]').disabled`);
assert.equal(await evaluate(`card.querySelector('[data-step-raw="left"]').value`),'210');
await click('[data-op="cancel-edit"]');await until('document.querySelectorAll(".step-fold[open]").length===0');
await evaluate(`window.card=document.querySelector('.step-card');card.querySelector('details').open=true;`);
assert(await evaluate(`JSON.stringify(values())===JSON.stringify(oldValues)`));
await click('[data-group="all"]');await until(`!document.querySelector('[data-group="all"]').disabled`);
await click('[data-op="gestures"]');await until('document.querySelectorAll(".step-fold[open]").length===0');
const saved=await state(`await(await fetch('/api/teaching/recording?id='+fixtureClip.id)).json()`);
assert(saved.frames[0].joints.arm_left_L1_Joint.position===0&&saved.frames[0].joints.arm_right_R1_Joint.position===0);
assert(saved.hand_actions.filter(a=>a.frame_id===saved.frames[0].id).every(a=>a.raw.every(v=>v===254)));
assert.deepEqual(saved.frames[1],await state('fixtureClip.frames[1]'));
assert(await evaluate(`posts.every(p=>['/read-step','/update-step'].some(path=>p.url.endsWith(path)))`),'No enable or motion commands');
await call('browsingContext.setViewport',{context,viewport:{width:390,height:844},devicePixelRatio:1});
await evaluate(`document.querySelector('.step-fold').open=true;document.querySelector('[data-group="all"]').scrollIntoView({block:'center'})`);await wait(300);
assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+2'));await shot(report+'read-all-mobile.png');
assert.deepEqual(errors.filter(e=>e.type==='javascript'),[]);
fs.writeFileSync(report+'browser.json',JSON.stringify({passed:true,checks:['one read for 26 targets','clear both gesture selections','preserve name delay speed and other steps','no implicit save','failed read preserves inputs','single group regression','cancel restores','save persists and collapses','no actuation','mobile fit'],errors},null,2));
console.log('read all targets browser checks passed');
}finally{if(started)await call('session.end').catch(()=>{});ws.close();}
})().catch(e=>{console.error(e.stack||e);ws.close();process.exitCode=1});
