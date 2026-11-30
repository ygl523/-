/* Authenticated lifecycle controls. No actions are sent on page load. */
(()=>{
 if(window.workspaceControls)return;
 const home='http://127.0.0.1:8765',local=location.origin===home||location.origin==='http://localhost:8765';
 const consoleMode=local&&new URLSearchParams(location.search).get('control-panel')==='1';
 window.workstationControlConsole=consoleMode;
 const allowedOrigins=new Set([8765,8766,8767,8780,8781,8784,8785,8786,8790,8791].flatMap(p=>['http://127.0.0.1:'+p,'http://localhost:'+p]));
 const operations=new Set(['start','stop','emergency']);
 let sending=false,polling=false,lastState=null,activeJob=null,peer=null,pending=null,started=false;
 const words={ready:'设备就绪',degraded:'设备待就绪',starting:'正在运行设备',stopping:'正在停止设备',stopped:'设备已停止'};
 function notice(message,bad=false,finished=false){
  let box=document.getElementById('workspace-control-feedback');
  if(!box){box=document.createElement('section');box.id='workspace-control-feedback';box.setAttribute('role','status');box.setAttribute('aria-live','polite');box.innerHTML='<div class="control-feedback-copy"></div><button type="button" aria-label="关闭提示">×</button>';box.querySelector('button').onclick=()=>{box.hidden=true;};document.body.append(box);}
  box.hidden=false;box.classList.toggle('control-failure',bad);box.querySelector('div').textContent=message;
  if(peer)peer.source.postMessage({type:'workstation-control-feedback',id:peer.id,message,bad,finished},peer.origin);
 }
 function render(){
  for(const el of document.querySelectorAll('[data-workstation-state]'))el.textContent=lastState?words[lastState.status]||lastState.status:local?'连接中':'设备控制';
  for(const el of document.querySelectorAll('[data-workstation-action]')){
   const a=el.dataset.workstationAction;
   // Emergency stop stays accessible even if a status poll failed.
   el.disabled=a==='emergency'?sending:sending||(local&&(!lastState||(a==='start'?!lastState.can_start:!lastState.can_stop)));
  }
 }
 async function api(path,body){
  const options={cache:'no-store',signal:AbortSignal.timeout(8000)};
  if(body!==undefined){const session=await api('session');Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':session.csrf},body:JSON.stringify(body)});}
  const r=await fetch('/api/system-control/'+path,options),data=await r.json();
  if(!r.ok)throw Error(data.error||'控制服务请求失败');return data;
 }
 async function refresh(){
  if(!local||polling)return;polling=true;
  try{
   lastState=await api('state');
   if(activeJob&&lastState.job?.id===activeJob&&lastState.job.status!=='running'){
    if(lastState.job.status==='failed')notice('操作未完成：'+(lastState.job.error||'请检查设备状态'),true,true);
    else if(lastState.status==='stopped')notice('硬件服务已停止。请以现场设备状态为准。',false,true);
    else notice('运行请求已完成，请查看设备就绪状态；任务需单独启动。',false,true);
    activeJob=null;
   }
  }catch(e){lastState=null;if(activeJob)notice('控制连接中断，停止状态尚未确认。紧急情况请使用现场物理急停。',true);}
  finally{polling=false;render();}
 }
 async function execute(action){
  if(!operations.has(action)||sending)return;
  sending=true;render();notice(action==='start'?'正在提交运行请求…':'正在提交停机请求，请等待反馈…');
  try{
   const result=await api(action==='emergency'?'stop':action,{});activeJob=result.job?.id||null;
   notice(action==='start'?'运行请求已接受，正在启动设备服务；任务不会自动执行。':'停机请求已接受，正在结束任务并关闭设备服务；当前尚未确认停止。');
  }catch(e){notice((action==='start'?'运行未确认：':'停机未确认：')+e.message+(action==='start'?'':'。紧急情况请使用现场物理急停。'),true,true);}
  finally{sending=false;render();await refresh();}
 }
 function openConsole(action){
  if(pending&&!pending.window.closed){pending.window.focus();notice('控制窗口正在处理请求，请查看该窗口。');return;}
  const id=crypto.randomUUID();const popup=window.open(home+'/index.html?control-panel=1','workstation-control-'+id,'popup,width=620,height=540');
  if(!popup){notice('控制窗口被浏览器拦截，未发送任何操作。请允许弹出窗口，或到工作首页操作。',true);return;}
  pending={window:popup,id,action};notice('正在连接设备控制窗口…');
  setTimeout(()=>{if(pending?.id===id&&!pending.connected){notice('控制窗口未确认连接，未发送操作。请到工作首页操作。',true);pending=null;}},12000);
 }
 function dispatch(action){
  if(!operations.has(action))return;
  if(action==='stop'&&!window.confirm('停止全部任务、相机和设备控制服务，并下使能机械臂？'))return;
  if(local)void execute(action);else openConsole(action);
 }
 window.addEventListener('message',event=>{
  const m=event.data;if(!m||typeof m!=='object')return;
  if(consoleMode&&event.source===window.opener&&allowedOrigins.has(event.origin)&&m.type==='workstation-control-command'&&!peer&&operations.has(m.action)&&typeof m.id==='string'){
   peer={source:event.source,origin:event.origin,id:m.id};void execute(m.action);return;
  }
  if(!pending||event.source!==pending.window||event.origin!==home)return;
  if(m.type==='workstation-control-ready'){
   const request=pending;
   event.source.postMessage({type:'workstation-control-command',id:request.id,action:request.action},home);
   request.sent=true;
  }else if(m.type==='workstation-control-feedback'&&m.id===pending.id){notice(m.message,!!m.bad);if(pending.sent)pending.connected=true;if(m.finished)pending=null;}
 });
 function connect(){
  document.querySelectorAll('[data-workstation-action]').forEach(button=>{
   if(button.dataset.bound)return;button.dataset.bound='1';button.addEventListener('click',()=>dispatch(button.dataset.workstationAction));
  });render();if(local&&!started){started=true;void refresh();setInterval(refresh,2000);}
 }
 window.workspaceControls={connect,dispatch};
 if(consoleMode){
  document.body.classList.add('control-console-mode');document.title='设备控制 · 灵心巧手';
  const panel=document.createElement('main');panel.className='control-console';
  panel.innerHTML='<p class="eyebrow">DEVICE CONTROL</p><h1>设备控制</h1><p data-workstation-state>连接中</p><p>运行启动设备服务；停止关闭设备服务。任务需单独启动。</p><div class="control-console-actions"><button data-workstation-action="start" type="button">运行</button><button data-workstation-action="stop" type="button">停止</button><button data-workstation-action="emergency" class="workspace-emergency" type="button">软件急停</button></div><p class="footnote">软件急停立即提交完整停机请求，不等同于硬件断电急停。服务或通信故障时，请使用现场物理急停。</p><a href="/index.html">返回工作首页</a>';
  document.body.append(panel);connect();
  if(window.opener)window.opener.postMessage({type:'workstation-control-ready'},'*');
 }
})();
