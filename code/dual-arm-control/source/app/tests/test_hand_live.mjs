import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const html=fs.readFileSync(new URL('../web/hand-poses.html',import.meta.url),'utf8');
const source=fs.readFileSync(new URL('../web/hand-live.js',import.meta.url),'utf8').replace(/^import[^\n]+\n/,'');
const catalog=JSON.parse(fs.readFileSync(new URL('../web/hand-presets.json',import.meta.url),'utf8'));
const motion=await import(`data:text/javascript;base64,${Buffer.from(fs.readFileSync(new URL('../web/hand-motion.js',import.meta.url),'utf8')).toString('base64')}`);
class Element {
  constructor(){this.disabled=false;this.checked=false;this.listeners={};this.children=[];this.style={};this.attributes={};this.value='';const c=new Set();this.classList={toggle:(k,on)=>on?c.add(k):c.delete(k),contains:k=>c.has(k)};}
  addEventListener(name,fn){this.listeners[name]=fn;}
  setAttribute(k,v){this.attributes[k]=v;}
  append(...items){this.children.push(...items);}
  click(){if(!this.disabled)return this.listeners.click?.();}
  input(value){this.value=String(value);this.listeners.input?.();}
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
async function harness(stopResult={stopped:true}, side='right') {
  const elements=new Map([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  const requests=[],timeouts=[],intervals=[],frames=new Map(),navigations=[],windowListeners={};
  const state={side,ready:true,lease_active:false,baseline_raw:[254,255,252,254,254,254],busy:false,cooldown_s:0,write_count:0,timestamp_unix:1000,
    profile:{target_execution:true,preset_execution:true,editable_channels:[0,1,2,3,4,5],channel_limits:[0,1,2,3,4,5].map(i=>({index:i,min_raw:0,max_raw:255})),minimum_interval_s:.1,speed_control:{min_scale:1,max_scale:12,default_scale:6,base_interval_s:1.2},direct_control:{available:true,default_speed_percent:50,min_speed_percent:1,max_speed_percent:100}},
    identity:{serial:`test-${side}`,channel:side==='left'?'can0':'can1',can_id:side==='left'?40:39,firmware:[3,0,4]},system:{cameras:[]},
    sample:{sample_unix:999.95,position_raw:[254,255,252,254,254,254],fault_raw:[0,0,0,0,0,0],temperature_c:[28,28,28,28,28,28]}};
  let now=0,fail=false,claimGate=null,nextFrame=0;
  const document={body:new Element(),hidden:false,listeners:{},getElementById:id=>{assert.ok(elements.has(id),id);return elements.get(id);},createElement:()=>new Element(),addEventListener(k,f){this.listeners[k]=f;}};
  const context=vm.createContext({...motion,document,location:{search:`?embed=1&side=${side}`,assign:url=>navigations.push(url)},URLSearchParams,AbortSignal,console,
    window:{addEventListener:(k,f)=>windowListeners[k]=f},performance:{now:()=>now},setTimeout:f=>timeouts.push(f),setInterval:f=>intervals.push(f),
    requestAnimationFrame:f=>{frames.set(++nextFrame,f);return nextFrame;},cancelAnimationFrame:id=>frames.delete(id),
    fetch:async(path,options)=>{
      requests.push({path,options,payload:options.body?JSON.parse(options.body):null});
      if(fail)throw Error('offline');
      path=path.replace('/api/left/','/api/');
      let data;
      if(path==='/hand-presets.json')data=structuredClone(catalog);
      else if(path==='/api/session')data={csrf:'csrf',mode:'hardware',hands:['right','left']};
      else if(path==='/api/state')data=structuredClone(state);
      else if(path==='/api/hands')data={hands:{right:{ready:true,busy:false},left:{ready:true,busy:false},[side]:structuredClone(state)}};
      else if(path==='/api/stop-all'){state.lease_active=false;data={stopped:true,hands:{right:{stopped:true},left:{stopped:true}}};}
      else if(path==='/api/claim'){if(claimGate)await claimGate;state.lease_active=true;data={token:'lease',sequence:0};}
      else if(path==='/api/stop'){state.lease_active=false;data=stopResult;}
      else if(path==='/api/heartbeat')data={alive:true};
      else if(path==='/api/move'){state.write_count++;data={accepted:true,steps:2};}
      else throw Error(path);
      return {ok:true,json:async()=>data};
    }});
  vm.runInContext(source,context);await flush();
  return {e:id=>elements.get(id),state,requests,document,context,frames,navigations,windowListeners,
    number:i=>elements.get('target-channels').children[i].children[1].children[0],
    slider:i=>elements.get('target-channels').children[i].children[2].children[1],
    async poll(){await timeouts.shift()();await flush();},
    async claim(){await elements.get('live-claim').click();},
    advance(ms){now+=ms;intervals.forEach(f=>f());},fail(v=true){fail=v;},gate(p){claimGate=p;},
    step(ms){now+=ms;const todo=[...frames.values()];frames.clear();todo.forEach(f=>f(now));}};
}
test('standard direct targets cover six channels and stay active when hidden',async()=>{
  const h=await harness();assert.ok(h.requests.every(r=>!r.options.method));await h.claim();
  for(let i=0;i<6;i++)h.number(i).input(i*30);
  await h.e('live-execute').click();const p=h.requests.find(r=>r.path==='/api/move').payload;
  assert.equal(p.execution_mode,'direct');assert.equal(p.speed_percent,50);assert.deepEqual(p.target_raw,[0,30,60,90,120,150]);
  h.document.hidden=true;h.document.listeners.visibilitychange();assert.equal(h.state.lease_active,true);
  assert.equal(h.requests.filter(r=>r.path==='/api/stop').length,0);
});
test('speed changes and replacement goals are allowed during an existing task',async()=>{
  const h=await harness();await h.claim();h.state.busy=true;h.state.motion={mode:'direct',target_sent:true,speed_percent:50};await h.poll();
  h.e('motion-speed').input(100);h.number(0).input(0);assert.equal(h.e('live-execute').disabled,false);
  await h.e('live-execute').click();assert.equal(h.requests.find(r=>r.path==='/api/move').payload.speed_percent,100);
});
test('invalid raw drafts never execute',async()=>{
 const h=await harness();await h.claim();for(const x of ['',256,-1,1.5]){h.number(2).input(x);assert.equal(h.e('live-execute').disabled,true);}
 assert.equal(h.state.write_count,0);
});
test('page connection loss preserves the server task and recovers ownership',async()=>{
 const h=await harness();await h.claim();h.fail();await h.poll();assert.equal(h.e('live-execute').disabled,true);assert.equal(h.state.lease_active,true);
 h.fail(false);await h.poll();assert.equal(h.e('live-execute').disabled,false);assert.equal(h.requests.filter(r=>r.path==='/api/claim').length,1);
});
test('left hand routes remain independent, switching pages does not stop tasks',async()=>{
 const h=await harness({stopped:true},'left');await h.claim();h.number(0).input(80);await h.e('live-execute').click();
 assert.equal(h.requests.find(r=>r.path==='/api/left/move').payload.target_raw[0],80);
 await h.e('select-right').click();assert.equal(h.state.lease_active,true);assert.deepEqual(h.navigations,['/hand-poses.html?embed=1&side=right']);
 assert.equal(h.requests.filter(r=>r.path==='/api/left/stop').length,0);
});
test('explicit both-hand stop remains available during tasks',async()=>{
 const h=await harness();await h.claim();h.state.busy=true;await h.poll();await h.e('live-stop-all').click();
 assert.equal(h.state.lease_active,false);assert.equal(h.requests.filter(r=>r.path==='/api/stop-all').length,1);
});
test('wrong hand identity cannot redirect a control request',async()=>{
 const h=await harness({stopped:true},'left');h.state.side='right';h.state.identity.can_id=39;await h.poll();
 assert.equal(h.e('live-execute').disabled,true);assert.equal(h.requests.filter(r=>r.path.includes('/move')).length,0);
});
