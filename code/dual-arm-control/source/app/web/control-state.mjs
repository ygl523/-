export const degrees = value => value * 180 / Math.PI;
export const radians = value => value * Math.PI / 180;
// SDK motor axes relative to workstation URDF; generated from physical_model_signs().
export const physicalModelSigns = {
  "arm_left_L1_Joint": -1,
  "arm_left_L2_Joint": -1,
  "arm_left_L3_Joint": -1,
  "arm_left_L4_Joint": -1,
  "arm_left_L5_Joint": -1,
  "arm_left_L6_Joint": -1,
  "arm_left_L7_Joint": -1,
  "arm_right_R1_Joint": -1,
  "arm_right_R2_Joint": -1,
  "arm_right_R3_Joint": -1,
  "arm_right_R4_Joint": 1,
  "arm_right_R5_Joint": -1,
  "arm_right_R6_Joint": 1,
  "arm_right_R7_Joint": -1
};
export const modelAngle = (sample, angle, name) => (physicalModelSigns[name] ?? sample?.model_sign ?? 1) * angle;
export const jointLabel = name => `${name.includes('_right_') ? '右臂' : '左臂'} J${name.match(/[LR](\d)_Joint/)?.[1] || '?'}`;
export function motionSettings(state, name, percent = state?.speed_control?.default_percent) {
  const joint = state?.joints?.[name];
  if (!state?.speed_control?.available) return {
    speed: state?.motion_limits?.speed_deg_s || 1,
    acceleration: state?.motion_limits?.acceleration_deg_s2 || 2, valid: true};
  const valid = Number.isFinite(percent) && percent >= 1 && percent <= 100
    && Number.isFinite(joint?.max_speed_deg_s) && joint.max_speed_deg_s > 0
    && Number.isFinite(joint?.max_acceleration_deg_s2) && joint.max_acceleration_deg_s2 > 0;
  return {valid, speed: valid ? joint.max_speed_deg_s * percent / 100 : NaN,
    acceleration: valid ? Math.max(180 / Math.PI, joint.max_acceleration_deg_s2 * (state.parameters?.acceleration_percent ?? percent) / 100) : NaN};
}
export function trajectorySeconds(delta, state, name, speedPercent) {
  const distance = Math.abs(degrees(delta));
  const settings = motionSettings(state, name, speedPercent);
  if (!settings.valid) return Infinity;
  return Math.max(.02, 1.875 * distance / settings.speed,
    Math.sqrt(5.78 * distance / settings.acceleration));
}
export function freshJoint(sample, state, elapsed = 0) {
  return Boolean(sample && state && sample.fresh && Number.isFinite(sample.position)
    && Number.isFinite(sample.timestamp_unix) && Number.isFinite(sample.enabled_timestamp_unix)
    && state.timestamp_unix - sample.timestamp_unix + elapsed >= -0.05
    && state.timestamp_unix - sample.timestamp_unix + elapsed <= 0.5
    && state.timestamp_unix - sample.enabled_timestamp_unix + elapsed >= -0.05
    && state.timestamp_unix - sample.enabled_timestamp_unix + elapsed <= 0.5);
}
export function executionSeconds(name,target,state,speedPercent){
  return trajectorySeconds(target-state.joints[name].position,state,name,speedPercent);
}
export function policy(state, name, ui = {}) {
    const sample=state?.joints?.[name],connected=Boolean(ui.connected&&state&&!state.closed);
    const fresh=connected&&freshJoint(sample,state,ui.elapsed||0);
    const allFresh=connected&&(state.enable_group||Object.keys(state.joints)).every(n=>freshJoint(state.joints[n],state,ui.elapsed||0)&&!state.joints[n].fault);
    const owned=Boolean(connected&&ui.token&&state.lease_active&&!state.error);
    const movable=Boolean(owned&&allFresh&&state.all_enabled&&!ui.busy&&motionSettings(state,name,ui.speedPercent).valid);
    const target=ui.previewTarget;
    const previewReason=!Number.isFinite(target)?'请设置目标角度':!movable?'接管并统一使能全部关节后可执行':target<sample.limits[0]||target>sample.limits[1]?'目标超出机械关节范围':null;
    return {connected,fresh,owned,movable,previewReason,poseReason:null,canRecoverTracking:allFresh,
      canClaim:Boolean(connected&&!ui.busy&&!state.lease_active),
      canEnable:Boolean(owned&&allFresh&&!ui.busy&&!state.all_enabled),
      canDisable:Boolean(connected&&!ui.busy&&state.enabled.length),canApply:movable&&!previewReason};
}
