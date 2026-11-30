// Offline DOM checks: no browser, camera or motor service is contacted.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

function setup({ready=false,switchMode=false,action='open',failure=false}={}) {
  const html=fs.readFileSync(new URL('../web/launch.html',import.meta.url),'utf8');
  const elements=new Map([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],{hidden:true,textContent:'',href:'',listeners:{},addEventListener(k,fn){this.listeners[k]=fn;}}]));
  const state={id:'dataset',name:'相机数据采集',mode:'vision',url:'http://127.0.0.1:8790/',
    ready,requires_switch:switchMode,busy:false,job:null,dataset:{count:20,target:50,output:'/batch'}};
  const requests=[],timers=[],navigation=[];
  const context=vm.createContext({document:{querySelector:q=>elements.get(q.slice(1))},URLSearchParams,
    location:{search:'?module=dataset'+(action!=='open'?'&action='+action:''),replace:url=>navigation.push(url)},
    setTimeout:fn=>timers.push(fn),console,
    fetch:async(path,options)=>{
      requests.push({path,options});let data=state;
      if(path==='/api/system-control/session')data={csrf:'token'};
      else if(options?.method==='POST') {
        if(failure)return {ok:false,status:409,json:async()=>({error:'相机启动失败'})};
        if(switchMode&&path.endsWith('/open'))data={requires_switch:true};
        else if(ready&&path.endsWith('/open'))data={ready:true,url:state.url};
        else {state.busy=true;state.job={id:'job1',status:'running',module:'dataset',phase:'正在启动采集服务'};data={job:state.job};}
      }
      return {ok:true,status:200,json:async()=>structuredClone(data)};
    }
  });
  vm.runInContext(fs.readFileSync(new URL('../web/launch.js',import.meta.url),'utf8'),context);
  return {state,elements,requests,timers,navigation,context};
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));

test('one UI entry posts startup then navigates only after readiness',async()=>{
  const {state,requests,timers,navigation,elements}=setup();await settle();
  assert.equal(navigation.length,0);
  assert.equal(requests.filter(r=>r.options?.method==='POST').length,1);
  const post=requests.find(r=>r.options?.method==='POST');
  assert.equal(post.path,'/api/modules/dataset/open');
  assert.equal(post.options.headers['X-CCF-CSRF'],'token');
  state.busy=false;state.ready=true;state.job.status='succeeded';
  await timers.shift()();await settle();
  assert.deepEqual(navigation,['http://127.0.0.1:8790/']);
  assert.match(elements.get('launch-detail').textContent,/20 \/ 50/);
  assert.equal(requests.filter(r=>r.options?.method==='POST').length,1);
});

test('running module immediately opens without repeated startup requests',async()=>{
  const {navigation,requests}=setup({ready:true});await settle();
  assert.deepEqual(navigation,['http://127.0.0.1:8790/']);
  assert.ok(requests.every(r=>!r.path.includes('/api/capture')));
});

test('errors are displayed and retry remains available',async()=>{
  const {elements,navigation}=setup({failure:true});await settle();
  assert.equal(navigation.length,0);
  assert.equal(elements.get('launch-retry').hidden,false);
  assert.equal(elements.get('launch-error').textContent,'相机启动失败');
});

test('hardware switch has a visible explicit button before restarting services',async()=>{
  const {elements,requests}=setup({switchMode:true});await settle();
  assert.equal(elements.get('launch-switch').hidden,false);
  assert.match(elements.get('launch-detail').textContent,/已保存图像保留/);
  assert.ok(requests.every(r=>!r.path.includes('switch-hardware')));
  await elements.get('launch-switch').listeners.click();await settle();
  assert.ok(requests.some(r=>r.path.endsWith('/switch-hardware')));
});

test('stop entry keeps user on retained-data result rather than reopening collector',async()=>{
  const {state,elements,timers,navigation,requests}=setup({action:'stop'});await settle();
  state.busy=false;state.job.status='succeeded';state.ready=false;state.dataset=null;
  await timers.shift()();await settle();
  assert.equal(navigation.length,0);
  assert.match(elements.get('launch-message').textContent,/数据保留/);
  assert.equal(elements.get('launch-again').hidden,false);
  assert.ok(requests.some(r=>r.path.endsWith('/stop')));
});

test('new-batch entry waits for explicit batch switch before entering',async()=>{
  const {state,timers,navigation,requests}=setup({ready:true,action:'new-batch'});await settle();
  assert.equal(navigation.length,0);
  assert.ok(requests.some(r=>r.path.endsWith('/new-batch')));
  state.busy=false;state.job.status='succeeded';state.dataset={count:0,target:50,output:'/new-batch'};
  await timers.shift()();await settle();
  assert.deepEqual(navigation,['http://127.0.0.1:8790/']);
});

test('module links preserve side and leave unrelated pages and exports alone',async()=>{
  const previous=globalThis.location;globalThis.location={href:'http://127.0.0.1:8765/'};
  try {
    const source=fs.readFileSync(new URL('../web/module-links.js',import.meta.url),'utf8');
    const {moduleForUrl,launcherUrl}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
    assert.equal(moduleForUrl('http://127.0.0.1:8790/'),'dataset');
    assert.equal(moduleForUrl('http://127.0.0.1:8781/?side=right'),'right-waypoints');
    assert.equal(moduleForUrl('http://127.0.0.1:8780/hand-poses.html?side=left'),'hands-left');
    assert.equal(moduleForUrl('/task2-perception.html'),'task2-perception');
    assert.equal(moduleForUrl('http://127.0.0.1:8790/dataset.zip'),null);
    assert.equal(moduleForUrl('https://example.org/'),null);
    assert.equal(launcherUrl('dataset'),'http://127.0.0.1:8765/launch.html?module=dataset');
  }finally{globalThis.location=previous;}
});
