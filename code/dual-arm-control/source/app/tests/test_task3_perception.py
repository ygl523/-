"""Synthetic RGB-D contract checks; no robot services and no training images."""
import copy
import importlib.util
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from task3_perception import Detector,ObservationPublisher,annotate,button_selection
from task3_planning import measured_observations
from test_task2_perception import rgbd


def raw_result(buttons=2,printers=1):
    def det(label,box,confidence):
        return {'label':label,'class_id':0 if label=='label_printer' else 1,'bbox_xyxy_px':box,
                'center_uv':[(box[0]+box[2])/2,(box[1]+box[3])/2],'confidence':confidence,
                'method':'predicted_printer_crop' if label=='button' else 'full_frame',
                'parent_printer_confidence':.8 if label=='button' else None}
    ds=[det('label_printer',[2,2,29,29],.8) for _ in range(printers)]
    ds.extend(det('button',box,.7) for box in [[5,9,10,14],[18,9,23,14],[11,20,16,25]][:buttons])
    return {'ok':True,'detections':ds,'objects':{k:[d for d in ds if d['label']==k] for k in ('label_printer','button')},
            'algorithm':'upstream','reasons':[],'button_function':None,'press_pose':None,'robot_motion_ready':False}


def normalized(buttons=2,printers=1):
    raw=raw_result(buttons,printers)
    d=Detector(SimpleNamespace(thresholds={'label_printer':.475,'button':.4},
               implementation={'weights_sha256':'fake'},predict=lambda image:raw))
    return d,d.predict(np.zeros((32,32,3),np.uint8)),raw


def frame_step(frame,i):
    frame.update(source_frame_id=i,observed_at_unix=100.+i*.2)
    frame['health']['frames']=i


def test_upstream_full_predict_and_explicit_alias_preserve_all_candidates():
    d,result,raw=normalized()
    assert raw['detections'][0]['label']=='label_printer'
    assert result['detections'][0]['label']=='printer' and result['detections'][0]['source_label']=='label_printer'
    assert result['objects']['printer']['unique'] and result['objects']['button']['count']==2
    assert result['objects']['button']['bbox_xyxy_px'] is None
    assert d.thresholds=={'label_printer':.475,'button':.4}
    assert all(a['confidence']==b['confidence'] and a['method']==b['method'] for a,b in zip(raw['detections'],result['detections']))
    assert result['robot_motion_ready'] is False and result['button_function'] is None and result['press_pose'] is None
    assert button_selection(result)['bbox_xyxy_px']==[18,9,23,14]
    image=np.zeros((32,32,3),np.uint8);assert annotate(image,result).shape==image.shape
    assert not image.any()


@pytest.mark.parametrize('buttons,printers',[(0,1),(1,1),(3,1),(2,0),(2,2)])
def test_ambiguous_counts_never_select_an_arbitrary_button(buttons,printers):
    _,result,_=normalized(buttons,printers)
    assert not button_selection(result)['available']
    assert len(result['detections'])==buttons+printers


def test_two_buttons_get_independent_stability_and_exact_frame_3d(rgbd):
    old,frame=rgbd;observer=ObservationPublisher(old.calibration_path)
    _,result,_=normalized();image=np.zeros((32,32,3),np.uint8)
    for i in range(1,4):
        frame_step(frame,i);scene=observer.build(frame,image,result,'run')
        assert len(scene['objects'])==3
        assert all(o['stable_frame_count']==i for o in scene['objects'])
        assert all(o['stable']==(i==3) for o in scene['objects'])
    left,right=[o for o in scene['objects'] if o['label']=='button']
    assert left['centroid_m'][0]<right['centroid_m'][0]
    assert set(observer.history)=={'printer','button_left','button_right'}
    envelope={'available':True,'same_source_frame':True,'mirrored':False,'run_id':'run',
              'source_camera_serial':'camera','source_frame_id':3,'observed_at_unix':100.6,
              'result':result,'observations':scene}
    cup=copy.deepcopy(envelope);cup_obj=copy.deepcopy(scene['objects'][0]);cup_obj['label']='cup_coverd'
    cup['result']={'objects':{'cup_coverd':copy.deepcopy(result['objects']['printer'])}}
    cup['observations']['objects']=[cup_obj]
    measured=measured_observations(envelope,cup,now=100.7)
    np.testing.assert_allclose(measured['button']['position_base_m'],right['centroid_m'])
    assert measured['button']['source_frame_id']==3 and measured['button']['label']=='button_right'
    envelope['observations']['source_frame_id']=4
    with pytest.raises(ValueError,match='同帧'):measured_observations(envelope,cup,now=100.7)


def test_missing_button_drops_both_histories_and_printer_remains_measured(rgbd):
    old,frame=rgbd;observer=ObservationPublisher(old.calibration_path);_,result,_=normalized()
    image=np.zeros((32,32,3),np.uint8)
    for i in range(1,4):frame_step(frame,i);observer.build(frame,image,result,'run')
    frame_step(frame,4);_,missing,_=normalized(1)
    scene=observer.build(frame,image,missing,'run')
    assert [o['label'] for o in scene['objects']]==['printer']
    frame_step(frame,5);scene=observer.build(frame,image,result,'run')
    assert all(o['stable_frame_count']==1 for o in scene['objects'] if o['label']=='button')
    duplicate=observer.build(frame,image,result,'run');assert duplicate==scene
    frame_step(frame,6);scene=observer.build(frame,image,result,'new-run')
    assert all(o['stable_frame_count']==1 for o in scene['objects'])


def test_zero_depth_never_produces_button_coordinates(rgbd):
    import cv2
    old,frame=rgbd;observer=ObservationPublisher(old.calibration_path);_,result,_=normalized()
    frame['depth_png']=cv2.imencode('.png',np.zeros((32,32),np.uint16))[1].tobytes()
    scene=observer.build(frame,np.zeros((32,32,3),np.uint8),result,'run')
    assert scene['calibrated'] and scene['objects']==[]


def test_publisher_binds_annotation_detections_depth_and_timestamp_in_one_envelope(rgbd,monkeypatch):
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('task3_publisher',root/'components/task3-printer-button/publish_dashboard.py')
    publisher=importlib.util.module_from_spec(spec);spec.loader.exec_module(publisher)
    old,frame=rgbd;observer=ObservationPublisher(old.calibration_path);d,_,_=normalized()
    frame_step(frame,1);monkeypatch.setattr(publisher.time,'time',lambda:100.3)
    state=publisher.build_state(np.zeros((32,32,3),np.uint8),frame,d,observer,'run')
    assert state['mirrored'] is False and state['same_source_frame']
    assert state['source_frame_id']==state['observations']['source_frame_id']==1
    assert state['observed_at_unix']==state['observations']['observed_at_unix']==100.2
    assert state['right_button']['bbox_xyxy_px']==[18,9,23,14]
    assert state['image_jpeg_base64'] and state['robot_motion_ready'] is False
    assert state['confidence_thresholds']=={'label_printer':.475,'button':.4}
    monkeypatch.setattr(publisher.time,'time',lambda:103.)
    with pytest.raises(ValueError,match='过期'):publisher.build_state(np.zeros((32,32,3),np.uint8),frame,d,observer,'run')

@pytest.mark.parametrize('mismatch',[False,True])
def test_publisher_follows_parent_run_and_clears_state_on_exit(tmp_path,monkeypatch,mismatch):
    import json,os
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('task3_lifecycle_publisher',root/'components/task3-printer-button/publish_dashboard.py')
    publisher=importlib.util.module_from_spec(spec);spec.loader.exec_module(publisher)
    (tmp_path/'reports').mkdir();(tmp_path/'package').mkdir()
    parent={'pid':os.getpid(),'run_id':'other' if mismatch else 'parent-run','stopped':False}
    parent_path=tmp_path/'reports/local-pipeline.json';parent_path.write_text(json.dumps(parent))
    states=[];d,_,_=normalized()
    monkeypatch.setattr(publisher,'WORKSPACE',tmp_path)
    monkeypatch.setattr(publisher,'ROOT',tmp_path/'package')
    monkeypatch.setattr(publisher,'Detector',lambda:d)
    monkeypatch.setattr(publisher,'atomic_publish',lambda path,value:states.append(copy.deepcopy(value)))
    monkeypatch.setattr(publisher.signal,'signal',lambda *args:None)
    monkeypatch.setattr(publisher.sys,'argv',['publisher','--state-file',str(tmp_path/'state.json'),'--parent-pid',str(os.getpid()),'--parent-run-id','parent-run'])
    calls=[]
    def capture(base):
        calls.append(base);parent['stopped']=True;parent_path.write_text(json.dumps(parent))
        raise ValueError('测试相机离线')
    monkeypatch.setattr(publisher,'capture',capture)
    publisher.main()
    assert len(calls)==(0 if mismatch else 1)
    assert states[0]['reason']=='任务三模型加载中'
    assert states[-1]['reason']=='任务三识别已停止' and states[-1]['image_jpeg_base64'] is None
    assert not states[-1]['available'] and states[-1]['result'] is None


def test_outside_printer_button_remains_visible_but_cannot_enter_target_depth(rgbd):
    old,frame=rgbd;observer=ObservationPublisher(old.calibration_path);_,result,_=normalized()
    distractor=copy.deepcopy(result['detections'][-1]);distractor.update(bbox_xyxy_px=[0,0,1,1],center_uv=[.5,.5])
    result['detections'].append(distractor)
    assert button_selection(result)['bbox_xyxy_px']==[18,9,23,14]
    scene=observer.build(frame,np.zeros((32,32,3),np.uint8),result,'run')
    assert len([o for o in scene['objects'] if o['label']=='button'])==2
    assert all(o['bbox_xyxy_px']!=[0,0,1,1] for o in scene['objects'])


@pytest.mark.parametrize('mode',['--vision-only','--simulate'])
def test_pipeline_starts_task3_vision_with_parent_guards_and_stops_it_in_order(tmp_path,monkeypatch,mode):
    import json,os
    import local_pipeline
    commands=[];terminated=[]
    class Process:
        def __init__(self,command,**kwargs):
            commands.append(command);self.command=command;self.pid=90000+len(commands);self.returncode=None
        def poll(self):return self.returncode
        def terminate(self):terminated.append(self.command);self.returncode=0
        def wait(self,**kwargs):return self.returncode
    class Event:
        def set(self):pass
        def is_set(self):return True
    (tmp_path/'deploy').mkdir()
    (tmp_path/'deploy/dashboard.json').write_text(json.dumps({'cameras':[{'port':8771}]}))
    monkeypatch.setattr(local_pipeline,'ROOT',tmp_path)
    monkeypatch.setattr(local_pipeline,'STATUS',tmp_path/'reports/local-pipeline.json')
    monkeypatch.setattr(local_pipeline.subprocess,'Popen',Process)
    monkeypatch.setattr(local_pipeline.threading,'Event',Event)
    monkeypatch.setattr(local_pipeline.signal,'signal',lambda *args:None)
    monkeypatch.setattr(local_pipeline.sys,'argv',['pipeline',mode])
    local_pipeline.main()
    task3=[c for c in commands if any('task3-printer-button/publish_dashboard.py' in str(x) for x in c)]
    if mode=='--simulate':assert not task3
    else:
        assert len(task3)==1
        command=task3[0];state=json.loads((tmp_path/'reports/local-pipeline.json').read_text())
        assert command[command.index('--parent-pid')+1]==str(os.getpid())
        assert command[command.index('--parent-run-id')+1]==state['run_id']
        assert command[command.index('--base-url')+1]=='http://127.0.0.1:8771'
        assert terminated.index(command)==2  # task2/task1 managers stop first
        assert state['stopped'] and state['services']['task3-perception']['pid']
