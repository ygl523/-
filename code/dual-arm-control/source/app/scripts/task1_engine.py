"""Task-one orchestration through existing loopback control services only."""
import copy
import json
import math
from pathlib import Path
import threading
import time
from hand_control_limits import POSITION_FEEDBACK_MAX_AGE_S
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler
import uuid

import numpy as np
from cup_task_waypoints import ROOT, DEFAULT_PLAN, plan_view, save
from task1_planning import (CONFIG_PATH, LeftArmKinematics, validate_config,
                            cup_observation, make_plan, make_reference_plan, refine_cup_position)

ACTIVE = {'perceiving', 'planning', 'running', 'paused'}


class LocalServices:
    def __init__(self):
        self.http = build_opener(ProxyHandler({}))
        self.credentials = {}
        self.sessions = {}

    def request(self, port, path, payload=None):
        headers = {}
        if payload is not None:
            if port not in self.sessions:
                self.sessions[port] = self.request(port, '/api/session')['csrf']
            headers = {'Content-Type': 'application/json', 'X-CCF-CSRF': self.sessions[port]}
        req = Request(f'http://127.0.0.1:{port}{path}', headers=headers,
                      data=None if payload is None else json.dumps(payload).encode())
        try:
            with self.http.open(req, timeout=1.2) as response:
                return json.load(response)
        except HTTPError as exc:
            body = json.loads(exc.read())
            if exc.code == 403:
                self.sessions.pop(port, None)
            raise ValueError(body.get('error', str(body))) from exc

    def state(self):
        return self.request(8766, '/api/state'), self.request(8780, '/api/left/state')

    def claim(self):
        for side, port, path in [('arm', 8766, '/api/claim'), ('hand', 8780, '/api/left/claim')]:
            if side not in self.credentials:
                self.credentials[side] = self.request(port, path, {})

    def command(self, side, payload):
        credential = self.credentials[side]
        credential['sequence'] += 1
        port, path = (8766, '/api/command') if side == 'arm' else (8780, '/api/left/move')
        return self.request(port, path, {**payload, **credential})

    def hold(self):
        errors = []
        for side in list(self.credentials):
            try:
                if side == 'arm':
                    self.request(8766, '/api/command', {'action': 'stop'})
                else:
                    result = self.request(8780, '/api/left/stop', {})
                    if result.get('stopped') is False:
                        until = time.monotonic()+1.5
                        while time.monotonic() < until:
                            state = self.request(8780, '/api/left/state')
                            if not state.get('direct_halt_required') and not state.get('busy'):
                                break
                            time.sleep(.05)
                        else:
                            raise ValueError(str(result))
                self.credentials.pop(side, None)
            except Exception as exc:
                errors.append(f'{side}: {exc}')
        if errors:
            raise ValueError('保持指令未确认：'+'；'.join(errors))


def hardware_ready(arm, hand, unclaimed=False, enabled=False):
    if arm.get('simulated') or hand.get('mode') != 'hardware':
        raise ValueError('自动任务只连接实机控制服务')
    if enabled and not arm.get('all_enabled'):
        raise ValueError('关节使能反馈丢失，任务中止')
    if arm.get('error') or arm.get('closed'):
        raise ValueError('臂控制异常：'+str(arm.get('error') or '服务关闭'))
    joints = arm.get('joints', {})
    if len(joints) != 14 or not all(j.get('fresh') and not j.get('fault') for j in joints.values()):
        raise ValueError('等待全部14关节新鲜、无故障反馈')
    sample = hand.get('sample') or {}
    if (not hand.get('ready') or hand.get('direct_halt_required') or
            not 0 <= time.time()-sample.get('sample_unix', 0) <= POSITION_FEEDBACK_MAX_AGE_S or
            any(sample.get('fault_raw', [1]))):
        raise ValueError('左手未就绪：'+str(hand.get('blocked_reason') or '反馈过期或保持未确认'))
    if unclaimed and (arm.get('moving') or hand.get('busy') or arm.get('lease_active') or hand.get('lease_active')):
        raise ValueError('手动工作台仍持有控制权或正在运动，请先释放控制后启动任务')


class Cancelled(Exception):
    pass


def guard_grasp_feedback(step, arm, require_preparation=False):
    if step.get('pose_id') != 'grasp':
        return
    guard = step['grasp_guard']
    preparation = guard['preparation_targets']
    center = guard.get('reference_targets', preparation)
    for i, name in enumerate(sorted(center)):
        maximum = math.radians(guard['joint_max_delta_deg'][i])
        target = step['targets'][name]
        actual = arm['joints'][name]['position']
        if abs(target-center[name]) > maximum+1e-9:
            region = '参考位限幅' if 'reference_targets' in guard else '准备位附近范围'
            raise ValueError(f'抓取J{i+1}目标超出{region}，任务中止')
        if require_preparation and abs(actual-preparation[name]) > math.radians(1):
            raise ValueError(f'抓取前J{i+1}尚未处于准备位附近，任务中止')
        # A pause can resume from a point along the same bounded move, but
        # never from an unrelated posture or through an angle wrapped by 2π.
        if not min(preparation[name],target)-math.radians(1) <= actual <= max(preparation[name],target)+math.radians(1):
            raise ValueError(f'抓取J{i+1}反馈偏离准备位到抓取位的关节区间，任务中止')


class TaskOne:
    def __init__(self, services=None, config_path=CONFIG_PATH, journal=True):
        self.services = services or LocalServices()
        self.config_path = Path(config_path)
        self.config = validate_config(json.loads(self.config_path.read_text()))
        self.kinematics = LeftArmKinematics()
        self.lock = threading.RLock()
        self.actions = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.worker = None
        self.pause_generation = 0
        self.journal = journal
        self.run = {'status': 'idle', 'message': '等待启动', 'step_index': -1, 'completed': [], 'events': []}
        # No saved active run is replayed when the service restarts.

    def event(self, message, **extra):
        with self.lock:
            entry = {'at': time.time(), 'message': message, **extra}
            self.run['message'] = message
            self.run['events'] = (self.run['events']+[entry])[-80:]
            if self.journal:
                try:
                    with (ROOT/'reports/task1-control.jsonl').open('a') as out:
                        out.write(json.dumps({'run_id': self.run.get('id'), **entry}, ensure_ascii=False)+'\n')
                    save(ROOT/'reports/task1-last-run.json', self.run)
                except OSError as exc:
                    # Logging failure must never bypass the hold/cancel path.
                    self.run['audit_error'] = str(exc)

    def observation(self):
        return cup_observation(json.loads((ROOT/'web/scene-state.json').read_text()),
                               json.loads((ROOT/'web/cup-perception-v7-state.json').read_text()))

    def preview(self):
        with self.lock:
            config = copy.deepcopy(self.config)
        try:
            observation = self.observation()
        except (ValueError, OSError) as exc:
            plan = make_reference_plan(config, str(exc), self.kinematics)
            plan['preview_only'] = True
            plan['fallback_after_s'] = config['perception_timeout_s']
            return plan
        return make_plan(config, observation, self.kinematics)

    def state(self):
        with self.lock:
            result = {'pid': __import__('os').getpid(), 'config': copy.deepcopy(self.config), 'run': copy.deepcopy(self.run),
                      'worker_active': bool(self.worker and self.worker.is_alive())}
        reasons = []
        try:
            arm, hand = self.services.state()
            result['arm'], result['hand'] = arm, hand
            hardware_ready(arm, hand, result['run']['status'] not in ACTIVE)
        except Exception as exc:
            reasons.append(str(exc))
        try:
            result['observation'] = self.observation()
        except Exception as exc:
            reasons.append(str(exc))
        result['readiness'] = {'ready': not reasons, 'reasons': reasons}
        view = plan_view(json.loads(DEFAULT_PLAN.read_text()))
        view['poses'] = {key: {k: pose.get(k) for k in ('id', 'name', 'targets', 'anchor')} for key, pose in view['poses'].items()}
        result['route'] = view
        result['reference_grasp_z_m'] = float(self.kinematics.pinch(
            view['poses']['grasp']['targets'], result['config']['tcp_in_flange_m'])[2])
        return result

    def configure(self, updates):
        with self.actions, self.lock:
            if self.run['status'] in ACTIVE or self.worker and self.worker.is_alive():
                raise ValueError('任务进行中不能更改参数')
            if not isinstance(updates, dict) or set(updates)-set(self.config):
                raise ValueError('不支持的任务参数')
            config = {**self.config, **updates}
            auto_tcp = config['grasp_raw'] != self.config['grasp_raw'] and config['tcp_source'] == 'model_initial_estimate' and config['tcp_in_flange_m'] == self.config['tcp_in_flange_m']
            if auto_tcp:
                config['tcp_in_flange_m'] = self.kinematics.model_tcp(config['grasp_raw'])
            config = validate_config(config)
            if not auto_tcp and config['tcp_in_flange_m'] != self.config['tcp_in_flange_m']:
                config['tcp_source'] = 'operator_adjusted'
            save(self.config_path, config)
            self.config = config
            return config

    def calibrate_tcp(self):
        # User places fingers in alignment manually; this endpoint only reads.
        with self.actions, self.lock:
            if self.run['status'] in ACTIVE:
                raise ValueError('请结束任务后标定')
            arm, hand = self.services.state()
            hardware_ready(arm, hand)
            if arm.get('moving') or hand.get('busy'):
                raise ValueError('标定时臂与手必须静止')
            if any(abs(a-b) > 2 for a, b in zip(hand['sample']['position_raw'], self.config['grasp_raw'])):
                raise ValueError('先在手动工作台将手设置为当前抓取姿态，并将夹取中心对准杯子')
            observation = self.observation()
            targets = {n: arm['joints'][n]['position'] for n in self.kinematics.names}
            flange = self.kinematics.flange(targets)
            point = refine_cup_position(observation, self.config)
            tcp = flange[:3, :3].T @ (point-flange[:3, 3])
            config = validate_config({**self.config, 'tcp_in_flange_m': tcp.tolist(), 'tcp_source': 'operator_aligned_capture'})
            save(self.config_path, config)
            save(ROOT/'reports/task1-tcp-calibration.json', {'observation': observation, 'arm_targets': targets,
                 'hand_raw': hand['sample']['position_raw'], 'config': config, 'captured_at_unix': time.time()})
            self.config = config
            return config

    def start(self):
        with self.actions, self.lock:
            if self.run['status'] in ACTIVE or self.worker and self.worker.is_alive():
                raise ValueError('已有任务正在执行')
            if self.services.credentials:
                raise ValueError('上次保持未确认，请再次停止确认后重试')
            hardware_ready(*self.services.state(), unclaimed=True)
            self.run = {'id': uuid.uuid4().hex, 'status': 'perceiving', 'message': '等待稳定杯子位置',
                        'step_index': -1, 'completed': [], 'events': [], 'started_at': time.time(), 'plan': None}
            self.worker = threading.Thread(target=self.execute, args=(copy.deepcopy(self.config),), daemon=True)
            self.worker.start()
            return {'accepted': True, 'run_id': self.run['id']}

    def gate(self):
        with self.changed:
            while self.run['status'] == 'paused':
                self.changed.wait(.2)
            if self.run['status'] not in ACTIVE:
                raise Cancelled()

    def pause(self):
        with self.actions, self.lock:
            if self.run['status'] not in ACTIVE or self.run['status'] == 'paused':
                raise ValueError('当前任务不能暂停')
            self.pause_generation += 1
            self.run['resume_status'] = self.run['status']
            self.run['status'] = 'paused'
            try:
                self.services.hold()
            except Exception as exc:
                self.run['status'] = 'failed'
                self.event(str(exc))
                self.changed.notify_all()
                raise
            self.event('已暂停，保持当前位置；继续将重发当前未完成步骤')
            return {'ok': True}

    def resume(self):
        with self.actions, self.lock:
            if self.run['status'] != 'paused':
                raise ValueError('当前任务未暂停')
            hardware_ready(*self.services.state(), unclaimed=True)
            self.run['status'] = self.run.pop('resume_status')
            self.event('继续当前任务')
            self.changed.notify_all()
            return {'ok': True}

    def stop(self):
        with self.actions, self.lock:
            if self.run['status'] in ACTIVE:
                self.run['status'] = 'stopped'
            self.changed.notify_all()
            try:
                self.services.hold()
                self.event('任务已停止，保持当前位置')
            except Exception as exc:
                self.run['status'] = 'failed'
                self.event(str(exc))
                raise
            return {'ok': True}

    def acquire(self):
        # Called under actions lock; never interferes with another owner.
        if len(self.services.credentials) == 2:
            return
        hardware_ready(*self.services.state(), unclaimed=True)
        self.services.claim()
        self.services.command('arm', {'action': 'enable_all'})
        until = time.monotonic()+4
        while time.monotonic() < until:
            if self.services.state()[0].get('all_enabled'):
                return
            time.sleep(.05)
        raise ValueError('统一使能反馈等待超时')

    def execute_step(self, step, config):
        sent_once = False
        while True:
            self.gate()
            with self.actions:
                with self.lock:
                    if self.run['status'] == 'paused':
                        continue
                    self.gate()
                self.acquire()
                if step['kind'] == 'arm':
                    if step.get('pose_id') == 'grasp':
                        arm, hand = self.services.state()
                        hardware_ready(arm, hand, enabled=True)
                        guard_grasp_feedback(step, arm, require_preparation=not sent_once)
                    self.services.command('arm', {'action': 'move_task', 'targets': step['targets'],
                        'speed_percent': config['arm_speed_percent'], 'acceleration_percent': config['arm_acceleration_percent']})
                    sent_once = True
                else:
                    payload = {'target_raw': step['target_raw'],
                               'speed_percent': config['hand_speed_percent'], 'timeout_s': config['hand_timeout_s']}
                    if step.get('completion_condition') == 'position_stable':
                        payload.update(completion_condition='position_stable', stable_s=step['stable_s'])
                    self.services.command('hand', payload)
                generation = self.pause_generation
            until = time.monotonic()+config[step['kind']+'_timeout_s']
            count, last_stamp = 0, None
            while True:
                with self.lock:
                    if self.run['status'] == 'paused' or generation != self.pause_generation:
                        break
                    if self.run['status'] not in ACTIVE:
                        raise Cancelled()
                arm, hand = self.services.state()
                with self.actions, self.lock:
                    if self.run['status'] == 'paused' or generation != self.pause_generation:
                        break
                    self.gate()
                    hardware_ready(arm, hand, enabled=self.run.get('manual') != 'hand')
                    guard_grasp_feedback(step, arm)
                # Stop controls from either manual page revoke our leases.
                if (self.run.get('manual') != 'hand' and not arm.get('lease_active')) or not hand.get('lease_active'):
                    raise ValueError('控制权已被释放，任务中止')
                if step['kind'] == 'arm':
                    feedback = arm.get('last_move_result') or {}
                    reached = (not arm.get('moving') and feedback.get('reached') and feedback.get('targets') == step['targets'] and
                               all(abs(arm['joints'][n]['position']-v) <= math.radians(.2) for n, v in step['targets'].items()))
                    stamp = min(arm['joints'][n].get('position_timestamp_unix', arm['joints'][n]['timestamp_unix']) for n in step['targets'])
                else:
                    feedback = hand.get('last_result') or {}
                    if step.get('completion_condition') == 'position_stable':
                        reached = (not hand.get('busy') and feedback.get('target_raw') == step['target_raw'] and
                                   feedback.get('status') == 'position_stable')
                    else:
                        reached = (not hand.get('busy') and feedback.get('target_raw') == step['target_raw'] and
                                   feedback.get('status') in ('target_reached', 'already_at_target') and
                                   all(abs(a-b) <= 1 for a, b in zip(hand['sample']['position_raw'], step['target_raw'])))
                    stamp = hand['sample']['sample_unix']
                if stamp != last_stamp:
                    count = count+1 if reached else 0
                    last_stamp = stamp
                if reached and step.get('completion_condition') == 'position_stable':
                    count = 2  # The hand service already confirmed the fresh stable window.
                if count >= 2:
                    with self.actions, self.lock:
                        if self.run['status'] == 'paused' or generation != self.pause_generation:
                            break
                        self.gate()
                        return
                if time.monotonic() > until:
                    raise ValueError(step['name']+'实测到位等待超时')
                time.sleep(.08)

    def execute(self, config):
        try:
            remaining = config['perception_timeout_s']
            observation, fallback_reason = None, None
            while True:
                self.gate()
                began = time.monotonic()
                try:
                    observation = self.observation()
                    break
                except (ValueError, OSError) as exc:
                    if self.run['message'] != str(exc):
                        self.event(str(exc))
                    time.sleep(min(.12, remaining))
                    remaining -= time.monotonic()-began
                    if remaining <= 0:
                        fallback_reason = str(exc)
                        break
            self.gate()
            with self.actions, self.lock:
                if self.run['status'] == 'paused':
                    self.run['resume_status'] = 'planning'
                elif self.run['status'] in ACTIVE:
                    self.run['status'] = 'planning'
                else:
                    raise Cancelled()
            if fallback_reason is not None:
                plan = make_reference_plan(config, fallback_reason, self.kinematics)
            else:
                plan = make_plan(config, observation, self.kinematics)
            with self.actions, self.lock:
                # A pause during IK remains paused until explicit resume.
                if self.run['status'] == 'paused':
                    self.run['resume_status'] = 'running'
                elif self.run['status'] in ACTIVE:
                    self.run['status'] = 'running'
                else:
                    raise Cancelled()
                self.run['plan'] = plan
                if fallback_reason is not None:
                    self.event(f'{config["perception_timeout_s"]:g}秒内未获得有效杯子位置，使用固定参考抓取位；整轮路线已冻结',
                               fixed_grasp_fallback=True, fallback_reason=fallback_reason)
                else:
                    self.event('抓取位解算完成，整轮路线已冻结')
            for i, step in enumerate(plan['steps']):
                self.gate()
                with self.lock:
                    self.run['step_index'] = i
                self.event('执行：'+step['name'], step_id=step['id'])
                self.execute_step(step, config)
                with self.lock:
                    self.run['completed'].append(step['id'])
                self.event(('夹取稳定，进入下一步：' if step.get('completion_condition') == 'position_stable' else '到位：')+step['name'], step_id=step['id'])
            while True:
                self.gate()
                with self.actions, self.lock:
                    if self.run['status'] == 'paused':
                        continue
                    self.gate()
                    self.services.hold()
                    self.run['status'] = 'completed'
                    self.run['finished_at'] = time.time()
                    self.event('任务一完成，已返回初始位并保持')
                    break
        except Cancelled:
            pass
        except Exception as exc:
            with self.actions, self.lock:
                if self.run['status'] not in ('stopped', 'failed'):
                    self.run['status'] = 'failed'
                    self.event(str(exc))
                try:
                    self.services.hold()
                except Exception as hold_error:
                    self.event(str(hold_error))
                self.changed.notify_all()
