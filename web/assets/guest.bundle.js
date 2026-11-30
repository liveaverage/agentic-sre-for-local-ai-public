(()=>{
const $ = (id) => document.getElementById(id);
function text(id, value) { const e=$(id),s=String(value??''); if(e&&e.textContent!==s)e.textContent=s; }
function show(id, visible=true) { const e=$(id); if(e)e.hidden=!visible; }
function node(tag, value, className) { const e=document.createElement(tag); if(value!==undefined)e.textContent=value; if(className)e.className=className; return e; }
async function api(path, {method='GET',body,csrf}={}) {
  const response=await fetch(path,{method,cache:'no-store',credentials:'same-origin',headers:{...(body!==undefined?{'Content-Type':'application/json'}:{}),...(csrf?{'X-CSRF-Token':csrf}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});
  let data; try{data=await response.json();}catch{data={detail:'The service did not return a valid response.'};}
  if(!response.ok){const e=new Error(typeof data.detail==='string'?data.detail:'Request rejected. Check the current session.');e.status=response.status;throw e;}
  return data;
}
function stateLabel(status) { return ({app_available:'Available at last check',app_unavailable:'Unavailable at last check',app_unchecked:'Application check pending',agent_investigating:'Agent investigating',agent_proposed:'Agent proposal complete',agent_stopped:'Agent stopped for review',agent_idle:'Agent idle',unqualified:'Setup required',stopping:'Ending prior work',resetting:'Preparing baseline',ready:'Healthy baseline',incident_ready:'Procedure unavailable',investigating:'Investigating',awaiting_approval:'Awaiting approval',repairing:'Applying approved repair',resolved:'Recovery verified',needs_review:'Presenter review',blocked:'Not ready',ended:'Session ended'})[status]||status; }
function badge(element,status){element.textContent=stateLabel(status);element.className='state-badge '+(['ready','resolved','app_available'].includes(status)?'good':['blocked','needs_review'].includes(status)?'error':'warning');}
function error(id,e){text(id,e.message||String(e));show(id);}
function activity(container,events,limit=5){container.replaceChildren();for(const event of events.slice(-limit).reverse()){const row=node('div',undefined,'activity-item');const time=node('time',new Date(event.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}));row.append(time,node('p',event.message));container.append(row);}if(!events.length)container.append(node('div','Service evidence and approved tool activity will appear here.','empty-state'));}
function followConversation(container,button){
  let following=true,unread=false;
  const update=()=>{button.hidden=following;button.textContent=unread?'New activity ↓':'Latest activity ↓';};
  container.addEventListener('scroll',()=>{following=container.scrollHeight-container.scrollTop-container.clientHeight<=24;if(following)unread=false;update();},{passive:true});
  button.onclick=()=>{following=true;unread=false;container.scrollTop=container.scrollHeight;update();container.focus({preventScroll:true});};
  container._resetFollow=()=>{following=true;unread=false;update();};
  container._syncFollow=changed=>{if(changed){if(following)container.scrollTop=container.scrollHeight;else unread=true;}update();};
  update();
}
function conversation(container,events,key,phone=false){
  let changed=false;
  if(container.dataset.turn!==key){container.replaceChildren();container.dataset.turn=key;container._seen=new Set();container._calls=new Map();container._resetFollow?.();changed=true;}
  const nearBottom=container.scrollHeight-container.scrollTop-container.clientHeight<=24;
  for(const event of events){if(container._seen.has(event.id))continue;container._seen.add(event.id);
    if(['restarted','revoked','resetting','ready','ended','tool'].includes(event.kind))continue;
    changed=true;
    const detail=event.detail||{},isUser=['question','approved','participant'].includes(event.kind),isTool=event.kind.startsWith('tool_');
    const call=detail.call_id||event.id;let row=isTool?container._calls.get(call):null;
    if(!row){
      row=node('article',undefined,'chat-message '+(isUser?'from-user':isTool?'from-tool':'from-agent'));
      row._meta=node('div',undefined,'chat-meta');row._label=node('strong');row._badge=node('span');row._time=node('time');row._body=node('p');row._evidence=node('div',undefined,'chat-evidence');
      row._meta.append(row._label,row._badge,row._time);row.append(row._meta,row._body,row._evidence);container.append(row);if(isTool)container._calls.set(call,row);
    }
    row._label.textContent=isUser?(phone?'You':'Participant'):isTool?({inspect_portal:'Inspect the stack',read_recovery_knowledge:'Read the local runbook',propose_repair:'Propose a scoped repair'}[detail.tool]||'Scoped tool broker'):event.kind==='model_queue'?'Local AI queue':'Local SRE';
    row._badge.textContent={requested:'Requested',checking:'Checking scope',completed:'Allowed · completed',denied:'Denied',failed:'Failed',queued:'Queued',started:'Started'}[detail.outcome]||'';row._badge.className='trace-outcome '+(detail.outcome||'');
    row._time.textContent=new Date(event.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});row._body.textContent=event.message;
    if(detail.evidence){row._evidence.replaceChildren();for(const finding of detail.evidence){const item=node('p',finding.name+': '+finding.finding,'evidence-'+finding.state);row._evidence.append(item);}}
  }
  if(!container.children.length)container.append(node('p','Investigation updates and tool decisions will appear here.','conversation-empty'));
  else if(container.children.length>1){const empty=container.querySelector('.conversation-empty');if(empty)empty.remove();}
  if(container._syncFollow)container._syncFollow(changed);
  else if(changed&&nearBottom)container.scrollTop=container.scrollHeight;
}

// Camera frames and selected photos stay in this browser. Only the invitation key
// reaches the existing same-origin, read-only validation endpoint.
function boothInvitation(value, origin) {
  if (typeof value !== 'string' || value.length > 2048) return null;
  try {
    const url = new URL(value);
    const params = new URLSearchParams(url.hash.slice(1));
    const key = params.get('key');
    if (url.origin !== origin || url.pathname !== '/join' || url.search ||
        url.username || url.password || params.size !== 1 ||
        !/^[A-Za-z0-9_-]{43}$/.test(key || '')) return null;
    return {key, target: '/join#key=' + encodeURIComponent(key)};
  } catch { return null; }
}

function setupQrScanner({dialog, video, status, photo, photoButton, cameraButton,
                                closeButton, buttons, checkInvitation, navigate,
                                origin = globalThis.location?.origin}) {
  const canvas = document.createElement('canvas');
  let stream = null, timer = null, epoch = 0, reading = false, lastRead = '', lastAt = 0;
  const message = value => { status.textContent = value; };
  function stopMedia() {
    epoch++;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    if (stream) for (const track of stream.getTracks()) track.stop();
    stream = null;
    reading = false;
    video.pause?.(); video.srcObject = null;
    video.hidden = true;
    canvas.width = 0; canvas.height = 0;
    cameraButton.hidden = false;
  }
  function close() { stopMedia(); if (dialog.open) dialog.close(); }
  async function found(raw, stamp = epoch) {
    if (!dialog.open || stamp !== epoch || reading) return false;
    const now = Date.now();
    if (raw === lastRead && now - lastAt < 2000) return false;
    lastRead = raw; lastAt = now;
    const invitation = boothInvitation(raw, origin);
    if (!invitation) { message('That code is not for this booth. Point at the current booth QR.'); return false; }
    reading = true; message('Checking this invitation…');
    try {
      await checkInvitation(invitation.key);
      if (!dialog.open || stamp !== epoch) return false;
      close(); navigate(invitation.target); return true;
    } catch (error) {
      if (dialog.open && stamp === epoch) message(
        error.status === 409 || error.status === 422
          ? 'That invitation expired or was already used. Scan the current code on the booth monitor.'
          : error.status === 403
            ? 'The presenter has paused admission. Wait for the booth to reopen, then scan a fresh code.'
            : 'The invitation could not be checked. Try scanning again when your connection is ready.');
      return false;
    } finally { if (stamp === epoch) reading = false; }
  }
  function decode(image, width, height, limit = 1280) {
    if (!width || !height) return null;
    const scale = Math.min(1, limit / Math.max(width, height));
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    const context = canvas.getContext('2d', {willReadFrequently: true});
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const frame = context.getImageData(0, 0, canvas.width, canvas.height);
    return globalThis.jsQR(frame.data, frame.width, frame.height, {inversionAttempts: 'attemptBoth'})?.data || null;
  }
  async function tick(stamp) {
    if (!dialog.open || !stream || stamp !== epoch) return;
    try {
      if (video.readyState >= 2 && !reading) {
        const raw = decode(video, video.videoWidth, video.videoHeight);
        if (raw && await found(raw, stamp)) return;
      }
    } catch { message('Hold the QR steady inside the camera view, or take a QR photo.'); }
    if (dialog.open && stream && stamp === epoch) timer = setTimeout(() => tick(stamp), 220);
  }
  async function startCamera() {
    stopMedia();
    const stamp = epoch;
    lastRead = ''; lastAt = 0;
    if (!globalThis.isSecureContext || !globalThis.navigator?.mediaDevices?.getUserMedia) {
      message('Live camera is unavailable here. Take a QR photo below, or scan with your phone’s Camera app.'); return;
    }
    if (typeof globalThis.jsQR !== 'function') {
      message('The QR reader did not load. Refresh this page, or scan with your phone’s Camera app.'); return;
    }
    cameraButton.hidden = true; message('Allow camera access, then point at the current QR on the booth monitor.');
    try {
      const next = await navigator.mediaDevices.getUserMedia({audio: false,
        video: {facingMode: {ideal: 'environment'}, width: {ideal: 1280}, height: {ideal: 720}}});
      // Permission prompts may resolve after Cancel or after leaving the page.
      if (!dialog.open || stamp !== epoch) { for (const track of next.getTracks()) track.stop(); return; }
      stream = next; video.srcObject = stream; video.hidden = false;
      await video.play();
      if (!dialog.open || stamp !== epoch) return;
      message('Point at the booth QR. Scanning starts automatically.');
      tick(stamp);
    } catch {
      if (dialog.open && stamp === epoch) {
        stopMedia(); message('Camera access is unavailable. Take a QR photo below, or use your phone’s Camera app.');
      }
    }
  }
  async function open() {
    if (!dialog.open) dialog.showModal();
    await startCamera();
  }
  function loadPhoto(file) {
    return new Promise((resolve, reject) => {
      const image = new Image(), url = URL.createObjectURL(file);
      image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
      image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Unreadable photo')); };
      image.src = url;
    });
  }
  photo.onchange = async () => {
    const file = photo.files?.[0]; photo.value = '';
    if (!file || !dialog.open) return;
    stopMedia(); const stamp = epoch; lastRead = ''; lastAt = 0;
    if (!file.type.startsWith('image/') || file.type === 'image/svg+xml' || file.size > 15 * 1024 * 1024) {
      message('Choose a camera photo under 15 MB.'); return;
    }
    if (typeof globalThis.jsQR !== 'function') { message('Refresh the page to load the QR reader, or use your phone’s Camera app.'); return; }
    message('Reading the QR photo on your device…');
    try {
      const image = await loadPhoto(file);
      if (!dialog.open || stamp !== epoch) return;
      const raw = decode(image, image.naturalWidth, image.naturalHeight, 1600);
      if (raw) await found(raw, stamp);
      else message('No QR found. Take a closer, well-lit photo of the code on the booth monitor.');
    } catch { if (dialog.open && stamp === epoch) message('This photo could not be read. Take another photo, or use your phone’s Camera app.'); }
  };
  photoButton.onclick = () => { stopMedia(); photo.click(); };
  cameraButton.onclick = startCamera;
  closeButton.onclick = close;
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', stopMedia);
  dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
  for (const button of buttons) button.onclick = open;
  window.addEventListener('pagehide', close);
  document.addEventListener?.('visibilitychange', () => {
    if (document.hidden && dialog.open) { stopMedia(); message('Camera paused. Choose Try live camera or take a QR photo.'); }
  });
  return {open, close, found};
}

const incidentHistoryStorage='sre.completed-incidents.v1';
const incidentIds=['database_address','proxy_port','database_stopped'];
function readIncidentHistory(){
  try{
    const saved=JSON.parse(localStorage.getItem(incidentHistoryStorage)||'null');
    if(saved&&Number.isFinite(saved.expires)&&saved.expires>Date.now()&&saved.expires<=Date.now()+86400000&&Array.isArray(saved.completed)&&saved.completed.length<=3&&saved.completed.every(id=>incidentIds.includes(id)))return [...new Set(saved.completed)];
    localStorage.removeItem(incidentHistoryStorage);
  }catch{}
  return [];
}
function saveIncidentHistory(completed){
  try{localStorage.setItem(incidentHistoryStorage,JSON.stringify({completed,expires:Date.now()+86400000}));}catch{}
}
followConversation($('phone-events'),$('latest-activity'));
const invitationStorage='sre.pending-invitation.v1';
let invitation=new URLSearchParams(location.hash.slice(1)).get('key')||'';
function rememberInvitation(expires=Date.now()+300000){
  try{
    sessionStorage.setItem(invitationStorage,JSON.stringify({key:invitation,expires}));
    // Only scrub after a tab-scoped copy exists. If storage is blocked, keep the
    // fragment (never sent over HTTP) so a refresh can still resume the invitation.
    history.replaceState(null,'',location.pathname);
  }catch{}
}
function forgetInvitation(){
  invitation='';
  try{sessionStorage.removeItem(invitationStorage);}catch{}
  history.replaceState(null,'',location.pathname);
}
if(invitation)rememberInvitation();
else try{
  const saved=JSON.parse(sessionStorage.getItem(invitationStorage)||'null');
  if(saved&&typeof saved.key==='string'&&saved.expires>Date.now()&&saved.expires<=Date.now()+300000)invitation=saved.key;
  else sessionStorage.removeItem(invitationStorage);
}catch{}
let csrf='', proposalId='', joined=false, stopped=false, polling=false, acting=false;
let approvalUntil=0, shownProposalId='', acceptedProposalId='';
const approvalDialog=$('phone-proposal');
const qrScanner=setupQrScanner({dialog:$('qr-scanner'),video:$('qr-camera'),status:$('qr-scan-status'),
  photo:$('qr-photo'),photoButton:$('qr-photo-button'),cameraButton:$('qr-camera-button'),
  closeButton:$('close-qr-scanner'),buttons:[$('scan-booth-qr-again')],
  checkInvitation:key=>api('/api/invitation/check',{method:'POST',body:{key}}),
  navigate:target=>location.assign(target)});
function clearApproval(){
  proposalId='';approvalUntil=0;
  show('approval-activity',false);show('review-approval-top',false);
  $('approve-button').disabled=true;
  if(approvalDialog.open)approvalDialog.close();
}
function openApproval(){
  if(!proposalId||acting||Date.now()>=approvalUntil){if(!acting)clearApproval();return;}
  if(!approvalDialog.open)approvalDialog.showModal();
}
function dismissApproval(){if(approvalDialog.open)approvalDialog.close();}
$('close-approval').onclick=dismissApproval;
$('review-approval').onclick=openApproval;
$('review-approval-top').onclick=openApproval;
approvalDialog.addEventListener('cancel',event=>{event.preventDefault();dismissApproval();});
approvalDialog.addEventListener('click',event=>{if(event.target===approvalDialog)dismissApproval();});
approvalDialog.addEventListener('close',()=>{if(proposalId&&!acting)$('review-approval').focus();});
window.addEventListener('hashchange',()=>{if(new URLSearchParams(location.hash.slice(1)).has('key'))location.reload();});
function view(id){if(id==='pending-section'||id==='active-section')qrScanner.close();for(const section of ['join-section','pending-section','active-section','ended-section'])show(section,section===id);}
function incident(lane,scenario){return `${scenario?.title||'Service recovery'} incident`;}
function clock(seconds){return `${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;}
function ended(receipt,outcome){
  clearApproval();stopped=true;if(receipt)joined=true;forgetInvitation();view('ended-section');
  text('phone-title',receipt?'Back online.':'Your turn has ended.');
  text('phone-intro',receipt?incident(receipt.lane,receipt.scenario):'This session no longer controls an incident.');
  text('completion-heading',receipt?'SOP 104 is available again.':'Control released.');
  text('completion-detail',receipt?'The original page and authenticated database read passed. You can review your recovery below.':outcome?.message||'This turn is no longer active. Scan a new invitation, or ask the presenter if it ended unexpectedly.');
  show('phone-error',false);show('completion-explain',!!receipt?.steps?.length);show('completed-preview',!!receipt?.page_available);
  if(!receipt)return;
  if(receipt.status==='resolved'&&receipt.verification?.ok&&incidentIds.includes(receipt.scenario?.id))saveIncidentHistory([...new Set([...readIncidentHistory(),receipt.scenario.id])]);
  conversation($('completion-events'),receipt.events||[],receipt.lane+':complete',true);
  const steps=$('recovery-steps');steps.replaceChildren();
  for(const step of receipt.steps||[]){const item=node('li');item.append(node('strong',step.title),node('p',step.detail));steps.append(item);}
  if(receipt.page_available)$('recovered-preview').src='/api/guest/recovered-page';
}
$('completion-explain').onclick=()=>{const open=$('recovery-explanation').hidden;show('recovery-explanation',open);$('completion-explain').setAttribute('aria-expanded',String(open));};
function invitationMessage(message,retry=false){
  show('join-form',false);$('join-form').querySelector('button').disabled=true;
  text('invitation-status',message);show('invitation-status');show('retry-invitation',retry);
}
function showJoinForm(){
  show('invitation-status',false);show('retry-invitation',false);show('join-form');
  $('join-form').querySelector('button').disabled=false;
}
async function prepareJoin(){
  if(!invitation){
    await poll();
    if(!joined){
      text('phone-intro','A current booth invitation is required to join.');
      invitationMessage('Scan the current QR code on the booth monitor. Each invitation is single-use and expires quickly.');
    }
    return;
  }
  invitationMessage('Checking your invitation…');
  try{
    const status=await api('/api/invitation/check',{method:'POST',body:{key:invitation}});
    rememberInvitation(Date.now()+Math.min(300,status.expires_in)*1000);
    showJoinForm();
  }catch(e){
    // Static assets can update without ending live turns. Older controllers lack
    // this read-only precheck; their atomic Join still enforces all admission rules.
    if(e.status===404)showJoinForm();
    else if(e.status===409||e.status===422){forgetInvitation();invitationMessage('This invitation was claimed or expired. Scan the current QR code on the booth monitor.');}
    else invitationMessage(e.message||'Unable to check your invitation. Please try again.',true);
  }
}
$('retry-invitation').onclick=prepareJoin;
$('join-form').onsubmit=async(e)=>{e.preventDefault();if(!invitation)return;show('phone-error',false);const button=e.submitter||$('join-form').querySelector('button');button.disabled=true;try{const result=await api('/api/join',{method:'POST',body:{key:invitation,name:$('display-name').value,completed_scenarios:readIncidentHistory()}});if(Array.isArray(result.completed_scenarios))saveIncidentHistory(result.completed_scenarios);forgetInvitation();csrf=result.csrf;joined=true;view('pending-section');poll();}catch(e){if(e.status===409){forgetInvitation();invitationMessage('This invitation was claimed or expired. Scan the current QR code on the booth monitor.');}else if(e.status===403)invitationMessage(e.message,true);else error('phone-error',e);}finally{button.disabled=!invitation||$('join-form').hidden;}};
$('investigate-button').onclick=async()=>{try{$('investigate-button').disabled=true;await api('/api/guest/investigate',{method:'POST',body:{},csrf});poll();}catch(e){error('phone-error',e);$('investigate-button').disabled=false;}};
$('approve-button').onclick=async()=>{if(acting||$('approve-button').disabled||!proposalId)return;if(Date.now()>=approvalUntil){clearApproval();await poll();return;}acting=true;const submitted=proposalId;try{show('approval-error',false);$('approve-button').disabled=true;text('approve-button','Submitting your approval…');await api('/api/guest/approve',{method:'POST',body:{proposal_id:submitted},csrf});acceptedProposalId=submitted;clearApproval();}catch(e){error('approval-error',e);error('phone-error',e);}finally{acting=false;await poll();}};
$('explain-button').onclick=async()=>{try{$('explain-button').disabled=true;await api('/api/guest/explain',{method:'POST',body:{},csrf});await poll();}catch(e){error('phone-error',e);}finally{$('explain-button').disabled=false;}};
async function poll(){
  if(stopped||polling)return;polling=true;
  try{
    const state=await api('/api/guest/state');joined=true;csrf=state.csrf;show('phone-error',false);
    if(state.status==='pending'){
      clearApproval();view('pending-section');show('conversation-section',false);
      text('pending-heading',state.auto_accept?(state.waiting_for_untried?'A different incident is next.':'You’re next in line.'):state.self_service?'Automatic assignment is paused.':'You’re in the queue.');
      text('pending-detail',state.auto_accept?(state.waiting_for_untried?'You’ve already recovered an incident in this browser. We’ll wait for one you haven’t tried; keep this page open.':`Queue position ${state.queue_position||'—'}. Your incident will open here as soon as one is ready.`):state.self_service?'The presenter has paused new assignments. Current investigations continue; keep this page open.':'The presenter will activate your turn here. Keep this page open.');return;
    }
    view('active-section');show('conversation-section',state.scenario_status!=='incident_ready');text('phone-title','Your local SRE.');text('phone-intro',incident(state.lane,state.scenario));
    text('incident-scenario',state.scenario?.summary||'Bring the operations knowledge hub back online.');
    show('healthy-preview',!!state.healthy_page_available);show('healthy-preview-unavailable',!state.healthy_page_available);
    const referenceKey=state.lane+':'+state.generation;
    if(state.healthy_page_available&&$('healthy-preview').dataset.reference!==referenceKey){$('healthy-preview').src='/api/guest/healthy-page';$('healthy-preview').dataset.reference=referenceKey;}
    const timer=state.timing;if(timer)text('phone-timer',`Turn ${clock(timer.turn_remaining_seconds)} · ${timer.idle_paused?'Idle timer paused during agent work':'Idle '+clock(timer.idle_remaining_seconds)}`);
    if($('expected-portal').dataset.started!==state.lane){$('expected-portal').open=state.scenario_status==='incident_ready';$('expected-portal').dataset.started=state.lane;}
    if(state.scenario_status!=='incident_ready'&&$('expected-portal').dataset.collapsed!=='yes'){$('expected-portal').open=false;$('expected-portal').dataset.collapsed='yes';}
    const phase=state.scenario_status;
    const proposal=state.proposal;
    // Older controllers may deliver a draft while still investigating. Fail closed.
    const accepted=!!proposal?.id&&proposal.id===acceptedProposalId;
    const canApprove=!accepted&&state.action?.state==='approve'&&phase==='awaiting_approval'&&proposal?.status==='pending'&&state.action.remaining_seconds>0;
    const action=accepted?{state:'working',title:'Your approval was accepted',detail:'The controller is applying and verifying your approved repair.'}:state.action||{state:'working',title:'Investigation in progress',detail:'No action needed. Waiting for a validated repair.'};
    text('phone-status',canApprove?'Your input is needed':accepted||phase==='repairing'?'Recovery in progress':phase==='incident_ready'?'Ready to investigate':'Agent working · no action needed');
    $('phone-next-step').dataset.state=action.state;
    text('next-step-title',action.title);text('next-step-detail',action.detail+(timer?.turn_remaining_seconds<=30?' This turn ends in '+clock(timer.turn_remaining_seconds)+'.':''));
    show('approval-countdown',canApprove);if(canApprove)text('approval-countdown',`Review window: ${clock(action.remaining_seconds)} remaining`);
    $('investigate-button').disabled=phase!=='incident_ready';show('investigate-button',phase==='incident_ready');
    show('approval-activity',canApprove);show('review-approval-top',canApprove);
    if(canApprove){
      if(proposalId!==proposal.id)show('approval-error',false);
      proposalId=proposal.id;text('proposal-summary',proposal.summary);text('proposal-rationale',proposal.rationale);
      approvalUntil=Date.now()+state.action.remaining_seconds*1000;
      text('approval-activity-summary',proposal.summary);
      text('modal-approval-countdown',`Approval window: ${clock(state.action.remaining_seconds)} remaining`);
      $('approve-button').disabled=acting;
      text('approve-button',acting?'Submitting your approval…':'Approve this repair');
    }else clearApproval();
    show('explain-button',!!state.inspection?.length);text('explain-button',canApprove?'Explain these findings (optional)':'Explain evidence so far (optional)');
    const first=state.events?.[0];conversation($('phone-events'),state.events||[],state.lane+':'+(first?.generation||first?.id||'active'),true);
    if(canApprove&&shownProposalId!==proposal.id){shownProposalId=proposal.id;openApproval();}
  }catch(e){
    if(e.status===401){let receipt;try{receipt=await api('/api/guest/receipt');}catch{}let outcome;if(!receipt&&joined)try{outcome=await api('/api/guest/outcome');}catch{}if(receipt||joined)ended(receipt,outcome);}
    else if(e.status!==401)error('phone-error',e);
  }finally{polling=false;}
}
prepareJoin();setInterval(()=>{if(proposalId&&Date.now()>=approvalUntil&&!acting)clearApproval();if(joined)poll();},1000);
})();
