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
let plan = null, routeId = 'initial_to_grasp', busy = false, generation = 0, dragging = null;
const routeSelect = $('capture-route');
let armSide = new URLSearchParams(location.search).get('side') === 'right' ? 'right' : 'left', armGeneration = 0;
const armLabel = () => armSide === 'right' ? '右臂' : '左臂';
function apiPath(path, side = armSide) { return path + (path.includes('?') ? '&' : '?') + 'side=' + side; }
function armControls() { for (const button of document.querySelectorAll('[data-reference]')) button.disabled = busy || !plan; for (const side of ['left','right']) { $('select-'+side).disabled = busy; $('select-'+side).setAttribute('aria-pressed', String(armSide === side)); } }
function armHeading() { $('arm-heading').textContent = `P7 · ${armLabel()}七轴 · 任务${armSide === 'right' ? '二' : '一'}`; $('live-title').textContent = `当前${armLabel()}姿态`; $('right-references').hidden = armSide !== 'right'; $('plan-description').textContent = armSide === 'right' ? '右臂独立记录 · 关键位等待现场采集 · 右手动作待配置' : '左臂独立记录 · 沿用任务一参考位与路线'; armControls(); }

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function message(text, error = false) {
  $('message').textContent = text;
  $('message').className = `task-message${error ? ' error' : ''}`;
}

async function request(path, payload, side = armSide) {
  const response = await fetch(apiPath(path, side), payload === undefined
    ? {cache: 'no-store', signal: AbortSignal.timeout(5000)}
    : {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload), signal: AbortSignal.timeout(6000)});
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '操作失败');
  return data;
}

function angles(pose) {
  return plan.joint_names.map(name => (pose.targets[name] * 180 / Math.PI).toFixed(2));
}

function endpoint(id) {
  return plan.poses[id === '@initial' ? plan.initial_pose : id];
}

function populate(select, options, value) {
  select.replaceChildren(...options.map(([id, name]) => {
    const option = element('option', name); option.value = id; return option;
  }));
  select.value = options.some(([id]) => id === value) ? value : options[0]?.[0] || '';
}

function updateIndex() {
  const route = plan?.routes[routeSelect.value];
  const options = [['', '追加到末尾 / 保留原顺序']];
  if (route) for (let i = 1; i <= route.via.length + 1; i++) options.push([String(i), `第 ${i} 个中间位`]);
  populate($('capture-index'), options, $('capture-index').value);
}

function updateMode() {
  const name = $('pose-name').value.trim(), pose = plan?.poses[name];
  $('record').textContent = busy ? '保存中…' : pose ? '重新采集并更新此姿态' : '采集并保存';
  $('record').disabled = busy || !plan || Boolean(pose?.anchor);
  $('record-mode').textContent = pose?.anchor ? '这是关键参考位，请为中间姿态另起名字。'
    : pose ? `将更新「${pose.name}」的七轴反馈，引用它的路线同步生效。`
      : '新名称创建姿态，同名采集更新原姿态。';
}

function suggestName() {
  let n = 1;
  while (plan.poses[`中间位${String(n).padStart(2, '0')}`]) n++;
  $('pose-name').value = `中间位${String(n).padStart(2, '0')}`;
}

async function mutate(path, payload, success) {
  if (busy || !plan) return false;
  busy = true; ++generation;
  document.querySelectorAll('button').forEach(button => { button.disabled = true; });
  updateMode();
  try {
    plan = await request(path, {...payload, side: armSide}); message(`${armLabel()}：${success}`); return true;
  } catch (error) {
    message(error.message, true); return false;
  } finally {
    busy = false; $('refresh').disabled = false; armControls(); render();
  }
}

function reorder(poses, success = '本段路线顺序已保存。') {
  return mutate('/api/order', {route: routeId, poses}, success);
}

function action(label, title, fn, disabled = false) {
  const button = element('button', label);
  button.type = 'button'; button.title = title; button.disabled = busy || disabled;
  button.addEventListener('click', fn); return button;
}

function routeItem(pose, label, index = null, poseId = null) {
  const item = element('div', undefined, `route-item${index === null ? ' endpoint' : ''}${!pose ? ' missing' : ''}`);
  const text = element('div', undefined, 'route-text');
  text.append(element('strong', pose?.name || (poseId === '@initial' ? '未指定初始姿态' : `${poseId || '参考位'} · 待采集`)),
    element('small', pose ? angles(pose).join(' / ') + ' °' : poseId === '@initial' ? '从已保存姿态中选择初始位' : `请采集并保存名为「${poseId}」的${armLabel()}姿态`));
  item.append(element('span', label, 'route-number'), text);
  if (index !== null) {
    const via = plan.routes[routeId].via;
    const actions = element('div', undefined, 'route-actions');
    actions.append(
      action('↑', '上移', () => {
        const next = [...via]; [next[index - 1], next[index]] = [next[index], next[index - 1]]; reorder(next);
      }, index === 0),
      action('↓', '下移', () => {
        const next = [...via]; [next[index + 1], next[index]] = [next[index], next[index + 1]]; reorder(next);
      }, index === via.length - 1),
      action('移出', '从本段移出，保留姿态记录', () => reorder(via.filter((_, i) => i !== index), '已从本段移出，姿态记录仍保留。')));
    item.append(actions); item.draggable = !busy;
    item.addEventListener('dragstart', event => {
      dragging = index; event.dataTransfer.setData('text/plain', String(index));
      event.dataTransfer.effectAllowed = 'move'; item.classList.add('dragging');
    });
    item.addEventListener('dragend', () => { dragging = null; item.classList.remove('dragging'); });
    item.addEventListener('dragover', event => {
      if (dragging !== null) { event.preventDefault(); item.classList.add('drag-over'); }
    });
    item.addEventListener('dragleave', () => item.classList.remove('drag-over'));
    item.addEventListener('drop', event => {
      event.preventDefault(); item.classList.remove('drag-over');
      if (dragging === null || dragging === index || busy) return;
      const next = [...via], [moved] = next.splice(dragging, 1); next.splice(index, 0, moved);
      dragging = null; reorder(next);
    });
  }
  return item;
}

function renderRoute() {
  const route = plan.routes[routeId];
  $('route-tabs').replaceChildren(...Object.entries(plan.routes).map(([id, value]) => {
    const tab = action(value.name, value.name, () => {
      routeId = id; routeSelect.value = id; updateIndex(); renderRoute();
    });
    tab.className = 'route-tab'; tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(id === routeId)); return tab;
  }));
  const rows = [routeItem(endpoint(route.start), '起', null, route.start)];
  if (!route.via.length) rows.push(element('div', `尚无中间位。调整${armLabel()}后采集，或从已保存姿态加入。`, 'empty-route'));
  route.via.forEach((id, index) => rows.push(routeItem(plan.poses[id], String(index + 1), index)));
  rows.push(routeItem(endpoint(route.end), '终', null, route.end));
  $('route-list').replaceChildren(...rows);
  $('export').href = apiPath(`/api/export?route=${encodeURIComponent(routeId)}`);
  $('export').download = armSide + '-' + routeId + '.json';
  const options = Object.entries(plan.poses).map(([id, pose]) => [id, pose.name]);
  populate($('add-pose'), options, $('add-pose').value);
  $('add').disabled = busy || !options.length;
  const p = plan.parameters;
  const missing = !endpoint(route.start) || !endpoint(route.end);
  $('route-meta').textContent = `${armLabel()} · ${missing ? '参考位未采集完整 · ' : ''}${route.via.length} 个中间位 · 导出包含起点和终点 · 速度 ${p.speed_percent}% · 加速度 ${p.acceleration_percent}% · 到位误差 ${p.arrival_tolerance_deg}°`;
}

function editPose(id, pose) {
  $('pose-name').value = id; $('pose-note').value = pose.note || '';
  $('capture-index').value = ''; $('make-initial').checked = false;
  updateMode(); $('pose-name').focus();
  message(`已选择「${pose.name}」。调整实机到新姿态后，点击重新采集更新。`);
}

function render() {
  armControls();
  if (!plan) { updateMode(); return; }
  const options = [['', '仅保存，不加入路线'], ...Object.entries(plan.routes).map(([id, value]) => [id, value.name])];
  populate(routeSelect, options, routeSelect.dataset.ready ? routeSelect.value : routeId);
  routeSelect.dataset.ready = 'yes'; updateIndex();
  if (!$('pose-name').value) suggestName();
  updateMode(); renderRoute();
  $('initial-meta').textContent = `默认初始位：${plan.poses[plan.initial_pose]?.name || '未指定'}`;
  $('pose-count').textContent = `${Object.keys(plan.poses).length} 个已保存姿态`;
  $('saved-poses').replaceChildren(...Object.entries(plan.poses).map(([id, pose]) => {
    const row = element('tr'), name = element('td'), heading = element('strong', pose.name);
    if (id === plan.initial_pose) heading.append(element('span', '初始', 'pose-tag'));
    name.append(heading, element('small', pose.anchor ? '关键参考位' : id));
    row.append(name, ...angles(pose).map(value => element('td', value, 'angle')));
    const details = element('td', undefined, 'pose-details');
    details.append(element('span', pose.recorded_at ? new Date(pose.recorded_at).toLocaleString('zh-CN', {hour12: false}) : '—'), element('small', pose.note || ''));
    const controls = element('td');
    if (!pose.anchor) controls.append(action('选择更新', '选择该姿态并重新采集', () => editPose(id, pose)));
    controls.append(action('设为初始', '将该姿态作为默认初始位', () => mutate('/api/set-initial', {pose: id}, `默认初始位已设为「${pose.name}」。`), id === plan.initial_pose));
    row.append(details, controls); return row;
  }));
}

async function loadPlan(notify = false) {
  if (busy) return;
  const current = ++generation;
  try {
    const data = await request('/api/plan');
    if (current !== generation || busy) return;
    if (data.side !== armSide) throw Error('服务器返回的机械臂不匹配，请刷新页面');
    plan = data;
    if (!plan.routes[routeId]) routeId = Object.keys(plan.routes)[0];
    render();
    if (notify) message('已读取最新姿态和路线配置。');
  } catch (error) { if (current === generation) message(error.message, true); }
}

async function pollLive() {
  const side = armSide, current = armGeneration;
  try {
    const live = await request('/api/live', undefined, side);
    if (current !== armGeneration) return;
    if (live.side !== side) throw Error('反馈机械臂不匹配');
    const joints = Object.values(live.joints);
    $('live-joints').replaceChildren(...joints.map((joint, i) => {
      const item = element('div', undefined, 'live-joint');
      item.append(element('small', `J${i + 1}`), element('strong', (joint.position * 180 / Math.PI).toFixed(2) + '°'));
      return item;
    }));
    $('live-badge').textContent = `${armLabel()}七轴反馈在线`; $('live-badge').className = 'pill good';
    $('live-meta').textContent = `${new Date(live.recorded_at).toLocaleTimeString('zh-CN', {hour12: false})} · ${live.enabled_at_capture ? '七轴已使能' : '部分或全部未使能'} · ${live.moving_at_capture ? '运动中' : '未执行运动'} · 原始电机角度`;
  } catch (error) {
    if (current !== armGeneration) return;
    $('live-badge').textContent = '反馈不可用'; $('live-badge').className = 'pill warning';
    $('live-meta').textContent = error.message;
    $('live-joints').replaceChildren(...Array.from({length: 7}, (_, i) => {
      const item = element('div', undefined, 'live-joint'); item.append(element('small', `J${i + 1}`), element('strong', '—')); return item;
    }));
  } finally { setTimeout(pollLive, 750); }
}

$('capture-form').addEventListener('submit', async event => {
  event.preventDefault();
  const name = $('pose-name').value.trim(), existed = Boolean(plan?.poses[name]);
  const payload = {name, route: routeSelect.value || null, note: $('pose-note').value,
    initial: $('make-initial').checked, index: $('capture-index').value ? Number($('capture-index').value) : null};
  if (await mutate('/api/record', payload, `已${existed ? '更新' : '保存'}「${name}」的当前七轴姿态。`)) {
    if (!existed) { suggestName(); $('pose-note').value = ''; }
    $('make-initial').checked = false; $('capture-index').value = ''; updateMode();
  }
});
$('pose-name').addEventListener('input', updateMode);
routeSelect.addEventListener('change', updateIndex);
$('refresh').addEventListener('click', () => loadPlan(true));
$('add').addEventListener('click', () => reorder([...plan.routes[routeId].via, $('add-pose').value], '已将保存的姿态加入本段路线。'));
async function switchArm(side) {
  if (busy || side === armSide) return;
  armSide = side; ++armGeneration; ++generation; dragging = null; plan = null;
  routeId = 'initial_to_grasp'; routeSelect.dataset.ready = ''; $('pose-name').value = ''; $('pose-note').value = '';
  $('make-initial').checked = false; $('capture-index').value = '';
  for (const id of ['live-joints','saved-poses','route-tabs','route-list','add-pose']) $(id).replaceChildren();
  $('live-badge').textContent = '等待'+armLabel()+'反馈'; $('live-badge').className = 'pill warning';
  $('live-meta').textContent = '等待所选机械臂七轴反馈'; $('initial-meta').textContent = '默认初始位 —'; $('pose-count').textContent = '—';
  $('add').disabled = true; $('export').removeAttribute('href'); updateMode(); armHeading();
  const url = new URL(location.href); url.searchParams.set('side',side); history.replaceState(null,'',url);
  message('正在读取'+armLabel()+'姿态和路线…'); await loadPlan(true);
}
for (const side of ['left','right']) $('select-'+side).addEventListener('click',()=>switchArm(side));
for (const button of document.querySelectorAll('[data-reference]')) button.addEventListener('click',()=>{
  if (busy || !plan || armSide !== 'right') return;
  const initial = button.dataset.reference === 'initial';
  $('pose-name').value = initial ? (plan.initial_pose || '默认初始位') : button.dataset.reference;
  routeSelect.value = ''; $('make-initial').checked = initial; $('capture-index').value = ''; updateIndex(); updateMode();
  message(`请将右臂调整到「${$('pose-name').value}」，然后点击采集并保存。`);
});
armHeading(); updateMode(); loadPlan(true); pollLive(); setInterval(() => loadPlan(), 5000);
