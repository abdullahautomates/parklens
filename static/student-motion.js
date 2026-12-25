'use strict';
// One transition owner: no competing page jumps or nested scroll animations.
window.ParkLensMotion = (() => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const stage = document.getElementById('assistantStage');
  const content = document.getElementById('stageContent');
  const ease = 'cubic-bezier(.22,1,.36,1)';
  let generation = 0, stageAnimation = null;
  const disclosures = new WeakMap();

  async function completed(animation,duration) {
    // A backgrounded tab can suspend the animation timeline. Always settle it.
    const deadline=setTimeout(()=>{
      if(animation.playState==='running' || animation.playState==='paused') animation.finish();
    },duration+100);
    try {await animation.finished;} finally {clearTimeout(deadline);}
  }
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden) return;
    stageAnimation?.finish();
    stage.querySelectorAll('.is-expanding').forEach(details=>disclosures.get(details)?.animation?.finish());
  });
  async function swap(update) {
    const current = ++generation;
    const from = stage.getBoundingClientRect().height;
    const opacity = getComputedStyle(stage).opacity;
    stageAnimation?.cancel(); stageAnimation=null;
    if (reduced.matches || document.hidden) {
      update(); cleanup(); return true;
    }
    stage.classList.add('is-transitioning');
    stage.style.height = `${from}px`;
    const outgoing = stage.animate([{opacity,transform:'translateY(0)'},{opacity:0,transform:'translateY(-3px)'}],
      {duration:80,easing:'ease-out',fill:'forwards'});
    stageAnimation = outgoing;
    try {await completed(outgoing,80);} catch (_) {return false;}
    if (current !== generation) return false;
    stage.querySelectorAll('.is-expanding').forEach(details=>disclosures.get(details)?.animation?.finish());
    // The UI changes once, while hidden, after the response is ready.
    try {update();} catch(error) {cleanup();outgoing.cancel();stageAnimation=null;throw error;}
    if(document.hidden || reduced.matches){cleanup();outgoing.cancel();stageAnimation=null;return true;}
    const to = content.getBoundingClientRect().height;
    stage.style.opacity = '0'; outgoing.cancel();
    const incoming = stage.animate([
      {height:`${from}px`,opacity:0,transform:'translateY(5px)'},
      {height:`${to}px`,opacity:1,transform:'translateY(0)'}
    ], {duration:240,easing:ease,fill:'forwards'});
    stageAnimation = incoming;
    try {await completed(incoming,240);} catch (_) {return false;}
    if (current !== generation) return false;
    cleanup(); incoming.cancel(); stageAnimation=null;
    return true;
  }
  function cleanup() {
    stage.classList.remove('is-transitioning');
    stage.style.removeProperty('height'); stage.style.removeProperty('opacity');
  }
  function reveal(element) {
    if (!element || element.closest('.hidden')) return;
    const rect = element.getBoundingClientRect();
    const top = (document.querySelector('.app-top')?.getBoundingClientRect().bottom || 0) + 14, bottom = window.innerHeight - 20;
    if (rect.top >= top && rect.bottom <= bottom) return;
    const delta = rect.height > bottom-top || rect.top < top ? rect.top-top : rect.bottom-bottom;
    window.scrollTo({top:Math.max(0,window.scrollY+delta),behavior:reduced.matches?'instant':'smooth'});
  }
  async function disclose(details, open) {
    const summary = details.querySelector('summary');
    const body = details.querySelector('.disclosure-body');
    if (!summary || !body) {details.open=open; return;}
    const previous = disclosures.get(details);
    const from = details.getBoundingClientRect().height;
    previous?.animation?.cancel();
    const state = {open, animation:null}; disclosures.set(details,state);
    summary.setAttribute('aria-expanded',String(open));
    if (reduced.matches || document.hidden) {
      details.open=open; details.style.removeProperty('height'); details.classList.remove('is-expanding'); return;
    }
    details.open=true;
    details.classList.add('is-expanding');
    const to = summary.getBoundingClientRect().height + (open ? body.getBoundingClientRect().height : 0) + 1;
    details.style.height=`${from}px`;
    const animation = details.animate([{height:`${from}px`},{height:`${to}px`}],
      {duration:260,easing:ease,fill:'forwards'});
    state.animation=animation;
    try {await completed(animation,260);} catch (_) {return;}
    if (disclosures.get(details)!==state) return;
    details.open=open;
    details.style.removeProperty('height'); details.classList.remove('is-expanding');
    animation.cancel(); state.animation=null;
  }
  document.querySelectorAll('details.disclosure').forEach(details => {
    const summary=details.querySelector('summary');
    summary.setAttribute('aria-expanded',String(details.open));
    summary.addEventListener('click',event=>{
      event.preventDefault();
      const state=disclosures.get(details);
      disclose(details,!(state?.animation ? state.open : details.open));
    });
  });
  return {swap,reveal,disclose,reduced};
})();
