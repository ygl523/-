const $=selector=>document.querySelector(selector);
const params=new URLSearchParams(location.search),key=params.get('module');
let action=params.get('action')||'open',csrf,jobId,sending=false,ended=false,lastState;
const modeText={hardware:'完整系统',vision:'相机与视觉服务'};
async function request(path,payload) {
  if(payload!==undefined&&!csrf)csrf=(await request('/api/system-control/session')).csrf;
  const r=await fetch(path,payload===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload)});
  const data=await r.json();if(!r.ok){if(r.status===403)csrf=undefined;throw Error(data.error||'模块启动失败');}return data;
}
function message(text,badge='准备中'){ $('#launch-message').textContent=text;$('#launch-badge').textContent=badge; }
function failure(text) { ended=true;message('模块未能打开，可重试或返回首页查看状态。','启动失败');$('#launch-error').textContent=text;$('#launch-error').hidden=false;$('#launch-retry').hidden=false; }
function enter(url) { ended=true;$('#launch-direct').href=url;$('#launch-direct').hidden=false;message('模块已就绪，正在进入…','已就绪');location.replace(url); }
function switchNeeded() {
  ended=true;message('当前仅运行视觉或模拟服务，此模块需要完整硬件系统。','需要切换');
  $('#launch-detail').textContent='切换将短暂重启相机与视觉服务，并停止当前采集服务；已保存图像保留。完成后打开工作台，任务需在任务页另行启动。';
  $('#launch-switch').hidden=false;
}
function render(s) {
  lastState=s;$('#module-name').textContent=s.name;
  $('#module-description').textContent=action==='stop'?'停止采集服务，保留已保存图像。':action==='new-batch'?'新建50张采集批次并打开，上一批图像保留。':`服务已运行时直接进入；否则启动${modeText[s.mode]||'所需服务'}。`;
  if(s.dataset)$('#launch-detail').textContent=`继续当前批次 · ${s.dataset.count} / ${s.dataset.target} 张 · ${s.dataset.output}`;
  if(s.busy)message(s.job.module&&s.job.module!==key?'正在等待另一项模块操作完成…':s.job.phase||'正在等待系统操作完成…');
}
async function start(next=action) {
  if(sending)return;sending=true;ended=false;jobId=undefined;action=next;
  $('#launch-retry').hidden=true;$('#launch-switch').hidden=true;$('#launch-error').hidden=true;
  try {
    const result=await request(`/api/modules/${encodeURIComponent(key)}/${action}`,{});
    if(result.ready)return enter(result.url);
    if(result.requires_switch)return switchNeeded();
    if(!result.waiting)jobId=result.job.id;
    message(result.waiting?'等待已有操作完成…':result.job.phase||'正在启动模块…');
  }catch(e){failure(e.message);}
  finally{sending=false;}
}
async function poll() {
  if(ended)return;
  try {
    const s=await request(`/api/modules/${encodeURIComponent(key)}/state`);render(s);
    if(jobId&&s.job?.id===jobId&&s.job.status==='failed')return failure(s.job.error);
    if(action==='stop'&&jobId&&s.job?.id===jobId&&s.job.status==='succeeded'){
      ended=true;message('采集服务已停止，已保存的数据保留。','已停止');$('#launch-again').hidden=false;return;
    }
    if(!s.busy) {
      if(action!=='stop'&&s.ready&&(action!=='new-batch'||jobId))return enter(s.url);
      if(action==='open'&&s.requires_switch)return switchNeeded();
      if(!jobId)await start();
      else if(s.job?.id===jobId&&s.job.status==='succeeded')return failure('服务已启动，但当前接口暂未就绪，请重试。');
      else if(s.job?.id!==jobId){jobId=undefined;await start();}
    }
  }catch(e){failure(e.message);}
  finally{if(!ended)setTimeout(poll,700);}
}
$('#launch-retry').addEventListener('click',async()=>{await start();poll();});
$('#launch-switch').addEventListener('click',async()=>{await start('switch-hardware');poll();});
async function init() {
  if(!key||!['open','stop','new-batch'].includes(action))return failure('模块入口无效，请返回首页重新选择。');
  try{render(await request(`/api/modules/${encodeURIComponent(key)}/state`));await start();poll();}
  catch(e){failure(e.message);}
}
init();
