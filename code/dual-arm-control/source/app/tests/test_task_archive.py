"""Task archives are data operations; verification comes only from execution receipts."""
import copy
import pytest
from test_continuous_teaching import app, return_test_module, ContinuousTeaching


def payload(c,**kwargs):
    return {'id':c['id'],'expected_revision':c['revision'],'name':'智慧咖啡存档','confirmed':True,**kwargs}


def test_archive_without_execution_persists_complete_copy_and_never_commands(app):
    c=return_test_module(app);before=app.path(c['id']).read_bytes()
    item=app.archive_task(payload(c,verification={'run_id':'forged'},verification_status='verified'))
    assert item['verification'] is None and item['verification_status']=='unverified'
    assert 'recording' not in item and item['frame_count']==len(c['frames'])
    restored=ContinuousTeaching(app.root,app.services)
    assert restored.task_library()['modules']==[item]
    clone=restored.load_task({'module_id':item['id']})
    assert clone['id']!=c['id'] and clone['name']=='智慧咖啡存档'
    for key in ('frames','hand_actions','motion_settings'):assert clone.get(key)==c.get(key)
    assert not restored.completed_task_records().get(clone['id'])
    assert app.path(c['id']).read_bytes()==before and not app.services.commands


def test_archive_marks_only_current_completed_revision_verified(app):
    c=return_test_module(app);app.start(payload(c));app.worker.join(4)
    assert app.run['status']=='completed'
    commands=copy.deepcopy(app.services.commands)
    verified=app.archive_task(payload(c))
    assert verified['verification_status']=='verified' and verified['verification']['revision']==c['revision']
    c=app.set_step_gestures({**payload(c),'frame_id':c['frames'][0]['id'],'delay_s':.2})
    pending=app.archive_task(payload(c))
    assert pending['verification_status']=='unverified' and pending['verification'] is None
    assert app.services.commands==commands


def test_rename_changes_only_archive_label_and_loaded_copy_name(app):
    c=return_test_module(app);item=app.archive_task(payload(c));original=copy.deepcopy(app._task_modules()['modules'][0])
    renamed=app.rename_task({'module_id':item['id'],'expected_name':item['name'],'name':'  新任务名称  '})
    assert renamed['name']=='新任务名称'
    stored=app._task_modules()['modules'][0]
    assert {k:v for k,v in stored.items() if k not in ('name','updated_at')}=={k:v for k,v in original.items() if k not in ('name','updated_at')}
    assert app.load_task({'module_id':item['id']})['name']=='新任务名称'
    with pytest.raises(ValueError,match='名称已改变'):app.rename_task({'module_id':item['id'],'expected_name':item['name'],'name':'覆盖'})
    assert app.get(c['id'])==c and not app.services.commands


@pytest.mark.parametrize('change',[{'name':''},{'name':' '*4},{'name':'a'*81},{'name':None},{'confirmed':False},{'expected_revision':-1}])
def test_invalid_archive_never_writes(app,change):
    c=return_test_module(app)
    with pytest.raises(ValueError):app.archive_task(payload(c,**change))
    assert app.task_library()['modules']==[] and not app.services.commands


def test_running_and_unsaved_revision_cannot_archive(app):
    c=return_test_module(app);app.run['status']='paused'
    with pytest.raises(ValueError):app.archive_task(payload(c))
    assert app.task_library()['modules']==[] and not app.services.commands
