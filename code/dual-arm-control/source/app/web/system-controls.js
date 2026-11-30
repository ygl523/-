const start=document.querySelector('#system-start');
const stop=document.querySelector('#system-stop');
const status=document.querySelector('#system-status');
const note=document.querySelector('#system-note');
const error=document.querySelector('#system-error');
let csrf=null, sending=false, refreshing=false;
const words={starting:'正在启动',stopping:'正在停止',ready:'系统就绪',degraded:'运行中 · 设备待就绪',stopped:'系统已停止'};
async function request(path,options={}){
  const response=await fetch('/api/system-control/'+path,{cache:'no-store',...options});
  const data=await response.json();
  if(!response.ok)throw Error(data.error||'系统控制服务未连接');
  return data;
}
function render(data){
  status.textContent=words[data.status]||data.status;
  status.className='badge '+(data.status==='ready'?'good':'warn');
  start.disabled=sending||!data.can_start;
  stop.disabled=sending||!data.can_stop;
  start.textContent=data.status==='starting'?'启动中…':data.pipeline.running&&data.pipeline.mode!=='hardware'?'切换到完整系统':'运行';
  stop.textContent=data.status==='stopping'?'停止中…':'停止';
  const labels={hardware:'硬件',vision:'仅视觉',simulation:'模拟'};
  note.textContent=data.busy?(data.job?.module?data.job.phase:data.status==='starting'?'正在识别设备并启动相机、感知、双臂、灵巧手与任务服务，请等待设备就绪。':'正在停止任务并关闭硬件服务，随后关闭 CAN 通信。'):
    data.pipeline.running?`${labels[data.pipeline.mode]||'本机'}服务运行中 · 相机 ${data.pipeline.cameras_online??0} 路 · 关节反馈${data.pipeline.telemetry_ready?'已就绪':'等待中'}。启动系统后，请到任务页启动任务。`:
    '硬件服务已停止。首页保持在线，可直接点击启动。';
  const issue=data.job?.status==='failed'?data.job.error:data.pipeline.running?data.pipeline.error:null;
  error.hidden=!issue;
  error.textContent=issue||'';
}
async function refresh(){
  if(refreshing)return;
  refreshing=true;
  try{render(await request('state'));}
  catch(e){status.textContent='控制服务未连接';start.disabled=true;stop.disabled=true;error.hidden=false;error.textContent=e.message;}
  finally{refreshing=false;}
}
async function act(action){
  if(sending)return;
  sending=true;start.disabled=true;stop.disabled=true;error.hidden=true;
  try{
    csrf=(await request('session')).csrf;
    await request(action,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:'{}'});
  }catch(e){error.hidden=false;error.textContent=e.message;}
  finally{sending=false;await refresh();}
}
if(start&&stop){start.addEventListener('click',()=>act('start'));stop.addEventListener('click',()=>act('stop'));refresh();setInterval(refresh,1500);}
