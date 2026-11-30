"""Task-two reference navigation: real motor angles and repeated route order."""
import copy
import json
from pathlib import Path
import sys

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cup_task_waypoints as waypoints


@pytest.fixture
def config():
    names = [f'arm_right_R{i}_Joint' for i in range(1, 8)]
    return {'side': 'right', 'coordinate_frame': 'motor_rad', 'initial_pose': 'initial',
            'poses': {ident: {'name': ident, 'targets': {n: (i+1)*.0123456789 for i,n in enumerate(names)}}
                      for ident in ('initial', 'pickup', 'sealer', 'sealed', 'final', 'via')},
            'keypoints': {key: {'reference_pose': ident} for key,ident in
                          [('pickup','pickup'),('sealer','sealer'),('sealed_pickup','sealed'),('final','final')]},
            'routes': {leg: [{'pose_id': 'via'}] for leg in
                       ('approach','to_sealer','after_sealing','to_final','return')}}


def test_task_navigation_retains_return_and_shared_waypoints(config):
    before = copy.deepcopy(config)
    view = waypoints.task2_navigation_view(config)
    assert view['routes']['full_task']['poses'] == ['initial','via','pickup','via','sealer','via','sealed','via','final','via','initial']
    assert view['routes']['after_sealing'] == {'name':'封口机退让 → 封口后抓取','start':'sealer','via':['via'],'end':'sealed','insert_after':[{'leg':'after_sealing','index':0},{'leg':'after_sealing','index':1},None]}
    assert view['routes']['full_task']['insert_after'][2]=={'leg':'to_sealer','index':0}
    assert view['routes']['full_task']['insert_after'][-1] is None
    assert view['poses']['pickup']['targets'] == config['poses']['pickup']['targets']
    assert view['poses']['pickup']['anchor'] and not view['poses']['via']['anchor']
    assert config == before


@pytest.mark.parametrize('error', ['side', 'mixed_targets', 'nan'])
def test_invalid_or_mixed_arm_navigation_rejected(config,error):
    if error == 'side': config['side'] = 'left'
    elif error == 'mixed_targets':
        config['poses']['via']['targets']['arm_left_L1_Joint'] = config['poses']['via']['targets'].pop('arm_right_R1_Joint')
    else: config['poses']['via']['targets']['arm_right_R1_Joint'] = float('nan')
    with pytest.raises(ValueError): waypoints.task2_navigation_view(config)


def test_task2_publication_replaces_updated_snapshot_without_touching_other_arm(config,monkeypatch,tmp_path):
    destination = tmp_path/'task2-plan.js'
    left = tmp_path/'plan.js'; left.write_text('left snapshot')
    monkeypatch.setattr(waypoints,'TASK2_CONTROL_PRESETS',destination)
    waypoints.publish_task2_control_presets(config)
    config['poses']['via']['targets']['arm_right_R1_Joint'] = .123456789
    waypoints.publish_task2_control_presets(config)
    view = json.loads(destination.read_text().removeprefix('export default ').strip().removesuffix(';'))
    assert view['poses']['via']['targets']['arm_right_R1_Joint'] == .123456789
    assert left.read_text() == 'left snapshot'
    assert not list(tmp_path.glob('.task2-plan-*'))
