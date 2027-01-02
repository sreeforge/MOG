import * as T from "./three.module.js";
import {campus,feeders,highlight} from "./twin-campus.js";
import {dispose,renderer,renderSize} from "./twin-geometry.js";

// Original contour field for visual orientation only. No implied terrain survey.
function ground() {
  const material=new T.ShaderMaterial({
    uniforms:{visibleLines:{value:1}},
    vertexShader:`varying vec2 coord;
      void main(){
        coord=(modelMatrix*vec4(position,1.)).xz;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
      }`,
    fragmentShader:`varying vec2 coord;
      uniform float visibleLines;
      float height(vec2 p){
        return sin(.16*p.x+.048*p.y+sin(p.y*.095))*1.7+
          sin(.19*p.y+1.1*cos(p.x*.15))+
          .31*sin(.36*p.x+.24*p.y)+.27*cos(.37*p.y-.16*p.x);
      }
      float grid(float a){
        return 1.-smoothstep(0.,max(fwidth(a),.000001),abs(fract(a+.5)-.5));
      }
      void main(){
        float disk=length(coord*vec2(.73,.83));
        float fade=1.-smoothstep(58.,94.,disk);
        float h=height(coord);
        float relief=smoothstep(.7,1.6,abs(h));
        float grain=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711,.005837))));
        vec3 sea=vec3(.006,.059,.104);
        vec3 base=sea+fade*(vec3(.032,.065,.084)+.004*h+grain*.024);
        float contour=grid(h*.96);
        float graticule=max(grid(coord.x/8.),grid(coord.y/8.));
        vec3 surface=base+visibleLines*(vec3(.073,.16,.213)*contour*fade*(.5+relief*.4)
          +vec3(.022,.059,.086)*graticule*(1.-fade*.58));
        gl_FragColor=vec4(surface,1.);
      }`,
  });
  const mesh=new T.Mesh(new T.PlaneGeometry(18000,18000),material);
  mesh.rotation.x=-Math.PI/2;
  mesh.position.y=-.67;
  return mesh;
}

export function threeSite(canvas,data) {
  const gpu=renderer(canvas);
  const scene=new T.Scene();
  const camera=new T.OrthographicCamera(-1,1,1,-1,1,16000);
  const terrain=ground();
  const {buildings,shell,cutaway,runway,pad}=campus(data), paths=feeders(data), branch=feeders(data,true);
  const ambient=new T.HemisphereLight(0xc8deff,0x586882,1.23);
  const key=new T.DirectionalLight(0xfff0d7,2.45);
  key.position.set(-52,104,34);
  const rim=new T.DirectionalLight(0xb1ceff,1.64);
  rim.position.set(20,32,-84);
  if (data.theme) {
    gpu.shadowMap.enabled=true;
    gpu.shadowMap.type=T.PCFShadowMap;
    gpu.shadowMap.autoUpdate=false;
    gpu.shadowMap.needsUpdate=true;
    key.castShadow=true;
    key.shadow.mapSize.set(2048,2048);
    Object.assign(key.shadow.camera,{left:-111,right:111,bottom:-109,top:109,near:.5,far:300});
    key.shadow.camera.updateProjectionMatrix();
    key.shadow.bias=-.00019;
    key.shadow.normalBias=.065;
  }
  scene.add(buildings,shell,cutaway,runway,pad,paths,branch,terrain,ambient,key,rim);
  let selection=null, selected=null;
  function draw(v) {
    const {width:w,height:h,center,span,yaw,pitch,focus,warning,layers}=v;
    renderSize(gpu,w,h);
    const width=span, height=span*h/w;
    const d=Math.max(240,span*1.25);
    camera.position.set(center[0]+d*Math.cos(pitch)*Math.sin(yaw),
      center[1]+d*Math.sin(pitch),center[2]+d*Math.cos(pitch)*Math.cos(yaw));
    camera.lookAt(...center);
    Object.assign(camera,{left:-width/2,right:width/2,top:height/2,bottom:-height/2,
                         near:Math.max(.1,d-6000),far:d+6000});
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    if (cutaway.visible!==layers.inside) {
      cutaway.visible=layers.inside;
      gpu.shadowMap.needsUpdate=true;
    }
    shell.visible=!layers.inside;
    runway.visible=!v.impact?.includes("L-PLANE");
    pad.visible=!v.impact?.includes("L-HELI");
    paths.visible=layers.power;
    branch.visible=layers.power && layers.inside;
    terrain.material.uniforms.visibleLines.value=layers.terrain?1:0;
    terrain.position.y=data.floor-.67;
    if (selected!==focus) {
      if (selection) {scene.remove(selection);dispose(selection);selection=null;}
      selected=focus;
      if (data.locations.has(focus)) {
        const [w,d]=data.size(focus);
        selection=highlight(data.locations.get(focus),w,d,warning);
        scene.add(selection);
      }
    }
    gpu.render(scene,camera);
    canvas.dataset.triangles=String(gpu.info.render.triangles);
    canvas.dataset.calls=String(gpu.info.render.calls);
    return ([x,y,z])=>{
      const screen=new T.Vector3(x,y,z).project(camera);
      return [(screen.x+1)*w/2,(1-screen.y)*h/2,screen.z];
    };
  }
  function destroy() {
    dispose(scene);gpu.dispose();
    if (!gpu.getContext().isContextLost()) gpu.forceContextLoss();
  }
  return {draw,destroy};
}
