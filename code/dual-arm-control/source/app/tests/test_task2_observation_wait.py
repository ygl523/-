"""Regression checks for real perception timing; fake services never open CAN."""
import copy
import threading
import time

import pytest

from test_task2_control import config, complete, app_for, supply, frames


def test_one_detector_snapshot_per_phase(tmp_path, config):
    app = app_for(tmp_path, complete(config))
    p, s = frames('cup')
    p['observed_at_unix'] = s['observed_at_unix'] = time.time()
    s['objects'][0]['stable_since_unix'] = time.time()-.2
    p['result']['objects']['target'] = copy.deepcopy(p['result']['objects']['cup'])
    s['objects'].append({**copy.deepcopy(s['objects'][0]), 'label': 'target'})
    p['observations'] = s
    calls = []
    def read():
        calls.append(1)
        assert len(calls) == 1, 'All labels must use one envelope'
        return p
    app.perception = read
    data, reason = app.phase_observations(app.config, 'initial', 0, 'live')
    assert reason is None and set(data) == {'cup', 'target'}


def test_delayed_post_sealing_stability_uses_ik_instead_of_fallback(tmp_path, config):
    c = complete(config)
    c['perception_timeout_s'] = .6
    app = app_for(tmp_path, c)
    supply(app)
    original = app.observation
    sealed_attempts = []
    def read(label, after=0, run_id=None, **kwargs):
        if label == 'cup_coverd':
            sealed_attempts.append(time.time())
            if len(sealed_attempts) < 3:
                raise ValueError('等待封口后新的三帧稳定窗口')
        return original(label, after, run_id, **kwargs)
    app.observation = read
    app.start()
    app.worker.join(6)
    assert app.run['status'] == 'completed'
    assert len(sealed_attempts) == 3
    assert app.run['plan']['execution_mode'] == 'perception'
    assert app.run['plan']['fallbacks'] == []


def test_stop_during_observation_retry_never_sends_fallback_motion(tmp_path, config):
    app = app_for(tmp_path, complete(config))
    app.config['perception_timeout_s'] = 3
    supply(app)
    entered = threading.Event()
    def missing(*args, **kwargs):
        entered.set()
        raise ValueError('等待唯一目标')
    app.observation = missing
    app.start()
    assert entered.wait(1)
    app.stop()
    app.worker.join(1)
    assert app.run['status'] == 'stopped' and not app.worker.is_alive()
    assert app.services.commands == [] and app.run['plan']['fallbacks'] == []


def test_hardware_fault_during_retry_stops_without_reference_fallback(tmp_path, config):
    app = app_for(tmp_path, complete(config))
    supply(app)
    app.services.claim()
    app.services.enabled = True
    app.run['status'] = 'running'
    def missing(*args, **kwargs):
        app.services.fault = True
        raise ValueError('等待目标')
    app.observation = missing
    with pytest.raises(ValueError, match='失联'):
        app.wait_observations(app.config, 'initial', 0, 'live')
    assert app.services.commands == []


def test_pause_does_not_exhaust_observation_budget(tmp_path, config):
    app = app_for(tmp_path, complete(config))
    supply(app)
    original = app.observation
    entered, release = threading.Event(), threading.Event()
    attempts = []
    def read(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            entered.set()
            assert release.wait(1)
            raise ValueError('等待新的稳定观测')
        return original(*args, **kwargs)
    app.observation = read
    app.start()
    assert entered.wait(1)
    app.pause()
    release.set()
    time.sleep(app.config['perception_timeout_s']+.1)
    assert app.run['status'] == 'paused' and app.services.commands == []
    app.resume()
    app.worker.join(6)
    assert app.run['status'] == 'completed'
    assert app.run['plan']['fallbacks'] == []
