'use strict';
const one=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)];
const menu=one('#menu'),button=one('#menuButton');
function closeNav(){button.setAttribute('aria-expanded','false');menu.classList.remove('open')}
button.onclick=()=>button.setAttribute('aria-expanded',menu.classList.toggle('open'));
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&menu.classList.contains('open')){closeNav();button.focus()}});
document.addEventListener('click',e=>{if(!button.contains(e.target))closeNav()});
const tabs=all('[role=tab]');
let onWorkflowChange=()=>{};
function focusPanel(el){
 tabs.forEach(b=>{b.setAttribute('aria-selected',b===el);b.tabIndex=b===el?0:-1;one('#'+b.getAttribute('aria-controls')).hidden=b!==el});
 onWorkflowChange(el);
}
tabs.forEach((b,i)=>{
 b.onclick=()=>focusPanel(b);
 b.onkeydown=e=>{
  const j={ArrowLeft:(i+tabs.length-1)%tabs.length,ArrowRight:(i+1)%tabs.length,Home:0,End:tabs.length-1}[e.key];
  if(j===undefined)return;e.preventDefault();focusPanel(tabs[j]);tabs[j].focus();
 };
});
const zoom=one('#zoom');
all('a.zoom').forEach(el=>el.onclick=e=>{
 if(!zoom.showModal || e.ctrlKey || e.metaKey)return;e.preventDefault();
 const photo=zoom.querySelector('img');photo.src=el.href;photo.alt=el.querySelector('img')?.alt||el.innerText;zoom.showModal();zoom.scrollTop=zoom.scrollLeft=0;document.body.classList.add('locked')
});
zoom.onclose=()=>{document.body.classList.remove('locked');zoom.classList.remove('full')};
zoom.onclick=e=>{if(e.target===zoom)zoom.close();else if(e.target.tagName==='IMG')zoom.classList.toggle('full')};
all('.contents a').forEach(a=>a.onclick=()=>{a.closest('details').open=false});
const sections=all('.reader section,main>#workflow,main>#docs,main>#faq');
const links=all('aside nav a, #menu a[href^="#"]');
function locate(){
 const active=sections.filter(s=>s.getBoundingClientRect().top<145).pop();
 links.forEach(l=>{if(l.hash==='#'+active?.id)l.setAttribute('aria-current','location');else l.removeAttribute('aria-current')})
}
if(links.length){window.addEventListener('scroll',locate,{passive:true});locate()}

const heat=one('#heatVideo');
if(heat){
 const figure=one('#heatFigure'), play=one('#heatPlay'), full=one('#heatFull');
 const slider=one('#heatScore'), readout=one('#heatReadout'), labels=all('.pcLabels div');
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 const fps=12;
 // DF exported 2 x 50 frames at equal SD intervals, with holds at both ends and the mean.
 // The return pass plays frames 118..9 in reverse. Use the same score on all axes.
 function drawScore(t){
  const n=Math.min(237,Math.round(t*fps)), f=n<128?n:246-n;
  const sd=f<8?-2:f<58?(f-57)*2/49:f<70?0:f<120?(f-70)*2/49:2;
  const text=(sd>0?'+':'')+sd.toFixed(2).replace('-','−')+' SD';
  readout.value=text;
  slider.value=sd.toFixed(2);
  const outside=[];
  labels.forEach((label,i)=>{
   const beyond=sd<Number(label.dataset.low)||sd>Number(label.dataset.high);
   label.querySelector('small').hidden=!beyond;
   if(beyond)outside.push('PC'+(i+1));
  });
  slider.setAttribute('aria-valuetext',text+(outside.length?', extrapolated on '+outside.join(' and '):''));
 }
 const follow=(_now,meta)=>{
  drawScore(meta.mediaTime);
  heat.requestVideoFrameCallback(follow);
 };
 if(heat.requestVideoFrameCallback)heat.requestVideoFrameCallback(follow);
 else heat.addEventListener('timeupdate',()=>drawScore(Math.floor(heat.currentTime*fps)/fps));
 heat.addEventListener('seeked',()=>drawScore(Math.floor(heat.currentTime*fps)/fps));
 function reflect(){
  play.classList.toggle('on',!heat.paused);
  play.setAttribute('aria-label',heat.paused?'Play heatmaps':'Pause heatmaps');
 }
 heat.onplay=heat.onpause=reflect;
 function start(){heat.play().catch(reflect)}
 play.onclick=heat.onclick=()=>heat.paused?start():heat.pause();
 slider.onkeydown=e=>{
  const delta={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1}[e.key];
  if(!delta)return;
  e.preventDefault();
  slider.value=(Math.round(slider.valueAsNumber*49/2)+delta)*2/49;
  slider.oninput();
 };
 slider.oninput=()=>{
  const n=Math.round(slider.valueAsNumber*49/2);
  heat.pause();
  const f=n<0?57+n:n>0?70+n:63;
  heat.currentTime=(f+.25)/fps;
  drawScore(f/fps);
 };
 if(figure.requestFullscreen && document.fullscreenEnabled){
  full.onclick=()=>document.fullscreenElement?document.exitFullscreen():figure.requestFullscreen();
  document.addEventListener('fullscreenchange',()=>full.setAttribute('aria-label',document.fullscreenElement?'Exit full screen':'View heatmaps in full screen'));
 }else if(heat.webkitEnterFullscreen){
  full.onclick=()=>heat.webkitEnterFullscreen();
 }else full.hidden=true;
 onWorkflowChange=el=>{
  if(el.id!=='tab5')heat.pause();
  else if(!reduced.matches)start();
 };
 document.addEventListener('visibilitychange',()=>{if(document.hidden)heat.pause()});
 drawScore(0);

}

function openWorkflowTab(){
 const index={'#import':1,'#align':2,'#pilot':3,'#atlas':4,'#explore':5}[location.hash];
 if(index&&tabs.length)focusPanel(one('#tab'+index));
}
window.addEventListener('hashchange',openWorkflowTab);
openWorkflowTab();
