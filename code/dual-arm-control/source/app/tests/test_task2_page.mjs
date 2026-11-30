// Offline UI checks only; these do not launch a browser or call robot services.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

function setup(search='',task=2) {
  const html=fs.readFileSync(new URL(`../web/task${task}.html`,import.meta.url),'utf8');
  const elements=new Map([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],{
    textContent:'',innerHTML:'',hidden:false,disabled:false,value:'',dataset:{},listeners:{},
    addEventListener(name,fn){this.listeners[name]=fn;}
  }]));
  const config=JSON.parse(fs.readFileSync(new URL(`../deploy/task${task}-control.json`,import.meta.url),'utf8'));
  config.poses={};config.initial_pose=null;config.tcp_in_flange_m=null;
  for(const point of Object.values(config.keypoints)){point.reference_pose=null;point.apply_adjustment_in_reference=false;}
  for(const leg of Object.keys(config.routes))config.routes[leg]=[];
  const payload={config,run:{status:'idle',step_index:-1,completed:[],events:[],message:'等待配置'},
    worker_active:false,steps:[{id:'a',name:'重新感知封口杯 cup_coverd',kind:'sense'}],
    readiness:{ready:false,reasons:['识别系统尚未支持 cup_coverd']},
    perception:{available:true,same_source_frame:true,observed_at_unix:Date.now()/1000,objects:{cup:{unique:true,count:1},target:{unique:false,count:0},cup_coverd:null}},
    arm:{joints:{}},hand:{ready:true,sample:{position_raw:[200,128,200,254,254,254]}}};
  const requests=[],timers=[],intervals=[],handlers={};
  const context=vm.createContext({
    document:{hidden:false,querySelector:q=>elements.get(q.slice(1)),querySelectorAll:()=>[]},
    structuredClone,Date,console,URLSearchParams,location:{search},setTimeout:fn=>timers.push(fn),setInterval:fn=>intervals.push(fn),
    fetch:async(path,opts)=>{
      requests.push({path,opts});
      if(task===3)path=path.replace('/api/task3/','/api/');
      if(handlers[path])return handlers[path](opts);
      let data=payload;
      if(path==='/api/session')data={csrf:'token'};
      if(path==='/api/config') {payload.config=JSON.parse(opts.body);data=payload.config;}
      return {ok:true,status:200,json:async()=>structuredClone(data)};
    }
  });
  vm.runInContext(fs.readFileSync(new URL(`../web/task${task}.js`,import.meta.url),'utf8'),context);
  return {context,elements,payload,requests,timers,intervals,handlers};
}

test('task-two page clearly blocks incomplete runs and displays exact sealed label',async()=>{
  const {elements,requests}=setup();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(elements.get('start').disabled,true);
  assert.match(elements.get('objects').innerHTML,/cup_covered/);
  assert.match(elements.get('objects').innerHTML,/待识别系统更新/);
  assert.match(elements.get('keypoints').innerHTML,/封口机放置位/);
  assert.match(elements.get('routes').innerHTML,/封口机退让/);
  assert.ok(requests.every(r=>r.path==='/api/state'&&!r.opts?.method));
});

test('management perception image uses the same annotated snapshot and clears on expiry',async()=>{
  const {context,elements,payload,intervals,requests}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.perception.image_jpeg_base64='all-three-boxes';
  payload.perception.objects.cup_coverd={unique:true,count:1};
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(elements.get('camera').src,'data:image/jpeg;base64,all-three-boxes');
  assert.equal(elements.get('camera').hidden,false);
  assert.match(elements.get('objects').innerHTML,/cup_covered/);
  assert.ok(requests.every(r=>r.path!=='/camera.jpg'));
  vm.runInContext('state.perception.observed_at_unix=Date.now()/1000-3',context);
  intervals[0]();
  assert.equal(elements.get('camera').hidden,true);
  assert.equal(elements.get('camera').src,'');
});

test('all four keypoints retain independent XYZ and orientation offsets with recorded base height',async()=>{
  const {context,elements,payload}=setup();await new Promise(resolve=>setImmediate(resolve));
  const html=elements.get('keypoints').innerHTML;
  assert.equal([...html.matchAll(/目标偏移 X \/ Y \/ Z/g)].length,4);
  assert.equal([...html.matchAll(/姿态微调 R \/ P \/ Y/g)].length,4);
  assert.match(html,/参考位的夹取中心肩心高度加Z偏移/);
  assert.doesNotMatch(html,/固定肩心 Z|z_m/);
  vm.runInContext('updatePath({dataset:{path:JSON.stringify(["keypoints","pickup","offset_m"]),type:"vector",scale:"1000"},value:"15 / 20 / 5"})',context);
  assert.equal(vm.runInContext('draft.keypoints.pickup.offset_m[0]',context),.015);
  assert.equal(vm.runInContext('draft.keypoints.pickup.offset_m[1]',context),.020);
  assert.equal(vm.runInContext('draft.keypoints.pickup.offset_m[2]',context),.005);
  assert.equal(vm.runInContext('draft.keypoints.sealer.offset_m[0]',context),payload.config.keypoints.sealer.offset_m[0]);
});

test('unsaved edits survive polling and disable launch until saved',async()=>{
  const {context,elements,payload}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.readiness={ready:true,reasons:[]};
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(elements.get('start').disabled,false);
  vm.runInContext('draft.sealing_wait_s=7;markDirty()',context);
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(vm.runInContext('draft.sealing_wait_s',context),7);
  assert.equal(elements.get('start').disabled,true);
  assert.match(elements.get('dirty').textContent,/未保存/);
  await elements.get('save').listeners.click();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(payload.config.sealing_wait_s,7);
  assert.equal(elements.get('dirty').textContent,'已保存');
});

test('running task freezes editor and stop remains available',async()=>{
  const {context,elements,payload}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.run.status='running';payload.run.step_index=0;payload.worker_active=true;
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(elements.get('editor').disabled,true);
  assert.equal(elements.get('pause').disabled,false);
  assert.equal(elements.get('stop').disabled,false);
  assert.equal(elements.get('start').disabled,true);
});

test('reference fallback remains visible when perception is unavailable and launch is ready',async()=>{
  const {context,elements,payload}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.readiness={ready:true,reasons:[]};payload.perception.available=false;
  payload.steps=[{id:'a',name:'封口后抓取位',reference_fallback:true,dynamic:false}];
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(elements.get('start').disabled,false);
  assert.match(elements.get('readiness').innerHTML,/识别不满足或解算失败时使用参考位保底/);
  assert.match(elements.get('timeline').innerHTML,/参考位保底/);
  assert.doesNotMatch(elements.get('timeline').innerHTML,/感知解算/);
});

test('preview shows reference-only targets and the recognition failure reason',async()=>{
  const {elements,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  handlers['/api/preview']=async()=>({ok:true,status:200,json:async()=>({
    issues:[],execution_mode:'reference_only',fallbacks:[{reason:'等待 target 三帧稳定'}],
    deferred:['封口后检查'],steps:[{name:'未封口抓取位',reference_fallback:true}],
    solutions:{pickup:{mode:'reference_fallback',targets:{arm_right_R1_Joint:.5}}}
  })});
  await elements.get('preview').listeners.click();
  assert.equal(elements.get('preview-result').hidden,false);
  assert.match(elements.get('preview-result').textContent,/参考位保底预览完成/);
  assert.match(elements.get('preview-result').textContent,/等待 target 三帧稳定/);
  assert.match(elements.get('preview-result').textContent,/arm_right_R1_Joint/);
});

test('names and diagnostics are escaped before HTML rendering',async()=>{
  const {context,elements,payload}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.readiness.reasons=['<img src=x onerror=bad()>'];
  payload.config.poses.x={name:'<script>bad()</script>',targets:{}};
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.ok(!elements.get('readiness').innerHTML.includes('<img'));
  assert.match(elements.get('readiness').innerHTML,/&lt;img/);
  assert.ok(!elements.get('initial-pose').innerHTML.includes('<script>'));
  assert.ok(!elements.get('pose-library').innerHTML.includes('<script>'));
});

test('capture saves directly even with incomplete edits and preserves the draft',async()=>{
  const {context,elements,payload,requests,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  vm.runInContext('draft.tcp_in_flange_m=[1,2];draft.sealing_wait_s=7;markDirty()',context);
  elements.get('new-pose-name').value='刚采集的位置';
  handlers['/api/capture']=async opts=>{
    assert.equal(JSON.parse(opts.body).name,'刚采集的位置');
    payload.config.poses.new={name:'刚采集的位置',targets:{arm_right_R1_Joint:0}};
    return {ok:true,status:200,json:async()=>structuredClone(payload.config)};
  };
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{capture:'via'}})}});
  assert.ok(!requests.some(r=>r.path==='/api/config'));
  assert.equal(vm.runInContext('draft.poses.new.name',context),'刚采集的位置');
  assert.equal(vm.runInContext('draft.sealing_wait_s',context),7);
  assert.deepEqual(Array.from(vm.runInContext('draft.tcp_in_flange_m',context)),[1,2]);
  assert.match(elements.get('pose-library').innerHTML,/刚采集的位置/);
  assert.match(elements.get('library-notice').textContent,/已采集并保存/);
  assert.equal(elements.get('new-pose-name').value,'');
  assert.equal(elements.get('editor').disabled,false);
  assert.match(elements.get('dirty').textContent,/未保存/);
});

test('late pre-capture poll cannot replace a newly saved pose library',async()=>{
  const {context,elements,payload,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  const stale=structuredClone(payload);let release;
  handlers['/api/state']=()=>new Promise(resolve=>{release=()=>resolve({ok:true,json:async()=>stale});});
  const polling=vm.runInContext('poll()',context);
  payload.config.poses.fresh={name:'新采集',targets:{}};
  vm.runInContext('adopt('+JSON.stringify(payload.config)+')',context);
  release();await polling;
  assert.equal(vm.runInContext('draft.poses.fresh.name',context),'新采集');
  assert.match(elements.get('pose-count').textContent,/1 个/);
  assert.match(elements.get('pose-library').innerHTML,/新采集/);
});

test('deletion persists, clears local references and keeps unrelated unsaved edits',async()=>{
  const {context,elements,payload,requests,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.config.poses.remove={name:'删除我',targets:{}};
  payload.config.initial_pose='remove';payload.config.keypoints.pickup.reference_pose='remove';
  payload.config.routes.approach=[{pose_id:'remove',before_hand:'prepare',after_hand:null,wait_s:2}];
  vm.runInContext('adopt('+JSON.stringify(payload.config)+');draft.sealing_wait_s=7;markDirty()',context);
  handlers['/api/delete-poses']=async opts=>{
    assert.deepEqual(JSON.parse(opts.body),{pose_ids:['remove']});
    delete payload.config.poses.remove;payload.config.initial_pose=null;payload.config.keypoints.pickup.reference_pose=null;
    payload.config.routes.approach[0].pose_id=null;
    return {ok:true,status:200,json:async()=>structuredClone(payload.config)};
  };
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{deletePose:'remove'}})}});
  assert.equal(vm.runInContext('draft.initial_pose',context),null);
  assert.equal(vm.runInContext('draft.keypoints.pickup.reference_pose',context),null);
  assert.equal(vm.runInContext('draft.routes.approach[0].pose_id',context),null);
  assert.equal(vm.runInContext('draft.routes.approach[0].wait_s',context),2);
  assert.equal(vm.runInContext('draft.sealing_wait_s',context),7);
  assert.match(elements.get('pose-count').textContent,/0 个/);
  assert.match(elements.get('library-notice').textContent,/已删除/);
  assert.ok(requests.some(r=>r.path==='/api/delete-poses'));
  assert.equal(elements.get('editor').disabled,false);
});

test('capture failure remains visible beside the library and leaves editing enabled',async()=>{
  const {elements,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  handlers['/api/capture']=async()=>({ok:false,status:409,json:async()=>({error:'等待右臂七轴新鲜反馈'})});
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{capture:'via'}})}});
  assert.match(elements.get('library-notice').textContent,/等待右臂/);
  assert.match(elements.get('library-notice').className,/warn/);
  assert.equal(elements.get('editor').disabled,false);
});

test('expired session refreshes once before capture, without replaying accepted operations',async()=>{
  const {elements,payload,handlers,requests}=setup();await new Promise(resolve=>setImmediate(resolve));
  let attempts=0;
  handlers['/api/capture']=async()=>{
    attempts++;
    if(attempts===1)return {ok:false,status:403,json:async()=>({error:'会话校验失败'})};
    payload.config.poses.new={name:'新位姿',targets:{}};
    return {ok:true,status:200,json:async()=>structuredClone(payload.config)};
  };
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{capture:'via'}})}});
  assert.equal(attempts,2);
  assert.equal(requests.filter(r=>r.path==='/api/session').length,2);
  assert.match(elements.get('pose-library').innerHTML,/新位姿/);
  assert.match(elements.get('library-notice').textContent,/已采集并保存/);
});

test('reteach updates the same pose while preserving unsaved name and parameters',async()=>{
  const {context,elements,payload,requests,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  payload.config.poses.old={name:'原名称',targets:{arm_right_R1_Joint:.1}};
  payload.config.initial_pose='old';
  vm.runInContext('adopt('+JSON.stringify(payload.config)+');draft.poses.old.name="新名称草稿";draft.sealing_wait_s=7;markDirty()',context);
  handlers['/api/reteach-pose']=async opts=>{
    assert.deepEqual(JSON.parse(opts.body),{pose_id:'old',expected_targets:{arm_right_R1_Joint:.1}});
    payload.config.poses.old.targets.arm_right_R1_Joint=.2;
    return {ok:true,status:200,json:async()=>structuredClone(payload.config)};
  };
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{reteachPose:'old'}})}});
  assert.equal(vm.runInContext('draft.poses.old.targets.arm_right_R1_Joint',context),.2);
  assert.equal(vm.runInContext('draft.poses.old.name',context),'新名称草稿');
  assert.equal(vm.runInContext('draft.initial_pose',context),'old');
  assert.equal(vm.runInContext('draft.sealing_wait_s',context),7);
  assert.match(elements.get('teach-notice').textContent,/重新示教并保存/);
  assert.ok(!requests.some(r=>r.path==='/api/config'));
});

test('capture inserts into the chosen gap and preserves unrelated unsaved edits',async()=>{
  const {context,elements,payload,handlers}=setup();await new Promise(resolve=>setImmediate(resolve));
  vm.runInContext('draft.sealing_wait_s=9;markDirty()',context);
  elements.get('insert-leg').value='to_final';elements.get('insert-gap').value='0';elements.get('insert-name').value='搬运抬高位';
  handlers['/api/insert-pose']=async opts=>{
    assert.deepEqual(JSON.parse(opts.body),{leg:'to_final',index:0,name:'搬运抬高位',expected_route:[],expected_endpoints:[null,null]});
    payload.config.poses.new={name:'搬运抬高位',targets:{}};
    payload.config.routes.to_final=[{pose_id:'new',before_hand:null,after_hand:null,wait_s:0}];
    return {ok:true,status:200,json:async()=>structuredClone(payload.config)};
  };
  await elements.get('editor').listeners.click({target:{closest:()=>({id:'insert-save',disabled:false,dataset:{}})}});
  assert.equal(vm.runInContext('draft.routes.to_final[0].pose_id',context),'new');
  assert.equal(vm.runInContext('draft.sealing_wait_s',context),9);
  assert.equal(elements.get('insert-name').value,'');
  assert.match(elements.get('teach-notice').textContent,/已采集并插入/);
});

test('inserting into an unsaved route requires saving it without discarding the draft',async()=>{
  const {context,elements,requests}=setup();await new Promise(resolve=>setImmediate(resolve));
  vm.runInContext('draft.routes.approach.push({pose_id:null,before_hand:null,after_hand:null,wait_s:0});markDirty()',context);
  elements.get('insert-leg').value='approach';elements.get('insert-gap').value='0';elements.get('insert-name').value='new';
  await elements.get('editor').listeners.click({target:{closest:()=>({id:'insert-save',disabled:false,dataset:{}})}});
  assert.ok(!requests.some(r=>r.path==='/api/insert-pose'));
  assert.match(elements.get('teach-notice').textContent,/先保存编排/);
  assert.equal(vm.runInContext('draft.routes.approach.length',context),1);
});

test('navigation insertion shortcut preselects route and gap without capture',async()=>{
  const {elements,requests}=setup('?insert_leg=to_final&insert_index=0');await new Promise(resolve=>setImmediate(resolve));
  assert.equal(elements.get('insert-leg').value,'to_final');assert.equal(elements.get('insert-gap').value,'0');
  assert.ok(requests.every(r=>!r.opts?.method));
});


test('inserting with an unsaved endpoint requires saving the route context',async()=>{
  const {context,elements,requests}=setup();await new Promise(resolve=>setImmediate(resolve));
  vm.runInContext('draft.initial_pose="new-start";markDirty()',context);
  elements.get('insert-leg').value='approach';elements.get('insert-gap').value='0';elements.get('insert-name').value='new';
  await elements.get('editor').listeners.click({target:{closest:()=>({id:'insert-save',disabled:false,dataset:{}})}});
  assert.ok(!requests.some(r=>r.path==='/api/insert-pose'));
  assert.match(elements.get('teach-notice').textContent,/先保存编排/);
});


for(const task of [2,3])test(`task ${task} exposes six-axis adjustments and independent reference switches with save and reset`,async()=>{
  const {context,elements,payload}=setup('',task);await new Promise(resolve=>setImmediate(resolve));
  const count=task===2?4:8,html=elements.get('keypoints').innerHTML;
  assert.equal([...html.matchAll(/class="pose-adjustment"/g)].length,count);
  assert.equal([...html.matchAll(/data-type="boolean"/g)].length,count);
  assert.equal([...html.matchAll(/固定参考轨迹模式下也生效/g)].length,count);
  assert.equal([...html.matchAll(/<input type="number"/g)].length,count*6);
  const key=task===2?'pickup':'button_press';
  vm.runInContext(`updatePath({dataset:{path:JSON.stringify(['keypoints','${key}','offset_m',0]),type:'number',scale:'1000'},value:'1.5'});updatePath({dataset:{path:JSON.stringify(['keypoints','${key}','orientation_offset_deg',2]),type:'number',scale:'1'},value:'2'});updatePath({dataset:{path:JSON.stringify(['keypoints','${key}','apply_adjustment_in_reference']),type:'boolean'},checked:true});`,context);
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.equal(vm.runInContext(`draft.keypoints.${key}.offset_m[0]`,context),.0015);
  assert.equal(vm.runInContext(`draft.keypoints.${key}.orientation_offset_deg[2]`,context),2);
  assert.equal(vm.runInContext(`draft.keypoints.${key}.apply_adjustment_in_reference`,context),true);
  await elements.get('save').listeners.click();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(payload.config.keypoints[key].apply_adjustment_in_reference,true);
  assert.equal(payload.config.keypoints[key].offset_m[0],.0015);
  assert.equal(Object.values(payload.config.keypoints).filter(p=>p.apply_adjustment_in_reference).length,1);
  await elements.get('editor').listeners.click({target:{closest:()=>({disabled:false,dataset:{resetAdjustment:key}})}});
  assert.deepEqual(Array.from(vm.runInContext(`draft.keypoints.${key}.offset_m`,context)),[0,0,0]);
  assert.deepEqual(Array.from(vm.runInContext(`draft.keypoints.${key}.orientation_offset_deg`,context)),[0,0,0]);
  assert.equal(vm.runInContext(`draft.keypoints.${key}.apply_adjustment_in_reference`,context),true);
  assert.match(elements.get('dirty').textContent,/未保存/);
  // Uncheck uses checked=false, regardless of the checkbox's default string value.
  vm.runInContext(`updatePath({dataset:{path:JSON.stringify(['keypoints','${key}','apply_adjustment_in_reference']),type:'boolean'},checked:false,value:'on'})`,context);
  assert.equal(vm.runInContext(`draft.keypoints.${key}.apply_adjustment_in_reference`,context),false);
});

test('task-three page exposes real model thresholds and selected right-button measured depth',async()=>{
  const {context,elements,payload}=setup('',3);await new Promise(resolve=>setImmediate(resolve));
  const bbox=[300,100,310,110];
  payload.perception={printer:{available:true,model_loaded:true,same_source_frame:true,
    observed_at_unix:Date.now()/1000,algorithm_version:'task3-printer-button-yolo11n-20261010',
    confidence_thresholds:{label_printer:.475,button:.4},image_jpeg_base64:'real-annotated-frame',
    result:{objects:{printer:{count:1},button:{count:2}}},right_button:{available:true,bbox_xyxy_px:bbox,center_uv:[305,105]},
    observations:{objects:[{label:'button',bbox_xyxy_px:bbox,stable:true}]}},cup:{}};
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.match(elements.get('model-info').textContent,/模型已加载/);
  assert.match(elements.get('model-info').textContent,/0.475 \/ 按钮 0.4/);
  assert.match(elements.get('model-info').textContent,/305.0 \/ 105.0 px/);
  assert.match(elements.get('model-info').textContent,/三帧稳定深度/);
  assert.match(elements.get('objects').innerHTML,/右侧为目标/);
  assert.equal(elements.get('camera').src,'data:image/jpeg;base64,real-annotated-frame');
  payload.perception.printer.observed_at_unix-=3;
  vm.runInContext('renderState('+JSON.stringify(payload)+')',context);
  assert.doesNotMatch(elements.get('model-info').textContent,/三帧稳定深度/);
  assert.match(elements.get('model-info').textContent,/已过期/);
  assert.equal(elements.get('camera').hidden,true);
});

for(const task of [2,3])test(`task ${task} keypoint and intermediate manual controls separate arm and hand with offsets`,async()=>{
  const {context,elements,payload,requests,handlers}=setup('',task);await new Promise(resolve=>setImmediate(resolve));
  const key=task===2?'pickup':'button_press',leg=task===2?'approach':'press';
  payload.config.poses.test={name:'测试位',targets:{}};
  payload.config.keypoints[key].reference_pose='test';
  payload.config.routes[leg]=[{pose_id:'test',before_hand:null,after_hand:'grasp',wait_s:0}];
  vm.runInContext('adopt('+JSON.stringify(payload.config)+')',context);
  assert.match(elements.get('keypoints').innerHTML,/机械臂移动至该位置（带手动偏移量）/);
  assert.match(elements.get('keypoints').innerHTML,/灵巧手改变到该姿势/);
  assert.equal([...elements.get('routes').innerHTML.matchAll(/data-manual-axis=/g)].length,6);
  handlers['/api/manual-move']=async()=>({ok:true,status:200,json:async()=>({accepted:true})});
  const before=requests.length;
  context.manualButton={dataset:{manualKind:'arm',manualLocation:JSON.stringify({key})},closest:()=>({querySelectorAll:()=>[]})};
  await vm.runInContext('moveManually(manualButton)',context);
  let posted=requests.slice(before).find(r=>r.path.endsWith('/manual-move'));
  assert.deepEqual(JSON.parse(posted.opts.body),{kind:'arm',location:{key},hand_slot:null,offset_m:null,orientation_offset_deg:null,expected_config:payload.config});
  context.manualButton={dataset:{manualKind:'hand',manualLocation:JSON.stringify({leg,index:0})},closest:()=>({querySelectorAll:()=>['2','-3','4','.2','.3','-.4'].map(value=>({value})),querySelector:()=>({value:'after_hand'})})};
  await vm.runInContext('moveManually(manualButton)',context);
  posted=requests.filter(r=>r.path.endsWith('/manual-move')).at(-1);
  assert.equal(JSON.parse(posted.opts.body).kind,'hand');assert.equal(JSON.parse(posted.opts.body).hand_slot,'after_hand');
  assert.deepEqual(JSON.parse(posted.opts.body).offset_m,[.002,-.003,.004]);
  vm.runInContext('markDirty()',context);
  const count=requests.length;
  await assert.rejects(vm.runInContext('moveManually(manualButton)',context),/先保存/);
  assert.equal(requests.length,count);
});
