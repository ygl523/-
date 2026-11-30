"""O6 adapter using existing authenticated local services; never accesses CAN."""
import json
import time
from urllib.request import Request, ProxyHandler, build_opener
from urllib.error import HTTPError


class LocalAPI:
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}))
        self.csrf = {}

    def request(self, port, path, payload=None):
        headers, data = {}, None
        if payload is not None:
            if port not in self.csrf:
                self.csrf[port] = self.request(port, '/api/session')['csrf']
            headers = {'Content-Type': 'application/json', 'X-CCF-CSRF': self.csrf[port]}
            data = json.dumps(payload).encode()
        try:
            with self.opener.open(Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers), timeout=1.2) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 403:
                self.csrf.pop(port, None)
            try:
                detail = json.loads(exc.read()).get('error', str(exc))
            except Exception:
                detail = str(exc)
            raise RuntimeError(detail) from exc


class O6Session:
    def __init__(self, api=None):
        self.api = api or LocalAPI()
        self.owned = {}
        self.last_check = 0
        self.pipeline = None

    def hand(self, side, action, payload=None):
        return self.api.request(8780, '/api/' + ('left/' if side == 'left' else '') + action, payload)

    @staticmethod
    def ready(state):
        if not state.get('ready') or state.get('direct_halt_required'):
            raise RuntimeError(state.get('blocked_reason') or '手部反馈未就绪或保持位置未确认')

    def acquire(self, sides, cancelled):
        system = self.api.request(8765, '/api/system-control/state')
        if system.get('status') not in ('ready', 'degraded') or not system.get('pipeline', {}).get('pid'):
            raise RuntimeError('设备服务未运行，请先从导航栏运行设备')
        self.pipeline = system['pipeline']['pid']
        for side in sides:
            s = self.hand(side, 'state')
            self.ready(s)
            if s.get('lease_active') or s.get('busy'):
                raise RuntimeError(('左手' if side == 'left' else '右手') + '正在被其他工作台使用')
        for side in sides:
            if cancelled.is_set():
                raise RuntimeError('接管前已取消')
            # Never retry a mutation: a lost reply is an unconfirmed operation.
            self.owned[side] = self.hand(side, 'claim', {'acknowledged': True})
        self.check(force=True)

    def check(self, force=False):
        if not force and time.monotonic() - self.last_check < .35:
            return
        system = self.api.request(8765, '/api/system-control/state')
        if system.get('status') not in ('ready', 'degraded') or system.get('pipeline', {}).get('pid') != self.pipeline:
            raise RuntimeError('设备已停止或重新启动，当前程序取消，不会自动续跑')
        for side, credentials in self.owned.items():
            self.hand(side, 'heartbeat', {'token': credentials['token']})
            self.ready(self.hand(side, 'state'))
        self.last_check = time.monotonic()

    def move(self, block, run):
        self.check(force=True)
        side = block['side']
        s = self.hand(side, 'state')
        self.ready(s)
        raw = [s['sample']['position_raw'][i] if v is None else v for i, v in enumerate(block['raw'])]
        c = self.owned[side]
        c['sequence'] = c.get('sequence', 0) + 1
        run.check()
        self.hand(side, 'move', {**c, 'target_raw': raw, 'speed_percent': block.get('speed', 20),
                                 'timeout_s': block.get('timeout', 10), 'completion_condition': 'target_reached'})
        deadline, samples, last_stamp = time.monotonic() + block.get('timeout', 10) + 1, 0, None
        while time.monotonic() < deadline:
            run.check()
            s = self.hand(side, 'state')
            self.ready(s)
            if not s.get('lease_active'):
                raise RuntimeError('手部控制权已释放，程序取消')
            result = s.get('last_result') or {}
            if result.get('status') in ('failed', 'timeout', 'stopped'):
                raise RuntimeError(result.get('reason') or '手部动作中断')
            sample = s.get('sample') or {}
            stamp = sample.get('sample_monotonic', sample.get('sample_unix'))
            reached = (not s.get('busy') and result.get('target_raw') == raw
                       and result.get('status') in ('target_reached', 'already_at_target')
                       and len(sample.get('position_raw', [])) == 6
                       and all(abs(a - b) <= 1 for a, b in zip(raw, sample['position_raw'])))
            if stamp is not None and stamp != last_stamp:
                samples = samples + 1 if reached else 0
                last_stamp = stamp
            if samples >= 2:
                return list(sample['position_raw'])
            run.sleep(.05)
        raise RuntimeError('等待手势位置反馈超时，程序取消')

    def close(self):
        errors = []
        for side, c in list(self.owned.items()):
            try:
                # Verify ownership before invoking the existing stop endpoint.
                # Never stop an unclaimed hand or reclaim a lost lease.
                self.hand(side, 'heartbeat', {'token': c['token']})
            except Exception as exc:
                try:
                    s = self.hand(side, 'state')
                    if s.get('direct_halt_required'):
                        errors.append(side + ' 保持位置未确认')
                    elif s.get('busy') and not s.get('lease_active'):
                        errors.append(side + ' 停止反馈待确认')
                    elif s.get('lease_active'):
                        errors.append(side + ' 控制权已变化或无法验证；未停止其他控制端，请查看手部工作台')
                except Exception:
                    errors.append(side + ' 无法确认连接：' + str(exc))
                continue
            try:
                self.hand(side, 'stop', {'token': c['token']})
                until = time.monotonic() + 2
                while True:
                    s = self.hand(side, 'state')
                    if not s.get('lease_active') and not s.get('busy') and not s.get('direct_halt_required'):
                        break
                    if time.monotonic() >= until:
                        raise RuntimeError('停止保持反馈未确认，请检查现场设备')
                    time.sleep(.05)
            except Exception as exc:
                errors.append(side + ' ' + str(exc))
        self.owned.clear()
        if errors:
            raise RuntimeError('；'.join(errors))
