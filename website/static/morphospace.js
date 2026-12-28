'use strict';
(()=>{
 const el=id=>document.getElementById(id);
 const panel=el('panel4'),svg=el('morpho'),grid=el('morphoGrid'),guides=el('morphoGuides'),marks=el('morphoPoints'),names=el('morphoLabel');
 const specimens=[...el('specimenThumb').children].map(img=>({img,id:img.dataset.id,xyz:img.dataset.scores.split(',').map(Number)}));
 const ratios=svg.dataset.ratios.split(','), fmt=x=>x.toFixed(3).replace('-','−');
 const activeID=el('specimenID'),scores=[...el('specimenScores').querySelectorAll('dd')];
 const init=Math.max(0,specimens.findIndex(s=>s.id===activeID.textContent)), rad=Math.PI/180;
 const limits=[[-1,2],[-2,1],[-1,1]];
 const initial=[69,16];
 let [az,tilt]=initial, selected=init, hover=-1, showLabels=false, drag=null;
 let coords=[],scale=1,width=0,height=0,compact=false,project,frame;
 const svgNS='http://www.w3.org/2000/svg';
 function put(root,tag,attrs,text){
  const node=document.createElementNS(svgNS,tag);
  Object.entries(attrs).forEach(([k,v])=>node.setAttribute(k,v));
  if(text!==undefined)node.textContent=text;
  root.appendChild(node);
  return node;
 }
 const line=(root,[x1,y1],[x2,y2],stroke,w,dash='none')=>put(root,'line',{x1,y1,x2,y2,stroke,'stroke-width':w,'stroke-dasharray':dash});
 const label=(root,[x,y],text,style,anchor='middle')=>put(root,'text',{x,y,class:style,'text-anchor':anchor,'dominant-baseline':'central'},text);
 const range=(axis,fn)=>{for(let k=limits[axis][0];k<=limits[axis][1];k++)fn(k)};
 const clamp=(v,lo,hi)=>Math.min(hi,Math.max(v,lo));
 const high=()=>hover===-1?selected:hover;
 const plus=(p,n,d)=>[p[0]+n[0]*d,p[1]+n[1]*d];
 function draw(){
  if(!svg.clientWidth||!svg.clientHeight)return;
  width=svg.clientWidth;height=svg.clientHeight;
  compact=width<460 || height<315;
  svg.setAttribute('viewBox','0 0 '+width+' '+height);
  const c=Math.cos(az*rad),s=Math.sin(az*rad),u=Math.sin(tilt*rad),v=Math.cos(tilt*rad);
  // Orthographic camera. All three native score axes use the same units per pixel.
  scale=Math.min((width-(compact?84:132))/(3*(Math.abs(c)+Math.abs(s))),
    (height-(compact?78:106))/(3*Math.abs(u)*(Math.abs(s)+Math.abs(c))+2*v));
  project=([X,Y,Z])=>{
   const x=X-.5,y=Y+.5;
   return [width/2+scale*(x*c+y*s),height/2-3-scale*(v*Z-u*(s*x-c*y)),v*(s*x-c*y)+u*Z];
  };
  const point=(x,y,z)=>project([x,y,z]);
  const nearX=s>=0?2:-1,farX=1-nearX,nearY=c>=0?-2:1,farY=-1-nearY;
  const bottom=tilt>=0?-1:1,top=-bottom;
  grid.replaceChildren();
  const face=(vertices,fill)=>put(grid,'polygon',{points:vertices.map(p=>p.slice(0,2).join(',')).join(' '),fill});
  face([point(farX,nearY,top),point(farX,farY,top),point(farX,farY,bottom),point(farX,nearY,bottom)],'#f5f9fa');
  face([point(nearX,farY,top),point(farX,farY,top),point(farX,farY,bottom),point(nearX,farY,bottom)],'#fafcfc');
  face([point(nearX,nearY,bottom),point(nearX,farY,bottom),point(farX,farY,bottom),point(farX,nearY,bottom)],'#f0f6f7');
  const rule=(a,b)=>line(grid,a,b,'#c9d8dd',.87);
  range(0,x=>{rule(point(x,nearY,bottom),point(x,farY,bottom));rule(point(x,farY,bottom),point(x,farY,top))});
  range(1,y=>{rule(point(nearX,y,bottom),point(farX,y,bottom));rule(point(farX,y,bottom),point(farX,y,top))});
  range(2,z=>{rule(point(nearX,farY,z),point(farX,farY,z));rule(point(farX,nearY,z),point(farX,farY,z))});
  const left=point(nearX,farY,bottom)[0]<width/2?[nearX,farY]:[farX,nearY];
  function axis(i,at){
   const a=at(limits[i][0]),b=at(limits[i][1]);
   const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
   if(len<(compact?53:83))return;
   const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
   const sign=i===2?1:(dx>=0?1:-1)*(-bottom);
   const n=i===2?[-1,0]:[-dy/len*sign,dx/len*sign];
   line(grid,a,b,'#769098',1.25);
   range(i,k=>{
    const p=at(k);
    const corner=(i===0&&k===nearX)||(i===1&&k===nearY)||(i===2&&k===bottom);
    const off=corner?(compact?7:9)*(k===limits[i][0]?1:-1):0;
    line(grid,p,plus(p,n,4),'#769098',1);
    label(grid,plus(plus(p,n,compact?11:14),[dx/len,dy/len],off),String(k).replace('-','−'),'tick');
   });
   const p=plus(mid,n,compact?27:34);
   let angle=Math.atan2(dy,dx)/rad;
   if(angle>90)angle-=180;if(angle< -90)angle+=180;
   const txt=label(grid,p,'PC'+(i+1)+' ('+ratios[i]+'%)','axisTitle');
   txt.setAttribute('transform','rotate('+angle+' '+p[0]+' '+p[1]+')');
  }
  axis(0,x=>point(x,nearY,bottom));axis(1,y=>point(nearX,y,bottom));axis(2,z=>point(...left,z));
  coords=specimens.map(spec=>project(spec.xyz));
  coords.forEach(([x,y],i)=>{specimens[i].node.setAttribute('transform','translate('+x+' '+y+')')});
  drawSelection();
 }
 function drawSelection(){
  const active=high(),chosen=specimens[active];
  if(activeID.textContent!==chosen.id||!scores[0].textContent){
   activeID.textContent=chosen.id;
   specimens.forEach((spec,i)=>spec.img.hidden=i!==active);
   scores.forEach((dd,k)=>dd.textContent=fmt(chosen.xyz[k]));
  }
  if(!coords.length)return;
  guides.replaceChildren();names.replaceChildren();
  const [X,Y]=chosen.xyz;
  const base=project([X,Y,tilt>=0?-1:1]);
  line(guides,coords[active],base,'#b76037',1.2,'4 4');
  put(guides,'circle',{cx:base[0],cy:base[1],r:2.6,fill:'#b76037'});
  const occupied=[];
  const order=specimens.map((s,i)=>i).sort((a,b)=>coords[a][2]-coords[b][2]);
  order.forEach(i=>{
   const {node,halo,dot}=specimens[i];
   const hit=active===i;
   halo.setAttribute('fill',hit?'#fbd9c8':'transparent');
   halo.setAttribute('r',compact?9:12);
   dot.setAttribute('fill',hit?'#bb4b19':'#087b86');
   dot.setAttribute('r',hit?(compact?5.5:8):(compact?4.6:7));
   node.setAttribute('aria-pressed',String(i===selected));
   if(!marks.contains(document.activeElement))marks.appendChild(node);
  });
  if(!marks.contains(document.activeElement))marks.appendChild(chosen.node);
  const markWidth=compact?43:53;
  for(const i of [active,...order.filter(i=>i!==active&&showLabels)]){
   const [x,y]=coords[i];
   const options=[[1,0],[-1,0],[0,-1],[0,1],[1,-1],[-1,-1],[1,1],[-1,1]];
   let best=Infinity,loc;
   for(const [a,b] of options){
    const px=x+a*(markWidth/2+(compact?10:13)),py=y+b*(compact?16:20);
    const cost=(px<markWidth/2+1||px>width-markWidth/2-1||py<8||py>height-8?1000:0)+
      occupied.filter(([u,v])=>Math.abs(u-px)<markWidth+4&&Math.abs(v-py)<17).length*100+
      coords.filter(([u,v],k)=>k!==i&&Math.abs(u-px)<markWidth/2+9&&Math.abs(v-py)<14).length*10;
    if(cost<best){loc=[px,py];best=cost}
   }
   occupied.push(loc);
   label(names,loc,specimens[i].id,i===active?'active':'other');
  }
 }
 function select(i){
  selected=(i+specimens.length)%specimens.length;hover=-1;
  drawSelection();
  const spec=specimens[selected];
  el('selectedSpec').textContent=spec.id+' selected. '+spec.xyz.map((x,k)=>'PC'+(k+1)+' '+fmt(x)).join(', ');
 }
 function nearest(e){
  const r=svg.getBoundingClientRect();
  const x=e.clientX-r.left,y=e.clientY-r.top;
  let found=-1,d=e.pointerType==='touch'?22:14;
  coords.forEach(([u,v],i)=>{const a=Math.hypot(u-x,v-y);if(a<d){found=i;d=a}});
  return found;
 }
 specimens.forEach(spec=>{
  const node=put(marks,'g',{class:'point',role:'button',tabindex:'-1','data-name':spec.id,'aria-label':spec.id+' '+spec.xyz.map((x,k)=>'PC'+(k+1)+' '+fmt(x)).join(', ')});
  spec.node=node;
  spec.halo=put(node,'circle',{class:'ptHalo'});
  spec.dot=put(node,'circle',{stroke:'#fff','stroke-width':1.4});
  node.onclick=e=>{if(e.detail===0)select(specimens.indexOf(spec))};
 });
 svg.onpointerdown=e=>{
  if(e.button!==0||drag)return;
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,az,tilt,moved:false};
  svg.setPointerCapture(e.pointerId);
 };
 svg.onpointermove=e=>{
  if(drag){
   if(e.pointerId!==drag.id)return;
   const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
   if(!drag.moved&&Math.hypot(dx,dy)<4)return;
   drag.moved=true;hover=-1;svg.classList.add('isMoving');
   az=drag.az+dx*200/width;tilt=clamp(drag.tilt+dy*120/height,-80,80);
   cancelAnimationFrame(frame);frame=requestAnimationFrame(draw);
  }else if(e.pointerType!=='touch'){
   const i=nearest(e);
   if(i!==hover){hover=i;drawSelection()}
  }
 };
 function end(e){
  if(e.pointerId!==drag?.id)return;
  if(e.type==='pointerup'&&!drag.moved){const i=nearest(e);if(i!==-1)select(i)}
  drag=null;svg.classList.remove('isMoving');
 }
 svg.onpointerup=svg.onpointercancel=svg.onlostpointercapture=end;
 svg.onpointerleave=()=>{if(!drag&&hover!==-1){hover=-1;drawSelection()}};
 function reset(){[az,tilt]=initial;hover=-1;draw()}
 svg.onkeydown=e=>{
  const keys={ArrowLeft:[-6,0],ArrowRight:[6,0],ArrowDown:[0,-5],ArrowUp:[0,5]};
  const move=keys[e.key];
  if(move){e.preventDefault();az+=move[0];tilt=clamp(tilt+move[1],-80,80);hover=-1;draw()}
  if(e.key==='Home'){e.preventDefault();reset()}
  if(e.key==='Enter'||e.key===' '){e.preventDefault();select(selected+(e.shiftKey?-1:1))}
 };
 el('prevSpec').onclick=()=>select(selected-1);
 el('nextSpec').onclick=()=>select(selected+1);
 el('morphoReset').onclick=reset;
 el('morphoLabels').onclick=e=>{
  showLabels=!showLabels;e.currentTarget.setAttribute('aria-pressed',String(showLabels));drawSelection()
 };
 const full=el('morphoFull');
 if(panel.requestFullscreen&&document.fullscreenEnabled){
  full.onclick=()=>document.fullscreenElement?document.exitFullscreen():panel.requestFullscreen();
  document.addEventListener('fullscreenchange',()=>full.setAttribute('aria-label',document.fullscreenElement===panel?'Exit full screen':'View atlas in full screen'));
 }else full.hidden=true;
 new ResizeObserver(draw).observe(svg);
 drawSelection();draw();
})();
