import {ArmViewer} from './control-viewer.js';
import {freshJoint} from './control-state.mjs';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import URDFLoader from 'urdf-loader';

// These viewers consume read-only telemetry; they never import command handlers.
const windows=new Map(),launchers=[...document.querySelectorAll('[data-float]')];
let feedback=null,received=0,z=40;
const channels=['thumb_cmc_pitch','thumb_cmc_yaw','index_mcp_pitch','middle_mcp_pitch','ring_mcp_pitch','pinky_mcp_pitch'];
window.addEventListener('teaching-feedback',e=>{feedback=e.detail;received=performance.now();});
function constrain(box,x=parseFloat(box.style.left)||0,y=parseFloat(box.style.top)||0){
 box.style.left=Math.max(0,Math.min(innerWidth-box.offsetWidth,x))+'px';
 box.style.top=Math.max(0,Math.min(innerHeight-box.offsetHeight,y))+'px';
}
function makeWindow(key){
 const title=key==='robot'?'机器人 · 实时空间':`${key==='left'?'左':'右'}手 · 实时空间`;
 const box=document.createElement('section');box.className='live-floating-window';box.dataset.window=key;box.setAttribute('aria-label',title);
 box.innerHTML=`<header class="float-titlebar"><strong tabindex="0" title="拖动移动；方向键微调位置">${title}</strong><button data-center title="恢复视角">居中</button><button data-close aria-label="收起${title}">收起 ×</button></header><div class="float-canvas"><div class="float-progress">正在加载模型…</div><div class="float-markers"></div></div><p class="float-feedback" role="status">等待新鲜反馈</p><small class="float-note">仅显示实测 · 手姿为近似映射 · 不用于碰撞判断</small>`;
 document.getElementById('observation-panel').append(box);
 box.style.left=Math.max(0,innerWidth-440-windows.size*28)+'px';box.style.top=Math.min(180+windows.size*45,Math.max(0,innerHeight-400))+'px';
 const header=box.querySelector('header'),handle=header.querySelector('strong'),view={box,host:box.querySelector('.float-canvas'),status:box.querySelector('.float-feedback'),progress:box.querySelector('.float-progress'),ready:false};
 let drag=null;
 header.onpointerdown=e=>{if(e.target.closest('button')||e.button!==0)return;const r=box.getBoundingClientRect();drag={x:e.clientX-r.left,y:e.clientY-r.top};header.setPointerCapture(e.pointerId);e.preventDefault();};
 header.onpointermove=e=>{if(drag)constrain(box,e.clientX-drag.x,e.clientY-drag.y);};
 header.onpointerup=header.onpointercancel=()=>{drag=null;};
 handle.onkeydown=e=>{const move={ArrowLeft:[-10,0],ArrowRight:[10,0],ArrowUp:[0,-10],ArrowDown:[0,10]}[e.key];if(move){e.preventDefault();const r=box.getBoundingClientRect();constrain(box,r.left+move[0],r.top+move[1]);}};
 box.addEventListener('pointerdown',()=>{box.style.zIndex=++z;});
 box.querySelector('[data-close]').onclick=()=>{box.hidden=true;const button=launchers.find(b=>b.dataset.float===key);button.setAttribute('aria-pressed','false');button.focus({preventScroll:true});};
 box.querySelector('[data-center]').onclick=()=>view.center?.();
 new ResizeObserver(()=>constrain(box)).observe(box);
 windows.set(key,view);return view;
}
async function robotView(view){
 const modelInfo=document.createElement('span');
 const viewer=new ArmViewer(view.host,()=>{}, {visibleOnly:true,pixelRatio:1,frameInterval:120,softwareFrameInterval:400,
  ui:{'model-info':modelInfo,'model-progress':view.progress,'joint-markers':view.box.querySelector('.float-markers')}});
 view.viewer=viewer;view.center=()=>viewer.recenter();await viewer.init();
}
async function handView(view,side){
 const response=await fetch(`/hand-models/o6/${side}/model.json`);if(!response.ok)throw Error('手模型资源不可用');
 const definition=await response.json(),scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(38,1,.001,20);
 camera.up.set(0,0,1);
 const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setPixelRatio(1);renderer.outputColorSpace=THREE.SRGBColorSpace;view.host.append(renderer.domElement);
 const orbit=new OrbitControls(camera,renderer.domElement);orbit.enableDamping=true;orbit.minDistance=.08;orbit.maxDistance=2;
 scene.add(new THREE.HemisphereLight(0xe1f0ff,0x61717e,2.6));const light=new THREE.DirectionalLight(0xffffff,3);light.position.set(1,-2,2);scene.add(light);
 new ResizeObserver(()=>{const w=view.host.clientWidth,h=view.host.clientHeight;if(!w||!h)return;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();}).observe(view.host);
 const manager=new THREE.LoadingManager();let model,failed=false;
 manager.onError=()=>{failed=true;view.progress.hidden=false;view.progress.textContent='模型网格加载失败，请刷新重试';};
 view.center=()=>{if(!model)return;model.updateMatrixWorld(true);const b=new THREE.Box3().setFromObject(model),c=b.getCenter(new THREE.Vector3()),size=b.getSize(new THREE.Vector3()),r=Math.max(size.x,size.y,size.z)*1.8;orbit.target.copy(c);camera.position.set(c.x+r*.65,c.y-r,c.z+r*.4);orbit.update();};
 manager.onLoad=()=>{if(failed)return;view.ready=true;view.progress.hidden=true;view.center();};
 const loader=new URDFLoader(manager);loader.parseCollision=false;model=loader.parse(definition.urdf,'');scene.add(model);
 let last=0;
 renderer.setAnimationLoop(t=>{if(document.hidden||view.box.hidden||t-last<150)return;last=t;orbit.update();renderer.render(scene,camera);});
 view.update=(raw,fresh)=>{const values={};for(const [i,suffix] of channels.entries()){const j=definition.joints.find(j=>j.name.endsWith(suffix));if(j)values[j.name]=j.lower+(255-(fresh?raw[i]:255))/255*(j.upper-j.lower);}model.setJointValues(values);};
}
for(const button of launchers){button.setAttribute('aria-pressed','false');button.onclick=()=>{
 const key=button.dataset.float;let view=windows.get(key);
 if(!view){view=makeWindow(key);(key==='robot'?robotView(view):handView(view,key)).catch(e=>{view.progress.hidden=false;view.progress.textContent='三维模型不可用：'+e.message;});}
 view.box.hidden=false;view.box.style.zIndex=++z;constrain(view.box);button.setAttribute('aria-pressed','true');view.box.querySelector('strong').focus({preventScroll:true});
};}
window.addEventListener('resize',()=>{for(const {box} of windows.values())if(!box.hidden)constrain(box);});
setInterval(()=>{
 const elapsed=(performance.now()-received)/1000;
 for(const [key,view] of windows){if(view.box.hidden)continue;
  if(key==='robot'){
   const arms=feedback?.arms?{...feedback.arms,timestamp_unix:feedback.sampled_at}:null;
   const count=Object.values(arms?.joints||{}).filter(j=>freshJoint(j,arms,elapsed)).length;
   view.status.textContent=count===14?'14 / 14 关节实测反馈':'反馈失效或不完整 · 灰色为参考姿态';view.status.classList.toggle('stale',count!==14);
   if(view.viewer?.ready){const positions={};for(const side of ['left','right']){const sample=feedback?.hands?.[side]?.sample;const valid=handFresh(side,sample,elapsed);for(const [i,suffix] of channels.entries()){const j=view.viewer.metadata.joints.find(j=>j.group==='hand_'+side&&j.name.endsWith(suffix));if(j&&valid)positions[j.name]=j.lower+(255-sample.position_raw[i])/255*(j.upper-j.lower);}}view.viewer.update(arms,{status:'partial',positions,age_s:0,receivedAt:performance.now()},null,null,elapsed);}else view.viewer?.update(arms,null,null,null,elapsed);
  }else{const sample=feedback?.hands?.[key]?.sample,fresh=handFresh(key,sample,elapsed);view.update?.(sample?.position_raw,fresh);view.status.textContent=fresh?'实时反馈 · O6 六通道近似映射':'反馈失效 · 显示参考姿态';view.status.classList.toggle('stale',!fresh);}
 }
},200);
function handFresh(side,sample,elapsed){const age=Date.now()/1000-(sample?.sample_unix??sample?.timestamp_unix??0);return !!sample&&!feedback?.errors?.[side]&&elapsed<1&&age>=-.05&&age<1&&sample.position_raw?.length===6&&sample.position_raw.every(v=>Number.isFinite(v)&&v>=0&&v<=255);}
