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
const $ = id => document.getElementById(id);
const copy = value => structuredClone(value);
const uid = () => crypto.randomUUID();
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const storageKey = 'linker-block-projects-v1';
const sessionKey = 'linker-block-active-v1';
const definition = {
 gesture: {name:'执行手势',icon:'✋',kind:'hand'},
 wait: {name:'等待',icon:'◷',kind:'flow'},
 repeat: {name:'重复',icon:'↻',kind:'flow'},
 if: {name:'如果 / 否则',icon:'◇',kind:'flow'},
 set: {name:'设置变量',icon:'=',kind:'data'},
 change: {name:'增加变量',icon:'+',kind:'data'},
 message: {name:'输出消息',icon:'≡',kind:'data'},
};
let catalog = [], project, projectId, projects = {}, selected = null, insertion = {parent:null,branch:'blocks'};
let undo = [], redo = [], csrf, owner = uid(), activeId = null, runState = null, busy = false, polling = false, pollFailures = 0;
let lastPose = '', lastEvents = '', pendingHardware = null, saveTimer;
const activeStatuses = new Set(['running','paused','stopping']);
const locked = () => busy || !!(activeId && (!runState || activeStatuses.has(runState.status)));
const operators = {eq:'等于',ne:'不等于',gt:'大于',gte:'大于等于',lt:'小于',lte:'小于等于'};
const symbols = {eq:'=',ne:'≠',gt:'>',gte:'≥',lt:'<',lte:'≤'};
const sideLabel = side => side === 'left' ? '左手' : '右手';

function notify(text, error=false) {
 $('program-notice').textContent = text;
 $('program-notice').classList.toggle('error', error);
}
async function api(path, payload) {
 const options = {cache:'no-store', signal:AbortSignal.timeout(6000)};
 if (payload !== undefined) {
  if (!csrf) csrf = (await api('/api/session')).csrf;
  Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify(payload)});
 }
 const r = await fetch(path, options);
 const data = await r.json();
 if (!r.ok) { if (r.status===403) csrf=null; const error=Error(data.error || '请求失败');error.status=r.status;throw error; }
 return data;
}
function find(id, blocks=project.blocks, parent=null, branch='blocks') {
 for (let i=0;i<blocks.length;i++) {
  const b=blocks[i];
  if (b.id===id) return {block:b,list:blocks,index:i,parent,branch};
  for (const key of ['body','then','else']) if (b[key]) { const r=find(id,b[key],b.id,key); if(r)return r; }
 }
 return null;
}
function each(blocks, callback) {
 for (const b of blocks) {callback(b);for(const key of ['body','then','else'])if(b[key])each(b[key],callback);}
}
function targetList(place=insertion) { return place.parent ? find(place.parent)?.block[place.branch] : project.blocks; }
function gesture(pose='open', side='right') {
 const p = catalog.find(x=>x.id===pose) || catalog[0] || {id:'open',name:'舒展',raw:[245,null,245,245,245,245]};
 return {id:uid(),type:'gesture',side,preset:p.id,name:p.name,raw:copy(p.raw),speed:20,timeout:10};
}
function newBlock(type) {
 if(type==='gesture')return gesture();
 return {id:uid(),type,...({wait:{seconds:1},repeat:{count:2,body:[]},if:{variable:'次数',operator:'gte',value:2,then:[],else:[]},set:{variable:'次数',value:0},change:{variable:'次数',value:1},message:{text:'你好，灵心巧手！'}}[type])};
}
function template(key='hello') {
 const wait=n=>({...newBlock('wait'),seconds:n}),msg=text=>({...newBlock('message'),text});
 if(key==='loop') return {version:1,name:'02 · 重复与计数',blocks:[{...newBlock('set'),value:0},{...newBlock('repeat'),count:3,body:[gesture('ready'),wait(.5),gesture('open'),{...newBlock('change'),value:1}]},msg('完成三次手势变化') ]};
 if(key==='condition') return {version:1,name:'03 · 我的条件程序',blocks:[{...newBlock('set'),variable:'选择',value:1},{...newBlock('if'),variable:'选择',operator:'eq',value:1,then:[gesture('victory'),msg('你选择了 V 形手势')],else:[gesture('point'),msg('你选择了指示手势')]},wait(1),gesture('open')]};
 if(key==='empty')return {version:1,name:'我的新程序',blocks:[]};
 return {version:1,name:'01 · 向世界打招呼',blocks:[gesture('open'),wait(1),gesture('point'),wait(1),gesture('open'),msg('你好，世界！我的第一个程序完成了。')]};
}
function selectProjects() {
 $('projects').innerHTML=Object.entries(projects).map(([id,p])=>`<option value="${escapeHTML(id)}" ${id===projectId?'selected':''}>${escapeHTML(p.name)}</option>`).join('');
}
function save() {
 clearTimeout(saveTimer);
 projects[projectId]=copy(project);
 try {
  localStorage.setItem(storageKey,JSON.stringify({current:projectId,projects}));
  $('save-status').textContent='已自动保存 · 本浏览器';
  selectProjects();
 } catch { $('save-status').textContent='本地保存失败，请导出项目'; notify('浏览器存储不可用或空间不足，请导出项目保留修改。',true); }
}
function changed() {
 $('save-status').textContent='保存中…';clearTimeout(saveTimer);saveTimer=setTimeout(save,300);
}
function commit(fn) {
 if(locked())return;
 undo.push(copy(project));if(undo.length>50)undo.shift();redo=[];
 invalidateRun();
 fn();changed();render();
}
function invalidateRun() {
 if(!runState)return;
 runState=null;lastPose='';
 $('run-status').textContent='未运行';
 $('run-summary').textContent='上次运行记录 · 当前程序已修改';
}
function history(action) {
 if(locked())return;
 const source=action==='undo'?undo:redo,dest=action==='undo'?redo:undo;
 if(!source.length)return;
 invalidateRun();
 dest.push(copy(project));project=source.pop();selected=null;insertion={parent:null,branch:'blocks'};changed();render();
}
function loadProject(p,id=uid()) {
 $('run-mode').value='preview';
 project=copy(p);projectId=id;selected=null;insertion={parent:null,branch:'blocks'};undo=[];redo=[];runState=null;
 lastEvents='';lastPose='';$('execution-trace').innerHTML='<li class="empty-copy">运行或单步后，执行过程显示在这里。</li>';$('variables').replaceChildren();$('run-status').textContent='未运行';$('run-summary').textContent='每一步都会留下记录';
 save();render();updatePose();
}
function describe(b) {
 if(b.type==='gesture')return [sideLabel(b.side)+' · '+b.name,`O6 · 速度 ${b.speed}% · 等待到位`];
 if(b.type==='wait')return [`等待 ${b.seconds} 秒`,'留出观察和响应的时间'];
 if(b.type==='repeat')return [`重复 ${b.count} 次`,'按顺序执行内部积木'];
 if(b.type==='if')return [`如果 ${b.variable} ${symbols[b.operator]} ${b.value}`,'判断后只执行一个分支'];
 if(b.type==='set')return [`设置 ${b.variable} 为 ${b.value}`,'建立或更新变量'];
 if(b.type==='change')return [`${b.variable} 增加 ${b.value}`,'在原数值上进行计算'];
 return ['输出消息',b.text];
}
function dropSlot(parent,branch) {
 const active=insertion.parent===parent&&insertion.branch===branch&&!insertion.after;
 return `<button type="button" class="drop-slot ${active?'insertion':''}" data-drop-parent="${parent||''}" data-drop-branch="${branch}">＋ 添加到这里</button>`;
}
function renderBlocks(blocks,parent=null,branch='blocks') {
 return blocks.map(b=>{
  const d=definition[b.type], [title,subtitle]=describe(b);
  let children='';
  if(b.type==='repeat')children=`<div class="block-body"><p class="branch-label">重复执行</p>${renderBlocks(b.body,b.id,'body')}</div>`;
  if(b.type==='if')children=`<div class="block-body"><p class="branch-label">条件成立时</p>${renderBlocks(b.then,b.id,'then')}</div><div class="block-body"><p class="branch-label">否则</p>${renderBlocks(b.else,b.id,'else')}</div>`;
  return `<article class="block-node ${selected===b.id?'selected':''}" data-id="${b.id}" data-kind="${d.kind}"><div class="block-heading" draggable="${!locked()}" tabindex="0" role="button" aria-label="编辑：${escapeHTML(title)}"><span class="block-icon">${d.icon}</span><div class="block-title"><strong>${escapeHTML(title)}</strong><small>${escapeHTML(subtitle)}</small></div><div class="block-tools"><button data-op="up" title="上移" aria-label="上移">↑</button><button data-op="down" title="下移" aria-label="下移">↓</button><button data-op="copy" title="复制积木" aria-label="复制积木">⧉</button><button data-op="delete" title="删除积木" aria-label="删除积木">×</button></div></div>${children}</article>`;
 }).join('')+dropSlot(parent,branch);
}
function field(label,key,value,type='text',extra='') {return `<label>${escapeHTML(label)}<input data-field="${key}" type="${type}" value="${escapeHTML(value)}" ${extra} ${locked()?'disabled':''}></label>`;}
function selectField(label,key,value,items) {return `<label>${escapeHTML(label)}<select data-field="${key}" ${locked()?'disabled':''}>${items.map(([v,t])=>`<option value="${escapeHTML(v)}" ${v===value?'selected':''}>${escapeHTML(t)}</option>`).join('')}</select></label>`;}
function renderInspector() {
 const b=selected&&find(selected)?.block;
 $('selected-type').textContent=b?definition[b.type].name:'选择积木';
 if(!b){$('block-inspector').innerHTML='<p class="empty-copy">点击画布中的积木，调整参数。</p>';return;}
 let html='';
 if(b.type==='gesture') {
  html=selectField('使用手部','side',b.side,[['right','右手'],['left','左手']])+selectField('手势目标快照','preset',b.preset||'custom',[...catalog.map(p=>[p.id,p.name]),['custom','自定义目标']]);
  html+=`<div class="field-pair">${field('速度 %','speed',b.speed,'number','min="1" max="30" step="1"')}${field('反馈超时（秒）','timeout',b.timeout,'number','min="1" max="15" step="1"')}</div><p class="param-note">课堂工作区速度上限 30%。下方为目标 raw，留空表示保持执行前的值；内置手势为未标定参考。</p><div class="raw-fields">`;
  ['拇指屈伸','拇指侧摆','食指','中指','无名指','小指'].forEach((name,i)=>{html+=field(name,'raw-'+i,b.raw[i]??'','number','min="0" max="255" step="1" placeholder="保持"');});
  html+='</div>';
 } else if(b.type==='wait')html=field('等待时长（秒）','seconds',b.seconds,'number','min="0" max="10" step="0.1"');
 else if(b.type==='repeat')html=field('重复次数','count',b.count,'number','min="1" max="10" step="1"')+'<p class="param-note">点击循环内部的“添加到这里”，再选择左侧积木。</p>';
 else if(['set','change','if'].includes(b.type)) {
  html=field('变量名称','variable',b.variable,'text','maxlength="20"');
  if(b.type==='if')html+=selectField('比较关系','operator',b.operator,Object.entries(operators));
  html+=field(b.type==='change'?'增加数值':'数值','value',b.value,'number','min="-10000" max="10000" step="any"');
  if(b.type==='if')html+='<p class="param-note">先用“设置变量”赋值，再进入条件判断。未赋值会中断并定位到本积木。</p>';
 } else html=`<label>输出内容<textarea data-field="text" maxlength="200" ${locked()?'disabled':''}>${escapeHTML(b.text)}</textarea></label>`;
 $('block-inspector').innerHTML=html;
}
function render() {
 $('project-name').value=project.name;
 $('program-blocks').innerHTML=renderBlocks(project.blocks);
 let count=0;each(project.blocks,()=>count++);$('block-count').textContent=count+' 块积木';
 const parent=insertion.parent&&find(insertion.parent)?.block;
 $('insert-hint').textContent='添加位置：'+(insertion.after?'所选积木之后':parent?(definition[parent.type].name+' · '+({body:'循环内部',then:'条件成立',else:'否则'}[insertion.branch])):'程序末尾');
 renderInspector();controls();highlight();
}
function controls() {
 const isLocked=locked(),running=runState&&activeStatuses.has(runState.status);
 for(const id of ['new-project','save-project','projects','import-project','project-name','run-mode'])$(id).disabled=isLocked;
 $('undo').disabled=isLocked||!undo.length;$('redo').disabled=isLocked||!redo.length;
 $('run-program').disabled=isLocked||!project.blocks.length;
 $('run-program').textContent=$('run-mode').value==='hardware'?'▶ 运行实机':'▶ 运行预览';
 $('step-program').disabled=busy||(!activeId&&!project.blocks.length)||(!!activeId&&(!runState||runState.status!=='paused'));
 $('pause-program').disabled=busy||!running||runState.status==='stopping';
 $('pause-program').textContent=runState?.status==='paused'?'连续执行':'步间暂停';
 $('stop-program').disabled=busy||!activeId;
 document.querySelector('.program-canvas').dataset.locked=isLocked;
 document.querySelectorAll('.palette-item,.template-card,.drop-slot,.block-tools button').forEach(el=>el.disabled=isLocked);
}
function highlight() {
 const done=new Set((runState?.events||[]).filter(e=>e.kind==='done').map(e=>e.block));
 document.querySelectorAll('.block-node').forEach(el=>{el.classList.toggle('selected',el.dataset.id===selected);el.classList.toggle('current',!!activeId&&el.dataset.id===runState?.current);el.classList.toggle('done',done.has(el.dataset.id));});
}
function add(type,place=insertion) {
 if(!definition[type]||locked())return;
 commit(()=>{const b=newBlock(type),list=targetList(place);if(!list)throw Error('添加位置已改变');const index=place.after?list.findIndex(x=>x.id===place.after)+1:list.length;list.splice(index,0,b);selected=b.id;insertion={parent:place.parent,branch:place.branch,after:b.id};});
}
function select(id) {
 selected=id;
 const r=find(id);if(!r)return;
 insertion={parent:r.parent,branch:r.branch,after:id};
 renderInspector();highlight();
 $('insert-hint').textContent='添加位置：所选积木之后';
 if(r.block.type==='gesture'&&!locked()){$('preview-side').value=r.block.side;updatePose(r.block);}
}
function move(id,place,before=null) {
 if(locked())return;
 const r=find(id);if(!r)return;
 const descendants=new Set([id]);each([r.block],b=>descendants.add(b.id));
 if(descendants.has(place.parent)||before===id)return;
 commit(()=>{const dest=targetList(place);if(!dest)return;r.list.splice(r.index,1);const index=before?dest.findIndex(b=>b.id===before):dest.length;dest.splice(index<0?dest.length:index,0,r.block);selected=id;insertion={parent:place.parent,branch:place.branch,after:id};});
}
function palette() {
 $('palette').innerHTML=[['手部动作',['gesture']],['程序控制',['wait','repeat','if']],['数据与反馈',['set','change','message']]].map(([title,types])=>`<div class="palette-group"><h3>${title}</h3>${types.map(type=>{const d=definition[type];return `<button class="palette-item" draggable="true" data-type="${type}" data-kind="${d.kind}"><i>${d.icon}</i><span>${d.name}</span><small>＋</small></button>`;}).join('')}</div>`).join('');
 $('templates').innerHTML=[['hello','01','向世界打招呼','手势 → 等待 → 手势','约 5 分钟 · 顺序执行'],['loop','02','重复与计数','重复手势，同时记录次数','约 10 分钟 · 循环与变量'],['condition','03','我的条件程序','修改变量，观察不同分支','约 10 分钟 · 条件判断']].map(([id,n,name,note,time])=>`<button class="template-card" data-template="${id}"><span class="template-number">PROJECT ${n}</span>${name}<small>${note}</small><small>${time}</small></button>`).join('');
}
function updatePose(block=null) {
 const side=$('preview-side').value;
 const reference=[245,255,245,245,245,245];
 let raw=runState?.pose?.[side]||reference,label=runState?.mode==='hardware'?'实机程序 · 最后确认姿态':'逻辑预览 · 参考姿态';
 if(block) {raw=block.raw.map((v,i)=>v??reference[i]);label='编辑目标 · 不发送动作';}
 else if(runState?.mode==='preview')label='逻辑预览 · 程序目标';
 if(runState?.mode==='hardware'&&!runState.events.some(e=>e.kind==='pose'&&e.side===side)){raw=reference;label='参考姿态 · 尚无实机到位反馈';}
 $('preview-mode-label').textContent=label;
 $('channel-readout').innerHTML=['拇屈','拇摆','食指','中指','无名','小指'].map((n,i)=>`<span>${n}<b>${raw[i]}</b></span>`).join('');
 const detail={side,raw};window.programmingPose=detail;document.dispatchEvent(new CustomEvent('programming-pose',{detail}));
}
async function start(step=false) {
 if(locked())return;
 busy=true;controls();
 try {
  const snapshot=copy(project),plan=await api('/api/validate',{project:snapshot});
  if($('run-mode').value==='hardware') {
   pendingHardware={project:snapshot,plan,step};
   const gestures=[];each(snapshot.blocks,b=>{if(b.type==='gesture')gestures.push(`${sideLabel(b.side)} · ${b.name} · ${b.speed}% · raw [${b.raw.map(v=>v??'保持').join(', ')}]`);});
   $('hardware-summary').innerHTML=`<strong>${escapeHTML(snapshot.name)}</strong><p>${plan.blocks} 块积木 · 最多 ${plan.max_steps} 步 · 超时预算 ${plan.max_seconds} 秒</p><ol>${gestures.map(text=>`<li>${escapeHTML(text)}</li>`).join('')}</ol><small>本次快照 ${plan.digest}；循环和分支按画布定义执行。</small>`;
   $('hardware-ack').checked=false;$('confirm-hardware').disabled=true;$('hardware-dialog').showModal();
  } else await launch(snapshot,'preview',step);
 } catch(e){notify(e.message,true);} finally {busy=false;controls();}
}
async function launch(snapshot,mode,step) {
 busy=true;controls();save();
 const requestedId=uid();
 activeId=requestedId;runState=null;
 try{sessionStorage.setItem(sessionKey,JSON.stringify({id:activeId,owner}));}catch{}
 try {
  const result=await api('/api/run',{project:snapshot,mode,owner,step,request_id:requestedId,acknowledged:mode==='hardware'});
  activeId=result.id;runState=null;lastEvents='';lastPose='';
  try{sessionStorage.setItem(sessionKey,JSON.stringify({id:activeId,owner}));}catch{}
  notify(mode==='preview'?'正在运行逻辑预览；未发送设备指令。':'正在执行实机程序，请保持页面连接并观察设备。');
  await pollRun();renderInspector();
 } catch(e){
  if(e.status===400||e.status===403){activeId=null;try{sessionStorage.removeItem(sessionKey);}catch{}}
  notify('启动未确认：'+e.message+'。未确认时请勿重复启动，检查手部工作台状态。',true);
 } finally {busy=false;controls();}
}
async function command(action) {
 if(!activeId)return;
 try {await api('/api/run/command',{id:activeId,owner,action});await pollRun();}
 catch(e){notify((action==='stop'?'停止未确认：':'运行操作失败：')+e.message,true);}
}
async function pollRun() {
 if(!activeId||polling)return;polling=true;
 try {
  const id=activeId;
  await api('/api/run/command',{id,owner,action:'heartbeat'});
  const state=await api('/api/run?id='+encodeURIComponent(id)+'&owner='+encodeURIComponent(owner));
  if(id!==activeId)return;
  runState=state;pollFailures=0;
  const labels={running:'执行中',paused:'等待单步',stopping:'正在停止',completed:'已完成',stopped:'已停止',failed:'已中断'};
  $('run-status').textContent=labels[state.status]||state.status;
  $('run-summary').textContent=(state.mode==='hardware'?'实机执行':'逻辑预览')+' · 已完成 '+state.steps+' 步 · '+state.plan.digest;
  $('variables').innerHTML=Object.entries(state.variables).map(([key,value])=>`<span>${escapeHTML(key)} = ${value}</span>`).join('');
  const events=state.events.filter(e=>!['enter','done'].includes(e.kind)),signature=JSON.stringify(events);
  if(signature!==lastEvents) {
   const trace=$('execution-trace'),bottom=trace.scrollHeight-trace.scrollTop-trace.clientHeight<35;
   trace.innerHTML=events.map(e=>`<li class="${e.kind}"><time>${e.elapsed.toFixed(1)}s</time>${escapeHTML(e.text)}</li>`).join('');
   if(bottom)trace.scrollTop=trace.scrollHeight;lastEvents=signature;
  }
  const poseSignature=JSON.stringify(state.pose);
  if(poseSignature!==lastPose){lastPose=poseSignature;updatePose();}
  if(!activeStatuses.has(state.status)) {
   activeId=null;try{sessionStorage.removeItem(sessionKey);}catch{}
   notify(state.warning||state.error||(state.mode==='preview'?'逻辑预览已结束。预览不代表实机可安全执行。':'本次实机程序已结束，控制权已释放。'),state.status==='failed');
   renderInspector();
  }
  controls();highlight();
 } catch(e) {
  pollFailures++;
  if(e.status===400&&!busy){activeId=null;try{sessionStorage.removeItem(sessionKey);}catch{};controls();notify('运行会话已不存在。不会自动重试或继续执行；如实机曾运行，请在工作台确认设备状态。',true);}
  else notify('运行连接未确认：'+e.message+'。断连超过 10 秒，服务会取消本程序；请等待停止反馈。',true);
 }
 finally{polling=false;}
}

$('program-blocks').addEventListener('click',e=>{
 const slot=e.target.closest('.drop-slot');
 if(slot&&!locked()){insertion={parent:slot.dataset.dropParent||null,branch:slot.dataset.dropBranch};render();return;}
 const node=e.target.closest('.block-node');if(!node)return;
 const op=e.target.closest('[data-op]')?.dataset.op;
 if(!op){select(node.dataset.id);return;}
 if(locked())return;
 const r=find(node.dataset.id);
 commit(()=>{
  if(op==='delete'){r.list.splice(r.index,1);selected=null;insertion={parent:null,branch:'blocks'};}
  if(op==='copy'){const b=copy(r.block);each([b],n=>n.id=uid());r.list.splice(r.index+1,0,b);selected=b.id;}
  if(op==='up'&&r.index>0)[r.list[r.index-1],r.list[r.index]]=[r.list[r.index],r.list[r.index-1]];
  if(op==='down'&&r.index<r.list.length-1)[r.list[r.index+1],r.list[r.index]]=[r.list[r.index],r.list[r.index+1]];
 });
});
$('program-blocks').addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.classList.contains('block-heading')){e.preventDefault();select(e.target.closest('.block-node').dataset.id);}});
$('block-inspector').addEventListener('change',e=>{
 const key=e.target.dataset.field;if(!key||locked())return;
 const block=find(selected)?.block;if(!block)return;
 commit(()=>{
  if(key==='preset'){const p=catalog.find(p=>p.id===e.target.value);if(p)Object.assign(block,{preset:p.id,name:p.name,raw:copy(p.raw)});else{block.preset='custom';block.name='自定义手势';}}
  else if(key.startsWith('raw-')){block.raw[Number(key.slice(4))]=e.target.value===''?null:Number(e.target.value);block.preset='custom';block.name='自定义手势';}
  else block[key]=e.target.type==='number'?Number(e.target.value):e.target.value;
 });
 if(block.type==='gesture'){$('preview-side').value=block.side;updatePose(block);}
});
$('palette').addEventListener('click',e=>{const b=e.target.closest('[data-type]');if(b)add(b.dataset.type);});
$('templates').addEventListener('click',e=>{const b=e.target.closest('[data-template]');if(b&&!locked()){save();loadProject(template(b.dataset.template));notify('已新建模板副本，可以直接修改；原项目保留在项目列表中。');}});
for(const which of ['blocks','templates']) $(which+'-tab').onclick=()=>{for(const t of ['blocks','templates'])$(t+'-tab').setAttribute('aria-selected',String(t===which));$('palette').hidden=which!=='blocks';$('templates').hidden=which!=='templates';};
document.addEventListener('dragstart',e=>{
 if(locked()){e.preventDefault();return;}
 const palette=e.target.closest('[data-type]'),node=e.target.closest('.block-heading');
 if(!palette&&!node)return;
 e.dataTransfer.setData('application/x-linker-block',JSON.stringify(palette?{type:palette.dataset.type}:{id:node.closest('.block-node').dataset.id}));e.dataTransfer.effectAllowed=palette?'copy':'move';
});
function dropTarget(e) {
 const slot=e.target.closest('.drop-slot');if(slot)return {el:slot,place:{parent:slot.dataset.dropParent||null,branch:slot.dataset.dropBranch}};
 const node=e.target.closest('.block-node');if(node){const r=find(node.dataset.id);return {el:node,place:{parent:r.parent,branch:r.branch},before:node.dataset.id};}
 return null;
}
$('program-blocks').addEventListener('dragover',e=>{if(locked()||!Array.from(e.dataTransfer.types).includes('application/x-linker-block'))return;const t=dropTarget(e);if(t){e.preventDefault();document.querySelectorAll('.drag-over').forEach(x=>x.classList.remove('drag-over'));t.el.classList.add('drag-over');}});
document.addEventListener('dragend',()=>document.querySelectorAll('.drag-over').forEach(x=>x.classList.remove('drag-over')));
$('program-blocks').addEventListener('drop',e=>{
 if(locked())return;const t=dropTarget(e);if(!t)return;e.preventDefault();
 try {const data=JSON.parse(e.dataTransfer.getData('application/x-linker-block'));if(data.id)move(data.id,t.place,t.before);else if(definition[data.type]){if(t.before){const r=find(t.before);commit(()=>{const b=newBlock(data.type);r.list.splice(r.index,0,b);selected=b.id;});}else add(data.type,t.place);}}
 catch{notify('无法移动该积木，请重试。',true);}
 document.querySelectorAll('.drag-over').forEach(x=>x.classList.remove('drag-over'));
});
$('project-name').addEventListener('change',()=>commit(()=>project.name=$('project-name').value.trim()||'未命名程序'));
$('save-project').onclick=()=>{save();notify('项目已保存在本浏览器；可通过“更多 → 导出项目”备份或分享。');};
$('new-project').onclick=()=>{if(!locked()){save();loadProject(template('empty'));notify('从左侧添加积木，开始编排你的程序。');}};
$('projects').onchange=()=>{if(!locked()){const id=$('projects').value;save();loadProject(projects[id],id);}};
$('undo').onclick=()=>history('undo');$('redo').onclick=()=>history('redo');
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'&&!e.target.closest('input,textarea,select')){e.preventDefault();history(e.shiftKey?'redo':'undo');}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();save();}});
$('check-program').onclick=async()=>{try{const p=await api('/api/validate',{project});notify(`结构检查通过：${p.blocks} 块积木，最多 ${p.max_steps} 步，执行超时预算 ${p.max_seconds} 秒。尚未检查实机碰撞和接触。`);}catch(e){notify(e.message,true);}};
$('run-mode').onchange=()=>{controls();notify($('run-mode').value==='hardware'?'实机模式：点击运行后需确认本次目标，编辑和选择模式不会让设备运动。':'逻辑预览模式：不会接管设备或发送动作。');};
$('run-program').onclick=()=>start(false);$('step-program').onclick=()=>activeId?command('step'):start(true);
$('pause-program').onclick=()=>command(runState?.status==='paused'?'resume':'pause');$('stop-program').onclick=()=>command('stop');
$('preview-side').onchange=()=>updatePose();
$('hardware-ack').onchange=()=>{$('confirm-hardware').disabled=!$('hardware-ack').checked;};
$('hardware-dialog').addEventListener('close',()=>{const pending=pendingHardware;pendingHardware=null;if($('hardware-dialog').returnValue==='execute'&&$('hardware-ack').checked&&pending)void launch(pending.project,'hardware',pending.step);});
$('code-view').onclick=()=>{$('program-code').textContent=JSON.stringify(project,null,2);$('code-dialog').showModal();};$('close-code').onclick=()=>$('code-dialog').close();
$('export-project').onclick=()=>{const blob=new Blob([JSON.stringify(project,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=project.name.replace(/[\\/:*?"<>|]/g,'_')+'.linker.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
$('import-project').onclick=()=>$('import-file').click();
$('import-file').onchange=async()=>{
 const file=$('import-file').files[0];$('import-file').value='';if(!file||locked())return;
 try {if(file.size>150000)throw Error('项目文件不能超过 150 KB');const p=JSON.parse(await file.text());await api('/api/validate',{project:p});save();loadProject(p);notify('项目已导入为新副本。运行模式保持逻辑预览。');$('run-mode').value='preview';controls();}
 catch(e){notify('导入失败：'+e.message,true);}
};
window.addEventListener('pagehide',()=>{if(activeId&&csrf)void fetch('/api/run/command',{method:'POST',headers:{'Content-Type':'application/json','X-CCF-CSRF':csrf},body:JSON.stringify({id:activeId,owner,action:'stop'}),keepalive:true}).catch(()=>{});});

async function devices() {
 try {const data=await api('/api/devices');$('device-status').textContent=data.available?'O6 手部服务在线 · 运行前检查控制权':'O6 手部服务未连接 · 可独立编辑与预览';}
 catch{$('device-status').textContent='设备状态暂不可用';}
}
async function init() {
 try {catalog=(await api('/api/catalog')).poses;}catch(e){notify('手势库读取失败：'+e.message,true);}
 palette();
 try {
  const saved=JSON.parse(localStorage.getItem(storageKey)||'null');
  if(saved?.projects&&saved.current&&saved.projects[saved.current]) {
   projects=saved.projects;projectId=saved.current;project=copy(projects[projectId]);
   // Reuse server schema for restored projects, except a deliberately empty draft.
   if(project.blocks?.length)await api('/api/validate',{project});
   else if(project.version!==1||!Array.isArray(project.blocks))throw Error('本地项目格式无效');
   selectProjects();render();updatePose();
  } else loadProject(template());
 } catch(e) {
  try{const original=localStorage.getItem(storageKey);if(original)localStorage.setItem(storageKey+'-recovery-'+Date.now(),original);}catch{}
  projects={};loadProject(template());notify('未能恢复本地项目，原始内容已尝试备份，已打开示例：'+e.message,true);
 }
 try {
  const previous=JSON.parse(sessionStorage.getItem(sessionKey)||'null');
  if(previous?.id&&previous.owner) {
   owner=previous.owner;activeId=previous.id;
   const state=await api('/api/run?id='+encodeURIComponent(activeId)+'&owner='+encodeURIComponent(owner));
   if(activeStatuses.has(state.status)){project=copy(state.project);render();await pollRun();}
   else{activeId=null;sessionStorage.removeItem(sessionKey);}
  }
 }catch{activeId=null;try{sessionStorage.removeItem(sessionKey);}catch{}}
 controls();void devices();setInterval(()=>{void pollRun();},800);setInterval(()=>{if(!document.hidden)void devices();},15000);
}
void init();
