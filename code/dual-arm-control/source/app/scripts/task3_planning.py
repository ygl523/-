"""Pure task-three pose validation, observed targets and fixed-reference plan."""
import copy
import math
import time

import cv2
import numpy as np
from scipy.optimize import least_squares

from task1_planning import vector, rpy_matrix
from task3_targets import select_button
from task2_planning import NAMES, targets, number, observation, ReferenceSolveError

KEYS = {'on_table':'上桌位', 'button_approach':'按钮靠近位', 'button_press':'按钮按压位',
        'button_retreat':'按钮退让位', 'label_pickup':'取标位', 'label_clearance':'标签脱离位',
        'label_apply':'贴签位', 'label_smooth':'贴签退让位'}
LEGS = {'to_table':'初始 → 上桌', 'to_button':'上桌 → 靠近按钮', 'press':'靠近 → 按压',
        'retreat':'按压 → 退让', 'to_label':'退让 → 取标', 'clearance':'取标 → 脱离',
        'to_cup':'脱离 → 贴签', 'after_apply':'贴签 → 退让', 'return':'退让 → 初始'}
ENDPOINTS = dict(zip(LEGS, zip([None, *KEYS], [*KEYS, None])))
BUTTON_KEYS = ('button_approach', 'button_press', 'button_retreat')
PRINTER_KEYS = ('label_pickup', 'label_clearance')
CUP_KEYS = ('label_apply', 'label_smooth')


def defaults():
    c = {'schema_version':1, 'revision':0, 'side':'right', 'coordinate_frame':'motor_rad',
            'scheme_intent':'B', 'poses':{}, 'initial_pose':None,
            'keypoints':{key:{'reference_pose':None, 'offset_m':[0,0,0],
                         'orientation_offset_deg':[0,0,0], 'apply_adjustment_in_reference':False, 'before_hand':None, 'after_hand':None}
                         for key in KEYS}, 'routes':{leg:[] for leg in LEGS},
            'hand_actions':{key:{'name':name, 'raw':None, 'completion':'target_reached'} for key,name in
                            [('press_prepare','按压手姿'),('label_prepare','取标准备'),('grasp','夹取标签'),('release','贴签松手')]},
            'press_tcp_in_flange_m':None, 'grasp_tcp_in_flange_m':None,
            'printer_reference_base_m':None, 'max_press_distance_m':.05,
            'max_shift_m':.15, 'joint_max_delta_deg':[30,30,25,20,30,30,30],
            'arm_speed_percent':10, 'arm_acceleration_percent':10, 'hand_speed_percent':30,
            'arm_timeout_s':30, 'hand_timeout_s':10, 'perception_timeout_s':5,
            'press_wait_s':.3, 'print_wait_s':2, 'grasp_stable_s':.3}
    c['keypoints']['button_approach']['before_hand']='press_prepare'
    c['keypoints']['label_pickup'].update(before_hand='label_prepare',after_hand='grasp')
    c['keypoints']['label_apply']['after_hand']='release'
    return c


def validate(config):
    c = copy.deepcopy(config)
    if not isinstance(c, dict) or set(c) != set(defaults()):
        raise ValueError('任务三配置字段不完整或包含未知字段')
    if c['schema_version'] != 1 or c['side'] != 'right' or c['coordinate_frame'] != 'motor_rad' or c['scheme_intent'] != 'B':
        raise ValueError('任务三使用右臂电机弧度及B方案')
    if type(c['revision']) is not int or c['revision'] < 0:
        raise ValueError('配置版本无效')
    if not isinstance(c['poses'], dict) or len(c['poses']) > 100:
        raise ValueError('位姿库最多100个位姿')
    for ident, pose in c['poses'].items():
        if not isinstance(ident, str) or not 0 < len(ident) <= 80 or not isinstance(pose,dict) or set(pose) != {'name','targets'}:
            raise ValueError('位姿字段无效')
        if not isinstance(pose['name'], str) or not 0 < len(pose['name'].strip()) <= 80:
            raise ValueError('位姿名称无效')
        targets(pose['targets'])
    def ref(ident):
        if ident is not None and (not isinstance(ident,str) or ident not in c['poses']):
            raise ValueError('引用的位姿不存在')
    def hand(ident):
        if ident is not None and (not isinstance(ident,str) or ident not in c['hand_actions']):
            raise ValueError('引用的手动作不存在')
    ref(c['initial_pose'])
    if not isinstance(c['hand_actions'], dict) or not 1 <= len(c['hand_actions']) <= 20:
        raise ValueError('手动作需要1–20项')
    for ident, action in c['hand_actions'].items():
        if (not isinstance(ident,str) or not 0 < len(ident) <= 80 or
                not isinstance(action,dict) or set(action) != {'name','raw','completion'} or not isinstance(action['name'],str) or
                not 0 < len(action['name']) <= 80 or action['completion'] != 'target_reached'):
            raise ValueError('任务三手动作须使用目标位置到位确认')
        raw = action['raw']
        if raw is not None and (not isinstance(raw,list) or len(raw) != 6 or
                               any(type(x) is not int or not 0 <= x <= 255 for x in raw)):
            raise ValueError('手动作需要六通道0–255整数')
    if not isinstance(c['keypoints'],dict) or not isinstance(c['routes'],dict) or set(c['keypoints']) != set(KEYS) or set(c['routes']) != set(LEGS):
        raise ValueError('任务三关键位或路线缺失')
    for p in c['keypoints'].values():
        if not isinstance(p,dict):
            raise ValueError('关键位字段无效')
        p.setdefault('apply_adjustment_in_reference',False)
        if type(p['apply_adjustment_in_reference']) is not bool:
            raise ValueError('固定参考轨迹微调开关必须是布尔值')
        if set(p) != {'reference_pose','offset_m','orientation_offset_deg','before_hand','after_hand','apply_adjustment_in_reference'}:
            raise ValueError('关键位字段无效')
        ref(p['reference_pose']); hand(p['before_hand']); hand(p['after_hand'])
        if np.linalg.norm(vector(p['offset_m'],3,'目标偏移')) > .3:
            raise ValueError('偏移不能超过300mm')
        if np.any(np.abs(vector(p['orientation_offset_deg'],3,'姿态微调')) > 180):
            raise ValueError('姿态微调不能超过180度')
    for rows in c['routes'].values():
        if not isinstance(rows,list) or len(rows) > 30:
            raise ValueError('每段最多30个中间位')
        for row in rows:
            if not isinstance(row,dict) or set(row) != {'pose_id','before_hand','after_hand','wait_s'}:
                raise ValueError('路线行字段无效')
            ref(row['pose_id']); hand(row['before_hand']); hand(row['after_hand'])
            number(row['wait_s'],0,60,'中间位等待')
    for key in ('press_tcp_in_flange_m','grasp_tcp_in_flange_m','printer_reference_base_m'):
        if c[key] is not None:
            v = vector(c[key],3,key)
            if np.linalg.norm(v) > (.4 if 'tcp' in key else 3):
                raise ValueError(key+'超出合理米制范围')
    delta = vector(c['joint_max_delta_deg'],7,'局部关节范围')
    if np.any(delta < 1) or np.any(delta > 60):
        raise ValueError('局部关节范围应为1–60度')
    for key in ('arm_speed_percent','arm_acceleration_percent','hand_speed_percent'):
        number(c[key],1,100,key)
    for key in ('arm_timeout_s','hand_timeout_s','perception_timeout_s'):
        number(c[key],.1,300,key)
    number(c['max_shift_m'],.001,.3,'参考区域半径')
    number(c['max_press_distance_m'],.001,.1,'最大按压行程')
    number(c['press_wait_s'],0,10,'按压保持')
    number(c['print_wait_s'],0,120,'出码等待')
    number(c['grasp_stable_s'],.2,2,'夹取稳定时间')
    return c


def endpoints(c, leg):
    return [c['initial_pose'] if key is None else c['keypoints'][key]['reference_pose'] for key in ENDPOINTS[leg]]


def issues(c, kin=None):
    out = []
    if c['initial_pose'] is None: out.append('未采集右臂初始位')
    out.extend('未采集'+KEYS[k] for k,p in c['keypoints'].items() if p['reference_pose'] is None)
    for key,p in c['keypoints'].items():
        if p.get('apply_adjustment_in_reference') and any(p['offset_m']+p['orientation_offset_deg']):
            tcp='press_tcp_in_flange_m' if key in BUTTON_KEYS else 'grasp_tcp_in_flange_m'
            if c[tcp] is None:out.append(KEYS[key]+'参考轨迹微调需要配置对应的右手TCP')
    for leg, rows in c['routes'].items():
        if any(row['pose_id'] is None for row in rows): out.append(LEGS[leg]+'存在未选择位姿的路线行')
    required = [('button_approach','before_hand'),('label_pickup','before_hand'),
                ('label_pickup','after_hand'),('label_apply','after_hand')]
    for key, when in required:
        if c['keypoints'][key][when] is None: out.append(KEYS[key]+'缺少手部动作')
    used = {p[h] for p in c['keypoints'].values() for h in ('before_hand','after_hand')}
    used |= {r[h] for rows in c['routes'].values() for r in rows for h in ('before_hand','after_hand')}
    out.extend('未配置手动作：'+c['hand_actions'][h]['name'] for h in used-{None} if c['hand_actions'][h]['raw'] is None)
    if not out and kin and c['press_tcp_in_flange_m'] is not None:
        a,b = [kin.pinch(c['poses'][c['keypoints'][k]['reference_pose']]['targets'],c['press_tcp_in_flange_m'])
               for k in ('button_approach','button_press')]
        if np.linalg.norm(a-b) > c['max_press_distance_m']:
            out.append('示教按压行程超过最大允许行程')
    return out


def compile_steps(c):
    steps = []
    def add(kind,name,**kw):steps.append({'id':f'step_{len(steps):03d}','kind':kind,'name':name,**kw})
    def hand(ident):
        if ident is not None:
            h=c['hand_actions'][ident]
            add('hand',h['name'],target_raw=h['raw'],completion_condition='target_reached')
    def arm(ident,name,**kw):add('arm',name,targets=c['poses'].get(ident,{}).get('targets'),pose_id=ident,**kw)
    add('sense','感知打印机、右侧按钮和封口杯')
    add('solve','解算任务三关键位或选择固定参考流程')
    arm(c['initial_pose'],'右臂初始位',stage='initial')
    for leg,(start,end) in ENDPOINTS.items():
        for row in c['routes'][leg]:
            hand(row['before_hand']);arm(row['pose_id'],c['poses'].get(row['pose_id'],{}).get('name','待选择中间位'),stage=leg)
            hand(row['after_hand'])
            if row['wait_s']:add('wait','中间位等待',seconds=row['wait_s'],stage=leg)
        if end is None:
            arm(c['initial_pose'],'回到右臂初始位',stage='return');continue
        p=c['keypoints'][end]
        hand(p['before_hand']);arm(p['reference_pose'],KEYS[end],keypoint=end,stage=leg);hand(p['after_hand'])
        if end == 'button_press':add('wait','按压保持',seconds=c['press_wait_s'],stage='press')
        if end == 'button_retreat':add('wait','等待出码',seconds=c['print_wait_s'],stage='print_wait')
    return steps


def measured_observations(printer, cup, now=None, run_ids=None):
    now=time.time() if now is None else now
    selected=select_button(printer)
    p=copy.deepcopy(printer);scene=p.get('observations') or {}
    obj={'unique':True,'count':1,'bbox_xyxy_px':selected['bbox_xyxy_px']}
    p.setdefault('result',{}).setdefault('objects',{})['button_right']=obj
    matches=[d for d in scene.get('objects',[]) if d.get('label')=='button' and d.get('bbox_xyxy_px')==selected['bbox_xyxy_px']]
    scene['objects']=[d for d in scene.get('objects',[]) if d.get('label')!='button_right']
    scene['objects'].extend({**d,'label':'button_right'} for d in matches)
    ids=run_ids or (None,None)
    return {'button':observation(p,scene,'button_right',now=now,run_id=ids[0]),
            'printer':observation(p,scene,'printer',now=now,run_id=ids[0]),
            'cup':observation(cup,cup.get('observations') or {},'cup_coverd',now=now,run_id=ids[1])}


def solve_target(c, key, point, tcp, prep, kin, mode):
    p=c['keypoints'][key];reference=c['poses'][p['reference_pose']]['targets']
    origin=kin.pinch(reference,tcp)
    if np.linalg.norm(point-origin)>c['max_shift_m']:
        raise ReferenceSolveError(KEYS[key]+'目标超出参考区域')
    q0=np.array([prep[n] for n in NAMES]);radius=np.radians(c['joint_max_delta_deg'])
    lower=np.maximum(kin.lower,q0-radius);upper=np.minimum(kin.upper,q0+radius)
    rotation=kin.flange(reference)[:3,:3]@rpy_matrix(np.radians(p['orientation_offset_deg']))
    def residual(q):
        m=kin.flange(dict(zip(NAMES,q)))
        return np.r_[(m[:3,:3]@tcp+m[:3,3]-point)/.003,
                     cv2.Rodrigues(rotation.T@m[:3,:3])[0].ravel()/.04,(q-q0)/radius*.05]
    seed=np.clip([reference[n] for n in NAMES],lower+1e-8,upper-1e-8)
    fit=least_squares(residual,seed,bounds=(lower,upper),max_nfev=180)
    solved=dict(zip(NAMES,fit.x.tolist()));error=np.linalg.norm(kin.pinch(solved,tcp)-point)*1000
    angle=np.linalg.norm(cv2.Rodrigues(rotation.T@kin.flange(solved)[:3,:3])[0])*180/math.pi
    if not fit.success or error>3 or angle>3:raise ReferenceSolveError(KEYS[key]+f'局部IK不可达（{error:.1f}mm / {angle:.1f}°）')
    return {'targets':solved,'mode':mode,'reference_pose':p['reference_pose'],'pinch_target_base_m':point.tolist(),
                    'position_error_mm':float(error),'orientation_error_deg':float(angle),
                    'grasp_guard':{'preparation_targets':prep,'joint_max_delta_deg':c['joint_max_delta_deg']}}


def check_press_distance(c, solutions, kin):
    if c['press_tcp_in_flange_m'] is not None:
        a,b=[kin.pinch(solutions[k]['targets'],c['press_tcp_in_flange_m'])
             for k in ('button_approach','button_press')]
        if np.linalg.norm(a-b)>c['max_press_distance_m']:
            raise ReferenceSolveError('解算后按压行程超限')


def reference_plan(c, reason, kin):
    solutions={};previous=c['poses'][c['initial_pose']]['targets']
    for leg,(_,key) in ENDPOINTS.items():
        if key is None:break
        p=c['keypoints'][key];reference=c['poses'][p['reference_pose']]['targets']
        if p.get('apply_adjustment_in_reference') and any(p['offset_m']+p['orientation_offset_deg']):
            tcp=c['press_tcp_in_flange_m' if key in BUTTON_KEYS else 'grasp_tcp_in_flange_m']
            if tcp is None:raise ReferenceSolveError(KEYS[key]+'参考轨迹微调需要配置对应的右手TCP')
            point=kin.pinch(reference,tcp)+p['offset_m']
            prep=c['poses'][c['routes'][leg][-1]['pose_id']]['targets'] if c['routes'][leg] else previous
            solutions[key]=solve_target(c,key,point,tcp,prep,kin,'reference_adjusted')
        else:
            solutions[key]={'targets':copy.deepcopy(reference),'mode':'reference_fallback','reference_pose':p['reference_pose']}
        previous=solutions[key]['targets']
    check_press_distance(c,solutions,kin)
    steps=compile_steps(c)
    for step in steps:
        if step.get('keypoint'):
            solved=solutions[step['keypoint']]
            step.update(targets=solved['targets'],reference_fallback=True,
                        reference_adjustment=solved['mode']=='reference_adjusted')
            if solved.get('grasp_guard'):step.update(pose_id='grasp',grasp_guard=solved['grasp_guard'])
    return {'steps':steps,'solutions':solutions,'execution_mode':'reference_only',
            'fallbacks':[{'phase':'initial','reason':reason,'keypoints':list(KEYS)}]}


def solve_plan(c, observed, kin):
    for field in ('press_tcp_in_flange_m','grasp_tcp_in_flange_m','printer_reference_base_m'):
        if c[field] is None:raise ReferenceSolveError('未标定'+field)
    press_tcp=np.asarray(c['press_tcp_in_flange_m']);grasp_tcp=np.asarray(c['grasp_tcp_in_flange_m'])
    ref=lambda key:c['poses'][c['keypoints'][key]['reference_pose']]['targets']
    button_delta=np.asarray(observed['button']['position_base_m'])-kin.pinch(ref('button_press'),press_tcp)
    printer_delta=np.asarray(observed['printer']['position_base_m'])-c['printer_reference_base_m']
    cup_delta=np.asarray(observed['cup']['position_base_m'])[:2]-kin.pinch(ref('label_apply'),grasp_tcp)[:2]
    solutions={}; previous=c['poses'][c['initial_pose']]['targets']
    for leg,(_,key) in ENDPOINTS.items():
        if key is None:break
        p=c['keypoints'][key];tcp=press_tcp if key in BUTTON_KEYS else grasp_tcp
        reference=ref(key);origin=kin.pinch(reference,tcp);point=origin.copy()
        if key in BUTTON_KEYS:point+=button_delta
        elif key in PRINTER_KEYS:point+=printer_delta
        elif key in CUP_KEYS:point[:2]+=cup_delta
        point+=p['offset_m']
        if np.linalg.norm(point-origin)>c['max_shift_m']:raise ReferenceSolveError(KEYS[key]+'目标超出参考区域')
        if key=='on_table' and not any(p['offset_m']+p['orientation_offset_deg']):
            solutions[key]={'targets':copy.deepcopy(reference),'mode':'recorded_reference'};previous=reference;continue
        prep=c['poses'][c['routes'][leg][-1]['pose_id']]['targets'] if c['routes'][leg] else previous
        solutions[key]=solve_target(c,key,point,tcp,prep,kin,'perception_ik')
        solved=solutions[key]['targets']
        previous=solved
    check_press_distance(c,solutions,kin)
    plan={'steps':compile_steps(c),'solutions':solutions,'execution_mode':'perception','fallbacks':[], 'observations':observed}
    for step in plan['steps']:
        if step.get('keypoint'):
            s=solutions[step['keypoint']];step['targets']=s['targets']
            if s.get('grasp_guard'):step.update(pose_id='grasp',grasp_guard=s['grasp_guard'])
    return plan
