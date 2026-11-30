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
