import {visualMetadata, visualUrdf, visualBase} from '/vendor/p7-o6-model.js';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import URDFLoader from 'urdf-loader';
import {interpolatePose} from './teaching-pose-state.mjs';
import {freshJoint, jointLabel, modelAngle} from './control-state.mjs';

export class ArmViewer {
  constructor(element, onSelect, options={}) {
    this.element = element; this.onSelect = onSelect; this.selected = 'arm_right_R6_Joint';
    this.markers = new Map(); this.missing = new Set(); this.ready = false;
    this.latest = null; this.hands = null; this.previewTarget = null;
    this.options=options;this.inViewport=true;
    if(options.visibleOnly)new IntersectionObserver(entries=>{this.inViewport=entries[0].isIntersecting;}).observe(element);
    this.ui=id=>options.ui?.[id]||document.getElementById(id);
    this.diagnostics = {modelReady:false, meshErrors:[], positions:{}, missing:[]};
    if(!options.ui)window.controlViewerDiagnostics=this.diagnostics;
  }
  async init() {
    const response = await fetch('/api/model');
    if (!response.ok) throw Error('模型元数据无法读取');
    this.metadata = {...await response.json(), ...visualMetadata};
    this.ui('model-info').textContent = `P7 双臂 + O6 双手 · 新版模型 · ${this.metadata.link_count} links`;
    const el = this.element;
    this.scene = new THREE.Scene();
    this.renderer = new THREE.WebGLRenderer({antialias:true, alpha:true});
    if(this.options.softwareFrameInterval){
      const gl=this.renderer.getContext(),debug=gl.getExtension('WEBGL_debug_renderer_info');
      const device=debug?gl.getParameter(debug.UNMASKED_RENDERER_WEBGL):'';
      if(/swiftshader|llvmpipe|software/i.test(device))this.options.frameInterval=this.options.softwareFrameInterval;
      this.diagnostics.renderer=device;
    }
    this.renderer.setPixelRatio(Math.min(devicePixelRatio,this.options.pixelRatio??1.6));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    el.append(this.renderer.domElement);
    this.camera = new THREE.PerspectiveCamera(38,1,0.01,100);
    this.camera.up.set(0,0,1);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.scene.add(new THREE.HemisphereLight(0xd9f3ff,0x526176,2.8));
    const key = new THREE.DirectionalLight(0xffffff,3); key.position.set(3,-4,5); this.scene.add(key);
    const fill = new THREE.DirectionalLight(0xa0dcec,1); fill.position.set(-2,3,2); this.scene.add(fill);
    const grid = new THREE.GridHelper(4,40,0x42606d,0x253e4c); grid.rotation.x = Math.PI/2; this.scene.add(grid);
    this.axes = new THREE.AxesHelper(0.11); this.axes.renderOrder=3; this.scene.add(this.axes);
    if(this.options.editPose){
      this.jointHandle=new THREE.Mesh(new THREE.TorusGeometry(.12,.009,12,64),new THREE.MeshBasicMaterial({color:0xffbd68,depthTest:false,transparent:true,opacity:.95}));
      this.jointHandle.visible=false;this.jointHandle.renderOrder=10;this.scene.add(this.jointHandle);this.installJointDragging();
    }
    new ResizeObserver(() => {
      const w=el.clientWidth, h=el.clientHeight;
      this.renderer.setSize(w,h); this.camera.aspect=w/h; this.camera.updateProjectionMatrix();
    }).observe(el);
    let down=null;
    this.renderer.domElement.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY];});
    this.renderer.domElement.addEventListener('pointerup',e=>{
      if(this.wasJointDrag){this.wasJointDrag=false;return;}
      if (!down || Math.hypot(e.clientX-down[0],e.clientY-down[1])>5 || !this.model) return;
      const bounds=this.renderer.domElement.getBoundingClientRect();
      const ray=new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2((e.clientX-bounds.left)/bounds.width*2-1,1-(e.clientY-bounds.top)/bounds.height*2),this.camera);
      for(const hit of ray.intersectObject(this.posePreview&&this.ghost?.visible?this.ghost:this.model,true)) {
        const name=this.armAncestor(hit.object);
        if(name){this.onSelect(name);break;}
      }
    });
    let last=0;
    this.renderer.setAnimationLoop(t=>{
      if(document.hidden || !this.inViewport || t-last<(this.options.frameInterval??32)) return;
      this.controls.update(); this.renderer.render(this.scene,this.camera); this.placeMarkers();
      // Leave idle time after costly software-rendered frames for feedback/UI.
      last=performance.now();
    });
    const manager=new THREE.LoadingManager();
    manager.setURLModifier(url => url.includes('/assets/') ? url + (url.includes('?') ? '&' : '?') + 'model=p7-o6-20261101' : url);
    manager.onProgress=(_url,loaded,total)=>{this.ui('model-progress').textContent=`加载模型 ${loaded} / ${total}`;};
    manager.onError=url=>this.diagnostics.meshErrors.push(url);
    manager.onLoad=()=>{
      if(!this.model) return;
      if(this.diagnostics.meshErrors.length) {this.ui('model-progress').textContent='部分网格加载失败，请刷新重试';return;}
      this.model.traverse(mesh=>{
        if(!mesh.isMesh) return;
        const materials=Array.isArray(mesh.material)?mesh.material:[mesh.material];
        const clones=materials.map(m=>{const clone=m.clone();clone.userData.originalColor=clone.color?.clone();clone.userData.originalEmissive=clone.emissive?.clone();return clone;});
        mesh.material=Array.isArray(mesh.material)?clones:clones[0];
      });
      this.ghost=this.model.clone(true);
      this.ghost.traverse(mesh=>{if(mesh.isMesh){mesh.material=new THREE.MeshBasicMaterial({color:0xefb366,transparent:true,opacity:0.27,depthWrite:false});mesh.renderOrder=2;}});
      this.ghost.visible=false;this.scene.add(this.ghost);
      this.ready=true;this.diagnostics.modelReady=true;this.diagnostics.linkCount=Object.keys(this.model.links).length;
      this.ui('model-progress').hidden=true;
      for(const joint of this.metadata.joints.filter(j=>j.group.startsWith('arm_'))){
        const button=document.createElement('button');button.className='joint-marker';
        button.textContent=joint.name.includes('_right_')?'R'+joint.name.match(/R(\d)/)[1]:'L'+joint.name.match(/L(\d)/)[1];
        button.title=jointLabel(joint.name);button.setAttribute('aria-label',`在模型中选择${jointLabel(joint.name)}`);
        button.onclick=()=>this.onSelect(joint.name);this.ui('joint-markers').append(button);
        this.markers.set(joint.name,button);
      }
      this.update(this.latest,this.hands,this.selected,this.previewTarget,this.elapsed||0);this.recenter();
    };
    const loader=new URDFLoader(manager);loader.parseCollision=false;
    try { this.model=loader.parse(visualUrdf,visualBase); this.scene.add(this.model); } catch(error) { this.ui('model-progress').textContent='模型加载失败：'+error.message; }
  }
  armAncestor(object) {
    for(let node=object;node;node=node.parent) if(node.isURDFJoint && /^arm_(left_L|right_R)\d_Joint$/.test(node.name)) return node.name;
    return null;
  }
  hasAncestor(object,names) {
    for(let node=object;node;node=node.parent) if(names.has(node.name)) return true;
    return false;
  }
  setPosePreview(pose){
    this.posePreview=pose;
    if(!this.ready)return;
    this.updateReturnPath(pose?.returnPath);
    if(!pose){this.update(this.latest,this.hands,this.selected,this.previewTarget,this.elapsed||0);return;}
    this.applyPosePreview();
  }
  updateReturnPath(path){
    if((path?.id||null)===(this.returnPathId||null))return;
    if(this.returnPathLines)for(const line of this.returnPathLines){this.scene.remove(line);line.geometry.dispose();line.material.dispose();}
    this.returnPathLines=[];this.returnPathId=path?.id||null;this.diagnostics.returnPathSamples=0;
    if(!path)return;
    const points={left:[],right:[]};
    for(let i=0;i<=64;i++){
      const q=interpolatePose(path.starts,path.targets,i/64),positions={...this.basePositions};
      for(const [n,v] of Object.entries(q))positions[n]=modelAngle(this.latest?.joints?.[n],v,n);
      this.ghost.setJointValues(positions);this.ghost.updateMatrixWorld(true);
      for(const side of ['left','right'])points[side].push(this.ghost.joints[`arm_${side}_${side==='left'?'L':'R'}7_Joint`].getWorldPosition(new THREE.Vector3()));
    }
    for(const [side,color] of [['left',0x64e2df],['right',0xffb96a]]){
      const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints(points[side]),new THREE.LineBasicMaterial({color,transparent:true,opacity:.95,depthTest:false}));
      line.renderOrder=4;this.scene.add(line);this.returnPathLines.push(line);
    }
    this.diagnostics.returnPathSamples=65;
  }
  applyPosePreview(){
    if(!this.posePreview||!this.ready)return;
    this.updateReturnPath(this.posePreview.returnPath);
    const positions={...this.basePositions};
    for(const [n,v] of Object.entries(this.posePreview.targets||{}))if(Number.isFinite(v)&&this.model.joints[n])positions[n]=modelAngle(this.latest?.joints?.[n],v,n);
    const suffixes=['thumb_cmc_pitch','thumb_cmc_yaw','index_mcp_pitch','middle_mcp_pitch','ring_mcp_pitch','pinky_mcp_pitch'];
    for(const side of ['left','right']){
      const raw=this.posePreview.handRaw?.[side];if(!raw)continue;
      suffixes.forEach((suffix,i)=>{const j=this.metadata.joints.find(j=>j.group==='hand_'+side&&j.name.endsWith(suffix));if(j&&Number.isFinite(raw[i]))positions[j.name]=j.lower+(255-Math.max(0,Math.min(255,raw[i])))/255*(j.upper-j.lower);});
    }
    this.ghost.visible=true;this.ghost.setJointValues(positions);
    this.ghost.traverse(mesh=>{if(mesh.isMesh){mesh.visible=!!this.armAncestor(mesh);mesh.material.opacity=.65;}});
    this.ghost.updateMatrixWorld(true);
    this.updateHandle();
    Object.assign(this.diagnostics,{previewPositions:positions,previewMotorTargets:{...this.posePreview.targets},posePreviewMode:this.posePreview.mode,dragEnabled:!!this.jointHandle?.visible});
  }
  updateHandle(){
    if(!this.jointHandle)return;
    const joint=this.ghost?.joints[this.selected];
    this.jointHandle.visible=!!(joint&&this.posePreview?.editable);
    if(!this.jointHandle.visible)return;
    const axis=joint.axis.clone().applyQuaternion(joint.getWorldQuaternion(new THREE.Quaternion())).normalize();
    joint.getWorldPosition(this.jointHandle.position);
    this.jointHandle.quaternion.setFromUnitVectors(new THREE.Vector3(0,0,1),axis);
    this.jointHandle.updateMatrixWorld(true);
    this.axes.position.copy(this.jointHandle.position);
  }
  installJointDragging(){
    const canvas=this.renderer.domElement;
    const rayFor=e=>{const r=canvas.getBoundingClientRect(),ray=new THREE.Raycaster();ray.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,1-(e.clientY-r.top)/r.height*2),this.camera);return ray;};
    const end=e=>{if(!this.jointDrag)return;this.jointDrag=null;this.controls.enabled=true;if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);this.options.onPoseDrag?.({phase:'end',joint:this.selected});};
    canvas.addEventListener('pointerdown',e=>{
      if(e.button!==0||!this.jointHandle?.visible)return;
      const ray=rayFor(e);if(!ray.intersectObject(this.jointHandle).length)return;
      e.preventDefault();e.stopImmediatePropagation();
      const center=this.jointHandle.position.clone(),normal=new THREE.Vector3(0,0,1).applyQuaternion(this.jointHandle.quaternion),plane=new THREE.Plane().setFromNormalAndCoplanarPoint(normal,center),point=ray.ray.intersectPlane(plane,new THREE.Vector3());
      this.jointDrag={joint:this.selected,center,normal,plane,last:point?.sub(center).normalize(),fallback:Math.abs(ray.ray.direction.dot(normal))<.1,lastY:e.clientY,value:this.posePreview.targets[this.selected]};
      this.wasJointDrag=true;this.controls.enabled=false;canvas.setPointerCapture(e.pointerId);this.options.onPoseDrag?.({phase:'start',joint:this.selected});
    },true);
    canvas.addEventListener('pointermove',e=>{
      const d=this.jointDrag;if(!d)return;e.preventDefault();e.stopImmediatePropagation();
      let delta=0;
      if(d.fallback){delta=(d.lastY-e.clientY)*Math.PI/720;d.lastY=e.clientY;}
      else{const p=rayFor(e).ray.intersectPlane(d.plane,new THREE.Vector3());if(!p)return;const v=p.sub(d.center).normalize();if(d.last)delta=Math.atan2(d.normal.dot(d.last.clone().cross(v)),d.last.dot(v));d.last=v;}
      d.value+=delta/modelAngle(this.latest?.joints?.[d.joint],1,d.joint);
      this.options.onPoseDrag?.({phase:'change',joint:d.joint,value:d.value});
      d.value=this.posePreview?.targets?.[d.joint]??d.value;
    },true);
    canvas.addEventListener('pointerup',end,true);canvas.addEventListener('pointercancel',end,true);canvas.addEventListener('lostpointercapture',end);
  }
  update(state,hands,selected,previewTarget,elapsed=0) {
    this.latest=state;this.hands=hands;this.selected=selected;this.previewTarget=previewTarget;this.elapsed=elapsed;
    if(!this.ready) return;
    this.missing.clear();const positions={};
    const handFresh=hands && ['live','partial'].includes(hands.status) && (hands.age_s||0)+(performance.now()-(hands.receivedAt||0))/1000<2;
    for(const joint of this.metadata.joints){
      if(joint.group.startsWith('arm_')){
        const sample=state?.joints[joint.name];
        if(freshJoint(sample,state,elapsed)) positions[joint.name]=modelAngle(sample,sample.position,joint.name);
        else {positions[joint.name]=Math.min(joint.upper,Math.max(joint.lower,0));this.missing.add(joint.name);}
      }else{
        positions[joint.name]=handFresh && Number.isFinite(hands.positions[joint.name])?hands.positions[joint.name]:Math.min(joint.upper,Math.max(joint.lower,0));
      }
    }
    this.model.setJointValues(positions);
    this.basePositions=positions;
    this.model.traverse(mesh=>{
      if(!mesh.isMesh) return;
      const missing=this.hasAncestor(mesh,this.missing);
      const active=this.hasAncestor(mesh,new Set([selected]));
      for(const material of Array.isArray(mesh.material)?mesh.material:[mesh.material]){
        if(material.color && material.userData.originalColor) material.color.copy(material.userData.originalColor);
        if(material.emissive && material.userData.originalEmissive) material.emissive.copy(material.userData.originalEmissive);
        if(missing) {material.color?.setHex(0x596574);material.emissive?.setHex(0x000000);}
        else if(active) material.emissive?.setHex(0x103f45);
      }
    });
    this.model.updateMatrixWorld(true);
    const joint=this.model.joints[selected];
    if(joint) {joint.getWorldPosition(this.axes.position);joint.getWorldQuaternion(this.axes.quaternion);}
    this.ghost.visible=Number.isFinite(previewTarget) && !this.missing.has(selected);
    if(this.ghost.visible){
      this.ghost.setJointValues(positions);this.ghost.setJointValue(selected,modelAngle(state?.joints[selected],previewTarget,selected));
      this.ghost.traverse(mesh=>{if(mesh.isMesh){mesh.visible=this.hasAncestor(mesh,new Set([selected]));mesh.material.opacity=.27;}});
    }
    if(this.posePreview)this.applyPosePreview();
    else if(this.jointHandle){this.jointHandle.visible=false;Object.assign(this.diagnostics,{posePreviewMode:null,previewMotorTargets:null,dragEnabled:false});}
    for(const [name,button] of this.markers){button.classList.toggle('selected',name===selected);button.classList.toggle('missing',this.missing.has(name));button.setAttribute('aria-pressed',String(name===selected));}
    Object.assign(this.diagnostics,{positions,missing:[...this.missing],selected,previewTarget:this.ghost.visible?previewTarget:null,previewOnly:true});
  }
  recenter(view='orbit') {
    if(!this.ready) return;
    this.model.updateMatrixWorld(true);
    const box=new THREE.Box3().setFromObject(this.model);const center=box.getCenter(new THREE.Vector3());const size=box.getSize(new THREE.Vector3());
    const radius=Math.max(size.x,size.y,size.z)*1.45;
    this.controls.target.copy(center);
    if(view==='front')this.camera.position.set(center.x+radius*1.2,center.y,center.z+radius*.15);
    else if(view==='side')this.camera.position.set(center.x,center.y-radius*1.2,center.z+radius*.15);
    else this.camera.position.set(center.x+radius,center.y-radius*.8,center.z+radius*.35);
    this.controls.update();
  }
  placeMarkers() {
    if(!this.ready)return;
    const occupied=[];const w=this.element.clientWidth,h=this.element.clientHeight;
    for(const [name,button] of this.markers){
      const point=(this.posePreview?this.ghost:this.model).joints[name].getWorldPosition(new THREE.Vector3()).project(this.camera);
      if(point.z>1 || point.z< -1){button.hidden=true;continue;}
      let x=(point.x+1)*w/2,y=(1-point.y)*h/2;
      const shift=name.includes('_right_')?-13:13;x+=shift;
      for(const p of occupied)if(Math.abs(p.x-x)<24 && Math.abs(p.y-y)<24)y=p.y+25;
      button.hidden=x<12||x>w-12||y<42||y>h-30;
      button.style.left=`${x}px`;button.style.top=`${y}px`;occupied.push({x,y});
    }
    if(this.jointHandle?.visible){
      this.diagnostics.dragRing=Array.from({length:32},(_,i)=>{const a=i/32*Math.PI*2,p=new THREE.Vector3(.12*Math.cos(a),.12*Math.sin(a),0).applyMatrix4(this.jointHandle.matrixWorld).project(this.camera);return {x:(p.x+1)*w/2,y:(1-p.y)*h/2};});
    }else this.diagnostics.dragRing=[];
  }
}
