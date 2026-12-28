'use strict';
// A shared orthographic camera for the three mesh views. All geometry is local.
(()=>{
 const get=id=>document.getElementById(id);
 const decode=(s,T)=>new T(Uint8Array.from(atob(s),x=>x.charCodeAt(0)).buffer);
 function meshView(id,surfaces,options={}){
 const figure=get(id+'Overlay'), canvas=get(id+'Model'), full=get(id+'Full');
 const inputs=options.inputs;
 const identity=[1,0,0,0,1,0,0,0,1];
 let R=identity,drag=null,renderer,frame=0,maxPixels=2500;
 function fallback(){
  figure.hidden=true;
  get(id+'Fallback').hidden=false;
 }
 // Mesh data are static. Only the common viewing matrix changes while dragging.
 function gpu(gl){
  const prog=gl.createProgram();
  function attach(type,code){
   const shader=gl.createShader(type);
   gl.shaderSource(shader,code);gl.compileShader(shader);
   if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
   gl.attachShader(prog,shader);
  }
  attach(gl.VERTEX_SHADER,`
   attribute vec3 position;
   attribute vec4 normal;
   attribute vec3 nextPoint, lastPoint, corner;
   uniform float pixelScale;
   varying vec3 edgeDistances;
   uniform mat3 rotation;
   uniform vec2 scale;
   varying vec3 N;
   varying float visibility;
   void main(){
    vec3 xyz=rotation*position;
    gl_Position=vec4(scale*xyz.xy,-0.5*xyz.z,1.0);
    // Each corner carries its projected altitude. Interpolation gives the
    // distance to each true triangle edge, in CSS pixels, in the same depth pass.
    vec2 a=(rotation*(nextPoint-position)).xy;
    vec2 b=(rotation*(lastPoint-position)).xy;
    float altitude=abs(a.x*b.y-a.y*b.x)/max(length(a-b),1e-8);
    edgeDistances=corner*(altitude*pixelScale);
    N=rotation*normal.xyz;
    visibility=normal.w;
   }`);
  attach(gl.FRAGMENT_SHADER,`
   precision highp float;
   varying vec3 N;
   varying float visibility;
   uniform vec3 pigment;
   uniform bool wire;
   varying vec3 edgeDistances;
   void main(){
    vec3 n=normalize(N);
    if(n.z<0.)n=-n;
    vec3 l=normalize(vec3(-.5,.75,.9));
    float light=dot(n,l);
    float shade=(.82+.24*light)*(.55+.45*visibility);
    float d=min(edgeDistances.x,min(edgeDistances.y,edgeDistances.z));
    float edge=1.-smoothstep(.0,.68,d);
    gl_FragColor=wire ? vec4(pigment,.245*edge) : vec4(pigment*shade*(1.-${inputs ? .37 : .255}*edge),1.);
   }`);
  gl.linkProgram(prog);
  if(!gl.getProgramParameter(prog,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(prog));
  gl.useProgram(prog);
  const wire=gl.getUniformLocation(prog,'wire');
  const pixelScale=gl.getUniformLocation(prog,'pixelScale');
  const rot=gl.getUniformLocation(prog,'rotation'),scale=gl.getUniformLocation(prog,'scale'),pigment=gl.getUniformLocation(prog,'pigment');
  const attributes=['position','nextPoint','lastPoint','corner','normal'].map(name=>gl.getAttribLocation(prog,name));
  for(const a of attributes)gl.enableVertexAttribArray(a);
  for(const s of surfaces){s.buf=null;s.loaded=null}
  function upload(s){
   // Expand only the render buffer, preserving the original face order and coordinates.
   const vertices=new Float32Array(s.faces.length*16);
   for(let i=0;i<s.faces.length;i++){
    const j=i*16,c=i%3,idx=s.faces[i];
    for(let k=0;k<3;k++){
     const v=s.faces[i-c+(c+k)%3]*3;
     for(let q=0;q<3;q++)vertices[j+k*3+q]=s.p[v+q];
    }
    vertices[j+9+c]=1;
    for(let q=0;q<4;q++)vertices[j+12+q]=s.n[idx*4+q]/127;
   }
   s.loaded=s.p;s.buf??=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,s.buf);
   gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.STATIC_DRAW);
  }
  gl.clearColor(1,1,1,1);gl.enable(gl.DEPTH_TEST);
  return (w,h,size)=>{
   gl.viewport(0,0,w,h);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   gl.uniform1i(wire,options.wire?1:0);
   if(options.wire){
    gl.disable(gl.DEPTH_TEST);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
   }else{
    gl.enable(gl.DEPTH_TEST);gl.disable(gl.BLEND);
   }
   gl.uniform1f(pixelScale,.5*size*canvas.clientWidth/w);
   gl.uniformMatrix3fv(rot,false,R);gl.uniform2f(scale,size/w,size/h);
   for(const s of surfaces){
    if(!s.control.checked)continue;
    if(s.loaded!==s.p)upload(s);
    gl.uniform3fv(pigment,s.color);
    gl.bindBuffer(gl.ARRAY_BUFFER,s.buf);
    attributes.forEach((a,i)=>gl.vertexAttribPointer(a,i===4?4:3,gl.FLOAT,false,64,i*12));
    gl.drawArrays(gl.TRIANGLES,0,s.faces.length);
   }
  };
 }
 // Embedded browsers sometimes expose only a 2D context. Rasterize the same triangles
 // with one depth buffer so that individual layers and rotation remain available there.
 function software(ctx){
  let image,depth;

  return (w,h,size)=>{
   if(!image||image.width!==w||image.height!==h){
    image=ctx.createImageData(w,h);depth=new Float32Array(w*h);
   }
   const lineWidth=.68*w/canvas.clientWidth;
   depth.fill(-Infinity);image.data.fill(255);
   for(const s of surfaces){
    if(!s.control.checked)continue;
    const {p,n,faces,color}=s;
    if(s.screen?.length!==p.length/3*4)s.screen=new Float32Array(p.length/3*4);
    const v=s.screen;
    for(let i=0,k=0;i<p.length;i+=3,k+=4){
     const x=p[i],y=p[i+1],z=p[i+2];
     v[k]=(w+size*(R[0]*x+R[3]*y+R[6]*z))*.5;
     v[k+1]=(h-size*(R[1]*x+R[4]*y+R[7]*z))*.5;
     v[k+2]=R[2]*x+R[5]*y+R[8]*z;
     const nx=R[0]*n[k]+R[3]*n[k+1]+R[6]*n[k+2];
     const ny=R[1]*n[k]+R[4]*n[k+1]+R[7]*n[k+2];
     const nz=R[2]*n[k]+R[5]*n[k+1]+R[8]*n[k+2];
     const light=(nz<0?-1:1)*(-.5*nx+.75*ny+.9*nz)/162;
     v[k+3]=255*(.82+.24*light)*(.55+.45*n[k+3]/127);
    }
    for(let i=0;i<faces.length;i+=3){
     const a=4*faces[i],b=4*faces[i+1],c=4*faces[i+2];
     const ax=v[a],ay=v[a+1],bx=v[b]-ax,by=v[b+1]-ay,cx=v[c]-ax,cy=v[c+1]-ay;
     const area=bx*cy-cx*by;
     if(Math.abs(area)<1e-8)continue;
     const twiceArea=Math.abs(area)/lineWidth;
     const ha=twiceArea/Math.hypot(bx-cx,by-cy),hb=twiceArea/Math.hypot(cx,cy),hc=twiceArea/Math.hypot(bx,by);
     const x0=Math.ceil(Math.min(ax,v[b],v[c])-.5),x1=Math.floor(Math.max(ax,v[b],v[c])-.5);
     const y0=Math.ceil(Math.min(ay,v[b+1],v[c+1])-.5),y1=Math.floor(Math.max(ay,v[b+1],v[c+1])-.5);
     for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
      const u=((x+.5-ax)*cy-(y+.5-ay)*cx)/area;
      const t=((y+.5-ay)*bx-(x+.5-ax)*by)/area;
      if(u<0||t<0||u+t>1)continue;
      const idx=y*w+x,z=(1-u-t)*v[a+2]+u*v[b+2]+t*v[c+2];
      const d=Math.min(1,(1-u-t)*ha,u*hb,t*hc);
      if(options.wire){
       const alpha=.245*(1-d*d*(3-2*d));
       if(alpha>0)for(let j=0;j<3;j++)image.data[idx*4+j]+=alpha*(color[j]*255-image.data[idx*4+j]);
       continue;
      }
      if(z<=depth[idx])continue;
      depth[idx]=z;
      const f=((1-u-t)*v[a+3]+u*v[b+3]+t*v[c+3])*(1-(inputs ? .37 : .255)*(1-d*d*(3-2*d)));
      for(let j=0;j<3;j++)image.data[idx*4+j]=color[j]*f;
     }
    }
   }
   ctx.putImageData(image,0,0);
  };
 }
 function draw(){
  frame=0;
  if(!canvas.clientWidth||!canvas.clientHeight||!renderer)return;
  const w=canvas.width,h=canvas.height;
  // Keep the same framing when a pilot layer is hidden.
  let x=0,y=0;
  for(const {p,control} of surfaces)if(p&&(inputs||options.keepFrame||control.checked))for(let k=0;k<p.length;k+=3){
   x=Math.max(x,Math.abs(R[0]*p[k]+R[3]*p[k+1]+R[6]*p[k+2]));
   y=Math.max(y,Math.abs(R[1]*p[k]+R[4]*p[k+1]+R[7]*p[k+2]));
  }
  if(!x||!y)return;
  const size=options.markers?Math.min(w*.875/x,h*.83/y):Math.min(w*.93/x,h*.928/y);
  renderer(w,h,size);
  if(!options.markers)return;
  const cw=canvas.clientWidth,ch=canvas.clientHeight,placed=[];
  const positions=options.markers.map(({node,point:[px,py,pz]})=>{
   const left=50+50*size/w*(R[0]*px+R[3]*py+R[6]*pz);
   const top=50-50*size/h*(R[1]*px+R[4]*py+R[7]*pz);
   return {node,left,top,x:cw*left/100,y:ch*top/100};
  });
  for(const {node,left,top,x,y} of positions){
   node.style.left=left+'%';node.style.top=top+'%';
   if(!node.firstChild)continue;
   const dirs=left>75?[-1,1]:[1,-1];
   // Give both members of a landmark pair room when they nearly coincide.
   const candidates=[-1,1].flatMap(dy=>dirs.map(dx=>({dx,dy,x:x+dx*23,y:y+dy*13})));
   const spot=candidates.find(p=>p.x>18&&p.x<cw-18&&p.y>10&&p.y<ch-10&&
    positions.every(q=>q.node===node||Math.abs(p.x-q.x)>23||Math.abs(p.y-q.y)>16)&&
    placed.every(q=>Math.abs(p.x-q.x)>36||Math.abs(p.y-q.y)>21));
   node.firstChild.hidden=!spot;
   if(spot){
    placed.push(spot);
    node.classList.toggle('leftLabel',spot.dx<0);
    node.classList.toggle('belowLabel',spot.dy>0);
   }
  }
 }
 function resize(){
  if(!canvas.clientWidth||!canvas.clientHeight)return;
  const ratio=Math.min(2.5,Math.max(1.5,devicePixelRatio||1),maxPixels/Math.max(canvas.clientWidth,canvas.clientHeight));
  const w=Math.round(canvas.clientWidth*ratio),h=Math.round(canvas.clientHeight*ratio);
  if(w!==canvas.width||h!==canvas.height){canvas.width=w;canvas.height=h}
  draw();
 }
 function rotate(dx,dy){
  const a=Math.sin(dx),b=Math.cos(dx),c=Math.sin(dy),d=Math.cos(dy),next=[];
  for(let i=0;i<9;i+=3){
   const x=R[i],y=R[i+1],z=R[i+2],z1=b*z-a*x;
   next.push(b*x+a*z,d*y-c*z1,c*y+d*z1);
  }
  R=next;if(!frame)frame=requestAnimationFrame(draw);
 }
 function layers(){
  const empty=!inputs.some(i=>i.checked);
  get('noSurface').hidden=!empty;
  canvas.classList.toggle('empty',empty);
  canvas.setAttribute('aria-label',get('specimenID').textContent+'. '+(empty?'No surface selected.':inputs.filter(i=>i.checked).map(i=>i.parentElement.textContent.trim()).join(' and ')+'. Drag or use arrow keys to rotate. Press Home to reset the view.'));
  draw();
 }
 function reset(){R=identity;draw()}
 try{
  const gl=canvas.getContext('webgl',{antialias:true,alpha:false,depth:true,preserveDrawingBuffer:true});
  if(!gl){
   const ctx=canvas.getContext('2d',{alpha:false});
   if(!ctx)throw Error('Canvas unavailable');
   maxPixels=1350;
   renderer=software(ctx);
  }else{
   renderer=gpu(gl);
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();renderer=null;fallback()});
  canvas.addEventListener('webglcontextrestored',()=>{
   renderer=gpu(gl);get(id+'Fallback').hidden=true;figure.hidden=false;resize();
  });
  }
 }catch{fallback();return}
 inputs?.forEach(i=>i.onchange=layers);
 get(id+'Reset').onclick=reset;
 canvas.onpointerdown=e=>{
  if(!e.isPrimary||e.button!==0||canvas.classList.contains('empty'))return;
  canvas.setPointerCapture(e.pointerId);drag={id:e.pointerId,x:e.clientX,y:e.clientY};
 };
 canvas.onpointermove=e=>{
  if(!drag||drag.id!==e.pointerId)return;
  const speed=Math.PI/Math.min(canvas.clientWidth,canvas.clientHeight);
  rotate((e.clientX-drag.x)*speed,(e.clientY-drag.y)*speed);
  drag.x=e.clientX;drag.y=e.clientY;
 };
 canvas.onlostpointercapture=canvas.onpointerup=canvas.onpointercancel=e=>{if(drag?.id===e.pointerId)drag=null};
 canvas.onkeydown=e=>{
  if(e.key==='Home'){e.preventDefault();reset();return}
  if(!e.key.startsWith('Arrow'))return;
  e.preventDefault();
  const step=e.shiftKey?.04:.17;
  rotate(e.key==='ArrowRight'?step:e.key==='ArrowLeft'?-step:0,e.key==='ArrowDown'?step:e.key==='ArrowUp'?-step:0);
 };
 if(figure.requestFullscreen&&document.fullscreenEnabled){
  full.onclick=()=>document.fullscreenElement?document.exitFullscreen():figure.requestFullscreen();
  document.addEventListener('fullscreenchange',()=>{
   full.setAttribute('aria-label',document.fullscreenElement===figure?'Exit full screen':inputs?'View overlay in full screen':'View in full screen');
   resize();
  });
 }else full.hidden=true;
 new ResizeObserver(resize).observe(canvas);
 if(inputs)layers();
 resize();
 return {draw,reset};
 }
 function pilot(){
 const inputs=[get('showOriginal'),get('showReconstruction')];
 const surfaces=window.PILOT_SURFACES.map(([xyz,normal,tri],i)=>({
  p:decode(xyz,Float32Array), n:decode(normal,Int8Array), faces:decode(tri,Uint16Array),
  color:i ? [.22,.535,.79]:[.92,.47,.21], control:inputs[i]
 }));
 delete window.PILOT_SURFACES;
 meshView('pilot',surfaces,{inputs});
 }
 pilot();

 const sample=window.TROCHANTERS;
 delete window.TROCHANTERS;
 const palette=[[.09,.61,.58],[.90,.26,.12],[.52,.23,.84],[.16,.58,.23],[.88,.50,.10],[.10,.37,.89],[.82,.18,.43],[.06,.52,.33],[.21,.28,.84],[.66,.25,.16],[.09,.65,.59],[.72,.24,.63]];
 const active=new Map();
 function geometry(row,state){
  const key=row.id+state;
  if(!active.has(key)){
   const [coords,normals,marks]=row[state];
   active.set(key,{p:decode(coords,Float32Array),n:decode(normals,Int8Array),faces:decode(row.faces,Uint16Array),marks});
  }
  return active.get(key);
 }
 function setup(id){
  const align=id==='align',select=get(id+'Select'),marks=get(id+'Marks');
  const caption=get(id+'Caption'),model=get(id+'Model'),pointBox=get(id+'Points');
  const slots=Array.from({length:align?sample.items.length:1},()=>({control:{checked:false}}));
  const options={markers:[],keepFrame:true};
  const layers=align?[get('alignTemplate'),get('alignOther')]:[];
  const viewer=meshView(id,slots,options);
  if(!viewer)return;
  let after=align;
  function show(){
   const all=select.value==='all';
   const chosen=sample.items.find(m=>m.id===select.value);
   const rows=all?sample.items:align?[sample.items.find(m=>m.id===sample.template),chosen]:[chosen];
   const state=after?'aligned':'raw';
   const models=rows.map(m=>geometry(m,state));
   // Frame all visible meshes together. Never recenter or resize them independently in Align.
   const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
   for(const {p} of models)for(let k=0;k<p.length;k+=3)for(let a=0;a<3;a++){
    lo[a]=Math.min(lo[a],p[k+a]);hi[a]=Math.max(hi[a],p[k+a]);
   }
   const center=lo.map((x,i)=>(x+hi[i])/2),scale=2/Math.max(...hi.map((x,i)=>x-lo[i]));
   options.wire=all;
   slots.forEach((s,i)=>{
    const g=models[i];
    s.control.checked=!!g&&(!align||all||layers[i].checked);
    if(!g){s.p=null;s.source=null;return}
    if(s.source!==g||s.group!==select.value){
     s.source=g;s.group=select.value;
     s.p=g.p.map((x,j)=>(x-center[j%3])*scale);
     s.n=g.n;s.faces=g.faces;
    }
    s.color=!align?[.70,.876,.825]:all?palette[i]:i?[.91,.47,.21]:[.21,.65,.59];
   });
   options.markers=[];
   pointBox.replaceChildren();
   function add(points,labels=true,color=''){
    points.forEach((p,j)=>{
     const node=document.createElement('span');
     if(labels){
      const label=document.createElement('b');
      label.textContent='LM'+(j+1);
      node.append(label);
     }else node.className='tinyDot';
     if(color)node.style.setProperty('--dot',color);
     pointBox.append(node);
     options.markers.push({node,point:p.map((x,a)=>(x-center[a])*scale)});
    });
   }
   if(marks.checked){
    if(all&&after)add(sample.consensus);
    else if(!align)add(models[0].marks);
    else models.forEach((g,i)=>slots[i].control.checked&&add(g.marks,!all,all?'':i?'#bf500c':'#00796c'));
   }
   const empty=slots.every(s=>!s.control.checked);
   get(id+'Empty').hidden=!empty;
   model.classList.toggle('empty',empty);
   if(align)get('alignPair').hidden=all;
   caption.replaceChildren();
   if(!align){
    const taxon=document.createElement('i');taxon.textContent=chosen.name;
    caption.append(taxon,chosen.id===sample.template?' · initial template. ':'. ',
     (models[0].p.length/3).toLocaleString('en-US')+' vertices, '+(models[0].faces.length/3).toLocaleString('en-US')+' triangles. Drag to rotate.');
   }else if(all){
    caption.append(after?'Twelve aligned trochanters. ':'Twelve trochanters in their original positions and orientations. ');
    if(marks.checked)caption.append(after?'Green dots show the mean landmark positions. ':'Green dots show each specimen’s landmarks. ');
    caption.append('Drag to rotate.');
   }else{
    const taxon=document.createElement('i');taxon.textContent=chosen.name;
    get('alignName').replaceChildren(chosen.id+' ',taxon);
    caption.append('Drag to rotate. Show either surface or both.');
   }
   model.setAttribute('aria-label',(align?(after?'After alignment. ':'Before alignment. '):chosen.id+'. ')+caption.textContent+' Use arrow keys to rotate and Home to reset.');
   viewer.draw();
  }
  if(align){
   const before=get('alignBefore'),aligned=get('alignAfter');
   layers.forEach(el=>el.onchange=show);
   function toggle(next){
    after=next;
    aligned.setAttribute('aria-pressed',String(after));
    before.setAttribute('aria-pressed',String(!after));
    show();
   }
   aligned.onclick=()=>toggle(true);before.onclick=()=>toggle(false);
  }else{
   const move=step=>{
    select.selectedIndex=(select.selectedIndex+select.length+step)%select.length;
    show();
   };
   get('importNext').onclick=()=>move(1);get('importPrev').onclick=()=>move(-1);
  }
  select.onchange=()=>{layers.forEach(el=>el.checked=true);show()};
  marks.onchange=show;
  show();
 }
 for(const id of ['import','align']){
  if(sample)setup(id);
  else{get(id+'Overlay').hidden=true;get(id+'Fallback').hidden=false}
 }
})();
