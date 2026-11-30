import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import URDFLoader from './vendor/curdf/URDFLoader.js';
const $=id=>document.getElementById(id),host=$('hand-model-view');
const diagnostic=window.handViewerDiagnostics={ready:false,model:'o6',errors:[],meshCount:0};
let robot,ghost,model='o6',side=new URLSearchParams(location.search).get('side')==='left'?'left':'right',definition,revision=0,state=window.handModelState;
const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(38,1,.001,20);
camera.up.set(0,0,1);
let renderer;
try{renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});}catch(e){$('hand-model-status').textContent='三维视图不可用，请启用浏览器硬件加速。';throw e;}
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));renderer.outputColorSpace=THREE.SRGBColorSpace;host.append(renderer.domElement);
const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.minDistance=.08;controls.maxDistance=2;
scene.add(new THREE.HemisphereLight(0xe1f0ff,0x61717e,2.6));
for(const [x,y,z,power] of [[1,-2,2,3],[-1,1,1,2]]){const light=new THREE.DirectionalLight(0xffffff,power);light.position.set(x,y,z);scene.add(light);}
const grid=new THREE.GridHelper(.6,20,0x456172,0x233845);grid.rotation.x=Math.PI/2;scene.add(grid);
new ResizeObserver(()=>{const {clientWidth:w,clientHeight:h}=host;if(!w||!h)return;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();}).observe(host);
let visible=true,last=0;
new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;}).observe(host);
renderer.setAnimationLoop(t=>{if(document.hidden||!visible||t-last<50)return;last=t;controls.update();renderer.render(scene,camera);});
function dispose(object){if(!object)return;scene.remove(object);const geometries=new Set(),materials=new Set(),textures=new Set();object.traverse(x=>{if(x.geometry)geometries.add(x.geometry);for(const m of [x.material].flat().filter(Boolean)){materials.add(m);for(const v of Object.values(m))if(v?.isTexture)textures.add(v);}});geometries.forEach(x=>x.dispose());materials.forEach(x=>x.dispose());textures.forEach(x=>x.dispose());}
function view(kind='orbit'){
 if(!robot)return;robot.updateMatrixWorld(true);const b=new THREE.Box3().setFromObject(robot),center=b.getCenter(new THREE.Vector3()),size=b.getSize(new THREE.Vector3()),radius=Math.max(size.x,size.y,size.z)*1.8;
 controls.target.copy(center);grid.position.z=b.min.z-.003;
 if(kind==='front')camera.position.set(center.x,center.y-radius,center.z+.03);
 else if(kind==='side')camera.position.set(center.x+radius,center.y,center.z+.03);
 else camera.position.set(center.x+radius*.65,center.y-radius,center.z+radius*.4);
 controls.update();
}
const channels=['thumb_cmc_pitch','thumb_cmc_yaw','index_mcp_pitch','middle_mcp_pitch','ring_mcp_pitch','pinky_mcp_pitch'];
function angles(raw){const result={};if(!raw)return result;channels.forEach((suffix,i)=>{const j=definition.joints.find(j=>j.name.endsWith(suffix));if(j)result[j.name]=j.lower+(255-Math.min(255,Math.max(0,raw[i])))/255*(j.upper-j.lower);});return result;}
function update(){
 if(!robot||!definition||model!=='o6')return;
 const valid=state?.fresh&&state?.side===side&&state.current;
 robot.setJointValues(angles(valid?state.current:[255,255,255,255,255,255]));
 if(ghost){ghost.setJointValues(angles(state?.target));ghost.visible=$('hand-target-visible').checked&&!!state?.target;}
 $('hand-model-status').textContent=valid?'O6 · 实机反馈近似映射':'O6 · 无新鲜反馈，显示参考姿态';
 diagnostic.feedbackFresh=!!valid;diagnostic.targetVisible=!!ghost?.visible;
}
function l20Controls(){
 const box=$('l20-joints');box.replaceChildren();
 for(const j of definition.joints){const label=document.createElement('label'),name=document.createElement('span'),output=document.createElement('output'),input=document.createElement('input');name.textContent=j.name;input.type='range';input.min=j.lower;input.max=j.upper;input.step=.005;input.value=Math.max(j.lower,Math.min(j.upper,0));output.textContent='0.0°';input.addEventListener('input',()=>{robot?.setJointValue(j.name,Number(input.value));output.textContent=(Number(input.value)*180/Math.PI).toFixed(1)+'°';});label.append(name,output,input);box.append(label);}
}
async function load(){
 const ticket=++revision;diagnostic.ready=false;diagnostic.model=model;diagnostic.side=side;diagnostic.errors=[];diagnostic.targetVisible=false;diagnostic.feedbackFresh=false;
 dispose(ghost);ghost=null;dispose(robot);robot=null;
 $('hand-model-status').textContent='正在加载 '+model.toUpperCase()+' 产品模型…';
 try{
  const r=await fetch(`/hand-models/${model}/${side}/model.json`,{cache:'no-store'});if(!r.ok)throw Error('模型资源不可用');const data=await r.json();if(ticket!==revision)return;definition=data;
  const manager=new THREE.LoadingManager();let candidate;
  manager.onError=url=>{if(ticket===revision)diagnostic.errors.push(url);};
  manager.onLoad=()=>{
   if(ticket!==revision){dispose(candidate);return;}
   if(diagnostic.errors.length){$('hand-model-status').textContent='模型加载失败，请重试切换型号。';return;}
   robot=candidate;scene.add(robot);diagnostic.meshCount=0;robot.traverse(x=>{if(x.isMesh)diagnostic.meshCount++;});
   if(model==='o6'){ghost=robot.clone(true);ghost.traverse(x=>{if(x.isMesh){x.geometry=x.geometry.clone();x.material=new THREE.MeshBasicMaterial({color:0xffb56e,transparent:true,opacity:.2,depthWrite:false});}});scene.add(ghost);update();}
   else{$('hand-model-status').textContent='L20 · '+(side==='left'?'左手':'右手')+' · 产品模型预览';l20Controls();}
   view();diagnostic.ready=true;
  };
  const loader=new URDFLoader(manager);loader.parseCollision=false;candidate=loader.parse(data.urdf,'');
 }catch(e){if(ticket===revision){diagnostic.errors.push(e.message);$('hand-model-status').textContent='模型加载失败：'+e.message;}}
}
$('hand-model-select').addEventListener('change',()=>{
 model=$('hand-model-select').value;const preview=model==='l20';document.body.classList.toggle('model-preview-only',preview);$('l20-preview').hidden=!preview;$('model-side-label').hidden=!preview;$('hand-target-visible').disabled=preview;
 side=preview?$('hand-model-side').value:(state?.side||side);
 $('hand-model-note').textContent=preview?'L20 官方产品模型，可旋转、缩放并独立调整预览关节。切换模型不会发送动作。':'拖动旋转 · 滚轮缩放 · 右键平移。O6 原始反馈按关节范围近似映射，不用于碰撞判断。';
 document.dispatchEvent(new CustomEvent('hand-model-selected',{detail:{model}}));load();
});
$('hand-model-side').addEventListener('change',()=>{if(model==='l20'){side=$('hand-model-side').value;load();}});
$('hand-target-visible').addEventListener('change',update);
$('l20-reset').addEventListener('click',()=>{if(model!=='l20'||!robot)return;for(const input of $('l20-joints').querySelectorAll('input')){input.value=Math.max(Number(input.min),Math.min(Number(input.max),0));input.dispatchEvent(new Event('input'));}view();});
for(const button of document.querySelectorAll('[data-hand-view]'))button.addEventListener('click',()=>view(button.dataset.handView));
document.addEventListener('hand-model-state',e=>{state=e.detail;update();});
load();
