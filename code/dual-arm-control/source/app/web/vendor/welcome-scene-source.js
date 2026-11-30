import * as THREE from 'three';
import URDFLoader from './curdf/URDFLoader.js';
import {visualUrdf,visualBase} from './p7-o6-model.js';
const host=document.getElementById('welcome-space'),status=document.getElementById('welcome-model-status');
const diagnostics=window.welcomeDiagnostics={ready:false,errors:[],meshCount:0};
const xml=new DOMParser().parseFromString(visualUrdf,'application/xml');
for(const node of [...xml.documentElement.children]){
 if(node.tagName==='link'&&!node.getAttribute('name').startsWith('hand_right_'))node.remove();
 if(node.tagName==='joint'&&(!node.querySelector('parent')?.getAttribute('link').startsWith('hand_right_')||!node.querySelector('child')?.getAttribute('link').startsWith('hand_right_')))node.remove();
}
const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(34,1,.001,10);
camera.up.set(0,0,1);
const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true});renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.2;host.append(renderer.domElement);
scene.add(new THREE.HemisphereLight(0xe9ffe6,0x2d5a62,3));
for(const [color,intensity,x,y,z] of [[0xffffff,4,-.5,-1,1],[0x8ce7db,3,1,.5,.3],[0xffdca2,2,-1,0,.1]]){const light=new THREE.DirectionalLight(color,intensity);light.position.set(x,y,z);scene.add(light);}
let robot,center=new THREE.Vector3(),extent=.25;
const turntable=new THREE.Group();scene.add(turntable);
const startAngle=0,turnDuration=36000;let turnElapsed=0;
function resize(){const w=host.clientWidth,h=host.clientHeight;renderer.setSize(w,h);camera.aspect=w/h;camera.clearViewOffset();camera.position.set(center.x+extent*.7,center.y-extent*2.1,center.z+extent*.5);camera.lookAt(center);camera.updateProjectionMatrix();if(w>600)camera.setViewOffset(w,h,-w*.27,0,w,h);else {camera.position.set(center.x+extent*.7,center.y-extent*4.5,center.z+extent*.5);camera.lookAt(center);camera.setViewOffset(w,h,-w*.12,h*.24,w,h);}}
new ResizeObserver(resize).observe(host);
const manager=new THREE.LoadingManager();manager.setURLModifier(url=>url.includes('/assets/')?url+'?model=welcome-o6-v1':url);
manager.onError=url=>{diagnostics.errors.push(url);status.textContent='模型资源加载失败 · 可直接进入平台';};
manager.onLoad=()=>{if(!robot||diagnostics.errors.length)return;robot.updateMatrixWorld(true);const box=new THREE.Box3().setFromObject(robot);center=box.getCenter(new THREE.Vector3());const size=box.getSize(new THREE.Vector3());extent=Math.max(size.x,size.y,size.z);robot.traverse(x=>{if(x.isMesh)diagnostics.meshCount++;});robot.position.sub(center);turntable.position.copy(center);turntable.rotation.z=startAngle;resize();diagnostics.rotationDegrees=0;diagnostics.ready=true;status.textContent='O6 · 灵巧手空间视图';};
const loader=new URDFLoader(manager);loader.parseCollision=false;robot=loader.parse(new XMLSerializer().serializeToString(xml),visualBase);turntable.add(robot);
const reduced=matchMedia('(prefers-reduced-motion: reduce)');let last=0;
document.addEventListener('visibilitychange',()=>{last=0;});
renderer.setAnimationLoop(t=>{
 if(document.hidden)return;
 if(last && t-last<50)return;
 const delta=last?Math.min(t-last,250):0;last=t;
 if(robot&&diagnostics.ready&&!reduced.matches){
  turnElapsed+=delta;
  const progress=(turnElapsed%turnDuration)/turnDuration;
  turntable.rotation.z=startAngle+Math.PI*2*progress;
  diagnostics.rotationDegrees=progress*360;
  diagnostics.completedTurns=Math.floor(turnElapsed/turnDuration);
  diagnostics.rotationMode='continuous';
 }
 renderer.render(scene,camera);
});
