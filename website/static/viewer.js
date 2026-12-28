'use strict';
// This is a display of saved PC1 samples. It performs no atlas fitting.
(()=>{
const root=document.querySelector('.specimen'),canvas=document.querySelector('#model');
const range=one('#score'),output=one('#value'),button=one('#play'),wire=one('#wire');
try {
const gl=canvas.getContext('webgl',{antialias:true,alpha:true,preserveDrawingBuffer:true});
if(!gl || !gl.getExtension('OES_standard_derivatives'))throw Error('WebGL unavailable');
function shader(src,type){
 const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
 if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
 return s;
}
const program=gl.createProgram();
gl.attachShader(program,shader(`
attribute vec3 p;
attribute vec4 n;
attribute vec3 bary;
varying vec3 b;
varying vec3 normal;
varying float ao;
varying vec3 xyz;
uniform mat3 R;
uniform vec2 size;
void main(){
 vec3 pos=R*p;
 gl_Position=vec4(pos.xy*size,-pos.z*0.42,1.);
 xyz=pos;
 b=bary;
 normal=R*n.xyz;
 ao=n.w;
}`,gl.VERTEX_SHADER));
gl.attachShader(program,shader(`#extension GL_OES_standard_derivatives : enable
precision highp float;
varying vec3 normal;
varying vec3 b;
varying vec3 xyz;
varying float ao;
uniform float lineWidth;
uniform float mesh;
void main(){
 vec3 N=normalize(normal);
 if(N.z<0.) N=-N;
 vec3 L=normalize(vec3(-.6,.8,.65));
 float bright=dot(L,N);
 float lambert=clamp(bright*.60+.46,0.,1.);
 float ambient=smoothstep(.03,1.,ao);
 float rim=pow(1.-max(0.,N.z),3.);
 float F=lambert*.82+xyz.y*.07+.085;
 vec3 col=mix(vec3(.055,.175,.21),vec3(.09,.43,.48),smoothstep(.0,.68,F));
 col=mix(col,vec3(.45,.745,.725),smoothstep(.46,1.,F));
 col+=vec3(.13,.135,.11)*pow(max(0.,dot(N,normalize(L+vec3(0.,0.,1.)))),15.);
 col+=vec3(.00,.045,.04)*max(0.,-xyz.x);
 col*=.32+.68*ambient;
 col+=rim*vec3(.11,.18,.21)*(.45+.55*ambient);
 float edge=min(min(b.x/max(.0001,fwidth(b.x)),b.y/max(.0001,fwidth(b.y))),b.z/max(.0001,fwidth(b.z)));
 float ink=(1.-smoothstep(.04*lineWidth,.63*lineWidth,edge))*mesh;
 float blend=smoothstep(-.49,.42,xyz.x+.16*xyz.y);
 col=mix(col,vec3(.03,.24,.34),ink*.12);
 col=mix(col,mix(vec3(.02,.24,.36),vec3(.84,.98,.955),.86),ink*blend*.65);
 gl_FragColor=vec4(col,1.);
}`,gl.FRAGMENT_SHADER));
gl.linkProgram(program);
if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
gl.useProgram(program);gl.enable(gl.DEPTH_TEST);
function decode(s,type){return new type(Uint8Array.from(atob(s),x=>x.charCodeAt(0)).buffer)}
const frames=window.PC_DEMO.frames.map(([t,p,n])=>[t,decode(p,Int16Array),decode(n,Int8Array)]);
const idx=decode(window.PC_DEMO.tri,Uint16Array);
delete window.PC_DEMO;
const count=idx.length,V=new Float32Array(count*7),B=new Float32Array(count*3);
for(let i=0;i<count;i++)B[i*3+i%3]=1;
function attribute(name,length,stride,offset){
 const a=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,length,gl.FLOAT,false,stride*4,offset*4);
}
gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
gl.bufferData(gl.ARRAY_BUFFER,B,gl.STATIC_DRAW);attribute('bary',3,0,0);
gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());attribute('p',3,7,0);attribute('n',4,7,3);
const uniform=k=>gl.getUniformLocation(program,k);
const R=uniform('R'),size=uniform('size'),lines=uniform('lineWidth'),mesh=uniform('mesh');
let yaw=0,pitch=0,mode=1,score=0,drag=null,dir=1,anim=0,t0=0;
// Keep a fixed scale across PC1 at any given viewing angle. The full range
// of modelled shapes must fit, including after a rotation on a small screen.
let extents=null;
function draw(){
 const w=canvas.width,h=canvas.height;
 const sx=Math.sin(pitch),cx=Math.cos(pitch),sy=Math.sin(yaw),cy=Math.cos(yaw);
 gl.uniformMatrix3fv(R,false,[cy,sy*sx,-sy*cx,0,cx,sx,sy,-cy*sx,cy*cx]);
 if(!extents||extents[0]!==yaw||extents[1]!==pitch){
  let x=0,y=0;
  for(const [,p] of frames)for(let k=0;k<p.length;k+=3){
   x=Math.max(x,Math.abs(cy*p[k]+sy*p[k+2]));
   y=Math.max(y,Math.abs(sy*sx*p[k]+cx*p[k+1]-cy*sx*p[k+2]));
  }
  extents=[yaw,pitch,x/16384,y/16384];
 }
 const length=Math.min(w*.81,h*.87,w*.94/extents[2],h*.956/extents[3]);
 gl.uniform2f(size,length/w,length/h);gl.uniform1f(lines,w/canvas.clientWidth);gl.uniform1f(mesh,mode);
 gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.drawArrays(gl.TRIANGLES,0,count);
}
function resize(){
 const ratio=Math.min(2.5,Math.max(1.35,window.devicePixelRatio));
 canvas.width=Math.max(2,Math.round(canvas.clientWidth*ratio));
 canvas.height=Math.max(2,Math.round(canvas.clientHeight*ratio));
 gl.viewport(0,0,canvas.width,canvas.height);draw();
}
const lo=frames[0][0],hi=frames[frames.length-1][0];
range.min=lo;range.max=hi;
function change(s){
 score=Math.min(hi,Math.max(lo,s));
 let f=1;
 while(f<frames.length-1&&frames[f][0]<score)f++;
 const [a,p,n]=frames[f-1],[b,q,m]=frames[f],k=(score-a)/(b-a);
 for(let i=0;i<count;i++){
  const j=idx[i],ii=i*7;
  for(let l=0;l<3;l++){const z=j*3+l;V[ii+l]=(p[z]+k*(q[z]-p[z]))/16384}
  for(let l=0;l<4;l++){const z=j*4+l;V[ii+3+l]=(n[z]+k*(m[z]-n[z]))/127}
 }
 gl.bufferData(gl.ARRAY_BUFFER,V,gl.DYNAMIC_DRAW);
 range.value=score;
 output.textContent=(score>=.005?'+':'')+(Math.abs(score)<.005?0:score).toFixed(2).replace('-','−')+' SD';
 range.style.setProperty('--pos',(100*(score-lo)/(hi-lo))+'%');
 range.setAttribute('aria-valuetext',output.textContent);draw();
}
function pause(){
 cancelAnimationFrame(anim);anim=0;t0=0;
 button.classList.remove('on');button.setAttribute('aria-label','Play PC1');
}
function tick(t){
 if(t0&&t-t0<32){anim=requestAnimationFrame(tick);return}
 let s=score+dir*(t0?Math.min(t-t0,100):0)*.00057;t0=t;
 if(s>=hi)dir=-1;if(s<=lo)dir=1;
 change(s);anim=requestAnimationFrame(tick);
}
button.onclick=()=>{
 if(anim){pause();return}
 button.classList.add('on');button.setAttribute('aria-label','Pause PC1');anim=requestAnimationFrame(tick);
};
wire.onclick=()=>{mode=1-mode;wire.setAttribute('aria-pressed',mode?'true':'false');draw()};
range.oninput=()=>{pause();change(Number(range.value))};
range.onkeydown=e=>{
 let s={ArrowLeft:score-.05,ArrowRight:score+.05,ArrowDown:score-.05,ArrowUp:score+.05,Home:lo,End:hi,'0':0}[e.key];
 if(s!==undefined){e.preventDefault();pause();change(s)}
};
function reset(){pause();dir=1;yaw=pitch=0;mode=1;wire.setAttribute('aria-pressed','true');change(0)}
one('#reset').onclick=reset;
canvas.onpointerdown=e=>{
 if(!e.isPrimary || e.button!==0)return;
 canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,yaw,pitch];
};
canvas.onpointermove=e=>{if(!drag||!e.isPrimary)return;
 yaw=drag[2]+(e.clientX-drag[0])*.009;pitch=drag[3]+(e.clientY-drag[1])*.009;draw()
};
canvas.onlostpointercapture=canvas.onpointercancel=()=>{drag=null};
canvas.onkeydown=e=>{
 if(e.key==='Home'){e.preventDefault();reset();return}
 if(!e.key.startsWith('Arrow'))return;
 e.preventDefault();yaw+=e.key==='ArrowRight'?.2:e.key==='ArrowLeft'?-.2:0;
 pitch+=e.key==='ArrowUp'?-.2:e.key==='ArrowDown'?.2:0;draw();
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
new IntersectionObserver(es=>{if(!es[0].isIntersecting)pause()}).observe(root);
change(0);resize();new ResizeObserver(resize).observe(canvas);
}catch(e){
 root.classList.add('static');
 root.querySelector('.fallback').hidden=false;
 root.querySelector('.info').hidden=true;
}
})();
