"""Bounded block programs. Preview never creates a hardware client."""
import copy
import hashlib
import json
import math
import re
import secrets
import threading
import time

ACTIVE = {'running', 'paused', 'stopping'}
OPS = {'eq', 'ne', 'gt', 'gte', 'lt', 'lte'}


def number(value, lo, hi, label, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi or (integer and type(value) is not int):
        raise ValueError(f'{label}需要是 {lo}–{hi} 范围内的' + ('整数' if integer else '数字'))
    return value


def validate(project):
    if not isinstance(project, dict) or project.get('version') != 1:
        raise ValueError('不支持的项目格式，需要 version: 1')
    title = project.get('name')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 60:
        raise ValueError('项目名称需要 1–60 个字符')
    seen, sides = set(), set()

    def walk(blocks, depth=0):
        if not isinstance(blocks, list) or depth > 4:
            raise ValueError('积木列表无效，嵌套不能超过 4 层')
        cost, duration = 0, 0
        for b in blocks:
            if not isinstance(b, dict):
                raise ValueError('积木格式无效')
            bid = b.get('id', '')
            if not isinstance(bid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', bid) or bid in seen:
                raise ValueError('积木编号无效或重复')
            seen.add(bid)
            if len(seen) > 100:
                raise ValueError('一个项目最多 100 块积木')
            t = b.get('type')
            cost += 1
            if t == 'gesture':
                if b.get('side') not in ('left', 'right'):
                    raise ValueError('请选择左手或右手')
                sides.add(b['side'])
                raw = b.get('raw')
                if not isinstance(raw, list) or len(raw) != 6 or any(v is not None and (type(v) is not int or not 0 <= v <= 255) for v in raw):
                    raise ValueError('手势需要六个 0–255 整数；空通道表示保持当前值')
                if not isinstance(b.get('name'), str) or not 1 <= len(b['name']) <= 100:
                    raise ValueError('手势名称无效')
                number(b.get('speed', 20), 1, 30, '课堂手势速度', True)
                duration += number(b.get('timeout', 10), 1, 15, '反馈超时')
            elif t == 'wait':
                duration += number(b.get('seconds'), 0, 10, '等待秒数')
            elif t == 'repeat':
                n = number(b.get('count'), 1, 10, '重复次数', True)
                c, d = walk(b.get('body'), depth + 1)
                cost += n * (c + 1)
                duration += n * d
            elif t in ('set', 'change', 'if'):
                if not isinstance(b.get('variable'), str) or not re.fullmatch(r'[A-Za-z_\u4e00-\u9fff][A-Za-z_0-9\u4e00-\u9fff]{0,19}', b['variable']):
                    raise ValueError('变量名称需要以文字或字母开头，最多 20 个字符')
                number(b.get('value'), -10000, 10000, '变量数值')
                if t == 'if':
                    if b.get('operator') not in OPS:
                        raise ValueError('比较条件无效')
                    c1, d1 = walk(b.get('then'), depth + 1)
                    c2, d2 = walk(b.get('else'), depth + 1)
                    cost += max(c1, c2)
                    duration += max(d1, d2)
            elif t == 'message':
                if not isinstance(b.get('text'), str) or len(b['text']) > 200:
                    raise ValueError('输出消息不能超过 200 字')
            else:
                raise ValueError('不支持的积木类型：' + str(t))
        return cost, duration

    count, duration = walk(project.get('blocks'))
    if not seen:
        raise ValueError('请先添加至少一块积木')
    if count > 400 or duration > 180:
        raise ValueError('展开后不能超过 400 步或 180 秒，请减少循环次数或动作数量')
    return {'blocks': len(seen), 'max_steps': count, 'max_seconds': duration, 'sides': sorted(sides),
            'digest': hashlib.sha256(json.dumps(project, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]}


class Cancelled(Exception):
    pass


class ProgramRun:
    def __init__(self, project, mode, owner, hardware_factory, step=False):
        self.plan = validate(project)
        if mode not in ('preview', 'hardware'):
            raise ValueError('运行模式无效')
        self.id = secrets.token_urlsafe(18)
        self.owner = owner
        self.project = copy.deepcopy(project)
        self.mode = mode
        self.hardware_factory = hardware_factory
        self.status = 'paused' if step else 'running'
        self.step_mode, self.permits = step, int(step)
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.started = time.monotonic()
        self.heartbeat_at = self.started
        self.events, self.variables = [], {}
        self.pose = {'left': [245, 255, 245, 245, 245, 245], 'right': [245, 255, 245, 245, 245, 245]}
        self.current, self.error, self.warning = None, None, None
        self.steps = 0
        self.client = None
        self.thread = threading.Thread(target=self.execute, daemon=True, name='blocks-' + self.id)

    def emit(self, kind, text, block=None, **extra):
        with self.lock:
            self.events.append({'seq': len(self.events) + 1, 'kind': kind, 'text': text,
                                'block': block, 'elapsed': round(time.monotonic() - self.started, 2), **extra})

    def state(self):
        with self.lock:
            return copy.deepcopy({'id': self.id, 'status': self.status, 'mode': self.mode,
                                  'current': self.current, 'steps': self.steps, 'plan': self.plan,
                                  'project': self.project, 'variables': self.variables, 'pose': self.pose,
                                  'events': self.events[-500:], 'error': self.error, 'warning': self.warning,
                                  'step_mode': self.step_mode})

    def command(self, action):
        with self.lock:
            if action == 'heartbeat':
                self.heartbeat_at = time.monotonic()
            elif action == 'stop' and self.status in ACTIVE:
                self.status = 'stopping'
                self.cancelled.set()
            elif self.status in ('running', 'paused'):
                if action == 'pause':
                    self.step_mode, self.permits = True, 0
                elif action == 'step':
                    # A double click never queues several hardware actions.
                    self.step_mode = True
                    if self.status == 'paused':
                        self.permits = 1
                elif action == 'resume':
                    self.step_mode, self.permits, self.status = False, 0, 'running'
            return {'accepted': True}

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled()
        now = time.monotonic()
        if now - self.heartbeat_at > 10:
            raise RuntimeError('页面连接超过 10 秒未确认，程序已取消')
        if now - self.started > 300:
            raise RuntimeError('程序超过 5 分钟会话时限，已取消')
        if self.client:
            self.client.check()

    def sleep(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.check()
            self.cancelled.wait(min(.05, max(0, end - time.monotonic())))

    def gate(self, b):
        with self.lock:
            self.current = b['id']
        self.emit('enter', '即将执行', b['id'])
        while True:
            self.check()
            with self.lock:
                if not self.step_mode or self.permits:
                    self.permits = 0
                    self.status = 'running'
                    break
                self.status = 'paused'
            self.cancelled.wait(.05)
        self.check()

    def walk(self, blocks):
        for b in blocks:
            self.gate(b)
            t, bid = b['type'], b['id']
            if t == 'gesture':
                side = b['side']
                if self.client:
                    raw = self.client.move(b, self)
                else:
                    raw = [self.pose[side][i] if v is None else v for i, v in enumerate(b['raw'])]
                    self.sleep(.45)
                with self.lock:
                    self.pose[side] = raw
                self.emit('pose', ('实机反馈已到位' if self.client else '逻辑预览目标') + ' · ' + b['name'], bid, side=side, raw=raw)
            elif t == 'wait':
                self.emit('info', f"等待 {b['seconds']} 秒", bid)
                self.sleep(b['seconds'])
            elif t == 'message':
                self.emit('message', b['text'], bid)
            elif t in ('set', 'change'):
                with self.lock:
                    value = b['value'] if t == 'set' else self.variables.get(b['variable'], 0) + b['value']
                    number(value, -1000000, 1000000, '变量运行结果')
                    self.variables[b['variable']] = value
                self.emit('variable', f"{b['variable']} = {value}", bid)
            elif t == 'if':
                if b['variable'] not in self.variables:
                    raise ValueError('变量尚未赋值：' + b['variable'])
                a, c = self.variables[b['variable']], b['value']
                yes = {'eq': a == c, 'ne': a != c, 'gt': a > c, 'gte': a >= c, 'lt': a < c, 'lte': a <= c}[b['operator']]
                self.emit('branch', '条件成立' if yes else '条件不成立', bid)
                self.walk(b['then'] if yes else b['else'])
            elif t == 'repeat':
                for i in range(b['count']):
                    self.check()
                    self.emit('loop', f"第 {i + 1} / {b['count']} 次重复", bid)
                    self.walk(b['body'])
            with self.lock:
                self.steps += 1
            self.emit('done', '执行完成', bid)

    def execute(self):
        terminal = 'completed'
        try:
            self.emit('start', '开始逻辑预览 · 不发送设备指令' if self.mode == 'preview' else '开始实机程序 · 等待反馈后推进')
            self.check()
            if self.mode == 'hardware':
                self.client = self.hardware_factory()
                self.client.acquire(self.plan['sides'], self.cancelled)
            self.walk(self.project['blocks'])
        except Cancelled:
            terminal = 'stopped'
            self.emit('stop', '程序已取消，正在释放本程序控制权')
        except Exception as exc:
            terminal = 'failed'
            self.error = str(exc)
            self.emit('error', self.error, self.current)
        finally:
            if self.client:
                try:
                    self.client.close()
                except Exception as exc:
                    terminal = 'failed'
                    self.warning = '停止/释放未确认：' + str(exc)
                    self.emit('error', self.warning)
            with self.lock:
                self.status = terminal
            self.emit('finish', {'completed': '程序已完成', 'stopped': '程序已停止', 'failed': '程序中断，请查看记录'}[terminal])


class RunManager:
    def __init__(self, hardware_factory):
        self.factory, self.runs, self.lock = hardware_factory, {}, threading.Lock()

    def start(self, payload):
        owner = payload.get('owner')
        if not isinstance(owner, str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,100}', owner):
            raise ValueError('页面会话无效，请刷新')
        mode = payload.get('mode', 'preview')
        if mode == 'hardware' and payload.get('acknowledged') is not True:
            raise ValueError('请在实机执行窗口确认本次程序')
        run = ProgramRun(payload.get('project'), mode, owner, self.factory, payload.get('step') is True)
        requested_id = payload.get('request_id')
        if requested_id is not None:
            if not isinstance(requested_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,80}', requested_id):
                raise ValueError('运行请求编号无效')
            run.id = requested_id
        with self.lock:
            existing = self.runs.get(run.id)
            if existing:
                if existing.owner == owner and existing.plan['digest'] == run.plan['digest'] and existing.mode == mode:
                    return {'id': existing.id, 'plan': existing.plan}
                raise ValueError('运行请求编号已使用')
            active = [r for r in self.runs.values() if r.thread.is_alive() or r.status in ACTIVE]
            if any(r.owner == owner for r in active):
                raise ValueError('当前页面已有程序运行，请先停止')
            if len(active) >= 8:
                raise ValueError('并发预览已满，请先停止一个项目')
            if mode == 'hardware' and any(r.mode == 'hardware' for r in active):
                raise ValueError('已有图形化程序使用实机，请先停止该程序')
            recent = set(list(self.runs)[-30:])
            self.runs = {k: v for k, v in self.runs.items() if v in active or (k in recent and time.monotonic() - v.started < 3600)}
            self.runs[run.id] = run
            run.thread.start()
        return {'id': run.id, 'plan': run.plan}

    def get(self, run_id, owner):
        with self.lock:
            run = self.runs.get(run_id)
        if not run or not isinstance(owner, str) or not secrets.compare_digest(run.owner, owner):
            raise ValueError('运行会话不存在或不属于当前页面')
        return run
