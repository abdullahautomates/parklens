const $ = (id) => document.getElementById(id);
let job = null;
let spaces = [];
let pending = [];
let pollTimer = null;
let syncing = false;
let editing = false;
const pad = (n) => String(n).padStart(2, '0');
const cloneSpaces = (list) => (list || []).map(space => space.map(point => [...point]));

function setMessage(text, isError = false) {
  $('message').textContent = text;
  $('message').classList.toggle('error', isError);
}

function setStatus(text, state = '') {
  $('statusPill').className = 'status-pill ' + state;
  $('statusPill').lastElementChild.textContent = text;
}

async function requestJSON(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try { data = await response.json(); } catch { throw new Error('The server returned an unexpected response.'); }
  if (!response.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

// Progress stepper: 1 upload → 2 mark → 3 analyze → 4 review & link.
function updateSteps() {
  let current = 1;
  if (job) current = 2;
  if (job && spaces.length && !pending.length) current = 3;
  if (job?.status === 'processing') current = 3;
  if (job?.status === 'complete' && !editing) current = 4;
  document.querySelectorAll('#steps li').forEach(item => {
    const step = Number(item.dataset.step);
    item.classList.toggle('done', step < current);
    item.classList.toggle('current', step === current);
    if (step === current) item.setAttribute('aria-current', 'step'); else item.removeAttribute('aria-current');
  });
}

function canEdit() {
  return !!job && job.status !== 'processing' && (job.status !== 'complete' || editing);
}

function updateSpaceUI() {
  const editable = canEdit();
  $('totalCount').textContent = spaces.length;
  $('availableFraction').textContent = `/ ${spaces.length || '—'} MARKED`;
  $('occupiedFraction').textContent = `/ ${spaces.length || '—'} MARKED`;
  $('spaceListCount').textContent = `${spaces.length} ${spaces.length === 1 ? 'SPACE' : 'SPACES'}`;
  $('spaceList').innerHTML = spaces.length
    ? spaces.map((_, i) => `<div class="space-item" data-index="${i}"><span class="space-item-index">P${pad(i + 1)}</span><span>Parking space ${pad(i + 1)}</span><button class="space-remove" type="button" data-index="${i}" aria-label="Remove space P${pad(i + 1)}" ${editable ? '' : 'disabled'}>×</button></div>`).join('')
    : '<div class="space-empty">Your spaces will appear here.</div>';
  const next = `space P${pad(spaces.length + 1)}`;
  $('cornerHint').textContent = `SPACE ${pad(spaces.length + 1)} · CORNER ${pending.length + 1} OF 4`;
  $('imageBadgeText').textContent = pending.length
    ? `Corner ${pending.length + 1} of 4 for ${next} — keep going around the edge`
    : spaces.length ? `${spaces.length} marked · click to start ${next}, or run the analysis` : `Click corner 1 of 4 for ${next}`;
  $('undoButton').disabled = !editable || (!spaces.length && !pending.length);
  $('clearButton').disabled = !editable || (!spaces.length && !pending.length);
  $('analyzeButton').disabled = !spaces.length || !job || job.status === 'processing' || pending.length > 0;
  $('analyzeHint').textContent = !job ? 'Upload a video to get started.'
    : job.status === 'processing' ? ''
    : pending.length ? 'Finish the space you started (or press Esc) before running.'
    : !spaces.length ? 'Mark at least one parking space to continue.'
    : job.status === 'complete' && !editing ? ''
    : `Ready to analyze ${spaces.length} ${spaces.length === 1 ? 'space' : 'spaces'}.`;
  drawOverlay();
  updateSteps();
}

function svgElement(name, attributes) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
}

function drawOverlay() {
  const overlay = $('spaceOverlay');
  if (!job) return;
  overlay.setAttribute('viewBox', `0 0 ${job.width} ${job.height}`);
  overlay.replaceChildren();
  const scale = ([x, y]) => [x * job.width, y * job.height];
  spaces.forEach((space, index) => {
    const points = space.map(scale);
    overlay.append(svgElement('polygon', {points: points.map(p => p.join(',')).join(' '), class: 'space-polygon', 'data-index': index}));
    const center = points.reduce((a, p) => [a[0] + p[0], a[1] + p[1]], [0, 0]).map(v => v / 4);
    const label = svgElement('text', {x: center[0], y: center[1], class: 'space-label'});
    label.textContent = `P${pad(index + 1)}`;
    overlay.append(label);
  });
  if (pending.length) {
    const points = pending.map(scale);
    overlay.append(svgElement('polyline', {points: points.map(p => p.join(',')).join(' '), class: 'pending-line'}));
    points.forEach(([x, y], index) => overlay.append(svgElement('circle', {cx: x, cy: y, r: Math.max(5, job.width / 180), class: 'pending-point', 'data-corner': index + 1})));
  }
}

function showEditor() {
  $('emptyViewer').classList.add('hidden');
  $('videoViewer').classList.add('hidden');
  $('editorViewer').classList.remove('hidden');
  $('viewerTitle').textContent = 'Map your spaces';
  $('viewerSubtitle').textContent = `${job.width} × ${job.height} · ${formatTime(job.duration)} FOOTAGE`;
  $('backToPlayback').classList.toggle('hidden', !(job.status === 'complete' && editing));
}

function showFile(name, subtitle) {
  $('dropzone').classList.add('has-file');
  $('uploadTitle').textContent = name;
  $('uploadSubtitle').textContent = subtitle;
}

async function upload(file) {
  if (!file) return;
  clearInterval(pollTimer);
  job = null; spaces = []; pending = []; editing = false;
  $('mappingPanel').classList.add('hidden');
  updateSpaceUI();
  $('analyzeButton').disabled = true;
  showFile(file.name, 'Preparing video for playback…');
  setMessage('Uploading and preparing the first frame. Large videos can take a minute.');
  setStatus('Preparing footage', 'working');
  $('dropzone').classList.add('busy');
  const form = new FormData(); form.append('video', file);
  try {
    job = await requestJSON('/api/jobs', {method: 'POST', body: form});
    history.replaceState(null, '', `?job=${job.id}`);
    $('previewImage').src = `/api/jobs/${job.id}/preview`;
    showEditor();
    showFile(job.filename, 'Video ready · tap to replace');
    setStatus('Ready to map', 'ready');
    setMessage('Click the four corners of the first parking space on the frame.');
    updateSpaceUI();
  } catch (error) {
    $('dropzone').classList.remove('has-file');
    $('uploadTitle').textContent = 'Choose a video or drop it here';
    $('uploadSubtitle').textContent = 'MP4, MOV, AVI, MKV, WebM · up to 500 MB';
    setMessage(error.message, true);
    setStatus('Upload failed', 'error');
    updateSteps();
  } finally { $('dropzone').classList.remove('busy'); $('videoInput').value = ''; }
}

function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return '00:00';
  const s = Math.floor(seconds);
  return `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

function updateCounts(time) {
  if (!job?.samples?.length) return;
  const samples = job.samples;
  let lo = 0, hi = samples.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (samples[mid][0] <= time + 0.025) lo = mid; else hi = mid - 1;
  }
  const sample = samples[lo];
  $('availableCount').textContent = sample[1];
  $('occupiedCount').textContent = sample[2];
  $('playbackTime').textContent = `${formatTime(time)} / ${formatTime(job.duration)}`;
}

function syncVideos(source, target) {
  if (syncing) return;
  syncing = true;
  if (Math.abs(source.currentTime - target.currentTime) > 0.25) target.currentTime = source.currentTime;
  if (source.paused && !target.paused) target.pause();
  if (!source.paused && target.paused) target.play().catch(() => {});
  updateCounts(source.currentTime);
  syncing = false;
}

function showResults() {
  editing = false;
  $('progressWrap').classList.add('hidden');
  $('analyzeButton').disabled = false;
  $('analyzeText').textContent = 'Run analysis again';
  const poster = `/api/jobs/${job.id}/preview`;
  $('originalVideo').poster = poster;
  $('annotatedVideo').poster = poster;
  $('originalVideo').src = `/api/jobs/${job.id}/original`;
  $('annotatedVideo').src = `/api/jobs/${job.id}/annotated`;
  $('emptyViewer').classList.add('hidden');
  $('editorViewer').classList.add('hidden');
  $('videoViewer').classList.remove('hidden');
  $('viewerTitle').textContent = 'Detection playback';
  $('viewerSubtitle').textContent = 'ORIGINAL / AI ANNOTATED';
  setStatus('Analysis complete', 'complete');
  setMessage('Analysis complete. Press play — the counts above follow the video.');
  updateSpaceUI();
  updateCounts(0);
  setupMapping();
}

async function setupMapping() {
  if (!job || job.status !== 'complete') return;
  const panel = $('mappingPanel');
  panel.classList.remove('hidden');
  $('mappingMessage').textContent = '';
  $('mappingMessage').classList.remove('error');
  try {
    const config = await requestJSON('/api/student/source');
    if (job.id === config.unverified_demo_job_id) {
      $('mappingForm').classList.add('hidden');
      $('mappingMessage').textContent = 'This 34-second recording is not verified as a USM campus camera. It remains vision evidence and cannot be linked to a campus lot.';
      return;
    }
    $('mappingForm').classList.remove('hidden');
    const lots = Object.entries(config.lots);
    const saved = config.source?.job_id === job.id ? config.source.assignments : {};
    const lotOption = ([lotId, lot]) => {
      const option = document.createElement('option');
      option.value = lotId;
      option.textContent = `${lot.name} · ${lot.grid}`;
      return option;
    };
    const all = $('mappingAll');
    all.replaceChildren(new Option('Choose a lot…', ''), new Option('Unlink all spaces', '__none__'));
    lots.forEach(entry => all.append(lotOption(entry)));
    const rows = $('mappingRows');
    rows.replaceChildren();
    for (let index = 0; index < spaces.length; index++) {
      const spaceId = `P${pad(index + 1)}`;
      const row = document.createElement('div');
      row.className = 'mapping-row';
      const label = document.createElement('label');
      label.textContent = spaceId;
      label.htmlFor = `map-${spaceId}`;
      const select = document.createElement('select');
      select.id = `map-${spaceId}`;
      select.dataset.spaceId = spaceId;
      select.append(new Option('Not linked', ''));
      lots.forEach(entry => select.append(lotOption(entry)));
      select.value = saved[spaceId] || '';
      row.append(label, select);
      rows.append(row);
    }
    const values = [...rows.querySelectorAll('select')].map(select => select.value);
    all.value = values.length && values.every(value => value && value === values[0]) ? values[0] : '';
    $('mappingVerified').checked = config.source?.job_id === job.id;
    $('mappingCameraName').value = config.source?.job_id === job.id ? config.source.camera_name || '' : '';
    if (config.source?.job_id === job.id) $('mappingMessage').textContent = 'Campus link saved for this analysis.';
  } catch (error) { $('mappingMessage').textContent = error.message; $('mappingMessage').classList.add('error'); }
}

$('mappingAll').addEventListener('change', event => {
  const value = event.target.value;
  if (!value) return;
  $('mappingRows').querySelectorAll('select').forEach(select => { select.value = value === '__none__' ? '' : value; });
  if (value === '__none__') event.target.value = '';
});
$('mappingRows').addEventListener('change', () => {
  const values = [...$('mappingRows').querySelectorAll('select')].map(select => select.value);
  $('mappingAll').value = values.every(value => value && value === values[0]) ? values[0] : '';
});

$('publishMapping').addEventListener('click', async () => {
  if (!job) return;
  const assignments = {};
  $('mappingRows').querySelectorAll('select').forEach(select => { if (select.value) assignments[select.dataset.spaceId] = select.value; });
  try {
    await requestJSON('/api/student/source', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({job_id: job.id, camera_name: $('mappingCameraName').value.trim(), assignments, verified: $('mappingVerified').checked})});
    $('mappingMessage').classList.remove('error');
    $('mappingMessage').textContent = 'Campus link saved. The student view now shows these spaces as recorded footage.';
  } catch (error) { $('mappingMessage').classList.add('error'); $('mappingMessage').textContent = error.message; }
});

async function poll() {
  if (!job) return;
  try {
    job = await requestJSON(`/api/jobs/${job.id}`);
    $('progressBar').style.width = `${job.progress}%`;
    $('progressBar').parentElement.setAttribute('aria-valuenow', job.progress);
    $('progressText').textContent = `Processing frames · ${job.progress}%`;
    if (job.samples.length) updateCounts(job.samples[job.samples.length - 1][0]);
    if (job.status === 'complete') {
      clearInterval(pollTimer);
      showResults();
    } else if (job.status === 'error') {
      clearInterval(pollTimer);
      $('progressWrap').classList.add('hidden');
      $('analyzeText').textContent = 'Try analysis again';
      setStatus('Analysis failed', 'error');
      setMessage(job.error || 'Analysis failed.', true);
      updateSpaceUI();
    }
  } catch (error) { clearInterval(pollTimer); setMessage(error.message, true); }
}

$('spaceOverlay').addEventListener('click', event => {
  if (!canEdit()) return;
  const rect = event.currentTarget.getBoundingClientRect();
  pending.push([Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)), Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))]);
  if (pending.length === 4) { spaces.push(pending); pending = []; setMessage(`Space P${pad(spaces.length)} marked. Add another or run the analysis.`); }
  updateSpaceUI();
});

function undo() {
  if (!canEdit()) return;
  if (pending.length) pending.pop(); else if (spaces.length) { spaces.pop(); setMessage('Last space removed.'); }
  updateSpaceUI();
}
$('undoButton').addEventListener('click', undo);
$('clearButton').addEventListener('click', () => {
  if (spaces.length > 2 && !confirm(`Remove all ${spaces.length} marked spaces?`)) return;
  spaces = []; pending = []; updateSpaceUI(); setMessage('All marked spaces cleared.');
});
$('spaceList').addEventListener('click', event => {
  const button = event.target.closest('.space-remove');
  if (!button || !canEdit()) return;
  const index = Number(button.dataset.index);
  spaces.splice(index, 1);
  setMessage(`Space P${pad(index + 1)} removed. Remaining spaces were renumbered.`);
  updateSpaceUI();
});
for (const [type, on] of [['mouseover', true], ['mouseout', false], ['focusin', true], ['focusout', false]]) {
  $('spaceList').addEventListener(type, event => {
    const item = event.target.closest('.space-item');
    if (!item) return;
    $('spaceOverlay').querySelector(`polygon[data-index="${item.dataset.index}"]`)?.classList.toggle('is-highlighted', on);
  });
}
document.addEventListener('keydown', event => {
  if ($('editorViewer').classList.contains('hidden') || event.target.matches('input, select, textarea')) return;
  if (event.key === 'Escape' && pending.length) { pending = []; updateSpaceUI(); setMessage('Corners for this space were cancelled.'); }
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); undo(); }
});

$('editSpacesButton').addEventListener('click', () => {
  if (!job) return;
  editing = true;
  $('originalVideo').pause(); $('annotatedVideo').pause();
  $('mappingPanel').classList.add('hidden');
  showEditor();
  setStatus('Editing spaces', 'ready');
  setMessage('Adjust your spaces, then run the analysis again to refresh the results.');
  updateSpaceUI();
});
$('backToPlayback').addEventListener('click', () => {
  if (!job) return;
  spaces = cloneSpaces(job.spaces);
  pending = [];
  showResults();
});

$('analyzeButton').addEventListener('click', async () => {
  if (!job || !spaces.length || pending.length) return;
  $('analyzeButton').disabled = true;
  $('analyzeText').textContent = 'Analyzing footage…';
  $('mappingPanel').classList.add('hidden');
  setMessage('Saving spaces and starting YOLO detection.');
  try {
    await requestJSON(`/api/jobs/${job.id}/spaces`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({spaces})});
    job = await requestJSON(`/api/jobs/${job.id}/process`, {method: 'POST'});
    editing = false;
    $('progressWrap').classList.remove('hidden');
    $('progressBar').style.width = '0%';
    setStatus('Analyzing video', 'working');
    setMessage('Detecting vehicles in every sampled frame. You can keep this tab open.');
    updateSpaceUI();
    pollTimer = setInterval(poll, 900);
    poll();
  } catch (error) { $('analyzeButton').disabled = false; $('analyzeText').textContent = 'Run AI analysis'; setMessage(error.message, true); }
});

$('videoInput').addEventListener('change', event => upload(event.target.files[0]));
$('dropzone').addEventListener('keydown', event => {
  if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('videoInput').click(); }
});
for (const eventName of ['dragenter', 'dragover']) $('dropzone').addEventListener(eventName, event => { event.preventDefault(); $('dropzone').classList.add('dragging'); });
for (const eventName of ['dragleave', 'drop']) $('dropzone').addEventListener(eventName, event => { event.preventDefault(); $('dropzone').classList.remove('dragging'); });
$('dropzone').addEventListener('drop', event => upload(event.dataTransfer.files[0]));
// Dropping a file anywhere on the empty viewer also works.
for (const eventName of ['dragover', 'drop']) $('emptyViewer').addEventListener(eventName, event => { event.preventDefault(); if (eventName === 'drop') upload(event.dataTransfer.files[0]); });
for (const [source, target] of [[$('originalVideo'), $('annotatedVideo')], [$('annotatedVideo'), $('originalVideo')]]) {
  for (const eventName of ['play', 'pause', 'seeked', 'timeupdate']) source.addEventListener(eventName, () => syncVideos(source, target));
}

async function restoreJob() {
  const jobId = new URLSearchParams(location.search).get('job');
  if (!jobId) { updateSpaceUI(); return; }
  try {
    job = await requestJSON(`/api/jobs/${encodeURIComponent(jobId)}`);
    spaces = cloneSpaces(job.spaces);
    showFile(job.filename, 'Video ready · tap to replace');
    $('previewImage').src = `/api/jobs/${job.id}/preview`;
    updateSpaceUI();
    if (job.status === 'complete') showResults();
    else {
      showEditor();
      setStatus(job.status === 'processing' ? 'Analyzing video' : 'Ready to map', job.status === 'processing' ? 'working' : 'ready');
      if (job.status === 'processing') { $('progressWrap').classList.remove('hidden'); pollTimer = setInterval(poll, 900); poll(); }
      if (job.status === 'error') setMessage(job.error || 'Analysis failed.', true);
    }
  } catch {
    history.replaceState(null, '', location.pathname);
    setMessage('That saved analysis could not be found. Upload a video to start a new one.', true);
    updateSpaceUI();
  }
}
restoreJob();
