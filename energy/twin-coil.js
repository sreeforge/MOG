// An abstract cutaway of windings and light. This is a decorative illustration.
import * as T from "./three.module.js";
import {Parts,dispose,renderer,renderSize,tau} from "./twin-geometry.js";

const titanium=0x82959d, dark=0x25363e, line=0xb3c0c1, copper=0xce6228;
function assembly(concept) {
  const p=new Parts();
  const core=concept?0x047483:0x05ccb6;
  const panel=concept?copper:0x326572;
  const root=new T.Group();
  function ring(radius,tube,y,color,emission=0,scale=1) {
    const m=new T.MeshStandardMaterial({color,roughness:.31,metalness:.44,
      emissive:emission?color:0,emissiveIntensity:emission});
    const part=new T.Mesh(new T.TorusGeometry(radius,tube,16,96),m);
    part.rotation.x=Math.PI/2;part.scale.z=scale;part.position.y=y;
    root.add(part);
  }
  if(concept) {
    // The emitter is only a visual detail of the Arc Reactor. Static artwork
    // and WebGL share the same silhouette if a context is unavailable.
    const light=new T.ShaderMaterial({
      vertexShader:`varying vec2 coord;
        void main(){coord=uv*2.-1.; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader:`varying vec2 coord;
        void main(){
          float d=length(coord);
          vec3 c=mix(vec3(1.),vec3(.24,1.,1.),smoothstep(.32,.92,d));
          c=mix(c,vec3(.02,.53,.86),smoothstep(.88,1.,d));
          gl_FragColor=vec4(c,1.);
        }`
    });
    const surface=new T.Mesh(new T.CircleGeometry(1.79,80),light);
    surface.rotation.x=-Math.PI/2;
    surface.position.y=1.18;
    root.add(surface);
    ring(1.82,.1,1.19,0x01cbe7,.75);
    ring(1.95,.11,1.26,0x16495b);
    ring(1.94,.05,1.39,0xa7edf7);
    ring(1.83,.03,1.35,0x53eeff,.95);
    p.flare(0,1.56,0,6.2,4.8,0x36cdff);
  }
  ring(3.56,1.6,-.15,dark,0,.82);
  ring(3.54,1.48,.04,0x354847);
  ring(3.58,.85,1.01,core,.66);
  ring(3.6,.77,1.09,0x16a9b2,.14);
  for(const r of [2.1,2.31,2.59,4.46,4.71,4.92]) {
    ring(r,.087,1.52,r<2.4?dark:line);
    ring(r,.05,-1.04,titanium);
  }
  for (const r of [2.23,4.71]) {
    ring(r,.24,1.26,0x314950);
    ring(r,.035,1.48,0xc4edf2);
  }
  for (const y of [-.98,-.78,.73,1]) ring(5.03,.107,y,y>0?line:0x273a45);
  for(const y of [.39,-.36]) ring(5.12,.049,y,0x5e706e);
  for(let i=0;i<112;i++) {
    const t=i/112*tau,c=Math.cos(t),s=Math.sin(t);
    const band=i%14;
    function piece(r,y,w,h,d,color,type="metal",theta=0) {
      p.box(c*r,y,-s*r,w,h,d,color,[0,t,theta,"YXZ"],type);
    }
    piece(2.18,.21,.36,2.49,.147,band===0?line:dark);
    piece(4.63,1.14,.52,.69,.21,band===1?line:0x52636a);
    if (band>3 && band<13) {
      // Shallow luminous field ribs over an emissive torus.
      for(let j=0;j<8;j++) {
        const a=(j+.5)*Math.PI/8;
        const r=3.56+Math.cos(a)*.885,y=1.05+Math.sin(a)*.89;
        piece(r,y,.362,.067,.052,j<2?0x66f9fa:0x9bffff,"light",a-Math.PI/2);
      }
      piece(5.07,-.03,.29,1.93,.142,panel);
      piece(5.19,-.06,.19,1.55,.084,concept?0xe49460:line);
      piece(5.04,.93,.35,.16,.132,titanium);
      if(i%4===0) p.flare(3.58*c,1.91,-3.58*s,1,1.25,core);
    } else if (band===1) {
      piece(5.21,0,.37,2.65,1.02,dark);
      piece(5.4,.16,.13,2.19,.89,titanium);
      piece(5.49,-.08,.064,1.12,.18,0x00dee8,"light");
      piece(4.85,1.44,1.02,.47,.93,titanium);
      piece(4.88,1.66,.73,.09,.58,line);
      piece(2.43,1.48,.7,.46,.66,titanium);
      for(const dr of [2.41,4.75,5.04]) {
        p.round(dr*c,1.74,-dr*s,.085,.18,dark,"y","metal","bolt");
        p.round(dr*c,1.84,-dr*s,.048,.022,line,"y","metal","bolt");
      }
      p.flare(5.58*c,-.03,-5.58*s,.41,1.38,core);
    }
  }
  root.add(p.build());
  return root;
}

export function coil(mount,concept) {
  mount.classList.remove("illustration");
  const canvas=document.createElement("canvas");
  canvas.setAttribute("aria-hidden","true");
  const device=renderer(canvas);
  mount.replaceChildren(canvas);
  const scene=new T.Scene(), object=assembly(concept);
  const camera=new T.OrthographicCamera(-6,6,6,-6,1,70);
  camera.position.set(0,concept?15:13,19);
  camera.lookAt(0,0,0);
  const sun=new T.DirectionalLight(0xffeee1,2.8);
  sun.position.set(-6,11,4);
  const edge=new T.DirectionalLight(0x9ae7f3,2.1);
  edge.position.set(5,7,-6);
  const spot=new T.PointLight(0x4fffef,14);
  spot.position.set(1,3,1);
  scene.add(object,new T.HemisphereLight(0xc4d2ef,0x2c3445,.89),sun,edge,spot);
  object.rotation.z=.19;
  let id=0, start=null;
  const render=()=>{
    id=0;
    const w=mount.clientWidth,h=mount.clientHeight;
    if (!w || !h) return;
    renderSize(device,w,h,390000);
    const span=Math.max(6.2,4.82*w/h);
    Object.assign(camera,{left:-span,right:span,top:span*h/w,bottom:-span*h/w});
    camera.updateProjectionMatrix();
    device.render(scene,camera);
  };
  const schedule=()=>{if (!id) id=requestAnimationFrame(render);};
  canvas.onpointerdown=e=>{start=[e.clientX,object.rotation.y];canvas.setPointerCapture(e.pointerId);};
  canvas.onpointermove=e=>{if (start) {object.rotation.y=start[1]+(e.clientX-start[0])*.014;schedule();}};
  canvas.onlostpointercapture=()=>{start=null;};
  let disposed=false;
  const lost=()=>{
    mount.classList.add("illustration");
    destroy();
  };
  canvas.addEventListener("webglcontextlost",lost,{once:true});
  const resize=new ResizeObserver(schedule);
  resize.observe(mount);
  render();
  function destroy(){
    if(disposed) return;
    disposed=true;
    canvas.removeEventListener("webglcontextlost",lost);
    resize.disconnect();
    cancelAnimationFrame(id);
    dispose(scene);device.dispose();
    if(!device.getContext().isContextLost()) device.forceContextLoss();
    canvas.remove();
  }
  return {destroy};
}
