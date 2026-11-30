// DOM unit test in Node: no browser, camera, or hardware is controlled.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
class Element {
  constructor(tag='div'){this.tagName=tag;this.children=[];this.options=[];this.dataset={};this.style={};this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.attributes={};this.classes=new Set();this.classList={add:(...x)=>x.forEach(v=>this.classes.add(v)),remove:(...x)=>x.forEach(v=>this.classes.delete(v)),toggle:(x,v)=>v?this.classes.add(x):this.classes.delete(x)};}
  append(...elements){for(const e of elements){e.parent=this;this.children.push(e);}}
  prepend(e){e.parent=this;this.children.unshift(e);}
  replaceChildren(...elements){this.children=[];this.append(...elements);}
  remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this);}
  get lastChild(){return this.children.at(-1);}
  setAttribute(k,v){this.attributes[k]=v;}
  add(option){this.options.push(option);}
}
test('page renders 14 joints; preview sends no command; execution is explicit',async()=>{
  const html=fs.readFileSync(new URL('../web/control.html',import.meta.url),'utf8');
  const elements=new Map([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  elements.get('step').value='0.25';elements.get('activity').append(new Element());
  elements.get('preset-side').value='left';
  const doc={hidden:false,activeElement:null,getElementById:id=>{assert.ok(elements.has(id),`Missing HTML id ${id}`);return elements.get(id);},createElement:tag=>new Element(tag),createTextNode:text=>({textContent:text}),querySelectorAll:()=>[],addEventListener(){}};
  const state={control_mode:"task",enable_group:[],all_enabled:false,parameters:{speed_percent:10,acceleration_percent:10},simulated:true,closed:false,error:null,timestamp_unix:100,lease_active:false,allowed_sides:['left','right'],observe_sides:['left','right'],enabled:[],moving:false,joints:{},motion_limits:{target_range:'joint_limits',multiple_enabled:true},speed_control:{available:true,default_percent:10},tracking_fault_recovery:{available:true,fault:'轨迹跟踪误差超过 2°'}};
  for(const [side,prefix]of [['left','L'],['right','R']])for(let i=1;i<=7;i++)state.joints[`arm_${side}_${prefix}${i}_Joint`]={fresh:true,position:0,timestamp_unix:99.9,enabled_timestamp_unix:99.9,enabled:false,locked:false,fault:0,limits:[-1.59,1.59]};
  state.enable_group=Object.keys(state.joints);
  const leftNames=state.enable_group.filter(n=>n.includes('_left_'));
  const targetPose={id:'middle',name:'中间位01',targets:Object.fromEntries(leftNames.map((n,i)=>[n,(i+1)/100]))};
  const presetPlan={side:'left',coordinate_frame:'motor_rad',joint_names:leftNames,initial_pose:'initial',
    poses:{initial:{id:'initial',name:'初始位',targets:Object.fromEntries(leftNames.map(n=>[n,0]))},middle:targetPose},
    routes:{test:{name:'测试路线',start:'@initial',via:[],end:'middle'}}};
  const rightNames=state.enable_group.filter(n=>n.includes('_right_'));
  const rightPose={id:'pickup',name:'未封口抓取位',targets:Object.fromEntries(rightNames.map((n,i)=>[n,-(i+1)/10]))};
  const rightPlan={side:'right',coordinate_frame:'motor_rad',joint_names:rightNames,initial_pose:'initial',
    poses:{initial:{id:'initial',name:'右臂初始位',targets:Object.fromEntries(rightNames.map(n=>[n,0]))},pickup:rightPose},
    routes:{full_task:{name:'任务二完整位姿顺序',poses:['initial','pickup','initial'],insert_after:[{leg:'approach',index:0},{leg:'return',index:0},null]}}};
  const thirdPlan=structuredClone(rightPlan);thirdPlan.task='task3';thirdPlan.routes.full_task.name='任务三完整位姿顺序';thirdPlan.routes.full_task.insert_after[1]={leg:'press',index:0};
  const writes=[];let offline=false;
  for(const joint of Object.values(state.joints)){joint.max_speed_deg_s=420;joint.max_acceleration_deg_s2=2864;}
  const fetch=async(path,options={})=>{
    if(offline)throw Error('offline');let data;
    if(options.method==='POST'){
      const p=JSON.parse(options.body);writes.push({path,...p});
      if(path==='/api/claim'){if(p.recover_tracking_fault)state.error=null;state.lease_active=true;data={token:'owned',sequence:0};}
      else{if(p.action==='enable_all'){state.enabled=[...state.enable_group];state.all_enabled=true;for(const j of Object.values(state.joints))j.enabled=true;}
        if(p.action==='move'){state.joints[p.joint].position=p.target_rad;state.last_move_result={targets:{[p.joint]:p.target_rad},reached:true};}
        if(p.action==='move_task'){for(const [n,v]of Object.entries(p.targets))state.joints[n].position=v;state.last_move_result={targets:p.targets,reached:true};}
        if(p.action==='stop')state.lease_active=false;
        if(p.action==='disable_all'){state.enabled=[];state.all_enabled=false;for(const j of Object.values(state.joints))j.enabled=false;}
        data={ok:true};}
    }else if(path==='/api/state')data=structuredClone(state);
    else if(path==='/api/session')data={csrf:'test'};
    else if(path==='/api/cameras')data={simulated:true,cameras:[],healthy_count:0,total:0};
    else if(path==='/api/joints')data={simulated:true,status:'offline',positions:{}};
    else throw Error(`Unexpected URL ${path}`);
    return {ok:true,json:async()=>data};
  };
  const timeouts=[],intervals=[];
  const context=vm.createContext({document:doc,window:{},console,fetch,AbortSignal,Option:class{constructor(t,v){this.text=t;this.value=v;}},performance:{now:()=>1000},setTimeout:fn=>{timeouts.push(fn);},setInterval:fn=>{intervals.push(fn);},URL,Date});
  const entry=new vm.SourceTextModule(fs.readFileSync(new URL('../web/control.js',import.meta.url),'utf8'),{context,
    importModuleDynamically:async name=>{assert.match(name,/^\/vendor\/task-waypoints\/(plan|task2-plan|task3-plan)\.js\?revision=/);const plan=name.includes('task3-plan')?thirdPlan:name.includes('task2-plan')?rightPlan:presetPlan;const module=new vm.SourceTextModule('export default '+JSON.stringify(plan),{context});await module.link(()=>{});await module.evaluate();return module;}});
  const policy=new vm.SourceTextModule(fs.readFileSync(new URL('../web/control-state.mjs',import.meta.url),'utf8'),{context});
  const viewer=new vm.SourceTextModule('export class ArmViewer{async init(){} update(){} recenter(){}}',{context});
  await entry.link(name=>name.includes('viewer')?viewer:policy);await entry.evaluate();
  const settle=async()=>{for(let i=0;i<30;i++)await Promise.resolve();};await settle();
  assert.equal(elements.get('joint').options.length,14);assert.equal(writes.length,0);
  assert.equal(elements.get('preset-pose').value,'initial');
  elements.get('preset-next').onclick();await settle();
  assert.equal(elements.get('preset-pose').value,'middle');assert.equal(writes.length,0);
  elements.get('speed-max').onclick();
  assert.equal(elements.get('speed-percent').value,'100');assert.equal(writes.length,0);
  assert.match(elements.get('speed-readout').textContent,/420/);
  assert.equal(elements.get('claim').disabled,false);
  elements.get('preview-slider').value='30';elements.get('preview-slider').oninput();assert.equal(writes.length,0);
  await elements.get('claim').onclick();await settle();await elements.get('enable').onclick();await settle();
  assert.equal(state.enabled.length,14);assert.equal(elements.get('apply-target').disabled,false);
  await elements.get('apply-target').onclick();await settle();assert.match(elements.get('result').textContent,/已到位/);
  const move=writes.find(x=>x.action==='move');assert.equal(move.joint,'arm_right_R6_Joint');assert.ok(Math.abs(move.target_rad-Math.PI/6)<1e-12);
  assert.equal(move.speed_percent,100);assert.equal(elements.get('enabled-joints').children.length,14);
  // A capture-page update is reloaded at execution; raw radians are not rounded.
  targetPose.targets[leftNames[0]]=.123456789;
  await elements.get('preset-execute').onclick();await settle();
  const presetMove=writes.find(x=>x.action==='move_task');
  assert.deepEqual(presetMove.targets,targetPose.targets);
  assert.equal(presetMove.speed_percent,100);assert.equal(presetMove.acceleration_percent,10);
  assert.equal(elements.get('preset-pose').value,'middle'); // no automatic advance
  assert.match(elements.get('preset-status').textContent,/七轴已到位/);
  assert.ok(Math.abs(state.joints.arm_right_R6_Joint.position-Math.PI/6)<1e-12);
  // Side and route navigation never moves; right execution reloads task-two data.
  const beforeNavigation=writes.length,leftBefore=leftNames.map(n=>state.joints[n].position);
  elements.get('preset-side').value='right';elements.get('preset-side').onchange();await settle();
  assert.equal(elements.get('preset-route').value,'full_task');
  assert.equal(elements.get('preset-pose').value,'initial');
  elements.get('preset-next').onclick();await settle();
  assert.equal(elements.get('preset-pose').value,'pickup');assert.equal(writes.length,beforeNavigation);
  assert.match(elements.get('preset-note').textContent,/右臂.*左臂保持/);
  assert.equal(elements.get('preset-editor').href,'http://127.0.0.1:8786/');
  assert.match(elements.get('preset-reteach').href,/teach_pose=pickup/);
  assert.match(elements.get('preset-insert').href,/insert_leg=return&insert_index=0/);
  elements.get('preset-next').onclick();await settle();
  assert.equal(elements.get('preset-pose').value,'initial@visit2');
  assert.equal(elements.get('preset-next').disabled,true);assert.equal(elements.get('preset-insert').hidden,true);
  elements.get('preset-prev').onclick();await settle();
  assert.equal(elements.get('preset-pose').value,'pickup');assert.equal(writes.length,beforeNavigation);
  rightPose.targets[rightNames[0]]=-.23456789;
  await elements.get('preset-execute').onclick();await settle();
  const rightMove=writes.filter(x=>x.action==='move_task').at(-1);
  assert.deepEqual(rightMove.targets,rightPose.targets);
  assert.equal(rightMove.speed_percent,100);assert.equal(rightMove.acceleration_percent,10);
  assert.deepEqual(leftNames.map(n=>state.joints[n].position),leftBefore);
  assert.equal(elements.get('preset-pose').value,'pickup');
  assert.match(elements.get('preset-status').textContent,/七轴已到位/);
  // Reject an accidentally published left-side plan before any command.
  rightPlan.side='left';const beforeWrongSide=writes.length;
  await elements.get('preset-execute').onclick();await settle();
  assert.equal(writes.length,beforeWrongSide);assert.match(elements.get('result').textContent,/不匹配/);
  rightPlan.side='right';
  const beforeThird=writes.length;
  elements.get('preset-side').value='right-task3';elements.get('preset-side').onchange();await settle();
  assert.equal(writes.length,beforeThird);
  assert.equal(elements.get('preset-editor').href,'http://127.0.0.1:8765/task3.html');
  elements.get('preset-next').onclick();await settle();
  assert.match(elements.get('preset-reteach').href,/task3.html\?teach_pose=pickup/);
  assert.match(elements.get('preset-insert').href,/task3.html\?insert_leg=press&insert_index=0/);
  thirdPlan.poses.pickup.targets[rightNames[0]]=-.3456789;
  await elements.get('preset-execute').onclick();await settle();
  assert.deepEqual(writes.filter(x=>x.action==='move_task').at(-1).targets,thirdPlan.poses.pickup.targets);
  assert.deepEqual(leftNames.map(n=>state.joints[n].position),leftBefore);
  assert.match(elements.get('preset-note').textContent,/右臂.*左臂保持/);
  thirdPlan.task='task2';const beforeWrongTask=writes.length;
  await elements.get('preset-execute').onclick();await settle();
  assert.equal(writes.length,beforeWrongTask);assert.match(elements.get('result').textContent,/不匹配/);
  await elements.get('stop').onclick();await settle();assert.equal(state.enabled.length,14);
  await elements.get('disable').onclick();await settle();assert.equal(state.enabled.length,0);
  offline=true;await timeouts.find(fn=>fn.name==='polling')();await settle();assert.equal(context.window.controlDiagnostics.connected,false);
});
