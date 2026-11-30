"""Isolated settings UI/API fixture: temporary files, no device or lifecycle calls."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_safety import load, defaults, revision, BOUNDS, joint_bounds, mode_specs, soft_bounds
from system_control import SystemControl, handler_for


class SettingsFixture(SystemControl):
    blocked = False

    def state(self):
        return {'status':'stopped','pipeline':{'running':False},'can':{},'busy':False,'can_start':False,'can_stop':False}

    def action(self, action):
        raise ValueError('隔离预览禁止设备启停')

    def _settings_block_reason(self):
        return '模拟：硬件服务正在运行，不能保存' if self.blocked else None

    def motor_settings(self):
        value=load(self.root)
        return {'saved':value,'defaults':defaults(),'revision':revision(value),'active':None,
                'can_save':not self.blocked,'blocked_reason':self._settings_block_reason(),
                'bounds':BOUNDS,'joint_bounds':joint_bounds(value['motion_mode']), 'motion_modes':mode_specs(), 'soft_bounds':soft_bounds()}


def create(root, port=0):
    (root/'web').symlink_to(Path(__file__).resolve().parents[1]/'web')
    app=SettingsFixture(root)
    server=ThreadingHTTPServer(('127.0.0.1',port),lambda *args:None)
    base=handler_for(app,server.server_port)
    class Handler(base):
        def do_POST(self):
            if self.path!='/api/motor-settings':return self.send(403,{'error':'隔离预览禁止设备命令'})
            super().do_POST()
        def do_GET(self):
            if self.path=='/api/teaching/state':return self.send(200,{'library':[]})
            if self.path in ('/fixture/blocked','/fixture/stopped'):
                app.blocked=self.path.endswith('blocked')
                return self.send(200,{'fixture_only':True})
            super().do_GET()
    server.RequestHandlerClass=Handler
    return app,server


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='motor-settings-fixture-') as tmp:
        app,server=create(Path(tmp),18869)
        print('Isolated settings preview: http://127.0.0.1:18869/motor-settings.html',flush=True)
        try:server.serve_forever()
        finally:server.server_close()
