import test from 'node:test';
import assert from 'node:assert/strict';
import {freshJoint,policy,radians,modelAngle} from '../web/control-state.mjs';
const name='arm_right_R6_Joint';
function fixture(){return {timestamp_unix:100,closed:false,error:null,lease_active:true,allowed_sides:['right'],observe_sides:['right'],enabled:[name],moving:false,motion_limits:{target_range:'joint_limits',multiple_enabled:true,speed_deg_s:1,acceleration_deg_s2:2},joints:{[name]:{position:0,fresh:true,timestamp_unix:99.9,enabled_timestamp_unix:99.9,enabled:true,locked:false,fault:0,limits:[-1.59,1.59]}}};}
const ui={connected:true,token:'test',previewTarget:radians(.25)};
test('task requires fresh group power but no onsite, selected-joint lock or idle-only gate',()=>{
  const s=fixture();s.control_mode='task';s.enable_group=[name];s.all_enabled=true;
  assert.equal(policy(s,name,ui).canApply,true);s.moving=true;s.joints[name].locked=true;
  assert.equal(policy(s,name,{...ui,onsite:false}).canApply,true);
  for(const patch of [{connected:false},{token:null},{busy:true},{elapsed:.6}])assert.equal(policy(s,name,{...ui,...patch}).canApply,false);
  s.joints[name].enabled_timestamp_unix=99;assert.equal(policy(s,name,ui).canApply,false);
});
test('task range validation and explicit group release',()=>{
 const s=fixture();s.enable_group=[name];s.all_enabled=true;
 for(const target of [NaN,Infinity,1.590001,-1.590001])assert.equal(policy(s,name,{...ui,previewTarget:target}).canApply,false);
 for(const target of [0,1.59,-1.59])assert.equal(policy(s,name,{...ui,previewTarget:target}).canApply,true);
 s.error='CAN fault';assert.equal(policy(s,name,{...ui,supported:false}).canDisable,true);
 assert.equal(policy(s,name,ui).canClaim,false);s.lease_active=false;assert.equal(policy(s,name,{connected:true}).canClaim,true);
});
test('model angle signs never modify the motor target',()=>{
 for(const sign of [-1,1])assert.equal(modelAngle({model_sign:sign},.4),sign*.4);
});
