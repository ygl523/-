import * as THREE from 'three';
const $ = id => document.getElementById(id);
const fmt = v => v?.map(x => (x*100).toFixed(1)).join(' / ') || '—';

export class WorldScene {
  constructor(robot) {
    this.root = new THREE.Group();
    this.root.name = 'calibrated-scene';
    robot.links.base_base_link.add(this.root);
    this.cameraGroup = new THREE.Group(); this.cloudGroup = new THREE.Group();
    this.root.add(this.cameraGroup, this.cloudGroup);
    this.robot = {}; this.state = null; this.cameraKey = null;
  }
  clearGroup(group) {
    for(const child of [...group.children]) {
      child.traverse(node => {node.geometry?.dispose(); if(node.material) for(const m of [node.material].flat()) m.dispose();});
      group.remove(child);
    }
  }
  update(state) {
    this.state = state;
    this.robot = state.robot || {};
    if(this.robot.telemetry_to_physical_signs) this.telemetrySigns=this.robot.telemetry_to_physical_signs;
    this.expired = false;
    const age = Date.now()/1000-state.published_at_unix;
    const fresh = age >= -1 && age < 3;
    const framesFresh = fresh && Date.now()/1000-state.observed_at_unix < 3;
    const key = JSON.stringify((state.cameras || []).map(c => [c.serial,c.T_base_camera,c.intrinsics]));
    if(key !== this.cameraKey) {
      this.cameraKey = key; this.clearGroup(this.cameraGroup);
      for(const c of state.cameras || []) {
        if(!c.T_base_camera || !c.intrinsics) continue;
        const rig = new THREE.Group(); rig.matrixAutoUpdate = false;
        rig.matrix.set(...c.T_base_camera.flat());
        const body = new THREE.Mesh(new THREE.BoxGeometry(.08,.035,.025),new THREE.MeshStandardMaterial({color:0x58d5ef,metalness:.35,roughness:.5}));
        rig.add(body, new THREE.AxesHelper(.075));
        const p = c.intrinsics.intrinsic, w = c.intrinsics.width, h = c.intrinsics.height;
        const z = .7, corners = [[0,0],[w,0],[w,h],[0,h]].map(([u,v]) => new THREE.Vector3((u-p.cx)/p.fx*z,(v-p.cy)/p.fy*z,z));
        const lines = [];
        corners.forEach((v,i) => lines.push(new THREE.Vector3(),v,v,corners[(i+1)%4]));
        rig.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lines),new THREE.LineBasicMaterial({color:0x58d5ef,transparent:true,opacity:.45})));
        this.cameraGroup.add(rig);
      }
    }
    this.clearGroup(this.cloudGroup);
    if(framesFresh) for(const object of state.objects || []) {
      if(!object.point_count) continue;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position',new THREE.Float32BufferAttribute(object.points_m.flat(),3));
      const colors = [];
      for(const rgb of object.colors_rgb) {const color = new THREE.Color().setRGB(...rgb.map(x => x/255),THREE.SRGBColorSpace); colors.push(color.r,color.g,color.b);}
      geometry.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));
      this.cloudGroup.add(new THREE.Points(geometry,new THREE.PointsMaterial({size:.004,vertexColors:true})));
      const bounds = new THREE.Box3().setFromBufferAttribute(geometry.getAttribute('position'));
      this.cloudGroup.add(new THREE.Box3Helper(bounds,0x7de0ad));
    }
    this.renderEntities(fresh,framesFresh);
    window.dashboardDiagnostics.scene = {fresh,framesFresh,cameras:this.cameraGroup.children.length,
      objects:framesFresh?(state.objects || []).length:0,points:framesFresh?(state.objects || []).reduce((a,b) => a+b.point_count,0):0,
      baseFrame:state.base_frame,robotJoints:this.robot.joint_count};
  }
  renderEntities(fresh,framesFresh) {
    const entities = $('scene-entities'); entities.replaceChildren();
    const add = (name,detail) => {const row=document.createElement('div');row.className='scene-entity';const title=document.createElement('strong'),text=document.createElement('span');title.textContent=name;text.textContent=detail;row.append(title,text);entities.append(row);};
    const robot = this.robot;
    add('机器人 · P7双臂 / O6双手',fresh && robot.joint_count ? `${robot.joint_count}/14轴实时反馈 · ${robot.enabled_count}/14轴已使能${robot.moving?' · 运动中':''} · 手部读数近似映射`:'等待机械臂反馈');
    for(const c of this.state.cameras || []) {
      add(c.label,c.calibrated?`已标定 · XYZ ${fmt(c.translation_m)} cm · 残差 ${c.trans_std_mm.toFixed(2)} mm / ${c.rot_dev_deg_mean.toFixed(2)}°`:'外参待标定 · 在线状态见下方相机视野');
    }
    if(framesFresh && this.state.objects?.length) for(const [i,o] of this.state.objects.entries()) {
      add(`杯子 ${i+1} · ${(o.confidence*100).toFixed(1)}%`,`${o.point_count}点 / ${o.valid_depth_count}有效深度 · 中位 XYZ ${fmt(o.centroid_m)} cm${o.point_count?'':' · 框内无有效深度'}`);
    } else add('场景物体',framesFresh?this.state.point_cloud_reason:'等待新鲜识别与深度帧');
    $('scene-badge').textContent=fresh?'实时场景':'场景过期';$('scene-badge').className=`pill ${fresh?'good':'warning'}`;
    $('scene-meta').textContent=framesFresh?`335L源帧 ${this.state.source_frame_id} · RGB-D配准 · 肩部坐标系 / m`:(this.state.point_cloud_reason || '场景服务连接中');
  }
  positions() {
    const stamp = this.robot.timestamp_unix;
    return stamp && Date.now()/1000-stamp < 2.5 ? this.robot.urdf_joint_positions || {} : {};
  }
  jointPosition(name,feedback) {
    if(Number.isFinite(feedback) && this.telemetrySigns?.[name]) return feedback*this.telemetrySigns[name];
    return this.positions()[name] ?? feedback;
  }
  expire() {
    if(this.state && Date.now()/1000-this.state.published_at_unix >= 3 && !this.expired) {this.expired=true;this.update({...this.state,objects:[],robot:{}});}
  }
  focus(camera,controls) {
    this.root.updateWorldMatrix(true,true);
    const target=this.root.localToWorld(new THREE.Vector3(.25,0,-.18));
    controls.target.copy(target);camera.position.copy(target).add(new THREE.Vector3(1.15,-1.05,.65));controls.update();
  }
}
