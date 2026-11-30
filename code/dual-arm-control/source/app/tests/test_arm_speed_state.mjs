import test from 'node:test';
import assert from 'node:assert/strict';
import {motionSettings,trajectorySeconds,policy} from '../web/control-state.mjs';
const name='arm_left_L2_Joint';
function state(){return {control_mode:"task",enable_group:[name],all_enabled:true,timestamp_unix:100,closed:false,error:null,lease_active:true,allowed_sides:['left','right'],enabled:[name],moving:false,
  speed_control:{available:true,default_percent:10},motion_limits:{speed_deg_s:1,acceleration_deg_s2:2},
  joints:{[name]:{position:0,fresh:true,timestamp_unix:99.9,enabled_timestamp_unix:99.9,enabled:true,locked:false,fault:0,
    limits:[-.07,3.2],max_speed_deg_s:10.47*180/Math.PI,max_acceleration_deg_s2:50*180/Math.PI}}};}
test('100 percent reaches the selected joint ceiling and time estimate uses both speed and acceleration',()=>{
  const s=state();assert.equal(motionSettings(s,name,100).speed,s.joints[name].max_speed_deg_s);
  assert.ok(trajectorySeconds(3,s,name,100)<trajectorySeconds(3,s,name,10));
  assert.ok(trajectorySeconds(3,s,name,10)<trajectorySeconds(3,s,name,1));
});
test('invalid speed blocks execution but never blocks stopping or release',()=>{
  const s=state(),ui={connected:true,token:'owned',previewTarget:1,supported:true};
  for(const speedPercent of [0,101,NaN,Infinity]){
    const p=policy(s,name,{...ui,speedPercent});assert.equal(p.canApply,false);assert.equal(p.movable,false);assert.equal(p.canDisable,true);
  }
});
test('task deadline does not impose an estimated-duration UI gate',()=>{
  const s=state();s.deadline_unix=105;
  const ui={connected:true,token:'owned',previewTarget:3};
  assert.equal(policy(s,name,{...ui,speedPercent:1}).canApply,true);
  assert.equal(policy(s,name,{...ui,speedPercent:100}).canApply,true);
});
test('older service keeps its fixed speed and never advertises a new maximum',()=>{
  const s=state();delete s.speed_control;
  assert.equal(motionSettings(s,name,100).speed,1);
  assert.ok(trajectorySeconds(3,s,name,100)>300);
});
