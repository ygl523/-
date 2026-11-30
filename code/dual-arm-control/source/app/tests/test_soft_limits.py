"""Soft limits are tested with in-memory drivers only."""
import copy
import json
import math
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_safety import defaults,validate,load,revision,save,soft_bounds,effective_limits
from arm_control_driver import SimulationDriver
from arm_motion_fixture import SettledControlEngine
from test_arm_safety import rig, R1


def test_v1_migrates_in_memory_without_rewriting(tmp_path):
    old=defaults();old.pop('return_poses');old.pop('motion_mode');old['schema_version']=1
    for row in old['joints'].values():
        del row['soft_min_deg'];del row['soft_max_deg']
    old['joints'][R1]['speed_deg_s']=4
    path=tmp_path/'deploy/arm-safety.json';path.parent.mkdir();path.write_text(json.dumps(old))
    original=path.read_bytes();new=load(tmp_path)
    assert new['schema_version']==4 and new['joints'][R1]['speed_deg_s']==4
    assert path.read_bytes()==original
    assert new['joints'][R1]['soft_min_deg']==soft_bounds()[R1][0]
    save(tmp_path,new,revision(new));assert json.loads(path.read_text())['schema_version']==4


@pytest.mark.parametrize('lo,hi',[(20,10),(10,10),(-999,0),(0,999),(float('nan'),10),(False,10)])
def test_invalid_soft_ranges_rejected(lo,hi):
    p=defaults();p['joints'][R1].update(soft_min_deg=lo,soft_max_deg=hi)
    with pytest.raises(ValueError):validate(p)


def test_command_rejects_soft_target_before_driver_configuration(rig):
    e,d,events,cmd,tick,settle=rig
    e.safety_settings['joints'][R1].update(soft_min_deg=-5,soft_max_deg=5)
    e.limits=effective_limits(e.safety_settings,d.limits)
    cmd('enable_all');settle();before=copy.deepcopy(events)
    with pytest.raises(ValueError,match='软限位'):cmd('move_task',targets={R1:math.radians(6)})
    assert not e.trajectory and events==before
    state=e.state()['joints'][R1]
    assert state['limits']==list(map(math.radians,[-5,5]))
    assert state['hardware_limits']==list(d.limits[R1])
    cmd('move_task',targets={R1:math.radians(5)})
    assert e.trajectory['targets'][R1]==math.radians(5)


def test_outside_feedback_is_reported_and_no_automatic_return(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle()
    e.limits[R1]=(math.radians(5),math.radians(10))
    assert e.state()['joints'][R1]['soft_limit_exceeded']
    before=copy.deepcopy(events)
    with pytest.raises(ValueError,match='实测位置超出软限位'):cmd('move_task',targets={R1:math.radians(7)})
    assert events==before and not e.trajectory


def test_replay_cannot_clip_away_soft_limit_violation(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle();e.limits[R1]=(-.1,.1)
    from teaching_trajectory import NAMES
    q=[0.]*14;q[list(NAMES).index(R1)]=.2
    with pytest.raises(ValueError,match='回放目标超出软限位'):
        e._begin_replay([{'t':0,'q':[0.]*14},{'t':1,'q':q},{'t':2,'q':[0.]*14}])
    assert not e.trajectory


def test_hand_model_routes_cannot_escape_assets():
    from control_visuals import VisualResources
    v=VisualResources(True)
    assert v.read('/hand-models/o6/left/model.json')[0]==200
    assert v.read('/hand-models/../../deploy/arm-safety.json') is None
