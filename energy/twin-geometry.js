// Instanced primitives shared by the facility and the connector illustration.
// SI metres in the facility. Three.js x is east, y is up and z is south.
import * as T from "./three.module.js";

export const tau=2*Math.PI;
export function seed(n=27) {
  let s=n>>>0;
  return ()=>{s=(Math.imul(1664525,s)+1013904223)>>>0;return s/4294967296;};
}
export function dispose(root) {
  const resources=new Set();
  root.traverse(node=>{
    for (const v of [node.geometry,node.material,node.shadow?.map,node.isInstancedMesh?node:null]) {
      if (v) resources.add(v);
    }
  });
  for (const item of resources) item.dispose();
  root.clear();
}
export function renderer(canvas) {
  const config={alpha:true,antialias:true,powerPreference:"low-power",stencil:false,preserveDrawingBuffer:false};
  const context=canvas.getContext("webgl2",config);
  if (!context || context.isContextLost()) throw Error("webgl-unavailable");
  const device=new T.WebGLRenderer({...config,context,canvas});
  device.setClearColor(0,0);
  return device;
}
export function renderSize(device,w,h,limit=2100000) {
  const d=Math.min(Math.max(w<620?1.74:1.37,devicePixelRatio||1),1.8,Math.sqrt(limit/(w*h)));
  const width=Math.round(w*d),height=Math.round(h*d);
  if (device.domElement.width!==width || device.domElement.height!==height) device.setSize(width,height,false);
}
function foliage() {
  const rnd=seed(821);
  const positions=[], normals=[], colors=[];
  const v=(i,r,y)=>[r*Math.cos(i*tau/32),y,r*Math.sin(i*tau/32)];
  const points=Array.from({length:32},(_,i)=>v(i,i%2?.96+rnd()*.26:.46+rnd()*.23,-.18-rnd()*.49));
  for (let j=0;j<32;j++) {
    const n=new T.Vector3(), a=points[j], b=points[(j+1)%32], top=v(j,.22,.41+rnd()*.31);
    n.crossVectors(new T.Vector3(...b).sub(new T.Vector3(...top)),
                   new T.Vector3(...a).sub(new T.Vector3(...top))).normalize();
    const q=.6+.92*rnd();
    positions.push(...top,...b,...a);normals.push(...n,...n,...n);
    colors.push(.34,.39,.42,q,q,q,q*.49,q*.65,q*.65);
  }
  const geo=new T.BufferGeometry();
  for (const [name,data] of [["position",positions],["normal",normals],["color",colors]])
    geo.setAttribute(name,new T.Float32BufferAttribute(data,3));
  return geo;
}
const shapes={
  box:()=>new T.BoxGeometry(1,1,1), post:()=>new T.CylinderGeometry(1,1,1,7),
  round:()=>new T.CylinderGeometry(1,1,1,20),bolt:()=>new T.CylinderGeometry(1,1,1,6),
  cone:()=>new T.CylinderGeometry(.62,1,1,12),leaf:foliage,rock:()=>new T.DodecahedronGeometry(1),
  patch:()=>new T.PlaneGeometry(1,1),ring:()=>new T.TorusGeometry(1,.043,8,36),
  globe:()=>new T.SphereGeometry(1,12,7),
};
function patch(type) {
  const flare=type==="flare", shade=type==="shadow";
  return new T.ShaderMaterial({transparent:true,depthWrite:false,
    blending:shade?T.NormalBlending:T.AdditiveBlending,
    vertexShader:`varying vec2 st; varying vec3 tint;
      void main() {
        st=uv*2.-1.; tint=instanceColor;
        vec4 q=modelViewMatrix*instanceMatrix*vec4(position,1.);
        ${flare?`q=modelViewMatrix*instanceMatrix*vec4(0.,0.,0.,1.); q.xy+=position.xy*vec2(length(instanceMatrix[0].xyz),length(instanceMatrix[1].xyz));`:""}
        gl_Position=projectionMatrix*q;
      }`,
    fragmentShader:`varying vec2 st; varying vec3 tint;
      void main(){
        float d=length(st); float g=clamp(1.-d,0.,1.);
        ${shade?"gl_FragColor=vec4(.001,.006,.015,.83*smoothstep(.04,.71,g));":flare?"gl_FragColor=vec4(tint, .84*g*g*g+.8*pow(g,12.));":"gl_FragColor=vec4(tint,.58*g*g);"}
      }`});
}
function surface(type) {
  if (type==="light") return new T.MeshBasicMaterial();
  if (type==="shadow" || type==="pool" || type==="flare") return patch(type);
  if (type==="leaves") return new T.MeshLambertMaterial({vertexColors:true,side:T.DoubleSide});
  const m=new T.MeshPhongMaterial({shininess:type==="metal"?34:13,
    specular:type==="metal"?0x5a6b78:type==="glass"?0x80919d:0x1a2228});
  if (type==="grit") {
    m.onBeforeCompile=shader=>{
      shader.vertexShader="varying vec3 groundPos;\n"+shader.vertexShader.replace("#include <begin_vertex>",
        "#include <begin_vertex>\ngroundPos=(instanceMatrix*vec4(position,1.)).xyz;");
      shader.fragmentShader="varying vec3 groundPos;\n"+shader.fragmentShader.replace("#include <color_fragment>",
        `#include <color_fragment>
        vec2 point=groundPos.xz*11.;
        float grain=fract(52.982*fract(dot(floor(point),vec2(.06711,.005837))));
        diffuseColor.rgb*=.81+grain*.4;`);
    };
  }
  return m;
}
const up=new T.Vector3(0,1,0);
const cylinderAxis={x:[0,0,Math.PI/2],y:[0,0,0],z:[Math.PI/2,0,0]};

export class Parts {
  constructor() {
    this.offset=[0,0,0];
    this.bins=new Map();
    this.lineData=[];this.lineColors=[];
    this.obj=new T.Object3D();this.color=new T.Color();
  }
  at(x=0,y=0,z=0) {this.offset=[x,y,z];return this;}
  add(shape,material,x,y,z,w,h,d,color,rotation=null) {
    const obj=this.obj, off=this.offset;
    obj.position.set(x+off[0],y+off[1],z+off[2]);
    obj.scale.set(w,h,d);
    if (rotation?.isQuaternion) obj.quaternion.copy(rotation);
    else if (rotation) obj.rotation.set(...rotation);
    else obj.rotation.set(0,0,0);
    obj.updateMatrix();
    const key=shape+":"+material;
    if (!this.bins.has(key)) this.bins.set(key,[]);
    const batch=this.bins.get(key);
    batch.push(obj.matrix.clone(),this.color.set(color).clone());
  }
  box(x,y,z,w,h,d,color,angle=0,material="paint") {
    this.add("box",material,x,y,z,w,h,d,color,typeof angle==="number"?[0,angle,0]:angle);
  }
  round(x,y,z,r,h,color,axis="y",type="metal",shape="round") {
    this.add(shape,type,x,y,z,r,h,r,color,cylinderAxis[axis]);
  }
  ball(x,y,z,r,color,material="metal") {
    this.add("globe",material,x,y,z,r,r,r,color);
  }
  beam(a,b,r,color,material="metal",shape="post") {
    const direction=new T.Vector3(b[0]-a[0],b[1]-a[1],b[2]-a[2]), len=direction.length();
    if (len<1e-5) return;
    const orientation=new T.Quaternion().setFromUnitVectors(up,direction.normalize());
    this.add(shape,material,(a[0]+b[0])/2,(a[1]+b[1])/2,(a[2]+b[2])/2,r,len,r,color,orientation);
  }
  wire(points,color) {
    const c=this.color.set(color);
    for(let i=1;i<points.length;i++) {
      for(const v of [points[i-1],points[i]]) {
        this.lineData.push(...v.map((x,j)=>x+this.offset[j]));
        this.lineColors.push(c.r,c.g,c.b);
      }
    }
  }
  pipes(points,r,color,material="metal") {
    for (let i=1;i<points.length;i++) this.beam(points[i-1],points[i],r,color,material);
  }
  pool(x,y,z,w,d,color) {this.add("patch","pool",x,y,z,w,d,1,color,[-Math.PI/2,0,0]);}
  shade(x,y,z,w,d) {this.add("patch","shadow",x,y,z,w,d,1,0);}
  flare(x,y,z,w,h,color) {this.add("patch","flare",x,y,z,w,h,1,color);}
  build() {
    const root=new T.Group();
    for (const [key,items] of this.bins) {
      const [shape,type]=key.split(":");
      const mesh=new T.InstancedMesh(shapes[shape](),surface(type),items.length/2);
      for(let i=0;i<mesh.count;i++) {
        mesh.setMatrixAt(i,items[i*2]);
        mesh.setColorAt(i,items[i*2+1]);
      }
      mesh.castShadow=shape!=="patch" && type!=="light";
      mesh.receiveShadow=mesh.castShadow && type!=="leaves";
      if (shape==="patch") mesh.renderOrder=type==="shadow"?1:2;
      mesh.computeBoundingSphere();
      root.add(mesh);
    }
    if(this.lineData.length) {
      const g=new T.BufferGeometry();
      g.setAttribute("position",new T.Float32BufferAttribute(this.lineData,3));
      g.setAttribute("color",new T.Float32BufferAttribute(this.lineColors,3));
      root.add(new T.LineSegments(g,new T.LineBasicMaterial({vertexColors:true})));
    }
    this.bins.clear();
    return root;
  }
}
