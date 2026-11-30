/* UI PREFERENCES ENTRY */
(()=>{
 if(window.workstationPreferences)return;window.workstationPreferences=true;
 const key='workstation-preferences-v1';let prefs={theme:'dark',language:'zh'};
 try{Object.assign(prefs,JSON.parse(localStorage.getItem(key)||'{}'));}catch{}
 // Cookies share the preference across local service ports.
 try{const cookie=document.cookie.split('; ').find(x=>x.startsWith(key+'='));if(cookie)Object.assign(prefs,JSON.parse(decodeURIComponent(cookie.slice(key.length+1))));}catch{}
 const dictionary={
 '图形化编程':'Visual Programming','入门工作区':'Starter Workspace','把想法连接成程序，让每一步都看得见。':'Connect ideas into a program. See every step.',
 '积木':'Blocks','模板':'Templates','程序画布':'Program Canvas','执行记录':'Execution Trace','积木参数':'Block Settings','O6 空间预览':'O6 3D Preview','程序结束':'End of program','当点击运行时':'When run is clicked',
 '检查程序':'Check Program','单步':'Step','步间暂停':'Pause between steps','连续执行':'Continue','▶ 运行预览':'▶ Run Preview','▶ 运行实机':'▶ Run Hardware','■ 停止':'■ Stop','◇ 逻辑预览':'◇ Logic Preview','◉ O6 实机':'◉ O6 Hardware',
 '＋ 新建':'+ New','更多 ···':'More ···','导出项目':'Export Project','导入项目':'Import Project','查看程序结构':'View Program Structure','执行手势':'Hand Gesture','等待':'Wait','重复':'Repeat','如果 / 否则':'If / Else','设置变量':'Set Variable','增加变量':'Change Variable','输出消息':'Print Message',
 '手部动作':'Hand Actions','程序控制':'Control Flow','数据与反馈':'Data & Feedback','选择积木':'Select a block','未运行':'Not started','执行中':'Running','等待单步':'Waiting for step','已完成':'Completed','已中断':'Interrupted','第一阶段 · O6 手势与程序逻辑':'Stage 1 · O6 gestures and program logic',
 '确认执行到实机':'Confirm Hardware Run','确认并执行':'Confirm & Run','使用手部':'Hand Side','手势目标快照':'Gesture Snapshot','速度 %':'Speed %','反馈超时（秒）':'Feedback Timeout (s)','变量名称':'Variable Name','比较关系':'Comparison','数值':'Value','增加数值':'Increment','等待时长（秒）':'Wait Duration (s)','重复次数':'Repeat Count','输出内容':'Message',

 '运行':'Run','软件急停':'Software E-stop','设备控制':'Device Controls','设备就绪':'Devices Ready','设备待就绪':'Devices Pending','设备已停止':'Devices Stopped','正在运行设备':'Starting Devices','正在停止设备':'Stopping Devices','观察模型 → 设定目标 → 执行':'Inspect Model → Set Target → Execute',
 '机器人工作空间':'Robot Workspace','新标签打开 ↗':'Open in New Tab ↗','新标签打开':'Open in New Tab','在新标签页打开当前工作台':'Open this workspace in a new tab',
 '欢迎来到':'Welcome to','灵心巧手':'Linkerbot','灵心巧手-生态建设部':'Linkerbot · Ecosystem Department','让灵感，触及现实':'Bring inspiration to life','从指尖的精密，到创造的无限。':'From precise fingertips to limitless creation.','选择你的机器人工作空间，开启探索。':'Choose your robot workspace and start exploring.','黑客松竞赛机器人':'Hackathon Robot','P7教学机器人':'P7 Teaching Robot','开发中':'Coming soon','进入可视化平台 · 示教 / 感知 / 任务控制':'Enter workspace · Teaching / Perception / Tasks','面向教学与实践的机器人空间，敬请期待':'A workspace for teaching and practice. Coming soon.','灵巧，由此展开':'Dexterity unfolds here','六通道灵巧手 · 产品三维模型':'Six-channel hand · Product 3D model','O6 · 灵巧手空间视图':'O6 · 3D hand view',
 '工作首页':'Home','工作空间':'Workspaces','机器人示教':'Robot Teaching','灵巧手工作台':'Dexterous Hand Studio','全部任务':'All Tasks','任务执行':'Task Execution','设备与观测':'Devices & Observation','配置与数据':'Configuration & Data','空间与感知':'Space & Perception','双臂工作台':'Dual-arm Studio','中间位与路线':'Waypoints & Routes','手眼标定':'Hand–Eye Calibration','相机数据采集':'Camera Dataset','01 · 杯子取放':'01 · Cup Pick & Place','02 · 封口摆放':'02 · Seal Placement','03 · 取标贴签':'03 · Label Application','学术竞赛工作站':'Academic Competition Workstation','生态建设部 · P7 / O6':'Ecosystem Department · P7 / O6','生态建设部 · 学术竞赛工作站':'Ecosystem Department · Competition Workstation','设备动作以现场反馈为准':'Verify motion using on-site feedback','返回欢迎页 ↗':'Welcome page ↗','展开导航':'Show navigation','收起导航':'Hide navigation','工作首页 / 本地客户端':'Home / Local client','实时查看现场，进入机器人示教或灵巧手工作台。':'Monitor the workspace and open robot teaching or hand control.',
 '整个系统':'System','启动整个系统':'Start System','停止整个系统':'Stop System','系统启停 ↓':'System controls ↓','系统就绪':'System Ready','系统已停止':'System Stopped','正在启动':'Starting','启动中…':'Starting…','读取状态中':'Reading status','相机视野':'Camera Views','机器人空间视图':'Robot 3D View','等待相机状态':'Waiting for cameras','相机连接中断':'Camera connection lost','连接中断':'Disconnected','在线':'Online','离线':'Offline','已连接':'Connected','连接中':'Connecting','等待连接':'Waiting for connection','立体':'3D','正面':'Front','侧面':'Side','居中':'Center','⛶ 全屏放大':'⛶ Full screen','↙ 退出全屏':'↙ Exit full screen','进入机器人示教':'Open Robot Teaching','彩色':'Color','深度预览':'Depth preview','原始截图':'Snapshot','深度 PNG':'Depth PNG','内参':'Intrinsics','等待新画面…':'Waiting for a new frame…','加载机器人模型…':'Loading robot model…','等待关节反馈':'Waiting for joint feedback','相机与空间视图':'Cameras & 3D View','关节与手部':'Joints & Hands','手势库':'Gesture Library','保存姿态':'Save Pose','步骤编排':'Sequence Editor','检查演示':'Review & Play','任务模块':'Task Modules','停止 / 保持':'Stop / Hold','调节姿态 · 编排步骤 · 执行演示':'Adjust poses · Build sequences · Play demonstrations',
 '让手势，直接表达。':'Express yourself with gestures.','选一个手势，或直接调整每个通道。设好目标，一次执行。':'Choose a gesture or adjust channels, then execute your target.','未接管':'Not claimed','控制权已接管':'Control claimed','反馈正常':'Feedback OK','当前目标':'Current Target','产品型号':'Product Model','模型侧别':'Model Side','右手':'Right Hand','左手':'Left Hand','正面':'Front','立体 / 居中':'3D / Center','目标叠加':'Target Overlay','已改变通道':'Changed Channels','目标位移最大值':'Maximum Target Change','↺ 以实机当前值为目标':'↺ Use Current Feedback','六通道，直接设定':'Set Six Channels','完整编排':'Full Range','实机范围':'Device Range','拇指屈伸':'Thumb Flexion','拇指侧摆':'Thumb Abduction','食指':'Index','中指':'Middle','无名指':'Ring','小指':'Little','预设手势 · O6':'Preset Gestures · O6','我的手势':'My Gestures','输入手势名称':'Enter gesture name','保存当前目标':'Save Target','保存在本浏览器，左右手分别管理':'Stored in this browser, separately for each hand','舒展':'Open','浅弯预备':'Slight Bend','半合拢':'Half Closed','松拳':'Loose Fist','食指指示':'Point','双指 V 形':'V Sign','三指预备':'Three-finger Ready','杯形预备':'Cup Ready','载入后可执行':'Load to prepare','删除':'Delete','运动速度':'Motion Speed','慢':'Slow','快':'Fast','执行前可调节':'Adjust before execution','接管右手':'Claim Right Hand','接管左手':'Claim Left Hand','▷ 预览过渡':'▷ Preview Transition','执行目标 ↗':'Execute Target ↗','■ 停止':'■ Stop','■ 双手停止':'■ Stop Both Hands','R · 右手':'R · Right Hand','L · 左手':'L · Left Hand','等待反馈':'Waiting for Feedback','三路现场画面':'Live Camera Views','设备遥测与控制范围':'Telemetry & Control Limits','动作序列与轨迹工具':'Sequences & Trajectories','工作首页 ↗':'Home ↗','灵巧手控制台':'Dexterous Hand Console','学术竞赛工作站 · 首页':'Competition Workstation · Home','保存':'Save','取消':'Cancel','刷新':'Refresh','开始':'Start','停止':'Stop','复位预览关节':'Reset Preview Joints'
 };
 const records=new WeakMap();const attributeRecords=new WeakMap();
 function translated(s){const trimmed=s.trim();return dictionary[trimmed]?s.replace(trimmed,dictionary[trimmed]):s;}
 function text(node){if(node.parentElement?.closest('script,style,pre,code,textarea,[contenteditable],#ui-preferences'))return;let r=records.get(node);if(!r||node.nodeValue!==r.output)r={source:node.nodeValue};const output=prefs.language==='en'?translated(r.source):r.source;r.output=output;records.set(node,r);if(node.nodeValue!==output)node.nodeValue=output;}
 function translate(root){if(root.nodeType===3){text(root);return;}if(root.nodeType!==1&&root.nodeType!==9)return;const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let n;while(n=walk.nextNode())text(n);const elements=root.querySelectorAll('[title],[aria-label],[placeholder]');for(const el of elements){let record=attributeRecords.get(el)||{};for(const attr of ['title','aria-label','placeholder']){if(!el.hasAttribute(attr))continue;const current=el.getAttribute(attr);let r=record[attr];if(!r||current!==r.output)r={source:current};r.output=prefs.language==='en'?translated(r.source):r.source;if(current!==r.output)el.setAttribute(attr,r.output);record[attr]=r;}attributeRecords.set(el,record);}}
 const bar=document.createElement('div');bar.id='ui-preferences';bar.setAttribute('aria-label','Display preferences');
 const theme=document.createElement('button'),language=document.createElement('button');theme.type=language.type='button';bar.append(theme,language);document.body.append(bar);
 function apply(save=false){document.documentElement.dataset.theme=prefs.theme==='light'?'light':'dark';document.documentElement.lang=prefs.language==='en'?'en':'zh-CN';theme.textContent=prefs.language==='en'?(prefs.theme==='light'?'☀ Day':'☾ Night'):(prefs.theme==='light'?'☀ 日间':'☾ 夜间');theme.setAttribute('aria-pressed',String(prefs.theme==='light'));language.textContent=prefs.language==='en'?'中文 / EN':'中文 / English';language.setAttribute('aria-pressed',String(prefs.language==='en'));translate(document.body);if(save){try{localStorage.setItem(key,JSON.stringify(prefs));document.cookie=key+'='+encodeURIComponent(JSON.stringify(prefs))+'; Path=/; Max-Age=31536000; SameSite=Strict';}catch{}}}
 theme.onclick=()=>{prefs.theme=prefs.theme==='light'?'dark':'light';apply(true);};language.onclick=()=>{prefs.language=prefs.language==='en'?'zh':'en';apply(true);};apply();
 const observer=new MutationObserver(changes=>{observer.disconnect();for(const m of changes){if(m.type==='characterData')text(m.target);else for(const n of m.addedNodes)translate(n);}observer.observe(document.body,{childList:true,subtree:true,characterData:true});});observer.observe(document.body,{childList:true,subtree:true,characterData:true});
 window.addEventListener('storage',e=>{if(e.key===key){try{Object.assign(prefs,JSON.parse(e.newValue));apply();}catch{}}});
})();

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

(()=>{
 window.mountWorkstationShell=()=>{
  if(window.workstationControlConsole||document.getElementById('workspace-header-v3'))return;
  if(document.getElementById('welcome')&&location.pathname!=='/index.html')return;
  if(new URLSearchParams(location.search).get('embed')==='1')return;
  const home='http://127.0.0.1:8765',launch=key=>home+'/launch.html?module='+key;
  const groups=[['工作空间',[
   ['工作首页',home+'/index.html','home'],['机器人示教',home+'/teaching.html','teaching'],['灵巧手工作台',launch('hands'),'hands'],['图形化编程','http://127.0.0.1:8791/','programming'],['全部任务',home+'/tasks.html','tasks']]],
   ['任务执行', [['01 · 杯子取放',launch('task1'),'task1'],['02 · 封口摆放',launch('task2'),'task2'],['03 · 取标贴签',home+'/task3.html','task3']]],
   ['设备与观测',[['空间与感知',launch('scene'),'scene'],['双臂工作台',launch('arms'),'arm']]],
   ['配置与数据',[['关节限位与电机设置',home+'/motor-settings.html','motor-settings'],['中间位与路线',launch('waypoints'),'waypoints'],['手眼标定',launch('handeye'),'calibration'],['相机数据采集',launch('dataset'),'dataset']]]];
  const hand=!!document.getElementById('hand-model-select');
  const portKeys={8766:'arm',8767:'scene',8780:'hands',8781:'waypoints',8784:'calibration',8785:'task1',8786:'task2',8790:'dataset',8791:'programming'};
  const active=hand?'hands':document.body.dataset.page==='launch'?new URLSearchParams(location.search).get('module'):document.body.dataset.page||portKeys[location.port]||'scene';
  document.body.classList.add('top-navigation');if(hand)document.body.classList.add('hand-studio');
  let header=document.getElementById('sidebar');
  if(!header){header=document.createElement('header');header.id='sidebar';const old=document.querySelector('.client-nav');if(old)old.replaceWith(header);else document.body.prepend(header);}
  const item=([label,url,key])=>`<div class="module-link ${key===active?'current':''}"><a href="${url}" ${key===active?'aria-current="page"':''}>${label}</a><a class="module-popout" href="${url}" target="_blank" rel="noopener" aria-label="新标签打开：${label}" title="新标签打开">↗</a></div>`;
  header.innerHTML=`<div class="workspace-header" id="workspace-header-v3"><a class="brand" href="${home}/"><i>灵</i><span>灵心巧手<small>生态建设部 · 学术竞赛工作站</small></span></a><div class="workspace-device-controls" aria-label="设备控制"><span data-workstation-state>设备控制</span><button type="button" class="workspace-run" data-workstation-action="start" title="启动设备服务，任务需单独启动">▶ <span>运行</span></button><button type="button" data-workstation-action="stop" title="停止任务并关闭设备服务">■ <span>停止</span></button></div><div class="workspace-tools"><div class="workspace-preferences-slot"></div><button type="button" class="workspace-emergency" data-workstation-action="emergency" title="立即提交软件停机请求，不等同硬件断电急停">⏹ <span>软件急停</span></button></div></div><nav id="workstation-navigation" aria-label="工作站导航"><div class="primary-modules">${groups[0][1].map(item).join('')}</div><div class="secondary-modules">${groups.slice(1).map(([title,links])=>`<details class="module-menu"><summary>${title}<span aria-hidden="true">⌄</span></summary><div class="module-menu-panel">${links.map(item).join('')}</div></details>`).join('')}</div></nav>`;
  const preferences=document.getElementById('ui-preferences');if(preferences)header.querySelector('.workspace-preferences-slot').append(preferences);
  const settings=document.createElement('a');settings.className='workspace-settings';settings.href=home+'/motor-settings.html';settings.textContent='⚙ 设置';settings.title='关节软限位、电机速度、加速度与回零保护';header.querySelector('.workspace-tools').prepend(settings);
  const menus=[...header.querySelectorAll('.module-menu')];
  for(const menu of menus)menu.addEventListener('toggle',()=>{if(menu.open)for(const other of menus)if(other!==menu)other.open=false;});
  document.addEventListener('click',event=>{if(!header.contains(event.target))for(const menu of menus)menu.open=false;});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')for(const menu of menus)if(menu.open){menu.open=false;menu.querySelector('summary').focus();}});
  const syncHeight=()=>document.documentElement.style.setProperty('--workspace-header-height',header.offsetHeight+'px');
  new ResizeObserver(syncHeight).observe(header);syncHeight();window.workspaceControls.connect();
 };
 window.mountWorkstationShell();
})();

/* END SHARED UI PREFERENCES */
import {ArmViewer} from './control-viewer.js';
import {degrees,radians,jointLabel,freshJoint,policy,executionSeconds,motionSettings} from './control-state.mjs';
const $=id=>document.getElementById(id);
let csrf=null,token=null,sequence=0,state=null,connected=false,busy=false,heartbeatPending=false;
let selected='arm_right_R6_Joint',previewTarget=null,receivedAt=0,latency=0,epoch=0,queue=Promise.resolve(),hands=null,side='all';
const rows=new Map(),groups=new Map(),cameras=new Map(),enabledButtons=new Map();let history=[],lastSampleStamp=null,lastMoveKey=null;const taskFields=new Map();let parametersInitialized=false;
let speedPercent=10;
let presetPlan=null,presetError='',presetExecution=null,presetLoading=false,presetLoadGeneration=0;
function rememberControl(){try{sessionStorage.setItem('p7-task-control',JSON.stringify({csrf,token,sequence}));}catch{}}
try{const saved=JSON.parse(sessionStorage.getItem('p7-task-control'));if(saved)({csrf,token,sequence}=saved);}catch{}
function speedPayload(){return state?.speed_control?.available?{speed_percent:speedPercent}:{};}
const viewer=new ArmViewer($('viewer'),selectJoint);
window.controlDiagnostics={connected:false,selected,previewOnly:true,requests:[]};
async function getJSON(path,timeout=1200){const r=await fetch(path,{cache:'no-store',signal:AbortSignal.timeout(timeout)});if(!r.ok)throw Error(`HTTP ${r.status}`);return r.json();}
async function request(path,payload){
  if(!csrf)throw Error('控制连接尚未就绪');
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload),signal:AbortSignal.timeout(2000)});
  const data=await r.json();if(!r.ok)throw Error(data.error||'请求失败');return data;
}
function command(action,extra={}){
  const queuedEpoch=epoch;
  const task=queue.then(()=>{if(queuedEpoch!==epoch)throw Error('操作已被停止取消');++sequence;rememberControl();return request('/api/command',{action,token,sequence,...extra});});
  queue=task.catch(()=>{});return task;
}
function activity(message,error=false){
  if(!$('activity').dataset.started){$('activity').replaceChildren();$('activity').dataset.started='true';}
  const li=document.createElement('li'),time=document.createElement('time'),text=document.createElement('span');
  time.textContent=new Date().toLocaleTimeString('zh-CN',{hour12:false});text.textContent=message;li.append(time,text);li.classList.toggle('error',error);$('activity').prepend(li);
  while($('activity').children.length>20)$('activity').lastChild.remove();
}
function notify(message,error=false){$('result').textContent=message;$('result').classList.toggle('error',error);activity(message,error);}
async function run(action,message){
  if(busy)return;busy=true;render();
  try{await action();notify(message);}
  catch(error){notify(error.message,true);}
  finally{busy=false;await refresh();}
}
async function stop(){
  ++epoch;token=null;rememberControl();previewTarget=null;presetExecution=null;render();
  try{await request('/api/command',{action:'stop'});notify('已停止轨迹并保持当前位置；控制权已释放。');}
  catch(error){notify(`停止请求未确认：${error.message}；请现场确认`,true);}
  await refresh();
}
function buildJoints(){
  if(rows.size||!state)return;$('joint-list').replaceChildren();
  for(const arm of ['right','left']){
    const section=document.createElement('section');section.dataset.side=arm;
    const title=document.createElement('div');title.className='joint-group-title';title.textContent=arm==='right'?'右臂 / RIGHT':'左臂 / LEFT';section.append(title);groups.set(arm,section);
    for(const name of Object.keys(state.joints).filter(n=>n.includes(`_${arm}_`)).sort()){
      const button=document.createElement('button');button.className='joint-item';button.dataset.joint=name;
      const number=document.createElement('span');number.className='joint-number';number.textContent=jointLabel(name).split(' ')[1];
      const content=document.createElement('span'),angle=document.createElement('span'),status=document.createElement('small'),icon=document.createElement('span');angle.className='joint-angle';icon.className='joint-state-icon';content.append(angle,status);button.append(number,content,icon);
      button.onclick=()=>selectJoint(name);button.setAttribute('aria-label',`选择${jointLabel(name)}`);section.append(button);rows.set(name,{button,angle,status,icon});
      $('joint').add(new Option(jointLabel(name),name));
      const label=document.createElement('label'),input=document.createElement('input');label.className='task-goal';
      label.append(document.createTextNode(jointLabel(name)));input.type='number';input.step='any';input.placeholder='保持';
      input.setAttribute('aria-label',jointLabel(name)+'任务目标角度');input.oninput=render;label.append(input,document.createTextNode('°'));
      $('task-goals').append(label);taskFields.set(name,input);

    }
    $('joint-list').append(section);
  }
  $('joint').value=selected;
}
function selectJoint(name){
  if(!state?.joints[name])return;selected=name;previewTarget=null;history=[];lastSampleStamp=null;$('joint').value=name;$('preview-slider').value=0;
}
function ui(){return{connected,busy,token,elapsed:Math.max(0,(performance.now()-receivedAt)/1000),previewTarget,speedPercent};}
function presetEntries(){
  if(!presetPlan)return [];
  const route=presetPlan.routes[$('preset-route').value];
  const ids=route?(route.poses||[route.start,...route.via,route.end]).map(id=>id==='@initial'?presetPlan.initial_pose:id):Object.keys(presetPlan.poses);
  const seen=new Set();
  return ids.map((id,index)=>{const value=seen.has(id)?`${id}@visit${index}`:id;seen.add(id);return{id,value,insertAfter:route?.insert_after?.[index]};}).filter(entry=>entry.id&&presetPlan.poses[entry.id]);
}
function presetPoseIds(){return presetEntries().map(entry=>entry.value);}
function selectedPresetEntry(){return presetEntries().find(entry=>entry.value===$('preset-pose').value);}
function selectedPreset(){return presetPlan?.poses[selectedPresetEntry()?.id];}
function populatePresetPoses(preferred=$('preset-pose').value){
  $('preset-pose').replaceChildren();
  const ids=presetPoseIds();
  presetEntries().forEach((entry,index)=>{const pose=presetPlan.poses[entry.id];$('preset-pose').add(new Option(`${index+1}. ${pose.name}${pose.anchor?' · 关键位':''}`,entry.value));});
  $('preset-pose').value=ids.includes(preferred)?preferred:(ids[0]||'');
  render();
}
function presetArm(){return $('preset-side').value==='left'?'left':'right';}
function presetEditor(){return $('preset-side').value==='right-task3'?'http://127.0.0.1:8765/task3.html':'http://127.0.0.1:8786/';}
async function loadPresets(){
  const choice=$('preset-side').value||'left',arm=presetArm(),generation=++presetLoadGeneration;
  const file=choice==='right-task3'?'task3-plan.js':arm==='right'?'task2-plan.js':'plan.js';
  presetLoading=true;render();
  let plan;
  try {
    ({default:plan}=await import(`/vendor/task-waypoints/${file}?revision=${Date.now()}-${generation}`));
    if(generation!==presetLoadGeneration||choice!==($('preset-side').value||'left'))return null;
    if(choice==='right-task3'&&plan.task!=='task3')throw Error('任务三位姿导航数据不匹配');
    const names=Array.from({length:7},(_,i)=>`arm_${arm}_${arm==='right'?'R':'L'}${i+1}_Joint`);
    if(plan.coordinate_frame!=='motor_rad'||plan.side!==arm||JSON.stringify(plan.joint_names)!==JSON.stringify(names))throw Error('预设姿态机械臂或七轴电机坐标不匹配');
    for(const pose of Object.values(plan.poses))if(Object.keys(pose.targets).length!==7||names.some(n=>!Number.isFinite(pose.targets[n])))throw Error('位姿需要所选机械臂完整七轴目标');
  } finally {
    if(generation===presetLoadGeneration){presetLoading=false;render();}
  }
  const previousRoute=$('preset-route').value;
  presetPlan=plan;presetError='';$('preset-route').replaceChildren();
  for(const [id,route] of Object.entries(plan.routes))$('preset-route').add(new Option(route.name,id));
  $('preset-route').add(new Option('全部已保存姿态','@all'));
  $('preset-route').value=(previousRoute==='@all'||plan.routes[previousRoute])?previousRoute:(Object.keys(plan.routes)[0]||'@all');
  populatePresetPoses();
  return plan;
}
function renderPresets(p){
  const pose=selectedPreset(),ids=presetPoseIds(),index=ids.indexOf($('preset-pose').value);
  const locked=busy||presetLoading;
  $('preset-prev').disabled=locked||index<=0;$('preset-next').disabled=locked||index<0||index>=ids.length-1;
  $('preset-side').disabled=busy;
  $('preset-route').disabled=locked||!presetPlan;$('preset-pose').disabled=locked||!pose;
  $('preset-refresh').disabled=locked;
  $('preset-execute').disabled=locked||!pose||!p.movable;
  const arm=presetArm()==='right'?'右臂':'左臂',other=arm==='右臂'?'左臂':'右臂';
  $('preset-note').textContent=`每次执行${arm}的一个七轴录制参考位，${other}保持；灵巧手单独控制。上一位 / 下一位只切换选择。`;
  $('preset-editor').href=arm==='右臂'?presetEditor():'http://127.0.0.1:8765/launch.html?module=waypoints';
  $('preset-editor').textContent=arm==='右臂'?($('preset-side').value==='right-task3'?'任务三位姿 / 编排 ↗':'任务二位姿 / 编排 ↗'):'采集 / 更新 / 排序 ↗';
  const entry=selectedPresetEntry(),gap=entry?.insertAfter;
  $('preset-reteach').hidden=arm!=='右臂'||!pose||locked;
  $('preset-reteach').href=`${presetEditor()}?teach_pose=${encodeURIComponent(entry?.id||'')}#teach-tools`;
  $('preset-insert').hidden=arm!=='右臂'||!gap||locked;
  $('preset-insert').href=`${presetEditor()}?insert_leg=${encodeURIComponent(gap?.leg||'')}&insert_index=${gap?.index??0}#teach-tools`;
  $('preset-description').textContent=pose?`${index+1} / ${ids.length} · ${pose.name} · ${pose.recorded_at||''}${pose.note?' · '+pose.note:''}`:presetError||'正在读取已保存姿态…';
  $('preset-targets').replaceChildren();
  let duration=0;
  if(pose)for(const name of presetPlan.joint_names){
    const target=pose.targets[name],sample=state?.joints[name],fresh=connected&&freshJoint(sample,state,ui().elapsed),current=fresh?sample.position:null;
    const row=document.createElement('tr');
    for(const value of [jointLabel(name),current===null?'—':degrees(current).toFixed(2),degrees(target).toFixed(2),current===null?'—':degrees(target-current).toFixed(2)]){
      const cell=document.createElement('td');cell.textContent=value;row.append(cell);
    }
    $('preset-targets').append(row);
    if(current!==null)duration=Math.max(duration,executionSeconds(name,target,
      {...state,parameters:{...state.parameters,acceleration_percent:Number($('task-acceleration').value)}},speedPercent));
  }
  $('preset-settings').textContent=`速度 ${Number.isFinite(speedPercent)?speedPercent:'—'}% · 加速度 ${$('task-acceleration').value}%${duration>0&&Number.isFinite(duration)?` · 预计轨迹 ${duration.toFixed(1)}s`:''} · 使用当前任务参数`;
  let status=presetError||(!pose?'等待已保存姿态':!p.owned?'接管任务控制、统一使能后可执行所选姿态。':!state?.all_enabled?'请统一使能全部14关节，其他关节保持。':`已选择 ${pose.name}，点击执行到此姿态。`);
  if(presetExecution){
    const matches=targets=>targets&&Object.keys(targets).length===Object.keys(presetExecution.targets).length&&Object.entries(presetExecution.targets).every(([n,v])=>Math.abs(targets[n]-v)<1e-9);
    if(matches(state?.last_move_result?.targets))status=`${presetExecution.name}：${state.last_move_result.reached?'七轴已到位，可自行选择下一姿态':'未到位'}`;
    else if(matches(state?.motion?.targets))status=`${presetExecution.name}：运动中 / 等待七轴实测到位`;
    else status=`最近提交：${presetExecution.name}${state?.moving?' · 当前运动目标已改变':''}`;
  }
  $('preset-status').textContent=status;
  Object.assign(window.controlDiagnostics,{presetSide:$('preset-side').value||'left',presetPoseId:pose?.id,presetPoseCount:Object.keys(presetPlan?.poses||{}).length,presetExecution});
}
function render(){
  if(state)buildJoints();const p=policy(state,selected,ui()),sample=state?.joints[selected];
  if(state?.control_version!=='task-control-v9-enable-interlock')Object.assign(p,{canEnable:false,movable:false,canApply:false});
  if(state&&!parametersInitialized){$('task-acceleration').value=state.parameters?.acceleration_percent||10;$('task-tolerance').value=state.parameters?.arrival_tolerance_deg??.2;$('task-timeout').value=state.parameters?.arrival_timeout_s??0;parametersInitialized=true;}
  $('task-execute').disabled=!p.movable||![...taskFields.values()].some(input=>input.value!=='');
  $('task-save-parameters').disabled=!p.owned||busy;$('reset-fault').disabled=!!state?.safety_latched||!connected||!token||busy;
  renderPresets(p);

  $('claim').disabled=!p.canClaim;$('enable').disabled=!p.canEnable;$('disable').disabled=!p.canDisable;$('apply-target').disabled=!p.canApply;
  for(const id of ['minus','plus'])$(id).disabled=!p.movable;
  $('stop').disabled=!csrf;
  $('claim').textContent=p.owned?'本页已接管任务控制':'接管任务控制';
  $('enable').textContent=state?.all_enabled?'全部 14 关节已使能保持':'统一使能 14 关节 · 保持当前位置';
  $('target').disabled=!p.fresh;$('preview-slider').disabled=!p.fresh;
  const speedAvailable=Boolean(connected&&state?.speed_control?.available),speed=motionSettings(state,selected,speedPercent);
  for(const id of ['speed-slider','speed-percent','speed-max'])$(id).disabled=!speedAvailable;
  if(document.activeElement!==$('speed-percent'))$('speed-percent').value=Number.isFinite(speedPercent)?String(speedPercent):'';
  if(speed.valid)$('speed-slider').value=String(speedPercent);
  $('speed-readout').textContent=!speedAvailable?'当前服务使用固定速度':!speed.valid?'请输入 1–100%':`${speedPercent}% · 速度上限 ${speed.speed.toFixed(1)}°/s · 所选关节最高 ${sample.max_speed_deg_s.toFixed(1)}°/s`;
  $('selected-name').textContent=jointLabel(selected);
  $('connection').textContent=connected?'本机已连接':'控制连接中断';$('connection').style.color=connected?'var(--green)':'var(--red)';
  $('mode').textContent=state?.simulated?'仿真演练':state?'实机控制':'等待连接';$('mode').className=`badge ${state?.simulated?'warning':connected?'good':'bad'}`;
  $('ownership').textContent=p.owned?'本页已接管':state?.lease_active?'其他页面接管':'未接管';
  const elapsed=(performance.now()-receivedAt)/1000;
  const fresh=connected?Object.values(state.joints).filter(s=>freshJoint(s,state,elapsed)).length:0;
  $('coverage').replaceChildren(document.createTextNode(`${fresh} `),Object.assign(document.createElement('small'),{textContent:'/ 14'}));
  $('coverage-note').textContent=fresh===14?'全部臂关节反馈正常':`${14-fresh} 个关节缺失或过期`;
  const phaseLabel={before:'运动前：回到双臂侧平举',motion:'执行请求的运动目标',after:'运动后：回到双臂侧平举'}[state?.motion_cycle?.phase];
  const sync=state?.synchronization,adjusting=sync?.active&&sync.latest?.rate<.999;
  const syncLabel=adjusting?`${jointLabel(sync.latest.limiting_joint)}跟随滞后，正在协调各轴进度`:null;
  $('status').textContent=!connected?'控制连接中断，实机状态未知':state.closed?'服务已结束':state.error?`故障：${state.error}`:phaseLabel||syncLabel|| (state.moving?`${state.motion?jointLabel(state.motion.joint)+' ':''}正在移动 / 等待实测到位`:state.stopped_reason||(state.enabled.length?'保持当前角度':'就绪，未发送运动'));
  $('enabled-count').textContent=connected?`${state.enabled.length} 个关节`:'—';
  $('enabled-note').textContent=connected?(state.enabled.map(jointLabel).join('、')||'本控制器未使能关节'):'状态未知';
  $('motion-limits').textContent=speedAvailable&&speed.valid?`完整关节范围 · 所选速度 ${speedPercent}% · ≤ ${speed.speed.toFixed(1)}°/s`:'任务参数待获取';
  for(const [name,button] of enabledButtons)if(!state?.enabled.includes(name)){button.remove();enabledButtons.delete(name);}
  for(const name of state?.enabled||[]){let button=enabledButtons.get(name);if(!button){button=document.createElement('button');button.onclick=()=>selectJoint(name);$('enabled-joints').append(button);enabledButtons.set(name,button);}button.textContent=jointLabel(name);button.classList.toggle('selected',name===selected);button.disabled=!connected;}
  $('latency').replaceChildren(document.createTextNode(connected?`${Math.round(latency)} `:'— '),Object.assign(document.createElement('small'),{textContent:'ms'}));
  $('deadline').textContent=state?.deadline_unix?`北京时间 ${new Date(state.deadline_unix*1000).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})} 截止`:'未设置截止时间';
  $('footer-state').textContent=state?.simulated?'仿真环境 · 不连接硬件':$('deadline').textContent;
  $('selected-angle').textContent=p.fresh?`${degrees(sample.position).toFixed(2)}°`:'—';
  $('selected-target').textContent=p.fresh&&state.enabled.includes(selected)&&Number.isFinite(sample.target_rad)?`控制目标 ${degrees(sample.target_rad).toFixed(2)}°`:'控制目标 —';
  $('selected-limits').textContent=sample?`${degrees(sample.limits[0]).toFixed(2)}° ~ ${degrees(sample.limits[1]).toFixed(2)}°`:'—';
  $('selected-age').textContent=p.fresh?`${Math.max(0,(state.timestamp_unix-sample.timestamp_unix+elapsed)*1000).toFixed(0)} ms`:'—';
  $('selected-temperature').textContent=p.fresh&&Number.isFinite(sample.temperature)?`${sample.temperature} °C`:'未提供';
  $('selected-fault').textContent=p.fresh&&Number.isFinite(sample.fault)?String(sample.fault):'未提供';
  $('selected-badge').textContent=!p.fresh?'反馈缺失':sample.locked?'操作锁定':sample.enabled?'已使能':'未使能';
  $('selected-badge').className=`badge ${!p.fresh||sample?.locked?'warning':sample?.enabled?'good':''}`;
  const reason=!connected?'页面连接中断；已提交任务继续执行。':state.error?state.error:state.control_version!=='task-control-v9-enable-interlock'?'旧版服务尚未载入保护，请完成现场停机后重新启动。':!p.fresh?'位置或使能反馈缺失。':state.moving?(phaseLabel||'任务目标已发送，正在等待实测到位。'):p.owned?(state.all_enabled?'全部关节统一保持；可执行单关节或同步任务目标。':state.enabled.length?'等待全部 14 个关节的使能反馈；尚未进入整组保持。':'已接管控制权，尚未使能；点击“统一使能 14 关节”上电保持。'):'接管任务控制后统一使能，即可执行目标。';
  $('selected-reason').textContent=reason;$('selected-reason').classList.toggle('warning',!p.fresh||Boolean(sample?.locked)||Boolean(state?.error));
  const hasPreview=Number.isFinite(previewTarget);
  $('preview-badge').hidden=!hasPreview||!p.fresh;
  $('preview-delta').textContent=hasPreview&&p.fresh?`相对 ${degrees(previewTarget-sample.position)>=0?'+':''}${degrees(previewTarget-sample.position).toFixed(2)}°`:'未设置目标';
  $('preview-reason').textContent=hasPreview?p.previewReason||'目标在关节工作范围内，可点击执行。':'拖动滑块或输入角度以预览，点击执行才会发送指令。';
  if(document.activeElement!==$('target'))$('target').value=hasPreview?degrees(previewTarget).toFixed(2):p.fresh?degrees(sample.position).toFixed(2):'';
  if(sample){
    const [lower,upper]=sample.limits.map(degrees);
    for(const id of ['target','preview-slider']){$(id).min=String(lower);$(id).max=String(upper);}
    $('preview-min').textContent=`${lower.toFixed(2)}°`;$('preview-max').textContent=`${upper.toFixed(2)}°`;
    if(document.activeElement!==$('preview-slider'))$('preview-slider').value=hasPreview?degrees(previewTarget):p.fresh?degrees(sample.position):0;
  }
  const estimate=hasPreview&&p.fresh?executionSeconds(selected,previewTarget,state,speedPercent):null;
  $('preview-duration').textContent=estimate!==null?(Number.isFinite(estimate)?`预计轨迹 ${estimate.toFixed(1)} 秒，到位以实测反馈为准`:'任务参数暂不可用'):state?.motion?`轨迹剩余约 ${state.motion.remaining_s.toFixed(1)} 秒`:'任务控制 · 速度和加速度由任务设置决定';
  $('pose-badge').textContent=state?.simulated?`仿真姿态 · ${fresh}/14`:`${fresh}/14 臂关节实测${fresh<14?' · 部分默认姿态':''}`;
  $('pose-badge').className=`badge ${fresh===14&&!state?.simulated?'good':'warning'}`;
  const handFresh=hands&&['live','partial'].includes(hands.status)&&(hands.age_s||0)+(performance.now()-hands.receivedAt)/1000<2;
  $('hand-quality').textContent=state?.simulated?'手部默认姿态':handFresh?'手部为未标定近似映射':'手部反馈缺失 · 默认姿态';
  $('pose-note').textContent=`${fresh<14?'灰色关节及其末端包含默认姿态，不代表完整实机姿态。':'模型由臂关节实测反馈驱动。'}模型未进行碰撞检测。`;
  for(const [name,row] of rows){const s=state?.joints[name],valid=connected&&freshJoint(s,state,elapsed);row.angle.textContent=valid?`${degrees(s.position).toFixed(2)}°`:'—';row.status.textContent=!valid?'缺失 / 过期':s.enabled?'已使能':s.locked?'运动锁定':'未使能';row.icon.textContent=s?.locked?'⌑':valid?'●':'○';row.icon.style.color=valid&&!s?.locked?'var(--cyan)':'var(--muted)';row.button.classList.toggle('selected',name===selected);row.button.setAttribute('aria-pressed',String(name===selected));}
  for(const [arm,group] of groups)group.hidden=side!=='all'&&arm!==side;
  const step=Number($('step').value);$('minus').textContent=`− ${step}°`;$('plus').textContent=`＋ ${step}°`;
  if(p.fresh&&lastSampleStamp!==sample.timestamp_unix){lastSampleStamp=sample.timestamp_unix;history.push([sample.timestamp_unix,degrees(sample.position)]);history=history.filter(([t])=>sample.timestamp_unix-t<30).slice(-200);}
  if(history.length){const values=history.map(x=>x[1]),lo=Math.min(...values)-.05,hi=Math.max(...values)+.05;const span=Math.max(.2,hi-lo);$('trace-line').setAttribute('points',history.map((x,i)=>`${(i/Math.max(1,history.length-1)*280).toFixed(1)},${(58-(x[1]-lo)/span*52).toFixed(1)}`).join(' '));$('trace-range').textContent=`${Math.min(...values).toFixed(2)} ~ ${Math.max(...values).toFixed(2)}°`;}
  else{$('trace-line').setAttribute('points','');$('trace-range').textContent='—';}
  $('trace-line').style.stroke=p.fresh?'var(--cyan)':'var(--muted)';
  viewer.update(connected?state:null,hands,selected,previewTarget,elapsed);
  Object.assign(window.controlDiagnostics,{connected,selected,previewTarget,canApply:p.canApply,freshCount:fresh});
}
let refreshPending=false;
async function refresh(){
  if(refreshPending)return;refreshPending=true;
  try{
    const start=performance.now();const next=await getJSON('/api/state',1000);
    if(!connected){const session=await getJSON('/api/session');if(csrf!==session.csrf){token=null;++epoch;}csrf=session.csrf;}
    const moveKey=JSON.stringify(next.last_move_result||null);
    if(state&&next.last_move_result&&moveKey!==lastMoveKey){
      const result=next.last_move_result;
      notify(`任务 ${Object.keys(result.targets||{}).length} 个关节${result.reached?'已到位':'尚未到位'}。`,!result.reached);
    }
    lastMoveKey=moveKey;
    latency=performance.now()-start;state=next;receivedAt=performance.now();connected=true;
    if(token&&!state.lease_active)token=null;
    sequence=Math.max(sequence,state.sequence||0);rememberControl();
  }catch(error){connected=false;++epoch;}
  finally{refreshPending=false;render();}
}
$('claim').onclick=()=>run(async()=>{const result=await request('/api/claim',{});token=result.token;sequence=result.sequence;rememberControl();},'已取得任务控制权；关节使能状态未改变，统一使能请使用上方按钮。');
$('stop').onclick=stop;
$('enable').onclick=()=>run(()=>command('enable_all',{}),'已提交双臂与腕部全部 14 关节统一使能，保持当前位置。');
$('disable').onclick=()=>run(()=>command('disable_all',{}),'全部已接管关节已失能。');
for(const [id,sign] of [['minus',-1],['plus',1]])$(id).onclick=()=>run(async()=>{previewTarget=null;await command('move',{joint:selected,delta_deg:sign*Number($('step').value),...speedPayload()});},`${jointLabel(selected)} ${sign>0?'+':'−'}${$('step').value}° 指令已接受，等待实测到位。`);
$('apply-target').onclick=()=>run(async()=>{const target=previewTarget;await command('move',{joint:selected,target_rad:target,...speedPayload()});previewTarget=null;},'预览目标已提交，等待实测到位。');
function editSpeed(value){speedPercent=value===''?NaN:Number(value);render();}
$('speed-slider').oninput=()=>editSpeed($('speed-slider').value);
$('speed-percent').oninput=()=>editSpeed($('speed-percent').value);
$('speed-max').onclick=()=>editSpeed('100');
$('joint').onchange=()=>selectJoint($('joint').value);
$('preview-slider').oninput=()=>{const s=state?.joints[selected];if(!s)return;previewTarget=radians(Number($('preview-slider').value));render();};
$('target').oninput=()=>{previewTarget=$('target').value===''?null:radians(Number($('target').value));render();};
$('clear-preview').onclick=()=>{previewTarget=null;$('preview-slider').value=0;render();};
$('task-fill').onclick=()=>{for(const[name,input]of taskFields){const value=state?.joints[name]?.position;input.value=Number.isFinite(value)?degrees(value).toFixed(3):'';}render();};
$('task-clear').onclick=()=>{for(const input of taskFields.values())input.value='';render();};
$('task-execute').onclick=()=>run(()=>{const targets=Object.fromEntries([...taskFields].filter(([_,i])=>i.value!=='').map(([n,i])=>[n,radians(Number(i.value))]));return command('move_task',{targets,...speedPayload(),acceleration_percent:Number($('task-acceleration').value)});},'同步任务目标已提交，其余关节保持。');
$('preset-route').onchange=()=>populatePresetPoses('');
$('preset-side').onchange=()=>{presetPlan=null;presetExecution=null;presetError='';$('preset-route').replaceChildren();$('preset-route').value='';$('preset-pose').replaceChildren();$('preset-pose').value='';loadPresets().catch(error=>{presetError=`姿态加载失败：${error.message}`;render();});};
$('preset-pose').onchange=render;
for(const [id,delta] of [['preset-prev',-1],['preset-next',1]])$(id).onclick=()=>{const ids=presetPoseIds(),index=ids.indexOf($('preset-pose').value)+delta;if(index>=0&&index<ids.length)$('preset-pose').value=ids[index];render();};
$('preset-refresh').onclick=()=>loadPresets().catch(error=>{presetError=`姿态加载失败：${error.message}`;render();});
$('preset-execute').onclick=()=>{
  const id=selectedPresetEntry()?.id,name=selectedPreset()?.name,arm=$('preset-side').value||'left',requestedEpoch=epoch;
  return run(async()=>{
    // Re-read the saved pose so updates from the capture page take effect.
    const plan=await loadPresets();
    if(!plan||requestedEpoch!==epoch||arm!==($('preset-side').value||'left'))throw Error('位姿操作已取消，请重新选择');
    const pose=plan.poses[id];
    if(!pose)throw Error('所选姿态已删除，请重新选择');
    const targets={...pose.targets};
    try {
      await command('move_task',{targets,...speedPayload(),acceleration_percent:Number($('task-acceleration').value)});
    } catch(error) {
      presetError=`${pose.name} 未提交：${error.message}`;
      presetExecution=null;
      render();
      throw error;
    }
    presetExecution={id,name:pose.name,targets};previewTarget=null;
  },`${arm!=='left'?'右臂':'左臂'} ${name}七轴同步目标已提交，等待实测到位；${arm!=='left'?'左臂':'右臂'}继续保持。`);
};
$('task-save-parameters').onclick=()=>run(()=>command('set_parameters',{parameters:{speed_percent:speedPercent,acceleration_percent:Number($('task-acceleration').value),arrival_tolerance_deg:Number($('task-tolerance').value),arrival_timeout_s:Number($('task-timeout').value)}}),'任务参数已更新。');
$('reset-fault').onclick=()=>run(()=>command('reset_fault',{}),'已清除恢复后的故障，保持当前位置。');

$('step').onchange=render;
for(const button of document.querySelectorAll('[data-side]'))button.onclick=()=>{side=button.dataset.side;document.querySelectorAll('.side-tabs button').forEach(b=>b.classList.toggle('active',b===button));render();};
for(const button of document.querySelectorAll('[data-view]'))button.onclick=()=>viewer.recenter(button.dataset.view);
$('recenter').onclick=()=>viewer.recenter();
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.repeat){event.preventDefault();stop();}});
document.addEventListener('visibilitychange',render);
setInterval(()=>{if(token&&connected&&!busy&&!heartbeatPending&&!document.hidden){heartbeatPending=true;command('heartbeat').catch(()=>{render();}).finally(()=>{heartbeatPending=false;});}},400);
setInterval(()=>{if(connected&&performance.now()-receivedAt>500)render();},100);
(async function polling(){await refresh();setTimeout(polling,200);})();
viewer.init().catch(error=>{$('model-progress').textContent='三维视图不可用：'+error.message;});
loadPresets().catch(error=>{presetError=`姿态加载失败：${error.message}`;render();});

function cameraCard(config){
  const card=document.createElement('article');card.className='camera-card';card.dataset.serial=config.serial;
  const title=document.createElement('div');title.className='camera-title';const label=document.createElement('span');label.textContent=config.label;
  const select=document.createElement('select');select.setAttribute('aria-label',`${config.label}画面类型`);select.add(new Option('彩色','snapshot.jpg'));select.add(new Option('深度','depth-preview.jpg'));title.append(label,select);
  const view=document.createElement('div');view.className='camera-view';const img=document.createElement('img');img.className='hidden';img.alt=config.label;const overlay=document.createElement('div');overlay.className='camera-overlay';overlay.textContent='等待画面';view.append(img,overlay);
  const stats=document.createElement('div');stats.className='camera-stats';card.append(title,view,stats);$('cameras').append(card);
  const camera={card,img,overlay,stats,label,select,healthy:false,busy:false,url:null,version:0};select.onchange=()=>{camera.version++;cameraImage(camera,config.serial);};return camera;
}
async function cameraImage(camera,serial){
  if(!camera.healthy||camera.busy||document.hidden)return;camera.busy=true;const version=camera.version;
  try{const r=await fetch(`/cameras/${encodeURIComponent(serial)}/${camera.select.value}`,{cache:'no-store',signal:AbortSignal.timeout(1800)});if(!r.ok)throw Error();const blob=await r.blob();if(version!==camera.version||!camera.healthy)return;const url=URL.createObjectURL(blob);camera.img.src=url;if(camera.url)URL.revokeObjectURL(camera.url);camera.url=url;camera.img.classList.remove('hidden');camera.overlay.classList.add('hidden');}
  catch(_){camera.img.classList.add('hidden');camera.overlay.textContent='画面暂不可用';camera.overlay.classList.remove('hidden');}
  finally{camera.busy=false;}
}
(async function pollCameras(){
  try{const data=await getJSON('/api/cameras',2500);$('camera-count').textContent=data.simulated?'仿真 · 未连接相机':`${data.healthy_count} / ${data.total} 在线`;
    const serials=new Set(data.cameras.map(c=>c.serial));for(const [serial,c]of cameras)if(!serials.has(serial)){c.healthy=false;c.version++;c.card.remove();if(c.url)URL.revokeObjectURL(c.url);cameras.delete(serial);}
    if(data.simulated&&!$('cameras').children.length){const empty=document.createElement('p');empty.className='empty';empty.textContent='仿真使用独立状态，不读取实机相机。';$('cameras').append(empty);}
    for(const config of data.cameras){const c=cameras.get(config.serial)||cameraCard(config);cameras.set(config.serial,c);c.healthy=config.healthy;c.label.textContent=config.label;c.img.style.transform=config.preview_rotation_deg===180?'rotate(180deg)':'none';c.stats.textContent=`${config.serial} · ${config.healthy?config.average_fps+' fps':'离线'}`;if(!c.healthy){c.version++;c.img.classList.add('hidden');c.overlay.classList.remove('hidden');c.overlay.textContent='相机离线';}else cameraImage(c,config.serial);}
  }catch(_){$('camera-count').textContent='观测服务连接中断';for(const c of cameras.values()){c.healthy=false;c.version++;c.img.classList.add('hidden');c.overlay.classList.remove('hidden');c.overlay.textContent='连接中断 · 隐藏旧画面';}}
  setTimeout(pollCameras,1500);
})();
setInterval(()=>{for(const [serial,c]of cameras)cameraImage(c,serial);},500);
(async function pollHands(){try{hands=await getJSON('/api/joints',2200);hands.receivedAt=performance.now();}catch(_){hands=null;}setTimeout(pollHands,600);})();
