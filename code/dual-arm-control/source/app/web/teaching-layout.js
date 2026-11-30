const $=id=>document.getElementById(id),nav=document.querySelector('.teaching-nav'),bar=document.querySelector('.teaching-topbar');
const links=[...nav.querySelectorAll('a[href^="#"]')];
let live=null;
function offset(){return (document.getElementById('sidebar')?.getBoundingClientRect().height||0)+bar.getBoundingClientRect().height+16;}
function sizes(){document.documentElement.style.setProperty('--teaching-jump-offset',offset()+'px');}
new ResizeObserver(sizes).observe(bar);if($('sidebar'))new ResizeObserver(sizes).observe($('sidebar'));sizes();
function jump(link){
 const section=document.querySelector(link.hash);if(!section)return;
 const card=link.hash==='#sequence-panel'?(section.querySelector('.step-card[aria-current="step"]')||section.querySelector('.step-card[data-next-step="true"]')):null;
 const target=card||section;sizes();
 target.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});
 const heading=card?.querySelector('.step-fold>summary')||section.querySelector('h2')||target;
 heading.tabIndex=-1;heading.focus({preventScroll:true});history.replaceState(null,'',link.hash);
}
for(const link of links)link.addEventListener('click',e=>{e.preventDefault();jump(link);});
let scheduled=false;
function highlight(){scheduled=false;const active=links.filter(a=>document.querySelector(a.hash).getBoundingClientRect().top<=offset()+30).at(-1)||links[0];for(const a of links){if(a===active)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');}}
window.addEventListener('scroll',()=>{if(!scheduled){scheduled=true;requestAnimationFrame(highlight);}},{passive:true});highlight();
function warn(input,limits){
 if(!limits)return;
 const lo=limits[0]*180/Math.PI,hi=limits[1]*180/Math.PI,value=Number(input.value);
 const invalid=input.value.trim()!==''&&(!Number.isFinite(value)||value<lo-1e-4||value>hi+1e-4);
 input.classList.toggle('soft-limit-error',invalid);input.setAttribute('aria-invalid',String(invalid));
 const note=input.parentElement.querySelector('.step-limit-note');
 if(note)note.textContent=`${invalid?'超出软限位 · ':''}${lo.toFixed(2)}° ～ ${hi.toFixed(2)}°`;
 input.title=`${invalid?'超出软限位！':'软限位：'}${lo.toFixed(2)}° ～ ${hi.toFixed(2)}°`;
 if(note)note.classList.toggle('limit-warning',invalid);
 return invalid;
}
function limits(){
 if(!live?.arms?.joints)return;
 for(const [name,j] of Object.entries(live.arms.joints)){
  const actual=$('actual-'+name),exceeded=j.fresh&&j.limits&&(j.position<j.limits[0]||j.position>j.limits[1]);
  actual?.classList.toggle('limit-warning',!!exceeded);
  const status=$('status-'+name);if(exceeded&&status){status.textContent='实测超出软限位';status.classList.add('limit-warning');}
  const input=$('target-'+name);if(input)warn(input,j.limits);
 }
 for(const input of document.querySelectorAll('[data-step-joint]'))warn(input,live.arms.joints[input.dataset.stepJoint]?.limits);
 const selected=$('pose-selected')?.value;if(selected)warn($('pose-angle'),live.arms.joints[selected]?.limits);
 for(const card of document.querySelectorAll('.step-card')){
  const invalid=!!card.querySelector('[data-step-joint].soft-limit-error');card.classList.toggle('step-limit-error',invalid);
  let warning=card.querySelector('.step-summary-warning');if(!warning){warning=document.createElement('span');warning.className='step-summary-warning limit-warning';card.querySelector('.step-fold>summary').append(warning);}warning.textContent=invalid?'目标超出软限位':'';
 }
}
window.addEventListener('teaching-feedback',e=>{live=e.detail;limits();});
document.addEventListener('input',limits);document.addEventListener('change',limits);
new MutationObserver(limits).observe($('steps'),{childList:true});
// Mark unsaved edits even when their editor is collapsed; reopening never drops values.
$('steps').addEventListener('toggle',limits,true);
