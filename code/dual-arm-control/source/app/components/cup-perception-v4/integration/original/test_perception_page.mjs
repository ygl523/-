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

test('live image and candidates clear on stale source or network failure', async () => {
  const html = fs.readFileSync(new URL('../web/index.html', import.meta.url), 'utf8');
  const elements = new Map([...html.matchAll(/id="(perception-[^"]+)"/g)].map(m => {
    const classes = new Set(['hidden']);
    return [m[1], {textContent: '', className: '', src: '',
      classList: {add: x => classes.add(x), remove: x => classes.delete(x), contains: x => classes.has(x)},
      removeAttribute(key) { delete this[key]; }}];
  }));
  let now = 1000, offline = false;
  let payload = {available: true, age_s: .1, image_jpeg_base64: 'frame-one',
    source_camera_serial: 'test-camera', source_frame_id: 12, processing_ms: 50,
    coarse: {detected: true, detections: [{confidence: .91}]},
    v2: {objects: {dispenser: {detected: true}, exposed_cup: {detected: true}},
      candidate_valid_2d: true, stable_2d: true, visible_lower_rim_uv: [178, 272]}};
  const timeouts = [], intervals = [], requests = [];
  const ctx = vm.createContext({
    window: {dispatchEvent() {}}, CustomEvent: class {constructor(type, detail) {this.type=type; this.detail=detail;}},
    document: {getElementById: id => { assert.ok(elements.has(id), id); return elements.get(id); }},
    Image: class { async decode() {} },
    fetch: async (path, options) => {
      requests.push({path, options});
      if (offline) throw Error('offline');
      return {ok: true, json: async () => structuredClone(payload)};
    },
    AbortSignal, performance: {now: () => now},
    setTimeout: fn => timeouts.push(fn), setInterval: fn => intervals.push(fn), console
  });
  vm.runInContext(fs.readFileSync(new URL('../web/perception.js', import.meta.url), 'utf8'), ctx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements.get('perception-coarse').textContent, '检出 · 91.0%');
  assert.match(elements.get('perception-point').textContent, /178.0, 272.0/);
  assert.equal(elements.get('perception-image').src, 'data:image/jpeg;base64,frame-one');
  now = 4100;
  intervals[0]();
  assert.equal(elements.get('perception-point').textContent, '—');
  assert.equal(elements.get('perception-image').src, undefined);
  assert.ok(elements.get('perception-image').classList.contains('hidden'));
  // Same picture may contain a coarse box but no geometrically verified point.
  payload.v2 = {objects: {dispenser: {detected: false, reason: 'insufficient_feature_matches'},
    exposed_cup: {detected: true}}, candidate_valid_2d: false, stable_2d: false, visible_lower_rim_uv: null};
  await timeouts.shift()();
  assert.equal(elements.get('perception-badge').textContent, '粗检出 · 待验证');
  assert.equal(elements.get('perception-point').textContent, '未生成');
  assert.equal(elements.get('perception-dispenser').textContent, '特征匹配不足');
  offline = true;
  await timeouts.shift()();
  assert.equal(elements.get('perception-coarse').textContent, '—');
  assert.equal(elements.get('perception-image').src, undefined);
  assert.ok(requests.every(r => r.path === '/api/perception' && !r.options.method));
});
