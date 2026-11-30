// In-memory DOM verification; no browser or robot interface is controlled.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

test('main camera defaults to same-frame overlay and never keeps expired boxes', async () => {
  const source = fs.readFileSync(new URL('../web/camera-perception.js', import.meta.url), 'utf8');
  const {acceptPerception, renderPerception} = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
  const previousDocument = globalThis.document;
  globalThis.document = {createElement: () => ({})};
  const makeElement = () => {
    const classes = new Set();
    return {src:'', textContent:'', classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)},
      removeAttribute(key){delete this[key];}};
  };
  const image=makeElement(), overlay=makeElement(), options=[];
  const state={card:{querySelector:q=>q==='img'?image:overlay}, select:{prepend:o=>options.unshift(o)},
    mode:'snapshot.jpg', version:0, healthy:true, objectURL:null};
  const data={image_jpeg_base64:'frame-with-boxes',age_s:.2,source_frame_id:100};
  try {
    acceptPerception(state,data,1000);
    assert.equal(state.mode,'perception');
    assert.equal(state.select.value,'perception');
    assert.equal(state.version,1); // Invalidates in-flight raw image request.
    assert.equal(image.src,'data:image/jpeg;base64,frame-with-boxes');
    renderPerception(state,3900);
    assert.equal(image.src,undefined);
    assert.ok(image.classList.contains('hidden'));
    // A manual switch to raw color must survive subsequent detector updates.
    state.mode='snapshot.jpg'; state.select.value='snapshot.jpg'; image.src='raw-image';
    acceptPerception(state,{...data,source_frame_id:110},4000);
    assert.equal(state.mode,'snapshot.jpg');
    assert.equal(image.src,'raw-image');
    assert.equal(options.length,1);
  } finally {globalThis.document=previousDocument;}
});

for (const [revision, label] of [
  ['v7-direct-exposed-cup-yolo11n-20261008', 'v7'],
  ['v9-supplement-direct-exposed-cup-20261009', 'v9']
]) test(`${label} accepts any camera identity and clears stale or repeated frames`, async () => {
  const html = fs.readFileSync(new URL('../web/dashboard.html', import.meta.url), 'utf8');
  const elements = new Map([...html.matchAll(/id="(perception-[^"]+)"/g)].map(m => {
    const classes = new Set(['hidden']);
    return [m[1], {textContent:'', className:'', src:'',
      classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)},
      removeAttribute(key){delete this[key];}}];
  }));
  let now = 1000, offline = false, delayDecode = false, releaseDecode;
  let payload = {available:true,algorithm_version:revision,run_id:'local-test',
    source_camera_serial:'new-local-camera',source_frame_id:12,observed_at_unix:1000,
    processing_ms:50,image_jpeg_base64:'frame-one',
    result:{cup_bbox_xyxy_px:[150,240,206,304],objects:{exposed_cup:{detected:true,confidence:.15}},
      candidate_valid_2d:true,stable_2d:true,cup_center_uv:[178,272]}};
  const timeouts=[],intervals=[],requests=[];
  const ctx=vm.createContext({
    window:{dispatchEvent(){}},CustomEvent:class {},
    document:{getElementById:id=>elements.get(id)},Image:class {async decode(){if(delayDecode) await new Promise(resolve=>{releaseDecode=resolve;});}},
    fetch:async (path,options)=>{
      requests.push({path,options}); if(offline) throw Error('offline');
      return {ok:true,headers:{get:()=>new Date(1000000).toUTCString()},
        json:async()=>path==='/api/cameras'?{cameras:[{serial:'new-local-camera'}]}:structuredClone(payload)};
    },AbortSignal,performance:{now:()=>now},setTimeout:fn=>timeouts.push(fn),setInterval:fn=>intervals.push(fn),console
  });
  vm.runInContext(fs.readFileSync(new URL('../web/perception.js',import.meta.url),'utf8'),ctx);
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(elements.get('perception-point').textContent,/178.0, 272.0/);
  assert.equal(elements.get('perception-image').src,'data:image/jpeg;base64,frame-one');
  assert.equal(elements.get('perception-coarse').textContent, `${label} · YOLO11n 直接检测`);
  now=4100; intervals[0]();
  assert.equal(elements.get('perception-image').src,undefined);
  await timeouts.shift()(); // Repeated frame cannot regain freshness.
  assert.equal(elements.get('perception-image').src,undefined);
  payload.source_frame_id=13; payload.result.candidate_valid_2d=payload.result.stable_2d=false;
  payload.result.cup_center_uv=null;
  payload.result.objects.exposed_cup={detected:false,reason:'insufficient_feature_matches'};
  await timeouts.shift()();
  assert.equal(elements.get('perception-point').textContent,'未生成');
  assert.match(elements.get('perception-reason').textContent,/特征匹配不足/);
  payload.source_frame_id=14; payload.source_camera_serial='old-camera';
  await timeouts.shift()();
  assert.equal(elements.get('perception-image').src,'data:image/jpeg;base64,frame-one');
  assert.equal(elements.get('perception-point').textContent,'未生成');
  // Expiry of the previous image must not cancel a fresh image being decoded.
  now=6000; payload.source_frame_id=15; delayDecode=true;
  const pending=timeouts.shift()();
  await new Promise(resolve=>setImmediate(resolve));
  now=6200; intervals[0]();
  assert.equal(elements.get('perception-image').src,undefined);
  releaseDecode(); await pending; delayDecode=false;
  assert.equal(elements.get('perception-image').src,'data:image/jpeg;base64,frame-one');
  offline=true; await timeouts.shift()();
  assert.equal(elements.get('perception-image').src,undefined);
  assert.ok(requests.every(r=>r.path==='/cup-perception-v7-state.json'&&!r.options.method));
});
