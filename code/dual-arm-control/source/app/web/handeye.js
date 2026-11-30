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
let state = null, busy = false, initialized = false, generation = 0, tableKey = '', resultKey = '';
function el(tag, text, cls) { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node; }
function message(text, error = false) { $('message').textContent = text; $('message').className = `cal-message${error ? ' error' : ''}`; }
function number(value, digits = 2) { return Number.isFinite(value) ? value.toFixed(digits) : '—'; }
async function request(path, data) {
  const response = await fetch(path, data === undefined ? {cache: 'no-store', signal: AbortSignal.timeout(6000)}
    : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data), signal: AbortSignal.timeout(30000)});
  const value = await response.json(); if (!response.ok) throw Error(value.error || '操作失败'); return value;
}
function fillSettings(config) {
  const b = config.board;
  for (const [id, value] of Object.entries({'squares-x': b.squares_x, 'squares-y': b.squares_y,
    'square-mm': b.square_length_m*1000, 'marker-mm': b.marker_length_m*1000, dictionary: b.dict,
    'prior-x': config.camera_prior_m[0]*100, 'prior-y': config.camera_prior_m[1]*100,
    'prior-z': config.camera_prior_m[2]*100, 'prior-weight': config.prior_weight, 'reject-deg': config.reject_deg})) $(id).value = value;
  $('legacy').checked = b.legacy_pattern; $('auto-reject').checked = config.auto_reject;
}
function renderLive() {
  const live = state.live || {}, robot = live.robot || {}, board = live.detection || {};
  const fresh = live.available && Date.now()/1000-live.observed_at_unix < 3;
  $('preview').hidden = !fresh; $('preview-message').hidden = fresh;
  if (fresh) {
    $('preview').src = 'data:image/jpeg;base64,'+live.image_jpeg_base64;
    const color = live.calibration.color;
    $('preview').parentElement.style.aspectRatio = `${color.width} / ${color.height}`;
  }
  else { $('preview').removeAttribute('src'); $('preview-message').textContent = live.reason || '等待新帧'; }
  $('board-badge').textContent = fresh ? board.pose_valid ? '板姿态已检出' : '板未完整定位' : '相机连接中';
  $('board-badge').className = `pill ${board.pose_valid && fresh ? 'good' : 'warning'}`;
  $('corner-count').textContent = fresh ? `${board.corners} / ${(state.config.board.squares_x-1)*(state.config.board.squares_y-1)}` : '—';
  $('marker-count').textContent = fresh ? String(board.markers) : '—';
  $('reprojection').textContent = number(board.reprojection_rms_px)+' px';
  $('sync').textContent = number(robot.sync_max_offset_ms, 1)+' ms';
  $('frame-meta').textContent = fresh ? `${live.camera_serial} · ${live.calibration.color.width}×${live.calibration.color.height} · ${live.image_source_format || 'JPEG'}原图 · 帧 ${live.source_frame_id} · ${board.reason || '轴线：X红 / Y绿 / Z蓝'}` : '相机画面不可用';
  const valid = fresh && robot.available;
  $('robot-badge').textContent = valid ? '右臂七轴在线' : '右臂反馈不可用';
  $('robot-badge').className = `pill ${valid ? 'good' : 'warning'}`;
  $('joint-values').replaceChildren(...Array.from({length: 7}, (_, i) => { const node = el('div', undefined, 'joint-value'); node.append(el('small', `R${i+1}`), el('strong', valid ? number(robot.positions_deg[i])+'°' : '—')); return node; }));
  $('robot-pose').textContent = valid ? `末端位置：${robot.position_m.map(v => number(v*100)).join(' / ')} cm · ${state.config.ee_frame}` : '末端位置 —';
  $('robot-meta').textContent = valid ? `${robot.enabled ? '七轴已使能' : '部分或全部未使能'} · ${robot.moving ? '运动中，建议停稳采集' : '未执行运动'} · FK使用SDK物理转轴` : robot.reason || '';
}
function renderSamples() {
  const session = state.session, key = JSON.stringify(session.samples)+session.path;
  $('sample-count').textContent = `${session.samples.length}组 · ${session.samples.filter(s => s.enabled).length}组参与求解`;
  $('session-path').textContent = session.path;
  if (key === tableKey) return; tableKey = key;
  $('empty-samples').hidden = session.samples.length > 0;
  $('samples').replaceChildren(...session.samples.map(sample => {
    const row = el('tr'), use = el('td'), checkbox = el('input'); checkbox.type = 'checkbox'; checkbox.checked = sample.enabled; checkbox.disabled = busy;
    checkbox.setAttribute('aria-label', `样本${sample.id}参与求解`);
    checkbox.addEventListener('change', () => action('/api/sample', {id: sample.id, enabled: checkbox.checked}, '样本选择已保存。')); use.append(checkbox);
    const picture = el('td'), link = el('a'), image = el('img'); image.src = `/sample.png?id=${sample.id}`; image.alt = `样本${sample.id}`; image.loading = 'lazy'; link.href = image.src; link.target = '_blank'; link.rel = 'noopener'; link.append(image); picture.append(link);
    const id = el('td', sample.id); id.append(el('small', new Date(sample.captured_at).toLocaleTimeString('zh-CN', {hour12:false})));
    row.append(use, picture, id, el('td', `${sample.corners} · ${sample.pose_valid ? '已定位' : '待复检'}`),
      el('td', number(sample.reprojection_rms_px)+' px'), el('td', sample.position_m.map(v => number(v*100)).join(' / ')),
      el('td', number(sample.sync_max_offset_ms, 1)+' ms'), el('td', sample.note, 'note'));
    return row;
  }));
}
function renderResult() {
  const result = state.result;
  $('activate').disabled = busy || !result || state.result_stale;
  $('download-json').hidden = $('download-yaml').hidden = !result;
  const key = JSON.stringify([result, state.result_stale]); if (key === resultKey) return; resultKey = key;
  $('result-status').textContent = !result ? '尚未求解' : state.result_stale ? '样本或参数已改变，需重新求解' : `采用 ${result.method} · ${result.num_samples}组 · ${new Date(result.solved_at).toLocaleString('zh-CN', {hour12:false})}`;
  $('camera-position').textContent = result ? result.translation_m.map(v => number(v*100)).join(' / ') : '—';
  $('trans-residual').textContent = result ? number(result.trans_std_mm)+' mm' : '—';
  $('rot-residual').textContent = result ? `${number(result.rot_dev_deg_mean)}° / ${number(result.rot_dev_deg_max)}°` : '—';
  $('prior-distance').textContent = result ? number(result.prior_dist_cm)+' cm' : '—';
  $('result-quality').textContent = result ? `方法间平移差 ${number(result.method_translation_spread_cm)} cm，旋转差 ${number(result.method_rotation_spread_deg)}°；平均重投影 ${number(result.reprojection_rms_px_mean)} px。${result.warnings.join('；')}${result.excluded_outliers.length ? '；求解剔除：'+result.excluded_outliers.join(', ') : ''}` : '四种方法会比较固定的“末端到板”变换是否一致，并显示各组残差。';
  $('methods').replaceChildren(...Object.values(result?.methods || {}).map(method => {
    const row = el('tr', undefined, method.method === result.method ? 'selected-method' : '');
    for (const text of [method.method, method.translation_m.map(v => number(v*100)).join(' / '), number(method.trans_std_mm), number(method.rot_dev_deg_mean), number(method.rot_dev_deg_max), number(method.prior_dist_cm)]) row.append(el('td', text));
    return row;
  }));
  $('result-detail').textContent = result ? JSON.stringify({T_base_camera: result.T_base_camera, frame_convention: result.frame_convention,
    sample_residuals: result.sample_residuals, skipped_samples: result.skipped_samples,
    excluded_outliers: result.excluded_outliers, diversity: result.diversity, method_errors: result.method_errors}, null, 2) : '暂无结果';
}
function render() {
  if (!state) return;
  if (!initialized) { fillSettings(state.config); initialized = true; }
  renderLive(); renderSamples(); renderResult();
}
async function action(path, data, success) {
  if (busy) return;
  busy = true; ++generation;
  document.querySelectorAll('button').forEach(button => { button.disabled = true; });
  document.querySelectorAll('#samples input').forEach(input => { input.disabled = true; });
  message(path === '/api/solve' ? '正在重新检测原图并比较四种求解方法…' : '正在保存…');
  try {
    const response = await request(path, data); state = response.state;
    if (path === '/api/capture') { success = `已采集 #${response.id}；${state.session.samples.at(-1).corners}个角点。`; $('capture-note').value = ''; }
    if (path === '/api/settings') { fillSettings(state.config); $('board-pattern').src = '/board.png?t='+Date.now(); }
    message(success);
  } catch (error) { message(error.message, true); }
  finally {
    busy = false; tableKey = ''; document.querySelectorAll('button').forEach(button => { button.disabled = false; }); render();
  }
}
async function poll() {
  const current = generation;
  try {
    if (!busy) {
      const data = await request('/api/state');
      if (current !== generation || busy) return;
      state = data; render(); $('connection').textContent = '标定服务在线'; $('connection').className = 'pill good';
      if ($('message').textContent === '正在连接相机与右臂…') message('保持板与右臂末端刚性连接；摆好姿态后按空格采集。');
    }
  } catch (error) { $('connection').textContent = '连接中断'; $('connection').className = 'pill warning'; if (state) { state.live = {available:false,reason:'标定服务连接中断'}; renderLive(); } }
  finally { setTimeout(poll, 600); }
}
$('capture').addEventListener('click', () => action('/api/capture', {note: $('capture-note').value}, '已采集。'));
$('settings-form').addEventListener('submit', event => {
  event.preventDefault();
  action('/api/settings', {board: {squares_x: Number($('squares-x').value), squares_y: Number($('squares-y').value),
    square_length_m: Number($('square-mm').value)/1000, marker_length_m: Number($('marker-mm').value)/1000,
    dict: $('dictionary').value, legacy_pattern: $('legacy').checked},
    camera_prior_m: ['prior-x','prior-y','prior-z'].map(id => Number($(id).value)/100),
    prior_weight: Number($('prior-weight').value), reject_deg: Number($('reject-deg').value), auto_reject: $('auto-reject').checked},
    '参数已保存；求解会用这些尺寸重新检测全部原图。');
});
$('solve').addEventListener('click', () => action('/api/solve', {}, '四种方法求解完成，结果已保存到当前数据集。'));
$('activate').addEventListener('click', () => action('/api/activate', {}, '已保存当前相机标定到 deploy/handeye-gemini335l-result.json 和 .yaml。'));
$('new-session').addEventListener('click', () => action('/api/new-session', {}, '已新建采集批次，上一批图像和结果保留在原目录。'));
document.addEventListener('keydown', event => {
  if (event.repeat || event.ctrlKey || event.altKey || event.metaKey || ['INPUT','TEXTAREA','SELECT','BUTTON'].includes(document.activeElement.tagName)) return;
  if (event.code === 'Space' || event.key.toLowerCase() === 's') { event.preventDefault(); $('capture').click(); }
});
setInterval(() => { if (state?.live?.available && Date.now()/1000-state.live.observed_at_unix >= 3) renderLive(); }, 300);
poll();
