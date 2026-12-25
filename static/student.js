'use strict';
const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const mainMap = '/static/usm-hattiesburg-parking-zones-2024-25.jpg';
const visitorMap = '/static/usm-hattiesburg-visitor-parking.jpg';
const ui = window.ParkLensMotion;
let destinationId = null, mode = 'student', result = null, selectedId = null, routeShown = false;
let revision = 0, resultAbort = null;
let demoClass = null, classPromptActive = true;
let demoStart = {name:'Information Booth near Centennial Gateway', x:2550, y:2405};
let camera = {x:140, y:240, w:3100, h:2450};
const viewport = $('mapViewport'), map = $('campusMap');
function svg(tag, attrs = {}) {
  const node = document.createElementNS(svgNS, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}
function setCamera(x, y, width) {
  const w = Math.max(900, Math.min(3120, width));
  const h = w * 2450 / 3100;
  camera = {x: Math.max(80, Math.min(3200 - w, x)), y: Math.max(180, Math.min(2650 - h, y)), w, h};
  map.setAttribute('viewBox', `${camera.x} ${camera.y} ${camera.w} ${camera.h}`);
}
function focusMap(x, y, width = 2100) {
  const h = width * 2450 / 3100;
  setCamera(x - width / 2, y - h / 2, width);
}
function zoneClass(zone) {
  if (mode === 'visitor') return 'visitor';
  if (zone === 'Commuter') return 'commuter';
  if (zone === 'Faculty / staff') return 'faculty';
  if (zone === 'Residence halls') return 'residence';
  return 'open';
}
function formattedTime(value) {
  if (!value) return 'Processing time unavailable';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Processing time unavailable' : 'Processed ' + new Intl.DateTimeFormat(undefined, {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'}).format(date);
}
function availability(lot) {
  const ratio = lot.total_count ? lot.open_count / lot.total_count : 0;
  if (!lot.open_count) return {ratio:0, level:'full', label:'Full right now'};
  if (lot.open_count <= 2 || ratio < .3) return {ratio, level:'low', label:'Filling up'};
  return {ratio, level:'good', label:'Good availability'};
}
function sourceLabel(lot) {
  return lot.source_kind === 'recorded' ? 'RECORDED · NOT LIVE' : 'DEMO DATA';
}
function visibleLots() {
  return result ? result.lots : [];
}
function drawMap() {
  const markerLayer = $('markerLayer');
  const routeLayer = $('routeLayer');
  const startLayer = $('startLayer');
  markerLayer.replaceChildren();
  routeLayer.replaceChildren();
  startLayer.replaceChildren();
  const start = svg('g', {class: 'start-marker', transform: `translate(${demoStart.x} ${demoStart.y})`, 'aria-label': 'Fixed demo start at the Information Booth, not GPS'});
  start.append(svg('circle', {r: 78}));
  const you = svg('text', {x: 0, y: 7});
  you.textContent = 'DEMO';
  start.append(you);
  start.append(svg('rect', {class: 'start-label-bg', x: -170, y: -170, width: 340, height: 70, rx: 20}));
  const startText = svg('text', {class: 'start-label', x: 0, y: -124});
  startText.textContent = 'DEMO START';
  start.append(startText);
  startLayer.append(start);
  if (!result) return;
  const dest = result.destination;
  const chosen = result.lots.find(lot => lot.id === selectedId);
  if (chosen && routeShown) {
    routeLayer.append(svg('path', {d: `M ${demoStart.x} ${demoStart.y} L ${chosen.x} ${chosen.y}`, class: 'route-to-lot'}));
    routeLayer.append(svg('path', {d: `M ${chosen.x} ${chosen.y} L ${dest.x} ${dest.y}`, class: 'route-to-destination'}));
  }
  for (const [index, lot] of visibleLots().entries()) {
    const g = svg('g', {class: `lot-marker ${zoneClass(lot.zone)} ${lot.id === selectedId ? 'selected' : ''}`, transform: `translate(${lot.x} ${lot.y})`, role: 'button', tabindex: '0', 'aria-label': `${lot.name}, ${lot.open_count} of ${lot.total_count} ${lot.source_kind === 'recorded' ? 'mapped camera spaces' : 'sample spaces'} open, ${lot.source_kind === 'recorded' ? 'from recorded footage' : 'demo data'}`});
    g.append(svg('circle', {class: 'marker-hit', r: 125}));
    g.append(svg('circle', {class: 'marker-body', r: lot.id === selectedId ? 91 : 80}));
    const label = svg('text', {x: 0, y: 6});
    label.textContent = String(index + 1);
    g.append(label);
    g.addEventListener('click', () => {invalidateVoice(); selectLot(lot.id);});
    g.addEventListener('keydown', event => {if (event.key === 'Enter' || event.key === ' ') {event.preventDefault(); invalidateVoice(); selectLot(lot.id);}});
    markerLayer.append(g);
  }
  const g = svg('g', {class: 'destination-marker', transform: `translate(${dest.x} ${dest.y})`});
  g.append(svg('circle', {r: 89}));
  const label = svg('text', {x: 0, y: 6});
  label.textContent = '★';
  g.append(label);
  markerLayer.append(g);
}

function renderCards() {
  $('lotCards').replaceChildren();
  if (!result) return;
  for (const [index, lot] of result.lots.entries()) {
    if (lot.id === selectedId) continue;
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'lot-card';
    // Names/zones come from the fixed server catalog, never from a voice transcript.
    const level = availability(lot);
    card.setAttribute('aria-label', `${lot.name}: ${lot.open_count} of ${lot.total_count} spaces open, ${level.label.toLowerCase()}. ${lot.zone}. Tap to choose this lot.`);
    card.innerHTML = `<span class="lot-card-top"><span class="lot-rank">${index+1}</span><span class="lot-info"><strong>${lot.name}</strong><small>${lot.zone} · Grid ${lot.grid}</small></span><span class="lot-open">${lot.open_count} / ${lot.total_count}<small>${level.label}</small></span></span><span class="lot-meter ${level.level === 'good' ? '' : 'is-' + level.level}"><i style="width:${Math.round(level.ratio*100)}%"></i></span><span class="lot-card-meta"><span>${lot.source_kind === 'recorded' ? 'Mapped camera spaces' : 'Sample spaces'}</span><span>${sourceLabel(lot)}</span></span>`;
    card.addEventListener('click', async () => {invalidateVoice(); if(await ui.swap(()=>{clearVoiceFeedback();selectLot(lot.id);})) revealRecommendation();});
    $('lotCards').append(card);
  }
  $('otherCount').textContent = String(Math.max(0,result.lots.length-1));
}
function selectLot(id) {
  const lot = result?.lots.find(item => item.id === id);
  if (!lot) return;
  selectedId = id;
  routeShown = false;
  $('selectedLot').classList.remove('hidden');
  $('resultStatus').classList.add('hidden');
  $('routeNotice').classList.add('hidden');
  $('pickLabel').textContent = id === result.recommended_id ? 'BEST MATCH' : 'YOUR CHOICE';
  $('sourceTag').textContent = sourceLabel(lot);
  $('destinationText').textContent = `Parking near ${result.destination.short}`;
  $('selectedName').textContent = lot.name;
  $('openCount').textContent = `${lot.open_count} / ${lot.total_count}`;
  $('countScope').textContent = lot.source_kind === 'recorded' ? 'mapped spaces open' : 'demo spaces open';
  const level = availability(lot);
  $('availabilityLabel').textContent = level.label;
  $('availabilityMeter').style.width = `${Math.round(level.ratio*100)}%`;
  $('selectedLot').classList.toggle('is-low', level.level === 'low');
  $('selectedLot').classList.toggle('is-full', level.level === 'full');
  $('selectedDescription').textContent = mode === 'visitor' ? 'Visitor parking allowed' : `${lot.zone} · matches your permit`;
  $('selectionReason').textContent = id === result.recommended_id
    ? (result.recommendation_basis === 'recorded_navigation_handoff' ? 'Right next to Thad Cochran Center, with camera-counted spaces.' : `Closest lot to ${result.destination.short} that your permit allows.`)
    : 'You picked this alternative. It also matches your permit.';
  if (lot.main_zone === 'Open + reserved') $('selectionReason').textContent += ' Use open bays only; reserved bays have extra restrictions.';
  $('cardProvenance').textContent = lot.source_kind === 'recorded'
    ? `Counted from recorded footage of ${result.source_camera_name} (${lot.total_count} mapped spaces) · ${formattedTime(result.analyzed_at)} · not live.`
    : 'Sample availability for this demo · not live.';
  const pin = lot.maps_lot_pin;
  const validPin = ['usm_linked_lot_pin','user_supplied_lot_pin'].includes(pin?.kind) && Number.isFinite(pin.lat) && Number.isFinite(pin.lng);
  $('navigateLink').classList.toggle('hidden', !validPin);
  $('routeLimitation').classList.toggle('hidden', !validPin);
  $('handoffNote').classList.toggle('hidden', !validPin);
  $('previewButton').classList.toggle('secondary-action', validPin);
  $('routeCaption').classList.toggle('hidden',validPin);
  if (validPin) {
    const url = new URL('https://www.google.com/maps/dir/');
    url.search = new URLSearchParams({api:'1', destination:`${pin.lat},${pin.lng}`, travelmode:'driving'});
    $('navigateLink').href = url.toString();
    $('navigateLink').textContent = 'Open Google Maps';
    $('navigateLink').setAttribute('aria-label', `Open Google Maps directions to ${lot.name} (opens in a new tab)`);
    $('routeLimitation').textContent = 'For real driving directions, use “Open Google Maps” on your parking pick.';
  } else $('navigateLink').removeAttribute('href');
  const xs = [lot.x,result.destination.x,demoStart.x], ys = [lot.y,result.destination.y,demoStart.y];
  const width = Math.min(2800,Math.max(1400,Math.max(...xs)-Math.min(...xs)+700,(Math.max(...ys)-Math.min(...ys)+650)*3100/2450));
  focusMap((Math.max(...xs)+Math.min(...xs))/2,(Math.max(...ys)+Math.min(...ys))/2,width);
  renderCards(); drawMap();
  if(voiceEnabled && voiceState==='idle')$('voiceStatus').textContent=voiceHint();
  liveAgent?.syncContext();
}
function revealRecommendation() {
  $('results').focus({preventScroll:true});
  ui.reveal($('results'));
}
function resultBusy(busy) {
  $('results').setAttribute('aria-busy',String(busy));
  $('classPrompt').querySelector('.class-card').setAttribute('aria-busy',String(busy));
  $('classYes').disabled=busy || !demoClass;
  $('classYes').innerHTML=busy?'<i class="spinner" aria-hidden="true"></i> Finding parking…':'Yes, find parking <span aria-hidden="true">→</span>';
  $('previewButton').disabled=busy;
  $('navigateLink').setAttribute('aria-disabled',String(busy));
  if(busy && result) {
    $('resultStatus').textContent='Updating your parking pick…';
    $('resultStatus').classList.remove('hidden');
  } else if(result) $('resultStatus').classList.add('hidden');
}
function cancelResult() {
  revision++; resultAbort?.abort(); resultAbort=null; resultBusy(false);
}
$('navigateLink').addEventListener('click',event=>{
  if($('results').getAttribute('aria-busy')==='true') event.preventDefault();
});
function markDestination() {
  document.querySelectorAll('.destination-card').forEach(card => {
    const active = card.dataset.destination === destinationId;
    card.classList.toggle('active', active);
    card.setAttribute('aria-pressed', String(active));
  });
}
function renderResult(data, scroll=true) {
  renderPermitControls();
  $('results').classList.remove('hidden');
  $('results').classList.add('has-result');
  result = data; demoStart = data.demo_start; selectedId = null; routeShown = false;
  markDestination();
  $('resultsHeading').textContent = 'Your parking pick';
  $('results').setAttribute('aria-busy','false');
  $('otherLots').classList.toggle('hidden',data.lots.length < 2);
  $('mapImage').setAttribute('href', mode === 'visitor' ? visitorMap : mainMap);
  $('mapTitle').textContent = mode === 'visitor' ? 'Southern Miss · visitor parking' : 'Southern Miss · parking zones';
  $('mapSubtitle').textContent = (mode === 'visitor' ? 'USM visitor map' : 'USM 2024–25 map') + ' · approximate markers';
  $('mapSource').textContent = 'Source: USM Department of Parking and Transit Services · ' + (mode === 'visitor' ? 'visitor parking image.' : '2024–25 Hattiesburg parking-zone image.') + ' Markers are approximate; no GPS precision.';
  $('dataHeadline').textContent = data.source_job_id ? 'Verified mapped recordings are labeled; all other counts are demo data.' : 'Demo availability — no campus camera connected.';
  $('freshnessText').textContent = data.source_job_id ? `${data.source_camera_name} · ${formattedTime(data.analyzed_at)}. Capture time unknown. Nothing is live.` : 'All default counts are invented samples. The image map does not report occupancy.';
  $('evidenceLink').classList.toggle('hidden',!data.source_job_id);
  if (data.source_job_id) $('evidenceLink').href = '/?job='+encodeURIComponent(data.source_job_id);
  if (data.recommended_id) selectLot(data.recommended_id);
  else {
    $('selectedLot').classList.add('hidden');
    $('resultStatus').classList.remove('hidden');
    $('resultStatus').textContent = 'No open lots match this permit right now. Try another permit or destination.';
    renderCards(); drawMap();
  }
  if (scroll) revealRecommendation();
}
async function loadResult(scroll=true, {journey=false}={}) {
  if (!destinationId) return;
  resultAbort?.abort();
  const controller=new AbortController(); resultAbort=controller;
  const current=++revision;
  const requested=destinationId;
  markDestination(); resultBusy(true);
  try {
    const response=await fetch('/api/student/recommendations?'+new URLSearchParams({destination:requested,mode,permit:$('permitSelect').value}),{signal:controller.signal});
    const data=await response.json();
    if(current!==revision) return;
    if(!response.ok) throw new Error(data.error || 'Could not load parking data.');
    const changed=await ui.swap(()=>{
      if(current!==revision) return;
      clearVoiceFeedback();
      if(classPromptActive) showDashboard({journey});
      renderResult(data,false); resultBusy(false);
    });
    if(changed && current===revision && scroll) revealRecommendation();
  } catch(error) {
    if(current!==revision || error.name==='AbortError') return;
    resultBusy(false);
    $('results').classList.remove('hidden');
    $('resultStatus').classList.remove('hidden');
    $('resultStatus').textContent=result?'Could not change destination. Showing your previous pick.':'Could not load parking. Tap a destination to retry.';
    if(result){destinationId=result.destination.id;mode=result.mode;$('permitSelect').value=result.permit;renderPermitControls();markDestination();}
  } finally {
    if(current===revision) resultAbort=null;
  }
}
function renderPermitControls() {
  $('studentMode').classList.toggle('active',mode === 'student');
  $('studentMode').setAttribute('aria-pressed',String(mode === 'student'));
  $('visitorMode').classList.toggle('active',mode === 'visitor');
  $('visitorMode').setAttribute('aria-pressed',String(mode === 'visitor'));
  $('permitWrap').classList.toggle('hidden',mode === 'visitor');
  $('permitSummary').textContent = mode === 'visitor' ? 'Visitor parking' : $('permitSelect').selectedOptions[0].textContent;
}
function updatePermit() {
  invalidateVoice();
  if(destinationId) loadResult(false);
  else ui.swap(renderPermitControls);
}
document.querySelectorAll('.destination-card').forEach(card => card.addEventListener('click',() => {invalidateVoice(); destinationId = card.dataset.destination; loadResult();}));
$('permitSelect').addEventListener('change',updatePermit);
$('studentMode').addEventListener('click',() => {mode='student'; updatePermit();});
$('visitorMode').addEventListener('click',() => {mode='visitor'; updatePermit();});
$('zoomIn').addEventListener('click', () => focusMap(camera.x + camera.w/2, camera.y + camera.h/2, camera.w * .86));
$('zoomOut').addEventListener('click', () => focusMap(camera.x + camera.w/2, camera.y + camera.h/2, camera.w / .86));
$('zoomReset').addEventListener('click', () => {if (result) focusMap(result.destination.x, result.destination.y, window.innerWidth < 670 ? 1600 : 2050); else setCamera(140,240,3100);});
function zoomAtPointer(clientX, clientY, factor) {
  const ctm = map.getScreenCTM();
  if (!ctm) return;
  const anchor = new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
  const width = Math.max(900, Math.min(3120, camera.w * factor));
  const actualFactor = width / camera.w;
  setCamera(anchor.x - (anchor.x - camera.x) * actualFactor,
            anchor.y - (anchor.y - camera.y) * actualFactor, width);
}
viewport.addEventListener('wheel', event => {
  event.preventDefault();
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1;
  if (event.ctrlKey) {
    // Chrome reports a Mac trackpad pinch as a wheel event with ctrlKey.
    const factor = Math.max(.85, Math.min(1.15, Math.exp(event.deltaY * unit * .008)));
    zoomAtPointer(event.clientX, event.clientY, factor);
  } else {
    // Two-finger scrolling moves the map in both axes without changing zoom.
    const scale = Math.abs(map.getScreenCTM()?.a || 1);
    setCamera(camera.x + event.deltaX * unit / scale,
              camera.y + event.deltaY * unit / scale, camera.w);
  }
}, {passive:false});
let drag = null;
viewport.addEventListener('pointerdown', event => {
  // Touch gestures are handled together below so a second finger can zoom.
  if (event.pointerType === 'touch') return;
  if (event.target.closest('.lot-marker')) return;
  drag = {x:event.clientX, y:event.clientY, cx:camera.x, cy:camera.y};
  viewport.setPointerCapture(event.pointerId);
  viewport.classList.add('dragging');
});
viewport.addEventListener('pointermove', event => {
  if (event.pointerType === 'touch') return;
  if (!drag) return;
  const scale = Math.abs(map.getScreenCTM()?.a || 1);
  setCamera(drag.cx - (event.clientX-drag.x)/scale, drag.cy - (event.clientY-drag.y)/scale, camera.w);
});
function endDrag() {drag = null; viewport.classList.remove('dragging');}
viewport.addEventListener('pointerup', endDrag);
viewport.addEventListener('pointercancel', endDrag);

// Touch events keep both fingers in one gesture. RAF batches map redraws to
// the phone's display cadence while touchmove's preventDefault stops page zoom.
let previousTouches = [];
let latestTouches = [];
let touchFrame = null;
function touchPoints(touches) {
  return Array.from(touches, touch => ({id: touch.identifier, x: touch.clientX, y: touch.clientY}))
    .sort((a, b) => a.id - b.id).slice(0, 2);
}
function gestureFrame() {
  touchFrame = null;
  const previous = previousTouches;
  const current = latestTouches;
  if (previous.length === 2 && current.length === 2 && previous[0].id === current[0].id && previous[1].id === current[1].id) {
    const midpoint = points => ({x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2});
    const distance = points => Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y);
    const before = midpoint(previous);
    const after = midpoint(current);
    const oldDistance = distance(previous);
    const newDistance = distance(current);
    if (oldDistance > 8 && newDistance > 8) zoomAtPointer(before.x, before.y, oldDistance / newDistance);
    const scale = Math.abs(map.getScreenCTM()?.a || 1);
    setCamera(camera.x - (after.x - before.x) / scale,
              camera.y - (after.y - before.y) / scale, camera.w);
  } else if (previous.length === 1 && current.length === 1 && previous[0].id === current[0].id) {
    const scale = Math.abs(map.getScreenCTM()?.a || 1);
    setCamera(camera.x - (current[0].x - previous[0].x) / scale,
              camera.y - (current[0].y - previous[0].y) / scale, camera.w);
  }
  previousTouches = current.map(point => ({...point}));
}
viewport.addEventListener('touchstart', event => {
  if (touchFrame !== null) { cancelAnimationFrame(touchFrame); gestureFrame(); }
  previousTouches = touchPoints(event.touches);
  latestTouches = previousTouches;
}, {passive: false});
viewport.addEventListener('touchmove', event => {
  event.preventDefault();
  latestTouches = touchPoints(event.touches);
  if (touchFrame === null) touchFrame = requestAnimationFrame(gestureFrame);
}, {passive: false});
function endTouch(event) {
  if (touchFrame !== null) { cancelAnimationFrame(touchFrame); gestureFrame(); }
  previousTouches = touchPoints(event.touches);
  latestTouches = previousTouches;
}
viewport.addEventListener('touchend', endTouch, {passive: false});
viewport.addEventListener('touchcancel', endTouch, {passive: false});
// Safari also exposes a proprietary gesture event during a pinch.
viewport.addEventListener('gesturestart', event => event.preventDefault(), {passive: false});
viewport.addEventListener('gesturechange', event => event.preventDefault(), {passive: false});

viewport.addEventListener('keydown',event => {
  if (event.target !== viewport) return;
  const offsets = {ArrowLeft:[-120,0],ArrowRight:[120,0],ArrowUp:[0,-120],ArrowDown:[0,120]};
  if (offsets[event.key]) {event.preventDefault(); const [x,y]=offsets[event.key]; setCamera(camera.x+x,camera.y+y,camera.w);}
  if (['+','=','-','0'].includes(event.key)) {event.preventDefault(); $(event.key==='0'?'zoomReset':event.key==='-'?'zoomOut':'zoomIn').click();}
});
$('previewButton').addEventListener('click',async()=>{
  if(!result || !selectedId || $('results').getAttribute('aria-busy')==='true') return;
  routeShown=true; drawMap();
  const lot=result.lots.find(lot=>lot.id===selectedId);
  $('routeSummary').textContent=`Fixed demo start → ${lot.name} → ${result.destination.short}`;
  $('routeNotice').classList.remove('hidden');
  await ui.disclose($('mapDetails'),true);
  ui.reveal($('routeNotice'));
});

// Push-to-talk uses server-side ElevenLabs. Optional wake listening is opt-in.
let voiceEnabled=false, voiceState='idle', recorder=null, stream=null, recordTimer=null;
let voiceRevision=0, voiceAbort=null, playback=null, playbackUrl=null, speaking=false, finishPlayback=null;
let liveAgent=null;
function voiceContext() {
  return {screen:classPromptActive?'class_prompt':result?'recommendation':'destination',
    class_id:classPromptActive?demoClass?.id:null,
    destination_id:classPromptActive?demoClass?.destination_id:destinationId,
    lot_id:classPromptActive?null:selectedId};
}
function rememberJourney() {
  if(!destinationId || !selectedId)return;
  try{sessionStorage.setItem('parklens.journey',JSON.stringify({destination:destinationId,lot:selectedId,mode,permit:$('permitSelect').value}));}catch(_){}
}
function stopPlayback() {
  if(playback){playback.pause();playback=null;}
  finishPlayback?.();finishPlayback=null;speaking=false;
  if(playbackUrl){URL.revokeObjectURL(playbackUrl);playbackUrl=null;}
  $('replayVoice').classList.add('hidden');
}
function resetTalk() {
  voiceState='idle';
  $('talkButton').disabled=!voiceEnabled;
  $('talkButton').classList.remove('recording');
  $('talkButton').setAttribute('aria-pressed','false');
  $('talkLabel').textContent='Ask ParkLens';
  $('cancelVoice').classList.add('hidden');
}
function invalidateVoice() {
  liveAgent?.pause();voiceRevision++;voiceAbort?.abort();voiceAbort=null;
  clearTimeout(recordTimer);
  if(recorder?.state==='recording')recorder.stop();
  stream?.getTracks().forEach(track=>track.stop());stream=null;
  stopPlayback();resetTalk();
  $('voiceConfirmation').classList.add('is-stale');
  if(voiceEnabled)$('voiceStatus').textContent=voiceHint();
  queueMicrotask(()=>liveAgent?.resume());
}
function clearVoiceFeedback(){ $('voiceConfirmation').classList.add('hidden');$('voiceConfirmation').classList.remove('is-stale'); }
async function sendRecording(blob,current,context) {
  const form=new FormData();
  form.append('context',context.screen);form.append('voice_context',JSON.stringify(context));
  form.append('audio',blob,'request.audio');form.append('mode',mode);form.append('permit',$('permitSelect').value);
  return sendVoice('/api/voice/request',{method:'POST',body:form},current);
}
async function sendVoice(url,options,current) {
  if(current!==voiceRevision)return;
  liveAgent?.pause();voiceState='sending';$('talkButton').disabled=true;$('talkLabel').textContent='Working…';
  $('voiceStatus').textContent='Working on your request…';$('cancelVoice').classList.add('hidden');
  const controller=new AbortController();voiceAbort=controller;
  const timeout=setTimeout(()=>controller.abort(),40000);
  let resume=true;
  try{
    const response=await fetch(url,{...options,signal:controller.signal});
    const data=await response.json();
    if(current!==voiceRevision)return;
    if(!response.ok){
      await ui.swap(()=>{
        $('voiceConfirmation').classList.remove('hidden','is-stale');
        $('heardText').textContent=data.transcript?`Heard: “${data.transcript}”`:'';
        $('replyText').textContent=data.error;
      });
      throw new Error(data.error || 'Voice unavailable. You can still use the buttons.');
    }
    cancelResult();
    const changed=await ui.swap(()=>{
      if(current!==voiceRevision)return;
      $('voiceConfirmation').classList.remove('hidden','is-stale');
      $('heardText').textContent=data.transcript?`Heard: “${data.transcript}”`:'';
      $('replyText').textContent=data.reply;
      if(data.action==='dashboard'){
        showDashboard();$('voiceStatus').textContent='Choose or say your next destination.';
      }else if(data.recommendation){
        const journey=data.action==='go_to_class' || !$('classJourney').classList.contains('hidden');
        showDashboard({journey});destinationId=data.destination_id;
        renderResult(data.recommendation,false);
        if(data.lot_id)selectLot(data.lot_id);
        $('voiceStatus').textContent=data.action==='open_maps'?data.reply:`Parking near ${data.recommendation.destination.short}.`;
      }else $('voiceStatus').textContent=data.reply;
    });
    if(!changed || current!==voiceRevision)return;
    clearTimeout(timeout);resetTalk();
    if(data.recommendation)revealRecommendation();
    if(data.action==='preview_route')$('previewButton').click();
    if(data.action==='open_maps'){
      // Same-tab navigation works without the transient click activation that a
      // popup would require after asynchronous transcription. URL comes from the
      // server catalog and must also match the selected card's handoff.
      if(data.navigation_url!==$('navigateLink').href || $('navigateLink').classList.contains('hidden'))
        throw new Error('The parking selection changed. Ask to open Google Maps again.');
      await speakRecommendation(current,'open_maps',6500);
      if(current!==voiceRevision)return;
      resume=false;liveAgent?.stop();rememberJourney();
      window.location.assign(data.navigation_url);
    }else if(data.action==='vision'){
      await speakRecommendation(current,'vision',4500);
      if(current!==voiceRevision)return;
      resume=false;liveAgent?.stop();rememberJourney();window.location.assign($('visionDashboardLink').href);
    }else{
      await speakRecommendation(current,['dashboard','cancel'].includes(data.action)?data.action:null);
    }
  }catch(error){
    if(current===voiceRevision)$('voiceStatus').textContent=error.name==='AbortError'?'Voice timed out. Try again or choose a destination button.':error.message;
  }finally{
    clearTimeout(timeout);
    if(current===voiceRevision){resetTalk();if(resume)liveAgent?.resume({followUp:true});}
  }
}
async function speakRecommendation(current,action=null,maxWait=22000) {
  liveAgent?.pause();speaking=true;
  const controller=new AbortController();voiceAbort=controller;
  const timeout=setTimeout(()=>{controller.abort();finishPlayback?.();},maxWait);
  try{
    const response=await fetch('/api/voice/speak',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,destination:destinationId,mode,permit:$('permitSelect').value,lot_id:selectedId}),signal:controller.signal});
    const data=await response.json();
    if(current!==voiceRevision)return;
    if(!response.ok)throw new Error(data.error);
    const bytes=Uint8Array.from(atob(data.audio),c=>c.charCodeAt(0));
    playbackUrl=URL.createObjectURL(new Blob([bytes],{type:'audio/mpeg'}));playback=new Audio(playbackUrl);
    $('replayVoice').classList.remove('hidden');
    await new Promise(resolve=>{
      finishPlayback=resolve;
      playback.onended=resolve;playback.onerror=resolve;
      playback.play().catch(()=>{
        if(current===voiceRevision)$('voiceStatus').textContent='Your request is ready. Tap “Play spoken response” to hear it.';
        resolve();
      });
    });
  }catch(error){
    if(current===voiceRevision)$('voiceStatus').textContent=action==='open_maps'?'Opening Google Maps. Audio is unavailable.':'Your request is ready. Audio is unavailable.';
  }finally{
    clearTimeout(timeout);
    if(current===voiceRevision){speaking=false;finishPlayback=null;if(playback)playback.pause();}
  }
}
$('talkButton').addEventListener('click',async()=>{
  if(voiceState==='recording'){
    clearTimeout(recordTimer);recorder.stop();stream?.getTracks().forEach(track=>track.stop());return;
  }
  if(!voiceEnabled || voiceState!=='idle')return;
  await liveAgent?.stop('Using recorded voice instead.');
  invalidateVoice();const current=voiceRevision;
  // Snapshot both the displayed question AND current selected lot for this turn.
  const context=voiceContext();
  voiceState='permission';$('talkButton').disabled=true;$('voiceStatus').textContent='Allow your microphone to talk.';
  try{
    const acquired=await navigator.mediaDevices.getUserMedia({audio:true});
    if(current!==voiceRevision){acquired.getTracks().forEach(track=>track.stop());return;}
    stream=acquired;
    const mime=['audio/webm;codecs=opus','audio/mp4','audio/webm'].find(type=>MediaRecorder.isTypeSupported(type));
    recorder=new MediaRecorder(stream,mime?{mimeType:mime}:undefined);const chunks=[];
    recorder.addEventListener('dataavailable',event=>{if(event.data.size)chunks.push(event.data);});
    recorder.addEventListener('stop',()=>{acquired.getTracks().forEach(track=>track.stop());if(current===voiceRevision)sendRecording(new Blob(chunks,{type:recorder.mimeType}),current,context);},{once:true});
    recorder.addEventListener('error',()=>{if(current===voiceRevision){invalidateVoice();$('voiceStatus').textContent='Recording failed. Try again or choose a destination.';}},{once:true});
    recorder.start();voiceState='recording';$('talkButton').disabled=false;
    $('talkButton').classList.add('recording');$('talkButton').setAttribute('aria-pressed','true');
    $('talkLabel').textContent='Tap to send';$('cancelVoice').classList.remove('hidden');
    $('voiceStatus').textContent=classPromptActive?'Say Yes, Not now, or a destination. Tap to send.':'Say a destination or “open Google Maps”. Tap to send.';
    recordTimer=setTimeout(()=>{if(current===voiceRevision && recorder.state==='recording'){recorder.stop();acquired.getTracks().forEach(track=>track.stop());}},11500);
  }catch(error){
    if(current!==voiceRevision)return;
    stream?.getTracks().forEach(track=>track.stop());resetTalk();
    $('voiceStatus').textContent=error.name==='NotAllowedError'?'Microphone access is blocked. Allow it in site settings or choose a destination button.':'No usable microphone. Choose a destination button.';
    liveAgent?.resume();
  }
});
$('cancelVoice').addEventListener('click',invalidateVoice);
$('replayVoice').addEventListener('click',()=>{
  if(!playback)return;
  liveAgent?.pause();speaking=true;playback.currentTime=0;
  const done=()=>{speaking=false;liveAgent?.resume();};
  playback.onended=done;playback.onerror=done;
  playback.play().catch(()=>{done();$('voiceStatus').textContent='Audio playback unavailable. Read the confirmation above.';});
});
async function runAgentTool(parameters,isCurrent) {
  const captured=voiceRevision;
  const response=await fetch('/api/voice/agent-tool',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({...parameters,voice_context:voiceContext(),mode,permit:$('permitSelect').value})});
  const data=await response.json();
  if(!isCurrent() || captured!==voiceRevision)throw new Error('The screen changed. Read the current state and try again.');
  if(!response.ok)throw new Error(data.error || 'Could not update parking.');
  if(parameters.action==='get_state')return {result:{success:true,state:data.state}};
  cancelResult();
  await ui.swap(()=>{
    if(!isCurrent() || captured!==voiceRevision)return;
    if(data.action==='dashboard')showDashboard();
    if(data.recommendation){
      const journey=data.action==='go_to_class' || !$('classJourney').classList.contains('hidden');
      destinationId=data.destination_id;showDashboard({journey});renderResult(data.recommendation,false);
      if(data.lot_id)selectLot(data.lot_id);
    }
    $('voiceConfirmation').classList.remove('hidden','is-stale');$('replyText').textContent=data.reply;
  });
  if(!isCurrent() || captured!==voiceRevision)throw new Error('The screen changed. Read its state again.');
  if(data.recommendation)revealRecommendation();
  if(data.action==='preview_route')$('previewButton').click();
  const lot=result?.lots.find(lot=>lot.id===selectedId);
  const output={result:{success:true,reply:data.reply,screen:voiceContext().screen,
    destination:result?.destination,selected_lot:lot?{id:lot.id,name:lot.name,source:lot.source_kind,
      open:lot.open_count,total:lot.total_count,maps_available:!!lot.maps_lot_pin}:null}};
  if(data.action==='open_maps'){
    if(data.navigation_url!==$('navigateLink').href)throw new Error('Selected lot changed.');
    output.navigation={kind:'maps',url:data.navigation_url};
  }else if(data.action==='vision')output.navigation={kind:'vision',url:$('visionDashboardLink').href};
  return output;
}
liveAgent=window.ParkLensAgent.create({button:$('liveAgentButton'),status:$('liveAgentStatus'),
  context:()=>({...voiceContext(),mode,permit:$('permitSelect').value,
    class:classPromptActive?demoClass:null,destination:result?.destination,
    selected_lot:result?.lots.find(lot=>lot.id===selectedId)}),
  onStart:invalidateVoice,
  onMessage:message=>{
    $('voiceConfirmation').classList.remove('hidden','is-stale');
    const user=message.source==='user' || message.role==='user';
    if(user)$('heardText').textContent=`Heard: “${message.message}”`;
    else $('replyText').textContent=message.message;
  },tool:runAgentTool,navigate:target=>{
    if(target.kind==='maps' && (target.url!==$('navigateLink').href || $('navigateLink').classList.contains('hidden'))){
      $('voiceStatus').textContent='The selected lot changed. Ask for directions again.';return;
    }
    rememberJourney();window.location.assign(target.url);
  }});
document.addEventListener('visibilitychange',()=>{if(document.hidden)invalidateVoice();});
fetch('/api/voice/status').then(response=>response.json()).then(data=>{
  const supported=!!(window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
  voiceEnabled=data.enabled && supported;$('talkButton').disabled=!voiceEnabled;
  $('voicePanel').classList.toggle('voice-off',!voiceEnabled);
  $('voiceStatus').textContent=!data.enabled?'Voice is off right now — every step works with the buttons.':!supported?'Voice needs localhost or HTTPS. Every step still works with the buttons.':voiceHint();
  liveAgent.availability(voiceEnabled,data.agent_configured);
}).catch(()=>{$('voicePanel').classList.add('voice-off');$('voiceStatus').textContent='Voice is unavailable — every step works with the buttons.';liveAgent.availability(false,false);});
drawMap();

function voiceHint() {
  if(classPromptActive)return 'Say “Yes” or tell us where you’re going.';
  if(result){
    const lot=result.lots.find(item=>item.id===selectedId);
    return lot?.maps_lot_pin?'Say “open Google Maps” or another destination.':'Say “preview the route” or another destination.';
  }
  return 'Say where you’re headed.';
}
function showDashboard({journey=false}={}) {
  classPromptActive=false;
  $('classPrompt').classList.add('hidden');
  $('dashboardIntro').classList.toggle('hidden',journey);
  $('classJourney').classList.toggle('hidden',!journey);
  $('destinationControls').classList.toggle('hidden',journey);
  $('permitSettings').classList.remove('hidden');
  $('mapDetails').classList.remove('hidden');
  $('dashboardNav').textContent='Back to class';$('dashboardNav').classList.add('is-back');
  document.body.classList.toggle('is-journey',journey);
  if(voiceEnabled && voiceState==='idle') $('voiceStatus').textContent=voiceHint();
  liveAgent?.syncContext();
}
function showClassPrompt() {
  classPromptActive=true;
  try{sessionStorage.removeItem('parklens.journey');}catch(_){}
  result=null;selectedId=null;destinationId=null;routeShown=false;
  $('classPrompt').classList.remove('hidden');
  ['dashboardIntro','classJourney','destinationControls','permitSettings','results','otherLots','mapDetails'].forEach(id=>$(id).classList.add('hidden'));
  $('dashboardNav').textContent='Destinations';$('dashboardNav').classList.remove('is-back');
  document.body.classList.remove('is-journey');
  if(voiceEnabled) $('voiceStatus').textContent=voiceHint();
  markDestination();drawMap();liveAgent?.syncContext();
}
async function navigateFlow(update, target) {
  invalidateVoice();cancelResult();
  if(await ui.swap(()=>{clearVoiceFeedback();update();})) {
    target?.focus({preventScroll:true});
    ui.reveal(target);
  }
}
$('dashboardNav').addEventListener('click',()=>{
  const toDashboard=classPromptActive;
  navigateFlow(()=>toDashboard?showDashboard():showClassPrompt(),toDashboard?$('destinationHeading'):$('classPromptHeading'));
});
$('classNo').addEventListener('click',()=>navigateFlow(()=>showDashboard(),$('destinationHeading')));
$('classYes').addEventListener('click',()=>{
  if(!demoClass) return;
  invalidateVoice();destinationId=demoClass.destination_id;loadResult(true,{journey:true});
});
$('changeDestination').addEventListener('click',()=>navigateFlow(()=>showDashboard(),$('destinationHeading')));
fetch('/api/student/schedule').then(response=>{if(!response.ok)throw new Error();return response.json();}).then(data=>{
  demoClass=data.next_class;
  $('classTime').textContent=demoClass.time_label;
  $('classCourse').textContent=demoClass.course;
  $('classDestination').textContent=demoClass.destination_name;
  $('classTitle').textContent=demoClass.title;
  $('journeyClass').textContent=`${demoClass.course} · ${demoClass.time_label}`;
  $('journeyDestination').textContent=demoClass.destination_name;
  $('classYes').disabled=false;
}).catch(()=>{$('classYes').textContent='Class unavailable — choose a destination below';$('classYes').disabled=true;});
if(new URLSearchParams(location.search).get('view')==='dashboard') showDashboard();

// Restore the validated trip after returning from same-tab navigation. Never
// retain audio or transcripts; destination/permit/lot are rechecked by Flask.
try{
  const saved=JSON.parse(sessionStorage.getItem('parklens.journey') || 'null');
  if(saved && ['thad_cochran_center','cook_library','payne_center'].includes(saved.destination)
      && ['student','visitor'].includes(saved.mode) && ['commuter','residence','faculty'].includes(saved.permit)){
    sessionStorage.removeItem('parklens.journey');
    destinationId=saved.destination;mode=saved.mode;$('permitSelect').value=saved.permit;
    showDashboard();renderPermitControls();
    const restoreRevision=revision+1;
    loadResult(false).then(()=>{if(revision===restoreRevision && result?.lots.some(lot=>lot.id===saved.lot))selectLot(saved.lot);});
  }
}catch(_){}
