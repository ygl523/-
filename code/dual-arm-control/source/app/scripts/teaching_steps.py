"""Reusable, immutable step snapshots and revision-checked sequence editing."""
import copy
import time
import uuid
from cup_task_waypoints import save


class StepModules:
    def step_library(self):
        path = self.directory/'step-modules.json'
        with self.lock:
            import json
            return json.loads(path.read_text()) if path.exists() else {'modules': []}

    def _editable_steps(self, p):
        self.idle()
        c = self.get(p.get('id'))
        if c.get('capture_mode') != 'steps' or type(p.get('expected_revision')) is not int or p['expected_revision'] != c['revision']:
            raise ValueError('请选择单步模块并刷新版本')
        return c

    @staticmethod
    def _label(value):
        if not isinstance(value, str) or not 0 < len(value.strip()) <= 80:
            raise ValueError('名称应为1–80字')
        return value.strip()

    def export_step(self, p):
        with self.actions, self.lock:
            c = self._editable_steps(p)
            frame = next((f for f in c['frames'] if type(p.get('frame_id')) is int and f['id'] == p['frame_id']), None)
            if frame is None: raise ValueError('步骤不存在')
            actions = [a for a in c['hand_actions'] if a['frame_id'] == frame['id']]
            if sorted(a['side'] for a in actions) != ['left', 'right']:
                raise ValueError('步骤必须包含唯一的左右手动作')
            library = self.step_library()
            if len(library['modules']) >= 1000: raise ValueError('步骤模块库已满')
            item = {'id': uuid.uuid4().hex, 'name': self._label(p.get('name', frame.get('name'))),
                    'frame': copy.deepcopy(frame), 'hand_actions': copy.deepcopy(actions),
                    'speed_percent': c.get('motion_settings', {}).get('step_speeds', {}).get(str(frame['id'])),
                    'source': {'recording_id': c['id'], 'revision': c['revision'], 'frame_id': frame['id'], 'name': c['name']},
                    'created_at': time.time()}
            library['modules'].append(item)
            save(self.directory/'step-modules.json', library)
            return item

    def edit_steps(self, p):
        with self.actions, self.lock:
            self.idle()
            operation = p.get('operation')
            if p.get('id'):
                c = self._editable_steps(p)
                original = copy.deepcopy(c)
            elif operation == 'insert':
                from teaching_trajectory import NAMES
                c = {'schema_version': 1, 'id': uuid.uuid4().hex, 'name': self._label(p.get('name')),
                     'revision': 0, 'coordinate_frame': 'motor_rad', 'joint_names': list(NAMES),
                     'sample_hz': 0, 'capture_mode': 'steps', 'created_at': time.time(), 'status': 'saved',
                     'frames': [], 'hand_actions': [], 'bridges': []}
                original = None
            else: raise ValueError('请先选择模块')
            frames = c['frames']; frame = next((f for f in frames if type(p.get('frame_id')) is int and f['id'] == p['frame_id']), None)
            if operation in ('rename', 'delete', 'duplicate') and frame is None: raise ValueError('步骤不存在')
            speeds = c.get('motion_settings', {}).get('step_speeds', {})
            if operation == 'rename': frame['name'] = self._label(p.get('step_name'))
            elif operation == 'delete':
                frames.remove(frame)
                c['hand_actions'] = [a for a in c['hand_actions'] if a['frame_id'] != frame['id']]
                speeds.pop(str(frame['id']), None)
            elif operation == 'reorder':
                order = p.get('order')
                if (not isinstance(order, list) or any(type(i) is not int for i in order) or
                        len(order) != len(frames) or len(set(order)) != len(order) or set(order) != {f['id'] for f in frames}):
                    raise ValueError('步骤排序必须完整且不重复')
                by_id = {f['id']: f for f in frames}; c['frames'] = frames = [by_id[i] for i in order]
            elif operation in ('insert', 'duplicate'):
                if len(frames) >= 250: raise ValueError('单步模块最多250步')
                if operation == 'duplicate':
                    source = {'frame': frame, 'name': frame['name']+' 副本',
                              'hand_actions': [a for a in c['hand_actions'] if a['frame_id'] == frame['id']],
                              'speed_percent': speeds.get(str(frame['id']))}
                    index = frames.index(frame)+1
                else:
                    source = next((m for m in self.step_library()['modules'] if m['id'] == p.get('module_id')), None)
                    if source is None: raise ValueError('步骤模块不存在')
                    index = p.get('index', len(frames))
                    if type(index) is not int or not 0 <= index <= len(frames): raise ValueError('插入位置无效')
                fid = max((f['id'] for f in frames), default=-1)+1
                new = copy.deepcopy(source['frame']); new.update(id=fid, name=source['name'][:80])
                if operation == 'insert': new['module_source'] = {'id': source['id'], **source['source']}
                frames.insert(index, new)
                for action in source['hand_actions']:
                    action = copy.deepcopy(action); action.update(id=uuid.uuid4().hex, frame_id=fid)
                    c['hand_actions'].append(action)
                if source.get('speed_percent') is not None:
                    motion = c.setdefault('motion_settings', {'speed_percent': 10, 'acceleration_percent': 3, 'smooth_transition_s': .8, 'step_speeds': {}})
                    motion['step_speeds'][str(fid)] = source['speed_percent']
            else: raise ValueError('未知步骤操作')
            # IDs stay stable; timestamps describe the new ordered point sequence.
            for i, f in enumerate(frames): f['t'] = float(i*3)
            c['revision'] += 1
            if original: save(self.directory/(c['id']+'.before-steps.json'), original)
            save(self.path(c['id']), c)
            return self.get(c['id'])

    def completed_task_records(self):
        import json
        path=self.directory/'completed-tasks.json'
        return json.loads(path.read_text()) if path.exists() else {}

    def remember_task_completion(self,plan):
        c=self.get(plan['recording_id'])
        if c.get('capture_mode')!='steps' or c['revision']!=plan['recording_revision']:return
        records=self.completed_task_records()
        records[c['id']]={'revision':c['revision'],'run_id':self.run['id'],
                          'completed_at':time.time(),'cycles':self.run['cycle']}
        save(self.directory/'completed-tasks.json',records)

    def _task_modules(self):
        import json
        path=self.directory/'task-modules.json'
        return json.loads(path.read_text()) if path.exists() else {'modules':[]}

    def task_library(self):
        with self.lock:
            return {'modules':[{k:v for k,v in item.items() if k!='recording'} for item in self._task_modules()['modules']]}

    def export_task(self,p):
        with self.actions,self.lock:
            c=self._editable_steps(p)
            if p.get('confirmed') is not True:raise ValueError('请先确认现场任务已经完成')
            receipt=self.completed_task_records().get(c['id'])
            if not receipt or receipt['revision']!=c['revision'] or receipt['run_id']!=p.get('run_id'):
                raise ValueError('当前版本尚未完整执行成功，请完成任务后再保存模块')
            library=self._task_modules()
            if len(library['modules'])>=500:raise ValueError('任务模块库已满')
            name=self._label(p.get('name'))
            item={'id':uuid.uuid4().hex,'name':name,'created_at':time.time(),'frame_count':len(c['frames']),
                  'source':{'recording_id':c['id'],'revision':c['revision'],'name':c['name']},
                  'verification':copy.deepcopy(receipt),'recording':copy.deepcopy(c)}
            library['modules'].append(item);save(self.directory/'task-modules.json',library)
            return {k:v for k,v in item.items() if k!='recording'}

    def archive_task(self,p):
        """Archive saved steps without requiring physical execution or issuing commands."""
        with self.actions,self.lock:
            c=self._editable_steps(p)
            if not c['frames']:raise ValueError('请先保存至少一个步骤')
            if p.get('confirmed') is not True:raise ValueError('请先确认已核对步骤与参数')
            name=self._label(p.get('name'))
            receipt=self.completed_task_records().get(c['id'])
            if not receipt or receipt.get('revision')!=c['revision']:receipt=None
            library=self._task_modules()
            if len(library['modules'])>=500:raise ValueError('任务存档已满')
            item={'id':uuid.uuid4().hex,'name':name,'created_at':time.time(),'frame_count':len(c['frames']),
                  'source':{'recording_id':c['id'],'revision':c['revision'],'name':c['name']},
                  'verification_status':'verified' if receipt else 'unverified',
                  'verification':copy.deepcopy(receipt),'recording':copy.deepcopy(c)}
            library['modules'].append(item);save(self.directory/'task-modules.json',library)
            return {k:v for k,v in item.items() if k!='recording'}

    def rename_task(self,p):
        with self.actions,self.lock:
            library=self._task_modules()
            item=next((m for m in library['modules'] if m['id']==p.get('module_id')),None)
            if item is None:raise ValueError('任务存档不存在，请刷新列表')
            if p.get('expected_name')!=item['name']:raise ValueError('任务名称已改变，请刷新后重试')
            item['name']=self._label(p.get('name'));item['updated_at']=time.time()
            save(self.directory/'task-modules.json',library)
            return {k:v for k,v in item.items() if k!='recording'}

    def load_task(self,p):
        with self.actions,self.lock:
            self.idle()
            item=next((m for m in self._task_modules()['modules'] if m['id']==p.get('module_id')),None)
            if item is None:raise ValueError('任务模块不存在')
            c=copy.deepcopy(item['recording'])
            c.update(id=uuid.uuid4().hex,name=item['name'],revision=1,created_at=time.time(),status='saved',
                     task_module_source={'id':item['id'],**item['source']})
            save(self.path(c['id']),c)
            return self.get(c['id'])
