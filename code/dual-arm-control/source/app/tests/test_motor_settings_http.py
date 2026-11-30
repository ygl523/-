import json
import threading
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
import pytest
from motor_settings_fixture import create


def test_settings_api_auth_revision_and_stop_guard(tmp_path):
    app,server=create(tmp_path)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    open_url=build_opener(ProxyHandler({})).open
    def get(path):return json.load(open_url(base+path))
    def post(body,headers):return json.load(open_url(Request(base+'/api/motor-settings',data=json.dumps(body).encode(),headers=headers)))
    try:
        data=get('/api/motor-settings');assert data['can_save']
        assert not (tmp_path/'deploy/arm-safety.json').exists()
        data['saved']['joints']['arm_right_R1_Joint']['speed_deg_s']=4.
        body={'password':'you','settings':data['saved'],'expected_revision':data['revision']}
        for headers in ({'Content-Type':'application/json'},
                        {'Content-Type':'application/json','X-CCF-CSRF':get('/api/system-control/session')['csrf'],'Origin':'http://attacker.test'}):
            with pytest.raises(HTTPError) as error:post(body,headers)
            assert error.value.code==403
        headers={'Content-Type':'application/json','X-CCF-CSRF':get('/api/system-control/session')['csrf']}
        for wrong in ('', 'wrong', None, 123):
            with pytest.raises(HTTPError):post({**body,'password':wrong},headers)
            assert not (tmp_path/'deploy/arm-safety.json').exists()
        missing={k:v for k,v in body.items() if k!='password'}
        with pytest.raises(HTTPError):post(missing,headers)
        result=post(body,headers)
        assert 'password' not in json.dumps(result) and 'you' not in (tmp_path/'deploy/arm-safety.json').read_text()
        assert result['saved']['joints']['arm_right_R1_Joint']['speed_deg_s']==4.
        with pytest.raises(HTTPError):post(body,headers)
        data=get('/api/motor-settings');body['expected_revision']=data['revision']
        app.blocked=True
        with pytest.raises(HTTPError):post(body,headers)
        assert not get('/api/motor-settings')['can_save']
    finally:server.shutdown();server.server_close();thread.join(2)
