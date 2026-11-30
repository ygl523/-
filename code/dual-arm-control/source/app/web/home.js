import {connectModuleLinks,launcherUrl} from './module-links.js';
const $=selector=>document.querySelector(selector);
const tools=[['空间与实时感知','机器人、三相机、杯子点云','scene','◇'],['双臂控制','七轴目标、同步运动与反馈','arms','↔'],['灵巧手控制','左右手六通道与动作预设','hands','✣'],['路线与中间位','姿态采集、排序与固定放置位','waypoints','≋'],['手眼标定','335L 相机与肩心坐标系','handeye','⌖'],['任务二感知','杯子、杯架与目标点','task2-perception','◎'],['相机数据采集','点击即启动 · 继续已有批次','dataset','▧'],['335L 原始预览','主相机 RGB-D 状态','camera-main','1'],['Gemini 2 · A','辅助相机 A 原始 RGB-D','camera-a','2'],['Gemini 2 · B','辅助相机 B 原始 RGB-D','camera-b','3']];
$('#utilities').innerHTML=tools.map(([name,detail,key,icon])=>`<a class="utility" href="${launcherUrl(key)}"><i>${icon}</i><div><strong>${name}</strong><small>${detail}</small></div><span class="arrow">↗</span></a>`).join('');
connectModuleLinks();
async function read(path){const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw Error(r.status);return r.json();}
async function poll(){
  const [c,j,d]=await Promise.allSettled(['/api/cameras','/api/joints','/api/modules/dataset/state'].map(read));
  $('#camera-status').textContent=c.status==='fulfilled'?`${c.value.healthy_count} / ${c.value.enabled_count??c.value.total}`:'未连接';
  $('#joint-status').textContent=j.status==='fulfilled'?`${j.value.direct_count??'—'} / 26`:'未连接';
  $('#connection-note').textContent='点击工具入口会自动启动所需服务。启动自动任务前，请在手动工作台释放控制权。';
  if(d.status==='fulfilled'){
    const s=d.value,running=s.service_available,starting=s.busy&&s.job.module==='dataset';
    $('#dataset-badge').textContent=starting?s.job.action==='stop'?'正在停止':'正在启动':running?'采集服务在线':'尚未启动';
    $('#dataset-badge').className='badge '+(running?'good':'warn');
    $('#dataset-open').textContent=running?'进入数据采集 →':'启动并打开数据采集 →';
    $('#dataset-note').textContent=running?`当前批次 ${s.dataset.count} / ${s.dataset.target} 张 · ${s.ready?'相机画面已就绪':'相机等待连接，点击入口自动准备'}`:'点击即可启动相机与采集服务，优先恢复已有批次；按键采集，不自动保存图像。';
    $('#dataset-output').textContent=s.dataset?.output||'已有数据保留，启动后显示当前目录';
    $('#dataset-stop').hidden=!running;
  }else{$('#dataset-badge').textContent='状态暂不可用';}
  setTimeout(poll,2500);
}
poll();
