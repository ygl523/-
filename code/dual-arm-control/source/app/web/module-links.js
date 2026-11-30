// Every link remains navigable and can open in a new tab. Startup mutations are
// made by the launcher page's CSRF-protected POST, never by a link's GET.
const base='http://127.0.0.1:8765/launch.html?module=';
const ports={'8766':'arms','8780':'hands','8784':'handeye','8785':'task1','8786':'task2',
  '8790':'dataset','8771':'camera-main','8772':'camera-a','8773':'camera-b'};
export function moduleForUrl(value) {
  const url=new URL(value,location.href);
  if(!['127.0.0.1','localhost'].includes(url.hostname))return null;
  if(url.port==='8781'&&['/','/cup-task-waypoints.html'].includes(url.pathname))return url.searchParams.get('side')==='right'?'right-waypoints':'waypoints';
  if(url.port==='8780'&&['/','/hand-poses.html'].includes(url.pathname)&&url.searchParams.get('side')==='left')return 'hands-left';
  if(ports[url.port]&&['/','/hand-poses.html','/control.html','/task1.html','/task2.html'].includes(url.pathname))return ports[url.port];
  if(['8765','8767'].includes(url.port)) {
    if(url.pathname==='/dashboard.html')return 'scene';
    if(url.pathname==='/task2-perception.html')return 'task2-perception';
  }
  return null;
}
export function launcherUrl(key) { return base+encodeURIComponent(key); }
export function connectModuleLinks(root=document) {
  for(const link of root.querySelectorAll('a[href]')) {
    const key=moduleForUrl(link.href);
    if(key)link.href=launcherUrl(key);
  }
}
