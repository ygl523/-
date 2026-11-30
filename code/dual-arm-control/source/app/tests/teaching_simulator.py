"""Isolated teaching UI fixture: in-memory arms and hands, no CAN or real HTTP clients.

Test-only adapters label simulated samples as hardware-shaped so the production
capture guards can be exercised. This server never connects to device services.
"""
import copy
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_control_driver import SimulationDriver
from arm_control_engine import ControlEngine
from continuous_teaching import ContinuousTeaching, arm_ready, hand_ready
from system_control import SystemControl, handler_for
from teaching_manual import TeachingManual


class SimulatedResources:
    def __init__(self):
        self.events=[]
        self.driver=SimulationDriver(self.events.append)
        self.engine=ControlEngine(self.driver)
        self.hand_positions={'left':[254]*6,'right':[254]*6}
        self.hand_owners={};self.hand_results={};self.stale=False
        self.commands=[];self.finished=threading.Event()
        self.thread=threading.Thread(target=self.tick,daemon=True);self.thread.start()

    def tick(self):
        while not self.finished.wait(.01):self.engine.tick()

    def service(self):return SimulationServices(self)

    def close(self):self.finished.set();self.thread.join(2);self.engine.close()


class SimulationServices:
    def __init__(self, resources):self.resources=resources;self.credentials={}
    def arm(self):
        state=self.resources.engine.state();state['simulated']=False;state['fixture_only']=True
        if self.resources.stale:
            for sample in state['joints'].values():sample['timestamp_unix']=sample['position_timestamp_unix']=time.time()-3
        return state
    def hand(self,side):
        return {'mode':'hardware','fixture_only':True,'ready':True,'busy':False,
                'lease_active':side in self.resources.hand_owners,
                'sample':{'position_raw':self.resources.hand_positions[side][:],'fault_raw':[0]*6,
                          'sample_unix':time.time(),'health_sample_unix':time.time()},
                'last_result':copy.deepcopy(self.resources.hand_results.get(side))}
    def claim_resource(self,key):
        if key in self.credentials:return
        if key=='arm':self.credentials[key]=self.resources.engine.claim()
        else:
            if key in self.resources.hand_owners:raise ValueError('手部已占用')
            self.resources.hand_owners[key]=self
            self.credentials[key]={'token':'fixture','sequence':0}
    def claim_resources(self,sides):
        for key in ['arm',*sorted(sides)]:self.claim_resource(key)
    def send(self,key,p):
        credential=self.credentials[key];credential['sequence']+=1
        self.resources.commands.append((key,copy.deepcopy(p)))
        if key=='arm':return self.resources.engine.command({**p,**credential})
        self.resources.hand_positions[key]=p['target_raw'][:]
        self.resources.hand_results[key]={'target_raw':p['target_raw'][:],'status':'target_reached','sequence':credential['sequence']}
        return {'ok':True,'sequence':credential['sequence']}
    def hold(self):
        for key in list(self.credentials):
            if key=='arm':self.resources.engine.command({'action':'stop'})
            else:self.resources.hand_owners.pop(key,None)
            self.credentials.pop(key)


def fixture(root):
    resources=SimulatedResources()
    app=ContinuousTeaching(root,resources.service())
    app.manual=TeachingManual(resources.service,arm_ready,hand_ready)
    return app,resources


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='teaching-ui-') as temporary:
        root=Path(temporary);(root/'web').symlink_to(Path(__file__).resolve().parents[1]/'web')
        app,resources=fixture(root)
        if '--safe-return-fixture' in sys.argv:
            resources.engine.safety_settings['return_poses']['safe']=dict.fromkeys(resources.engine.safety_settings['joints'],0.)
            resources.engine.safety_settings['return_poses']['safe']['arm_right_R1_Joint']=5.
        for side in ('left','right'):app.save_gesture({'name':'测试张开','side':side,'raw':[240]*6})
        system=SystemControl(root);system._teaching=app
        from control_visuals import VisualResources
        visuals=VisualResources(simulated=True)
        image=(Path(__file__).resolve().parents[1]/'web/hand-reference.jpg').read_bytes()
        class Observations(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                path=self.path.split('?')[0]
                kind='application/json';status=200;encoding=None
                if path=='/api/cameras':
                    body=json.dumps({'simulated':True,'healthy_count':3,'total':3,'enabled_count':3,'cameras':[
                        {'serial':f'sim-{i}','label':f'模拟相机 {i+1}','mount':'内存验收画面','healthy':True,
                         'size':'640x480','depth_size':'640x480','average_fps':5,'last_frame_age_s':.05} for i in range(3)]}).encode()
                elif path.startswith('/cameras/sim-'):
                    if path.endswith('calibration.json'):body=b'{}'
                    else:kind='image/jpeg';body=image
                elif path=='/cup-perception-v7-state.json':body=b'{"available":false,"reason":"simulation"}'
                else:
                    result=visuals.read(self.path,'gzip' in self.headers.get('Accept-Encoding',''))
                    if result:status,kind,body,encoding=result
                    else:status=404;body=b'{}'
                self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
                if encoding:self.send_header('Content-Encoding',encoding)
                self.end_headers();self.wfile.write(body)
        observation_server=ThreadingHTTPServer(('127.0.0.1',18867),Observations)
        threading.Thread(target=observation_server.serve_forever,daemon=True).start()
        server=ThreadingHTTPServer(('127.0.0.1',18865),handler_for(system,18865,backend_port=18867))
        print('Simulation only: http://127.0.0.1:18865/teaching.html',flush=True)
        try:server.serve_forever()
        finally:app.close();resources.close();server.server_close();observation_server.shutdown();observation_server.server_close()
