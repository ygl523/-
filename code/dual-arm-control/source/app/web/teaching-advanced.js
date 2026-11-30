const $=s=>document.querySelector(s);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let csrf,state,clip,pending=false,libraryKey='',previewed='',frameLibrary={poses:{}};
let mergeQueue=[],handPresets=[],editingHand=null,activeCheckpoint=null;
const names=Array.from({length:14},(_,i)=>`arm_${i<7?'left_L':'right_R'}${i%7+1}_Joint`);
const statuses={idle:'空闲',running:'回放中',pausing:'暂停中',paused:'已暂停',completed:'已完成',stopped:'已停止',failed:'回放失败'};
function feedbackNote(p){const s=p?.feedback;if(!s)return '';const joint=(s.limiting_joint||'').replace(/^arm_(left|right)_/,'').replace(/_Joint$/,'');return s.waiting?` · 等待 ${joint} 跟随 · 误差 ${s.max_tracking_error_deg.toFixed(2)}°`:s.rate<.999?` · 反馈限速 ${(s.rate*100).toFixed(0)}%${joint?' · '+joint:''}`:'';}
async function api(path,payload,retry=true){
  if(payload!==undefined&&!csrf)csrf=(await api('/session')).csrf;
  const response=await fetch('/api/teaching'+path,payload===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload)});
  const data=await response.json();
  if(!response.ok){if(response.status===403&&payload!==undefined&&retry){csrf=undefined;return api(path,payload,false);}throw Error(data.error||'请求失败');}
  return data;
}
function error(message){$('#error').hidden=!message;$('#error').textContent=message;}
function options(){return {id:clip?.id,expected_revision:clip?.revision,rate:Number($('#rate').value),repeat_count:Number($('#repeat-count').value),speed_percent:Number($('#speed').value),acceleration_percent:Number($('#acceleration').value)};}
function signature(){return JSON.stringify(options());}
function busy(){return pending||!state||Boolean(state.recording)||state.worker_active;}
function checkpointDone(p){return p.frame_id!==null&&clip.hand_actions.some(a=>a.frame_id===p.frame_id&&(!p.side||a.checkpoint_id===p.id));}
function missingHands(){return (clip?.checkpoints||[]).filter(p=>p.required&&!checkpointDone(p));}
function controls(){
  $('#step-save').disabled=busy()||!$('#step-confirm').checked;
  $('#step-new').disabled=busy();
  for(const id of ['export','undo','preview','play','seek','mark-start','mark-end','delete-range','capture-hand','add-hand','save-frame'])$('#'+id).disabled=busy()||!clip||clip.frames.length<2;
  $('#play').disabled=busy()||!clip||previewed!==signature()||missingHands().length>0;
  for(const id of ['queue-clip','add-checkpoint','seek-segment'])$('#'+id).disabled=busy()||!clip;
  $('#merge-clips').disabled=busy()||mergeQueue.length<2;
  $('#hand-preset').disabled=busy()||!clip;
  $('#add-hand').disabled=busy()||!clip||Boolean(activeCheckpoint&&activeCheckpoint.frame_id===null);
  for(const button of document.querySelectorAll('#checkpoints button,#merge-queue button,#hand-actions button'))button.disabled=busy();
  $('#undo').disabled=busy()||!clip||clip.revision<2;
  $('#record-start').disabled=busy();$('#record-finish').disabled=pending||!state?.recording;
  $('#library').disabled=busy();$('#record-name').disabled=busy();
  for(const id of ['rate','repeat-count','speed','acceleration'])$('#'+id).disabled=busy();
  $('#cursor').disabled=!clip;$('#stop').disabled=pending||!state;
  $('#pause').disabled=pending||state?.run.status!=='running';
  $('#resume').disabled=pending||state?.run.status!=='paused';
  $('#save-paused-pose').disabled=pending||state?.run.status!=='paused'||!state?.run.paused_pose;
  for(const button of document.querySelectorAll('[data-integrate-frame]'))button.disabled=busy();
}
async function transaction(work){if(pending)return;pending=true;error('');controls();try{await work();}catch(e){error(e.message);}finally{pending=false;controls();}}
function renderState(s){
  state=s;$('#connection').textContent='示教服务已连接';
  const key=JSON.stringify(s.library.map(c=>[c.id,c.name,c.revision]));
  if(key!==libraryKey){const selected=clip?.id||$('#library').value;$('#library').innerHTML='<option value="">请选择示范</option>'+s.library.map(c=>`<option value="${c.id}">${esc(c.name)} · ${c.frame_count}帧 · ${c.duration_s.toFixed(1)}s</option>`).join('');$('#library').value=selected;libraryKey=key;}
  $('#record-badge').textContent=s.recording?'● 正在录制':'未录制';$('#record-badge').className='badge '+(s.recording?'warn':'');
  $('#record-stats').textContent=s.recording?`${s.recording.duration_s.toFixed(2)}s · ${s.recording.frame_count}帧 · 实际 ${(s.recording.effective_sample_hz||0).toFixed(1)} Hz / 目标50 Hz`:'50 Hz 状态快照 · 左右臂各7轴';
  const progress=s.run.progress,activeProgress=['running','pausing','paused'].includes(s.run.status)&&progress&&!s.run.completed.includes(progress.step_id);
  $('#run-badge').textContent=statuses[s.run.status]||s.run.status;$('#run-message').textContent=`${s.run.message}${s.run.cycle?' · 第'+s.run.cycle+'轮':''}${progress?' · 录制时间 '+progress.source_time_s.toFixed(2)+' / '+progress.source_end_s.toFixed(2)+'s · 名义剩余 '+progress.remaining_s.toFixed(1)+'s':''}${feedbackNote(progress)}`;
  const steps=s.run.plan?.steps||[];$('#progress').max=Math.max(1,steps.length);$('#progress').value=s.run.completed.length+(activeProgress?progress.fraction:0);
  const paused=s.run.status==='paused'&&s.run.paused_pose;
  $('#paused-pose-info').hidden=!paused;
  $('#paused-pose-info').textContent=paused?`暂停实测位姿 · 对应录制时间 ${paused.t.toFixed(3)}s\n`+names.map((n,i)=>`${i<7?'L':'R'}${i%7+1}: ${(paused.joints[n].position*180/Math.PI).toFixed(3)}°`).join(' · '):'';
  $('#events').innerHTML=s.run.events.slice(-8).reverse().map(e=>`<li>${new Date(e.at*1000).toLocaleTimeString('zh-CN')} ${esc(e.message)}</li>`).join('');controls();
}
async function loadClip(id){
  clip=id?await api('/recording?id='+encodeURIComponent(id)):undefined;previewed='';
  resetHandEdit();
  $('#cursor').max=Math.max(0,(clip?.frames.length||1)-1);$('#cursor').value=0;
  $('#revision').textContent=clip?'版本 '+clip.revision:'—';
  $('#clip-info').textContent=clip?`${clip.name}\n${clip.frames.length} 帧 · ${(clip.frames.at(-1)?.t||0).toFixed(2)}s · ${clip.hand_actions.length} 个手动作 · ${clip.bridges.length} 个连接${clip.recording_error?'\n'+clip.recording_error:''}`:'尚未选择示范';
  $('#preview-result').textContent='编辑和预览不发送运动；预览后可启动回放。';
  drawChart();renderFrame();renderHands();renderSequence();await loadHandPresets();controls();
}
function current(){return clip?.frames[Number($('#cursor').value)];}
function clamped(n,q){const bounds=current()?.joints[n].limits;if(!bounds)return q;const margin=.2*Math.PI/180;return Math.max(bounds[0]+margin,Math.min(bounds[1]-margin,q));}
function renderFrame(){
  const f=current();$('#cursor-label').textContent=f?`${f.t.toFixed(3)}s · 帧 #${f.id} · ${Number($('#cursor').value)+1}/${clip.frames.length}`:'选择示范后查看每一帧';
  $('#frame-joints').innerHTML=f?names.map((n,i)=>{const j=f.joints[n],q=clamped(n,j.position),changed=Math.abs(q-j.position)>1e-10,stamp=j.position_timestamp_unix??j.timestamp_unix;return `<tr><td>${i<7?'L':'R'}${i%7+1}</td><td>${(j.position*180/Math.PI).toFixed(3)}</td><td class="${changed?'clamped':''}">${(q*180/Math.PI).toFixed(3)}${changed?' · 限幅':''}</td><td>${stamp?new Date(stamp*1000).toLocaleTimeString('zh-CN',{hour12:false})+'.'+String(Math.floor(stamp*1000)%1000).padStart(3,'0'):'—'}</td></tr>`;}).join(''):'';
  if(f)$('#seek-time').value=f.t.toFixed(3);
  $('#hand-location').textContent=f?`插入位置：${clip.name} · ${f.t.toFixed(3)}s · 帧 #${f.id}${f.source?' · 原片段 '+f.source.time_s.toFixed(3)+'s':''}`:'先在时间轴或动作点选择位置。';
  $('#frame-note').textContent=f?`记录于 ${new Date(f.observed_at_unix*1000).toLocaleString('zh-CN')}。原始角度始终保留，回放按当前驱动限位内侧0.2°重新夹取；表内使用录制时限位预览。`:'仅浏览，不发送运动。';
  const line=$('#chart-cursor');if(line&&f){const x=45+f.t/Math.max(clip.frames.at(-1).t,.001)*695;line.setAttribute('x1',x);line.setAttribute('x2',x);}
}
function drawChart(){
  if(!clip?.frames.length){$('#chart').innerHTML='<p>等待录制数据</p>';return;}
  const frames=clip.frames,duration=Math.max(.001,frames.at(-1).t),stride=Math.max(1,Math.ceil(frames.length/1200));
  const indices=frames.map((_,i)=>i).filter(i=>i%stride===0||i===frames.length-1),kind=$('#chart-joint').value;
  const joints=names.map((n,i)=>[n,i]).filter(([,i])=>kind==='all'||(kind==='left'?i<7:i>=7));
  let low=Infinity,high=-Infinity;for(const i of indices)for(const [n]of joints){const q=frames[i].joints[n].position*180/Math.PI;low=Math.min(low,q);high=Math.max(high,q);}low-=5;high+=5;
  const x=t=>45+t/duration*695,y=q=>195-(q-low)/(high-low)*170;
  const grid=Array.from({length:5},(_,i)=>{const q=low+(high-low)*i/4;return `<line x1="45" x2="740" y1="${y(q)}" y2="${y(q)}" stroke="#253847"/><text x="3" y="${y(q)+4}">${q.toFixed(0)}°</text>`;}).join('');
  const paths=joints.map(([n,j])=>`<polyline fill="none" stroke="${j<7?'#73ded3':'#ffc878'}" stroke-opacity="${.35+(j%7)*.09}" stroke-width="1.5" points="${indices.map(i=>`${x(frames[i].t).toFixed(2)},${y(frames[i].joints[n].position*180/Math.PI).toFixed(2)}`).join(' ')}"/>`).join('');
  const marks=clip.hand_actions.map(a=>{const f=frames.find(f=>f.id===a.frame_id);return f?`<circle cx="${x(f.t)}" cy="207" r="4" fill="#31567e"><title>${esc(a.name)} · ${f.t.toFixed(2)}s</title></circle>`:'';}).join('');
  const checks=(clip.checkpoints||[]).map(p=>{const f=frames.find(f=>f.id===p.frame_id);return f?`<g data-checkpoint="${p.id}"><line x1="${x(f.t)}" x2="${x(f.t)}" y1="18" y2="213" stroke="${checkpointDone(p)?'#73ded3':'#ffc878'}" stroke-dasharray="2 4"/><circle cx="${x(f.t)}" cy="18" r="6" fill="${checkpointDone(p)?'#73ded3':'#ffc878'}"/><title>${esc(p.name)}</title></g>`:'';}).join('');
  $('#chart').innerHTML=`<svg viewBox="0 0 760 235" role="img" aria-label="双臂14轴角度随时间变化曲线">${grid}${paths}${marks}${checks}<line id="chart-cursor" x1="45" x2="45" y1="18" y2="213" stroke="#91b6bf" stroke-dasharray="4 4"/><text x="45" y="229">0s</text><text x="690" y="229">${duration.toFixed(2)}s</text></svg>`;
  renderFrame();
}
function renderHands(){
  const ordered=[...(clip?.hand_actions||[])].sort((a,b)=>clip.frames.findIndex(f=>f.id===a.frame_id)-clip.frames.findIndex(f=>f.id===b.frame_id));
  $('#hand-actions').innerHTML=ordered.length?ordered.map(a=>{const f=clip.frames.find(f=>f.id===a.frame_id),peers=ordered.filter(b=>b.frame_id===a.frame_id);return `<article class="hand-action"><div><strong>${esc(a.name)} · ${a.side==='left'?'左手':'右手'}</strong><small>${f?.t.toFixed(3)}s · 帧 #${a.frame_id} · [${a.raw.join(', ')}] · 等待 ${a.wait_s}s${a.completion_condition==='stable_hold'?' · 稳定后保持'+(a.on_timeout==='hold_continue'?' / 超时保持并继续':''):''}${a.before_approach?' · 起点接近前':''}</small></div><div class="action-buttons"><button data-edit-hand="${a.id}">修改</button>${peers.indexOf(a)>0?`<button data-move-hand="${a.id}" data-direction="-1">前移</button>`:''}${peers.indexOf(a)<peers.length-1?`<button data-move-hand="${a.id}" data-direction="1">后移</button>`:''}<button data-seek-frame="${a.frame_id}">定位</button><button data-delete-hand="${a.id}" class="danger">删除</button></div></article>`;}).join(''):'<p class="footnote">尚未添加手动作。</p>';
}
async function edit(operation,extra){const frame=current()?.id,saved=await api('/edit',{id:clip.id,expected_revision:clip.revision,operation,...extra});await loadClip(saved.id);if(clip.frames.some(f=>f.id===frame))seekFrame(frame);renderState(await api('/state'));}
function seekFrame(id){const index=clip?.frames.findIndex(f=>f.id===id);if(index>=0){$('#cursor').value=index;renderFrame();}}
function resetHandEdit(){editingHand=null;activeCheckpoint=null;$('#add-hand').textContent='插入到当前关键帧';$('#cancel-hand-edit').hidden=true;}
function fillHand(a){$('#hand-side').value=a.side;$('#hand-name').value=a.name;$('#hand-raw').value=a.raw.join(',');$('#hand-speed').value=a.speed_percent??30;$('#hand-timeout').value=a.timeout_s??10;$('#hand-wait').value=a.wait_s??0;$('#hand-completion').value=a.completion_condition==='stable_hold'?(a.on_timeout==='hold_continue'?'hold_continue':'stable_hold'):'target_reached';}
async function loadHandPresets(){handPresets=(await api('/hand-presets')).presets;$('#hand-preset').innerHTML='<option value="">手动填写或读取当前手姿</option>'+handPresets.map((p,i)=>`<option value="${i}">${esc(p.name)} · ${p.side==='left'?'左手':'右手'} · ${esc(p.source)}</option>`).join('');}
function renderSequence(){
  const segments=clip?.segments||[],previous=$('#source-segment').value;
  $('#source-segment').innerHTML=segments.map(s=>`<option value="${s.id}">${esc(s.name)}</option>`).join('');if(segments.some(s=>s.id===previous))$('#source-segment').value=previous;
  $('#segments').innerHTML=segments.map(s=>`<article class="hand-action"><div><strong>${esc(s.name)}</strong><small>来源版本 ${s.revision}${s.start_frame_id===null?' · 已全部剪除':''}${s.join_from_previous?' · 与前段最大角差 '+s.join_from_previous.max_delta_deg.toFixed(1)+'°（'+esc(s.join_from_previous.joint.replace(/^arm_(left|right)_/,'').replace(/_Joint$/,''))+'）':''}</small></div><div class="action-buttons">${s.start_frame_id!==null?`<button data-seek-frame="${s.start_frame_id}">定位开头</button><button data-seek-frame="${s.end_frame_id}">定位结尾</button>`:''}</div></article>`).join('');
  $('#checkpoint-status').textContent=clip?`待配置 ${missingHands().length} 项`:'待选择示范';
  $('#checkpoints').innerHTML=(clip?.checkpoints||[]).map(p=>{const f=clip.frames.find(f=>f.id===p.frame_id);return `<article class="hand-action ${checkpointDone(p)?'configured':'needs-hand'}"><div><strong>${esc(p.name)}</strong><small>${checkpointDone(p)?'已配置':'待配置'} · ${p.side?(p.side==='left'?'左手':'右手')+' · ':''}${f?f.t.toFixed(3)+'s · 帧 #'+f.id:'尚未绑定时间位置'}</small></div><div class="action-buttons"><button data-checkpoint="${p.id}">${f?'配置手动作':'选择此动作点'}</button>${!checkpointDone(p)?`<button data-bind-checkpoint="${p.id}">绑定当前帧</button>`:''}<button data-delete-checkpoint="${p.id}">删除动作点</button></div></article>`;}).join('')||'<p class="footnote">可在任意帧标记手动作点。</p>';
}
function chooseCheckpoint(id){const p=clip.checkpoints.find(p=>p.id===id);resetHandEdit();activeCheckpoint=p;if(p.frame_id!==null)seekFrame(p.frame_id);$('#hand-name').value=p.name;if(p.side)$('#hand-side').value=p.side;$('#hand-raw').value='';$('#hand-preset').value='';const existing=clip.hand_actions.find(a=>a.checkpoint_id===p.id);if(existing){editingHand=existing.id;fillHand(existing);}$('#add-hand').textContent=existing?'保存手动作修改':'保存到所选动作点';$('#cancel-hand-edit').hidden=false;$('#hand-location').textContent=p.frame_id===null?`${p.name}：请先在片段内定位，再点击“绑定当前帧”。`:`${p.name} · ${current().t.toFixed(3)}s · 停稳后执行`;$('#hand-editor').scrollIntoView({behavior:'smooth',block:'start'});controls();}
function renderQueue(){$('#merge-queue').innerHTML=mergeQueue.map((c,i)=>`<li>${esc(c.name)} <button data-queue-up="${i}" ${i===0?'disabled':''}>上移</button> <button data-queue-remove="${i}">移除</button></li>`).join('');controls();}
$('#queue-clip').onclick=()=>{mergeQueue.push({id:clip.id,expected_revision:clip.revision,name:clip.name});renderQueue();};
$('#merge-queue').onclick=e=>{if(busy())return;const b=e.target.closest('button');if(!b)return;if(b.dataset.queueRemove!==undefined)mergeQueue.splice(Number(b.dataset.queueRemove),1);else{const i=Number(b.dataset.queueUp);if(i>0)[mergeQueue[i-1],mergeQueue[i]]=[mergeQueue[i],mergeQueue[i-1]];}renderQueue();};
$('#merge-clips').onclick=()=>transaction(async()=>{const saved=await api('/merge',{name:$('#merge-name').value,sources:mergeQueue,bridge_s:1});mergeQueue=[];renderQueue();await loadClip(saved.id);renderState(await api('/state'));$('#library').value=saved.id;});
$('#seek-segment').onclick=()=>{const segment=$('#source-segment').value,t=Number($('#segment-time').value),frames=clip.frames.filter(f=>f.source?.segment_id===segment);if(!frames.length)return;let best=frames[0];for(const f of frames)if(Math.abs(f.source.time_s-t)<Math.abs(best.source.time_s-t))best=f;resetHandEdit();seekFrame(best.id);controls();};
$('#add-checkpoint').onclick=()=>transaction(()=>edit('add_checkpoint',{frame_id:current().id,name:$('#checkpoint-name').value,side:$('#hand-side').value}));
$('#segments').onclick=e=>{const b=e.target.closest('[data-seek-frame]');if(b){resetHandEdit();seekFrame(Number(b.dataset.seekFrame));controls();}};
$('#checkpoints').onclick=e=>{const b=e.target.closest('button');if(!b||busy())return;if(b.dataset.checkpoint)chooseCheckpoint(b.dataset.checkpoint);else if(b.dataset.bindCheckpoint){const p=clip.checkpoints.find(p=>p.id===b.dataset.bindCheckpoint);transaction(()=>edit('update_checkpoint',{checkpoint_id:p.id,name:p.name,side:p.side,frame_id:current().id}));}else if(b.dataset.deleteCheckpoint)transaction(()=>edit('delete_checkpoint',{checkpoint_id:b.dataset.deleteCheckpoint}));};
$('#hand-preset').onchange=()=>{if($('#hand-preset').value==='')return;const preset=handPresets[Number($('#hand-preset').value)];if(activeCheckpoint?.side&&activeCheckpoint.side!==preset.side){error('请选择与动作点左右手一致的手姿');return;}fillHand(preset);if(activeCheckpoint)$('#hand-name').value=activeCheckpoint.name;};
$('#cancel-hand-edit').onclick=()=>{resetHandEdit();renderFrame();controls();};
$('#record-start').onclick=()=>transaction(async()=>{await api('/record-start',{name:$('#record-name').value});renderState(await api('/state'));});
$('#record-finish').onclick=()=>transaction(async()=>{const result=await api('/record-finish',{});renderState(await api('/state'));await loadClip(result.id);$('#library').value=result.id;});
$('#library').onchange=()=>transaction(()=>loadClip($('#library').value));
$('#refresh').onclick=()=>transaction(async()=>{renderState(await api('/state'));if(clip)await loadClip(clip.id);await loadFrameLibrary();});
$('#cursor').oninput=()=>{resetHandEdit();renderFrame();controls();};$('#chart-joint').onchange=drawChart;
function seek(t){if(!clip)return;let best=0;for(let i=1;i<clip.frames.length;i++)if(Math.abs(clip.frames[i].t-t)<Math.abs(clip.frames[best].t-t))best=i;$('#cursor').value=best;renderFrame();}
$('#seek').onclick=()=>{resetHandEdit();seek(Number($('#seek-time').value));controls();};
$('#chart').onclick=e=>{const mark=e.target.closest('[data-checkpoint]');if(mark&&!busy()){chooseCheckpoint(mark.dataset.checkpoint);return;}const svg=$('#chart svg');if(!svg||!clip)return;resetHandEdit();const bounds=svg.getBoundingClientRect();seek(Math.max(0,Math.min(1,((e.clientX-bounds.left)/bounds.width*760-45)/695))*clip.frames.at(-1).t);controls();};
$('#mark-start').onclick=()=>{$('#cut-start').value=current().t.toFixed(6);};$('#mark-end').onclick=()=>{$('#cut-end').value=current().t.toFixed(6);};
$('#delete-range').onclick=()=>transaction(()=>edit('delete_range',{start_s:Number($('#cut-start').value),end_s:Number($('#cut-end').value),bridge_s:Number($('#bridge').value)}));
$('#undo').onclick=()=>transaction(()=>edit('restore',{backup_revision:clip.revision-1}));
$('#capture-hand').onclick=()=>transaction(async()=>{$('#hand-raw').value=(await api('/capture-hand',{side:$('#hand-side').value})).raw.join(',');});
$('#add-hand').onclick=()=>transaction(async()=>{const text=$('#hand-raw').value.trim();if(!text)throw Error('请读取或填写六通道手姿');const checkpoint=activeCheckpoint;await edit(editingHand?'update_hand':'add_hand',{action_id:editingHand,action:{frame_id:current().id,side:$('#hand-side').value,name:$('#hand-name').value,raw:text.split(/[\s,，/]+/).map(Number),speed_percent:Number($('#hand-speed').value),timeout_s:Number($('#hand-timeout').value),wait_s:Number($('#hand-wait').value),completion_condition:$('#hand-completion').value==='target_reached'?'target_reached':'stable_hold',on_timeout:$('#hand-completion').value==='hold_continue'?'hold_continue':'fail',checkpoint_id:checkpoint?.id}});});
$('#hand-actions').onclick=e=>{const b=e.target.closest('button');if(!b||busy())return;if(b.dataset.deleteHand)transaction(()=>edit('delete_hand',{action_id:b.dataset.deleteHand}));else if(b.dataset.moveHand)transaction(()=>edit('move_hand',{action_id:b.dataset.moveHand,direction:Number(b.dataset.direction)}));else if(b.dataset.editHand){const a=clip.hand_actions.find(a=>a.id===b.dataset.editHand);resetHandEdit();editingHand=a.id;activeCheckpoint=clip.checkpoints?.find(p=>p.id===a.checkpoint_id);seekFrame(a.frame_id);fillHand(a);$('#add-hand').textContent='保存手动作修改';$('#cancel-hand-edit').hidden=false;controls();}else if(b.dataset.seekFrame){resetHandEdit();seekFrame(Number(b.dataset.seekFrame));controls();}};
function bKeys(){
  const values=$('#b-target').value==='task3'?{on_table:'上桌位',button_approach:'按钮靠近位',button_press:'按钮按压位',button_retreat:'按钮退让位',label_pickup:'取标位',label_clearance:'标签脱离位',label_apply:'贴签位',label_smooth:'贴签退让位'}:{pickup:'未封口抓取位',sealer:'封口机放置位',sealed_pickup:'封口后抓取位',final:'成品放置位'};
  $('#b-key').innerHTML=Object.entries(values).map(([k,v])=>`<option value="${k}">${v} · 参考关键位</option>`).join('')+'<option value="intermediate">中间位库（加入后编排路线）</option>';
  if($('#frame-kind').value==='intermediate')$('#b-key').value='intermediate';
}
async function loadFrameLibrary(){
  frameLibrary=await api('/frame-library');
  $('#frame-library').innerHTML=Object.values(frameLibrary.poses).reverse().map(p=>`<article class="hand-action"><div><strong>${esc(p.name)} · ${p.kind==='keypoint'?'关键位':'中间位'}</strong><small>${esc(p.source.recording_name)} · ${p.source.time_s.toFixed(3)}s · 帧 #${p.source.frame_id} · 双臂14轴${p.clipped_joints.length?' · 已限幅'+p.clipped_joints.length+'轴':''}</small></div><button data-integrate-frame="${esc(p.id)}">写入所选B类位置</button></article>`).join('')||'<p class="footnote">尚未保存帧位姿</p>';controls();
}
$('#b-target').onchange=bKeys;$('#frame-kind').onchange=bKeys;
$('#save-frame').onclick=()=>transaction(async()=>{const f=current();const p=await api('/save-frame',{id:clip.id,expected_revision:clip.revision,frame_id:f.id,kind:$('#frame-kind').value,name:$('#frame-name').value});$('#frame-save-note').textContent=`已保存「${p.name}」· 帧 #${f.id} · ${f.t.toFixed(3)}s · 可在下方直接集成或导出`;await loadFrameLibrary();});
$('#save-paused-pose').onclick=()=>transaction(async()=>{const p=await api('/save-paused-pose',{kind:$('#frame-kind').value,name:$('#frame-name').value});$('#frame-save-note').textContent=`已保存暂停实测「${p.name}」· ${p.source.time_s.toFixed(3)}s · 双臂14轴 · 回放可继续`;await loadFrameLibrary();});
$('#frame-library').onclick=e=>{const b=e.target.closest('[data-integrate-frame]');if(!b||busy())return;transaction(async()=>{const target=$('#b-target').value,key=$('#b-key').value,previous=await api('/target-config?target='+target);await api('/integrate-frame',{target,pose_id:b.dataset.integrateFrame,kind:key==='intermediate'?'intermediate':'keypoint',key:key==='intermediate'?null:key,expected_config:previous.config});$('#frame-save-note').textContent=`已写入${target==='task3'?'任务三':'任务二'}${key==='intermediate'?'中间位库':'参考关键位'}；请刷新对应管理页并预览B类编排。`;});};
$('#export-frames').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(frameLibrary,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='bimanual-b-frame-poses.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
for(const id of ['rate','repeat-count','speed','acceleration'])$('#'+id).oninput=()=>{previewed='';controls();};
$('#preview').onclick=()=>transaction(async()=>{const p=await api('/preview',options());previewed=signature();$('#preview-result').textContent=`${p.recording_name} · C类连续示范\n${p.pending_hand_points?.length?'仍需配置手动作：'+p.pending_hand_points.join('；')+'\n':''}每轮轨迹及固定等待预计 ${p.duration_s.toFixed(2)}s · 重复 ${p.repeat_count}次\n限幅 ${p.clipped_values} 个关节值 / ${p.clipped_joints.length}轴 · 内侧 ${p.margin_deg}°\n${p.timing_note}\n\n${p.steps.map((s,i)=>`${i+1}. ${s.name}${s.duration_s?' · '+s.duration_s.toFixed(2)+'s':''}${s.time_stretch?' · 安全时序拉伸 '+s.time_stretch.toFixed(2)+'倍':''}`).join('\n')}`;});
$('#play').onclick=()=>transaction(async()=>{if(previewed!==signature())throw Error('参数已变化，请重新预览');await api('/start',options());renderState(await api('/state'));});
$('#stop').onclick=()=>transaction(async()=>{await api('/stop',{});renderState(await api('/state'));});
for(const id of ['pause','resume'])$('#'+id).onclick=()=>transaction(async()=>{await api('/'+id,{});renderState(await api('/state'));});
$('#export').onclick=()=>{if(!clip)return;const url=URL.createObjectURL(new Blob([JSON.stringify(clip,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download=clip.name+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
async function poll(){try{if(!pending)renderState(await api('/state'));}catch(e){$('#connection').textContent='示教服务离线';state=undefined;controls();}setTimeout(poll,500);}async function init(){bKeys();await loadFrameLibrary();renderState(await api('/state'));const id=new URLSearchParams(location.search).get('id');if(id){await loadClip(id);$('#library').value=id;}}init().catch(e=>error(e.message)).finally(poll);

$('#step-confirm').onchange=controls;
let newStepModule=true;
$('#step-new').onclick=()=>{newStepModule=true;$('#step-module-name').value='';$('#step-name').value='步骤1';$('#step-confirm').checked=false;$('#step-summary').textContent='新模块：填写名称，摆好姿态后保存第一步。';controls();};
$('#library').addEventListener('change',()=>{newStepModule=false;$('#step-confirm').checked=false;controls();});
$('#step-save').onclick=()=>transaction(async()=>{
  const existing=!newStepModule&&clip;
  const saved=await api('/capture-step',{name:$('#step-module-name').value||existing?.name,
    step_name:$('#step-name').value,interval_s:Number($('#step-interval').value),confirmed:$('#step-confirm').checked,
    ...(existing?{id:existing.id,expected_revision:existing.revision}:{})});
  newStepModule=false;$('#step-confirm').checked=false;
  $('#step-module-name').value=saved.name;$('#step-name').value=`步骤${saved.frames.length+1}`;
  $('#step-summary').textContent=`已保存「${saved.name}」第${saved.frames.length}步：${saved.frames.at(-1).name}\n`+
    saved.hand_actions.slice(-2).map(a=>`${a.side==='left'?'左手':'右手'}：${a.raw.join(', ')}`).join('\n')+'\n摆好下一个姿态后再次确认并保存。';
  await loadClip(saved.id);renderState(await api('/state'));$('#library').value=saved.id;
});
