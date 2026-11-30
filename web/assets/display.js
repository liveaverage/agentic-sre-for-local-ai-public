import {$,text,show,node,api,conversation} from './common.js';
import {FlowMotion} from './flow-motion.js';
import {PolicyView} from './policy-view.js';
let selected='lane-1', follow=true, lastQR='', lastPreview='', lastState=null, previousAt=0, focusedComponent=null;
const seen=new Set(), monitorBase=location.pathname.replace(/\/$/,'');
const flow=new FlowMotion($('topology'),$('flow-caption'));
const policyView=new PolicyView(monitorBase,()=>({laneId:selected}));
const sprite='/assets/icons/booth.svg#i-';
const graphLabels={proxy:{ok:'NGINX uses the expected application port.',fault:'NGINX points at the wrong application port.'},wiki:{ok:'Wiki.js uses the expected database address.',fault:'Wiki.js uses a different database address.'},database:{ok:'PostgreSQL is available.',fault:'PostgreSQL is not ready.'}};
function icon(name,className='ui-icon'){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('class',className);svg.setAttribute('aria-hidden','true');svg.setAttribute('focusable','false');
  const use=document.createElementNS('http://www.w3.org/2000/svg','use');use.setAttribute('href',sprite+name);svg.append(use);return svg;
}
function className(el,value){if(el.getAttribute('class')!==value)el.setAttribute('class',value);}
function tone(id,state){const e=$(id);if(e)className(e,`graph-node ${id==='node-policy'?'policy-node ':''}${state||''}`);}
function badge(id,label,glyph,state=''){const el=$(id),signature=[label,glyph,state].join('|');if(el.dataset.badge===signature)return;el.dataset.badge=signature;el.className='state-badge '+state;el.replaceChildren(icon(glyph),node('span',label));}
function events(lane){
  const key=lane.id+':'+lane.generation;flow.select(key);
  if(!seen.has(key)){seen.add(key);for(const e of lane.conversation||[])seen.add(e.id);return;}
  for(const e of lane.conversation||[]){
    if(seen.has(e.id))continue;seen.add(e.id);if(Date.now()/1000-e.at>6)continue;const d=e.detail||{};
    if(e.kind==='model_run'&&d.outcome==='started')flow.observed('model_run',d);
    if(e.kind==='tool_request')flow.observed('tool_request',d);
    if(e.kind==='tool_result'){
      if(d.outcome==='denied')flow.observed('denied',d);
      else if(d.outcome==='failed')flow.observed('failed',d);
      else if(d.outcome==='completed'&&d.tool==='inspect_portal')flow.observed('inspect',d);
      else if(d.outcome==='completed'&&d.tool==='propose_repair')flow.observed('propose',d);
    }
    if(['approved','repair','verification'].includes(e.kind))flow.observed(e.kind,d);
  }
  if(seen.size>500)seen.clear();
}
function phase(lane){
  if(lane.status==='resolved')return ['Recovered','check','good'];
  if(lane.model_slot==='queued')return ['AI queued','clock','warning'];
  return ({incident_ready:[lane.active_name?'In use':'Available','person',''],investigating:['Investigating','search','working'],awaiting_approval:['Approval needed','person','warning'],repairing:['Repairing','tools','working'],resetting:['Preparing','tools',''],stopping:['Preparing','clock',''],blocked:['Review','alert','error'],needs_review:['Review','alert','error']})[lane.status]||['Standby','clock',''];
}
function firstName(name){return name?.trim().split(/\s+/)[0]||'';}
function repairPath(target){const direction=Math.sign(target-1160);return `M1160 260V212Q1160 198 ${1160+14*direction} 198H${target-14*direction}Q${target} 198 ${target} 184V163`;}
function graph(lane){
  const recovered=!!lane.verification?.ok;
  // Summaries are fixed broker-owned operations, not model-generated instructions.
  const repairTarget={
    'Restore the proxy application port, validate the configuration and reload NGINX.':570,
    'Restore the wiki database address and recreate only Wiki.js; refresh proxy DNS.':960,
    'Start the existing PostgreSQL service and verify its readiness without deleting data.':1350
  }[lane.proposal?.summary];
  $('edge-repair').setAttribute('visibility',repairTarget?'visible':'hidden');
  if(repairTarget)$('edge-repair').setAttribute('d',repairPath(repairTarget));
  tone('node-portal',recovered?'ok':lane.application_observation?.ok===false?'fault':'');
  text('portal-note',recovered?'Portal: original page verified.':lane.application_observation?.ok===false?'Portal: the original procedure does not open.':'Portal: not yet checked.');
  for(const tier of ['proxy','wiki','database']){
    const finding=(lane.inspection||[]).find(t=>t.tier===tier),state=recovered?'ok':finding?.state||'';
    tone('node-'+tier,state);text(tier+'-note',graphLabels[tier][state]||'Awaiting inspection.');
  }
  tone('node-agent',recovered||lane.model_slot==='completed'?'ok':lane.model_slot==='running'?'active':lane.model_slot==='queued'?'waiting':'');
  text('agent-note',lane.model_slot==='queued'?'Hermes: waiting for the shared local AI slot.':lane.status==='investigating'?'Hermes: investigating this incident.':recovered?'Hermes: recovery verified.':'Hermes: bounded local investigation.');
  tone('node-model',lane.model_slot==='running'?'active':lane.model_slot==='completed'?'ok':lane.model_slot==='queued'?'waiting':'');
  text('model-note',lane.model_slot==='running'?'Local model: agent run in progress.':lane.model_slot==='completed'?'Local model: investigation completed.':'Local model: shared accelerated inference.');
  tone('node-approval',lane.status==='awaiting_approval'?'waiting':lane.status==='repairing'||recovered?'ok':'');
  text('approval-note',lane.status==='awaiting_approval'?'Waiting for this participant to approve the exact repair.':lane.status==='repairing'||recovered?'The participant explicitly approved this repair.':'A person must approve before any repair.');
  const last=(lane.conversation||[]).filter(e=>e.kind==='tool_result').slice(-1)[0];
  tone('node-broker',last?.detail?.outcome==='denied'?'fault':last?.detail?.outcome==='completed'?'ok':'');
  text('broker-note',last?.detail?.outcome==='denied'?'Tool broker: request denied.':last?.detail?.outcome==='completed'?'Tool broker: scoped request allowed and completed.':'Tool broker: only named tools and fixed approved repairs.');
  const root=$('tier-findings'),signature=JSON.stringify([lane.id,lane.inspection,recovered]);
  if(root.dataset.signature!==signature){
    root.dataset.signature=signature;root.replaceChildren();
    for(const tier of lane.inspection||[]){const card=node('div',undefined,'tier-finding '+(recovered?'ok':tier.state));card.append(node('strong',tier.name),node('p',recovered?'Recovery verified through the original page and database record.':tier.finding));root.append(card);}
    if(!lane.inspection)root.append(node('p','The inspection will show a finding for each application tier.','empty-state'));
  }
  events(lane);
}
function stations(state){
  const root=$('station-overview');
  for(const lane of state.lanes){
    let b=$(lane.id+'-card');
    if(!b){
      b=node('button',undefined,'station-card');b.id=lane.id+'-card';b.type='button';
      b.append(icon({'lane-1':'app','lane-2':'network','lane-3':'database'}[lane.id]||'app','station-icon'),node('strong','','station-title'),node('span','','station-owner'),node('span','','station-phase'));
      b.onclick=()=>{selected=lane.id;follow=false;render(lastState);};root.append(b);
    }
    const [label,glyph,status]=phase(lane);
    className(b,'station-card '+status+(lane.active_name?' occupied':'')+(selected===lane.id?' selected':''));b.setAttribute('aria-pressed',String(selected===lane.id));
    const title=lane.scenario_title||lane.name,owner=lane.active_name?firstName(lane.active_name)+' · in use':lane.status==='incident_ready'?'Ready for the next person':lane.status==='resolved'?'Recovery verified':['blocked','needs_review'].includes(lane.status)?'Presenter review required':'Preparing for the next person';
    if(b.children[1].textContent!==title)b.children[1].textContent=title;
    const ownerLabel=owner;if(b.children[2].textContent!==ownerLabel)b.children[2].textContent=ownerLabel;
    const phaseKey=glyph+'|'+label;if(b.children[3].dataset.phase!==phaseKey){b.children[3].dataset.phase=phaseKey;b.children[3].replaceChildren(icon(glyph),node('span',label));}
    b.title=(lane.scenario_title||lane.name)+' · '+label;
  }
}
function progress(lane){
  let step=-1,caption='Scan to begin.';
  if(lane.status==='investigating'){step=lane.inspection?1:0;caption=lane.inspection?'Comparing evidence with the local runbook.':'Checking the application stack.';}
  if(lane.model_slot==='queued'){step=-1;caption='Waiting for local AI.';}
  if(lane.status==='awaiting_approval'){step=2;caption='Your approval is needed.';}
  if(lane.status==='repairing'){step=3;caption='Applying your approved repair.';}
  if(lane.status==='resolved'){step=4;caption='Portal and database verified.';}
  if(['stopping','resetting'].includes(lane.status))caption='Preparing the next turn.';
  if(['blocked','needs_review'].includes(lane.status))caption='Presenter review needed.';
  ['inspect','diagnose','approve','recover'].forEach((name,i)=>{$('step-'+name).className='journey-step '+(i<step?'done':i===step?'current':'');});
  text('live-caption',caption);
}
function render(state){
  if(!state?.lanes.length)return;lastState=state;
  if(follow){const active=state.lanes.filter(l=>l.active_name||l.status==='resolved').sort((a,b)=>(b.conversation?.slice(-1)[0]?.at||0)-(a.conversation?.slice(-1)[0]?.at||0));const next=active[0];if(next&&(next.conversation?.slice(-1)[0]?.at||0)>previousAt+2){selected=next.id;previousAt=next.conversation?.slice(-1)[0]?.at||0;}}
  const lane=state.lanes.find(l=>l.id===selected)||state.lanes[0];selected=lane.id;stations(state);graph(lane);progress(lane);
  text('follow-live',follow?'Auto-follow':lane.scenario_title||'Following incident');$('follow-live').setAttribute('aria-pressed',String(follow));
  text('mode-label',state.evidence_mode==='fixture'?'UI REVIEW · TEST FIXTURES · NO LIVE MODEL':state.mode==='local'?'Local walkthrough':state.auto_accept?'Self-service':state.admission_open?'Assignment paused':'Paused');
  text('topology-title',(lane.scenario_title||'Service recovery')+' incident');
  const owner=firstName(lane.active_name);
  text('station-context',owner?(lane.status==='incident_ready'?owner+' has the controls.':lane.model_slot==='queued'?owner+' is waiting for local AI.':lane.status==='awaiting_approval'?owner+' is reviewing the proposed repair.':lane.status==='repairing'?owner+' approved this repair. The adapter is restoring service.':owner+' is investigating this incident.'):(lane.status==='resolved'?(state.auto_accept?'Recovery verified. Preparing for the next person.':'Recovery verified. Automatic reset is paused.'):lane.status==='incident_ready'?(state.admission_open?'Available · a new participant can start here.':'Incident ready · new admission is paused.'):['blocked','needs_review'].includes(lane.status)?'Presenter review required before reuse.':'Preparing this incident.'));
  text('story-heading','Local AI. Real recovery.');
  if(lane.verification?.ok)badge('site-state','Online','check','good');else if(lane.application_observation?.ok===false)badge('site-state','Offline','alert','error');else badge('site-state','Not checked','clock');
  const [phaseLabel,phaseIcon,phaseTone]=phase(lane);badge('agent-state',phaseLabel,phaseIcon,phaseTone);
  const currentQR=state.self_service?state.lanes[0]?.invitation_url:lane.invitation_url;show('qr-stage',!!currentQR);show('local-card',!currentQR);
  text('local-heading',state.mode==='local'?'Local walkthrough':'Paused');text('local-description',state.mode==='local'?'Use the local keyboard.':'New invitations will resume shortly.');
  text('qr-instruction','Scan. Join. Approve.');text('qr-detail',state.auto_accept?'Next ready incident.':state.admission_open?'Presenter activation.':'');
  if(currentQR!==lastQR&&currentQR){$('qr-image').src=`${monitorBase}/api/qr/${state.self_service?state.lanes[0].id:lane.id}.svg?v=${Date.now()}`;lastQR=currentQR;}
  const occupied=state.lanes.filter(l=>!!l.active_name).length;text('slot-count',`${occupied} / ${state.lanes.length} active`);text('queue-count',`${state.queue.length} waiting`);
  const queue=$('queue-list'),queueKey=JSON.stringify([state.queue.map(p=>[p.id,p.name]),occupied,state.lanes.length,state.admission_open]);if(queue.dataset.version!==queueKey){queue.dataset.version=queueKey;queue.replaceChildren();for(const [i,p] of state.queue.slice(0,4).entries()){const row=node('div',undefined,'queue-row');row.append(node('span',firstName(p.name)),node('span',`Next ${i+1}`));queue.append(row);}if(!state.queue.length)queue.append(node('p',!state.admission_open?'New admission paused.':occupied<state.lanes.length?'Ready for you.':'All incidents in use.','queue-empty'));}
  conversation($('activity-feed'),lane.conversation||[],lane.id+':'+lane.generation,false);
  text('decision-title',lane.verification?.ok?'The original request works again.':lane.proposal?.summary?'Review the proposed repair.':lane.model_slot==='queued'?'Your investigation is queued.':'Evidence before action.');
  text('rationale',lane.proposal?.rationale||'The agent compares service evidence with the local runbook. Approval is required before a fixed repair runs.');
  text('verification-text',lane.verification?.ok?'Verified: original page + authenticated database record.':'Recovery requires the original page and database record to verify.');text('observation-note',lane.inspection?'Three tiers · one completed inspection':'Awaiting the first inspection');
  const preview=lane.preview_url?`${lane.preview_url}?generation=${lane.generation}&phase=${lane.status}`:'';if(preview!==lastPreview){$('live-preview').src=preview||'about:blank';lastPreview=preview;}
  const m=state.metrics||{};renderModel(m);if($('technical-details').open&&focusedComponent){const component=$(focusedComponent);text('component-heading',component?.querySelector('.component-label')?.textContent||'');text('component-observation',component?.querySelector('title')?.textContent||'');}metric('metric-tps',m.decode_tokens_per_second,' tok/s');text('metric-best-tps',m.best_decode_tokens_per_second==null?'—':m.best_decode_tokens_per_second+' tok/s');
  const producing=lane.model_slot==='running'&&m.model_metrics_available===true&&Number(m.decode_tokens_per_second)>0&&Number.isFinite(m.sampled_at)&&Date.now()/1000-m.sampled_at<10;
  flow.live(producing,m.sampled_at);metric('metric-gpu',m.gpu_utilization,' %');metric('metric-memory',m.system_memory_used_mb==null?null:(m.system_memory_used_mb/1024).toFixed(1),' GB');metric('metric-time',lane.started_at?Math.floor(lane.elapsed_seconds):null,' sec');
  text('gpu-name',m.gpu_name||'Unavailable');text('memory-total',m.system_memory_total_mb?`of ${(m.system_memory_total_mb/1024).toFixed(0)} GB`:'Unavailable');text('turn-owner',lane.active_name||'');text('route-status',state.mode==='local'?'Remote access paused':'Live events · shared GPU');
}
function renderModel(m){
  const names={'nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4':'Nemotron 3.5 Lightning · 30B-A3B · NVFP4'};
  const status=m.model_identity_status||'unavailable',model=m.active_model;
  text('active-model',model?(names[model]||model):'Inference endpoint unavailable');
  text('model-status',({'verified':'LOCAL MODEL · READY','observed':'LOCAL MODEL · OBSERVED','mismatch':'MODEL MISMATCH','ambiguous':'MODEL NOT PINNED'})[status]||'LOCAL MODEL · UNAVAILABLE');
  $('model-identity').classList.toggle('identity-warning',status!=='verified');
  $('model-identity').title=model?model+' — reported by the local inference endpoint; '+(status==='verified'?'matches the configured agent default.':'agent model identity is not verified.'):'No current model identity has been verified.';
  if(model)text('model-note',model+' · '+$('model-note').textContent);
}
function metric(id,value,unit){const e=$(id),key=String(value)+unit;if(e.dataset.value===key)return;e.dataset.value=key;e.replaceChildren(document.createTextNode(value==null?'—':String(value)),node('small',unit));}
$('follow-live').onclick=()=>{follow=!follow;previousAt=0;render(lastState);};
function detailView(policy){
  show('policy-pane',policy);show('incident-details',!policy);show('component-focus',!policy&&!!focusedComponent);
  $('detail-activity').setAttribute('aria-pressed',String(!policy));$('detail-policy').setAttribute('aria-pressed',String(policy));
  text('technical-title',policy?'OpenShell policy':'Recovery details');
  text('technical-eyebrow',policy?'CURRENT GATEWAY READBACK':'OBSERVED EVIDENCE + TOOL RECEIPTS');
  if(policy)policyView.load();
}
function openDetails(component){focusedComponent=component?.id||null;if(component)follow=false;const label=component?.querySelector('.component-label')?.textContent;const observation=component?.querySelector('title')?.textContent;text('component-heading',label||'');text('component-observation',observation||'');detailView(focusedComponent==='node-policy');$('technical-details').showModal();}
$('detail-activity').onclick=()=>detailView(false);$('detail-policy').onclick=()=>detailView(true);
for(const component of document.querySelectorAll('.graph-node')){component.onclick=()=>openDetails(component);component.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openDetails(component);}};}
$('details-button').onclick=()=>openDetails();$('close-details').onclick=()=>{$('technical-details').close();focusedComponent=null;};
const fullView={x:0,y:0,w:1640,h:430};let camera={...fullView},cameraFrame=0,drag=null;
function cameraTo(target,animate=true){
  cancelAnimationFrame(cameraFrame);const start={...camera},began=performance.now(),duration=animate&&!matchMedia('(prefers-reduced-motion: reduce)').matches?260:0;
  function frame(at){const t=duration?Math.min(1,(at-began)/duration):1,eased=1-Math.pow(1-t,3);for(const k of ['x','y','w','h'])camera[k]=start[k]+(target[k]-start[k])*eased;$('topology').setAttribute('viewBox',`${camera.x} ${camera.y} ${camera.w} ${camera.h}`);text('zoom-level',Math.round(1640/camera.w*100)+'%');if(t<1)cameraFrame=requestAnimationFrame(frame);}
  cameraFrame=requestAnimationFrame(frame);
}
function zoom(factor){const w=Math.max(330,Math.min(1640,camera.w/factor)),h=w*430/1640;cameraTo({x:camera.x+(camera.w-w)/2,y:camera.y+(camera.h-h)/2,w,h});}
function view(name,target){for(const key of ['all','stack','agent'])$('view-'+key).setAttribute('aria-pressed',String(key===name));cameraTo(target);}
$('view-all').onclick=()=>view('all',fullView);$('zoom-fit').onclick=$('view-all').onclick;
$('view-stack').onclick=()=>view('stack',{x:20,y:-110,w:1580,h:414});$('view-agent').onclick=()=>view('agent',{x:0,y:170,w:1640,h:430});
$('zoom-in').onclick=()=>zoom(1.35);$('zoom-out').onclick=()=>zoom(1/1.35);
$('focus-component').onclick=()=>{const component=focusedComponent&&$(focusedComponent);if(!component)return;const matrix=component.transform.baseVal.consolidate().matrix,box=component.getBBox(),w=560,h=w*430/1640;cameraTo({x:matrix.e+box.x+box.width/2-w/2,y:matrix.f+box.y+box.height/2-h/2,w,h});$('technical-details').close();focusedComponent=null;$('topology').focus();};
$('topology').addEventListener('keydown',e=>{if(['+','=','-','0'].includes(e.key)){e.preventDefault();if(e.key==='0')view('all',fullView);else zoom(e.key==='-'?1/1.35:1.35);}});
$('topology').addEventListener('pointerdown',e=>{if(e.target.closest('.graph-node'))return;cancelAnimationFrame(cameraFrame);drag={x:e.clientX,y:e.clientY,camera:{...camera}};$('topology').setPointerCapture(e.pointerId);});
$('topology').addEventListener('pointermove',e=>{if(!drag)return;const rect=$('topology').getBoundingClientRect();cameraTo({...drag.camera,x:drag.camera.x-(e.clientX-drag.x)*drag.camera.w/rect.width,y:drag.camera.y-(e.clientY-drag.y)*drag.camera.h/rect.height},false);});
$('topology').addEventListener('pointerup',()=>drag=null);$('topology').addEventListener('pointercancel',()=>drag=null);
async function update(){try{render(await api(`${monitorBase}/api/display`));}catch(e){flow.disconnect();metric('metric-tps',null,' tok/s');renderModel({});text('route-status','Reconnecting…');}}
update();setInterval(update,850);
