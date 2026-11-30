import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import URDFLoader from './vendor/curdf/URDFLoader.js';
const host=document.getElementById('program-model'),status=document.getElementById('viewer-status');
const diagnostic=window.programmingViewer={ready:false,errors:[],meshes:0};
const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(36,1,.001,10);
camera.up.set(0,0,1);
let robot,definition,side='right',ticket=0,pose=window.programmingPose||{side:'right',raw:[245,255,245,245,245,245]};
let renderer;
try{renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});}catch(e){status.textContent='三维视图不可用；仍可通过下方六通道数值查看目标。';throw e;}
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));renderer.outputColorSpace=THREE.SRGBColorSpace;host.append(renderer.domElement);
const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.minDistance=.16;controls.maxDistance=1.3;
scene.add(new THREE.HemisphereLight(0xffffff,0x8e9ba6,2.6));
for(const [x,y,z] of [[1,-2,2],[-1,1,1]]){const light=new THREE.DirectionalLight(0xffffff,2.4);light.position.set(x,y,z);scene.add(light);}
const grid=new THREE.GridHelper(.5,16,0x819e9b,0xa2b2b5);grid.rotation.x=Math.PI/2;grid.material.transparent=true;grid.material.opacity=.28;scene.add(grid);
function resize(){const w=host.clientWidth,h=host.clientHeight;if(!w||!h)return;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();}
new ResizeObserver(resize).observe(host);
let visible=true,last=0;new IntersectionObserver(es=>visible=es[0].isIntersecting).observe(host);
renderer.setAnimationLoop(t=>{if(document.hidden||!visible||t-last<40)return;last=t;controls.update();renderer.render(scene,camera);});
function center(){if(!robot)return;robot.updateMatrixWorld(true);const box=new THREE.Box3().setFromObject(robot),c=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()),r=Math.max(size.x,size.y,size.z)*1.75;controls.target.copy(c);camera.position.set(c.x+r*.38,c.y-r,c.z+r*.25);grid.position.z=box.min.z-.003;controls.update();}
const channels=['thumb_cmc_pitch','thumb_cmc_yaw','index_mcp_pitch','middle_mcp_pitch','ring_mcp_pitch','pinky_mcp_pitch'];
function update(){if(!robot||!definition)return;const values={};channels.forEach((suffix,i)=>{const j=definition.joints.find(j=>j.name.endsWith(suffix));if(j)values[j.name]=j.lower+(255-pose.raw[i])/255*(j.upper-j.lower);});robot.setJointValues(values);diagnostic.raw=pose.raw;}
function dispose(object){if(!object)return;scene.remove(object);const g=new Set(),m=new Set(),tx=new Set();object.traverse(x=>{if(x.geometry)g.add(x.geometry);for(const a of [x.material].flat().filter(Boolean)){m.add(a);for(const v of Object.values(a))if(v?.isTexture)tx.add(v);}});g.forEach(x=>x.dispose());m.forEach(x=>x.dispose());tx.forEach(x=>x.dispose());}
async function load(){const current=++ticket;side=pose.side;diagnostic.ready=false;diagnostic.errors=[];status.hidden=false;status.textContent='正在加载 O6 '+(side==='left'?'左手':'右手')+'…';dispose(robot);robot=null;
 try{const response=await fetch(`/hand-models/o6/${side}/model.json`);if(!response.ok)throw Error('模型资源不存在');const data=await response.json();if(current!==ticket)return;definition=data;
 const manager=new THREE.LoadingManager();let candidate;
 manager.onError=url=>{if(current===ticket)diagnostic.errors.push(url);};
 manager.onLoad=()=>{if(current!==ticket){dispose(candidate);return;}if(diagnostic.errors.length){status.textContent='部分模型资源未加载，请刷新重试。';return;}robot=candidate;scene.add(robot);diagnostic.meshes=0;robot.traverse(x=>{if(x.isMesh)diagnostic.meshes++;});update();center();status.hidden=true;diagnostic.ready=true;};
 const loader=new URDFLoader(manager);loader.parseCollision=false;candidate=loader.parse(data.urdf,'');
 }catch(e){status.textContent='模型加载失败：'+e.message;diagnostic.errors.push(e.message);}
}
document.getElementById('center-model').addEventListener('click',center);
document.addEventListener('programming-pose',e=>{pose=e.detail;if(pose.side!==side)load();else update();});
load();
