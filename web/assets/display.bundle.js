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

// One signal follows observed activity. This is a schematic, not a packet trace
// or an OpenShell policy-decision audit. All assets and animation run locally.
class FlowMotion {
  constructor(svg, caption) {
    this.svg=svg;this.caption=caption;this.queue=[];this.key=null;this.timeline=null;
    this.producing=false;this.sampleAt=0;this.current=null;this.gates=[];
    this.gsap=globalThis.gsap;this.motion=globalThis.MotionPathPlugin;
    this.reduced=matchMedia('(prefers-reduced-motion: reduce)');
    if(this.gsap&&this.motion)this.gsap.registerPlugin(this.motion);
    const ns='http://www.w3.org/2000/svg';
    this.layer=document.createElementNS(ns,'g');this.layer.setAttribute('class','signal-layer');
    this.layer.setAttribute('aria-hidden','true');this.layer.setAttribute('pointer-events','none');
    this.layer.setAttribute('opacity','0');
    this.trail=[];this.tail=document.createElementNS(ns,'path');this.tail.setAttribute('class','signal-tail');this.layer.append(this.tail);
    for(const [r,cls] of [[22,'signal-aura'],[11,'signal-ring'],[6,'signal-core']]){
      const c=document.createElementNS(ns,'circle');c.setAttribute('r',r);c.setAttribute('class',cls);this.layer.append(c);
    }
    svg.insertBefore(this.layer,svg.querySelector('.graph-node'));
    this.reduced.addEventListener('change',()=>this.clear());
    document.addEventListener('visibilitychange',()=>{if(document.hidden)this.clear();});
  }
  label(value){if(this.caption&&this.caption.textContent!==value)this.caption.textContent=value;}
  select(key){if(key!==this.key){this.clear();this.key=key;this.producing=false;this.label('Activity follows this incident');}}
  clear(){
    this.timeline?.kill();this.timeline=null;this.current=null;this.queue=[];
    this.layer.setAttribute('opacity','0');this.trail=[];this.tail.setAttribute('d','');
    for(const edge of this.svg.querySelectorAll('.signal-edge'))edge.classList.remove('signal-edge','signal-denied');
    for(const gate of this.gates)gate.setAttribute('opacity','0');
  }
  disconnect(){this.producing=false;this.clear();this.label('Waiting for fresh events');}
  live(producing,sampledAt){
    this.producing=producing;this.sampleAt=sampledAt||0;
    if(!producing&&this.current?.loop){this.clear();this.label('Waiting for the next observed action');}
    if(!this.timeline)this.next();
  }
  observed(kind,detail={}){
    const denied=['denied','failed'].includes(detail.outcome);
    const jobs={
      model_run:{edges:['edge-agent','edge-model'],gates:['node-policy','node-model'],label:'Agent to OpenShell to local inference'},
      tool_request:{edges:['edge-agent','edge-tools'],gates:['node-policy','node-broker'],label:'Scoped tool request',denied},
      inspect:{edges:['edge-request','edge-proxy','edge-database'],gates:['node-proxy','node-wiki','node-database'],label:'Inspecting the service path'},
      propose:{edges:['edge-propose'],gates:['node-approval'],label:'A proposal needs your approval'},
      approved:{edges:['edge-approve'],gates:['node-broker'],label:'Your explicit approval reached the broker'},
      repair:{edges:['edge-repair'],gates:[],label:'Applying the fixed approved repair'},
      verification:{edges:['edge-request','edge-proxy','edge-database'],gates:['node-proxy','node-wiki','node-database'],label:'Verifying the original service request'},
      denied:{edges:['edge-agent','edge-tools'],gates:['node-policy','node-broker'],label:'The broker denied this tool request',denied:true},
      failed:{edges:['edge-tools'],gates:['node-broker'],label:'The tool failed · review the service evidence',denied:true}
    };
    if(!jobs[kind]||document.hidden)return;
    const job={...jobs[kind],at:Date.now(),key:this.key};
    // A recorded tool action takes precedence over a repeating inference signal.
    if(this.current?.loop)this.clear();
    this.queue.push(job);if(this.queue.length>5)this.queue.shift();
    if(!this.timeline)this.next();
  }
  gate(id){
    const node=this.svg.querySelector('#'+id);if(!node)return null;
    let glow=node.querySelector('.signal-gate');
    if(!glow){
      const box=node.querySelector('rect');glow=document.createElementNS('http://www.w3.org/2000/svg','rect');
      for(const [k,v] of Object.entries({x:-6,y:-6,width:Number(box.getAttribute('width'))+12,height:Number(box.getAttribute('height'))+12,rx:24,opacity:0,class:'signal-gate'}))glow.setAttribute(k,v);
      node.insertBefore(glow,node.firstChild);this.gates.push(glow);
    }
    const rect=node.querySelector('rect:not(.signal-gate)'),matrix=node.transform.baseVal.consolidate().matrix;
    return {glow,x:matrix.e+Number(rect.getAttribute('width'))/2,y:matrix.f+Number(rect.getAttribute('height'))/2};
  }
  next(){
    if(this.timeline||document.hidden||!this.gsap||!this.motion)return;
    let job;
    while(this.queue.length){const candidate=this.queue.shift();if(candidate.key===this.key&&Date.now()-candidate.at<6500){job=candidate;break;}}
    if(!job&&this.producing&&Date.now()/1000-this.sampleAt<10)job={edges:['edge-agent','edge-model'],gates:['node-policy','node-model'],label:'Local inference · measured generation',loop:true,key:this.key};
    if(!job)return;
    this.label(job.label);this.current=job;
    const edges=job.edges.map(id=>this.svg.querySelector('#'+id)).filter(p=>p&&p.getAttribute('visibility')!=='hidden');
    if(!edges.length){this.current=null;return;}
    if(this.reduced.matches){this.current=null;return;}
    const pos={x:0,y:0},opacity={v:0};this.trail=[];
    const paint=()=>{
      this.layer.setAttribute('transform',`translate(${pos.x} ${pos.y})`);
      this.trail.push({...pos});if(this.trail.length>12)this.trail.shift();
      this.tail.setAttribute('d',this.trail.map((p,i)=>(i?'L':'M')+(p.x-pos.x).toFixed(1)+' '+(p.y-pos.y).toFixed(1)).join(''));
    };
    const tl=this.gsap.timeline({onComplete:()=>{this.timeline=null;this.current=null;this.layer.setAttribute('opacity','0');this.next();}});
    this.timeline=tl;
    for(const [i,edge] of edges.entries()){
      const raw=this.motion.getRawPath(edge),length=edge.getTotalLength();this.motion.cacheRawPathMeasurements(raw);
      const start=this.motion.getPositionOnPath(raw,0),progress={v:0};
      if(i)tl.to(pos,{x:start.x,y:start.y,duration:.22,ease:'sine.inOut',onUpdate:paint});
      else tl.call(()=>{pos.x=start.x;pos.y=start.y;paint();this.layer.setAttribute('opacity','1');});
      tl.call(()=>{const blocked=!!job.denied&&i===edges.length-1;this.layer.classList.toggle('signal-blocked',blocked);edge.classList.add('signal-edge');edge.classList.toggle('signal-denied',blocked);});
      tl.to(progress,{v:1,duration:Math.max(.5,Math.min(1.35,length/240)),ease:'sine.inOut',onUpdate:()=>{const p=this.motion.getPositionOnPath(raw,progress.v);pos.x=p.x;pos.y=p.y;paint();}});
      const gate=this.gate(job.gates[i]);
      if(gate){
        const light={v:0};
        tl.to(pos,{x:gate.x,y:gate.y,duration:.18,ease:'sine.out',onUpdate:paint});
        tl.to(light,{v:1,duration:.22,onUpdate:()=>gate.glow.setAttribute('opacity',light.v)});
        tl.to(light,{v:0,duration:.28,onUpdate:()=>gate.glow.setAttribute('opacity',light.v)});
      }
      tl.call(()=>edge.classList.remove('signal-edge','signal-denied'));
    }
    tl.to(opacity,{v:1,duration:.15,onUpdate:()=>this.layer.setAttribute('opacity',String(1-opacity.v))});
  }
}


// Effective endpoint data is separate from this demo's fixed host-side wiring guide.
function investigationAccess(policy, laneId){
  const rules=policy?.network_policies||{};
  const endpoint=name=>(rules[name]?.endpoints||[]).map(e=>`${e.host}:${e.port}${e.path||''}`).join(' · ')||'Not granted by the effective policy';
  const lane=/^lane-[1-3]$/.test(laneId||'')?laneId:null;
  const namespace=lane?'sre-'+lane:'sre-lane-N (assigned incident)';
  const target=lane?'sre-'+lane:'sre-lane-N';
  const prefix=`kubectl --namespace ${target}`;
  return {mcp:endpoint('mcp_bridge_sre'),model:endpoint('native_hosted_inference'),alias:endpoint('managed_inference'),namespace,
    page:lane?`HTTPX GET http://127.0.0.1:${18180+(Number(lane.slice(-1))-1)*10}/en/operations/network-equipment-maintenance`:'HTTPX GET to the assigned scenario’s loopback portal forward',
    pods:`${prefix} get pods -l app=wiki -o json`,
    proxy:`${prefix} exec -i --pod-running-timeout=2s deployment/proxy -- cat /etc/nginx/conf.d/default.conf`,
    database:`${prefix} exec -i --pod-running-timeout=2s deployment/db -- pg_isready -U wiki -d wiki`,
    logs:`${prefix} logs deployment/wiki --tail=50`};
}

// Presentation only: every non-comment line remains the gateway's sanitized YAML.
function commentedPolicy(yaml){
  const comments={
    filesystem_policy:['# FILE ACCESS: listed runtime paths may be read; listed workspace paths may be written.', '# These are sandbox paths, not a grant to read the Spark host filesystem.'],
    landlock:['# FILESYSTEM ENFORCEMENT: compatibility depends on this host kernel.', '# best_effort is a compatibility setting, not proof that every denial path was tested.'],
    network_policies:['# NETWORK ACCESS: only the destinations, calling binaries and API operations listed below are granted.', '# There is no general Internet grant. A binary listed here is an egress rule, not a general shell-tool grant.', '# Local inference routing and the private MCP bridge are separate from the attendee web route.'],
    process:['# PROCESS IDENTITY: the agent runs as the unprivileged sandbox user and group.', '# This section sets identity; it is not an executable-command allowlist.'],
  };
  const lines=['# DISPLAY COMMENTS added by the demo UI; the gateway policy itself is unchanged.',
    '# Hermes exposes only inspect_portal, read_recovery_knowledge and propose_repair in this demo.',
    '# The separate broker validates incident ownership; the controller requires single-use human approval for repairs.',
    '# OpenShell isolation, agent tool selection and application authorization are separate controls.',''];
  for(const line of yaml.split('\n')){
    const top=/^([a-z_]+):/.exec(line)?.[1];
    if(comments[top])lines.push(...comments[top]);
    if(/^  read_only:/.test(line))lines.push('  # Read-only runtime/configuration paths inside the sandbox.');
    if(/^  read_write:/.test(line))lines.push('  # Writes are limited to the listed sandbox and temporary/device paths.');
    if(/^  include_workdir:/.test(line))lines.push('  # Also include the sandbox working directory, not arbitrary host directories.');
    if(/^  mcp_bridge_sre:/.test(line))lines.push('  # Private SRE tool bridge. MCP protocol methods do not grant arbitrary Kubernetes or shell access.', '  # Tool names, arguments and run authority are independently checked by the broker.');
    if(/^  managed_inference:/.test(line))lines.push('  # Managed inference alias. The provider configuration determines the backing model endpoint.');
    if(/^  native_hosted_inference:/.test(line))lines.push('  # "hosted" is this integration rule name; inspect the destination below to determine locality.');
    lines.push(line);
  }
  return lines.join('\n');
}

class PolicyView {
  constructor(base,context=()=>({})){this.base=base;this.context=context;this.pending=null;this.annotated=true;this.yaml='';$('refresh-policy').onclick=()=>this.load();$('policy-annotations').onclick=()=>{this.annotated=!this.annotated;this.renderYaml();};}
  renderYaml(){
    text('policy-yaml',this.annotated?commentedPolicy(this.yaml):this.yaml);
    text('policy-source-label',this.annotated?'Effective policy · commented YAML':'Effective policy · raw sanitized YAML');
    text('policy-annotations',this.annotated?'Show raw YAML':'Show commented YAML');
    $('policy-annotations').setAttribute('aria-pressed',String(this.annotated));
  }
  async load(){
    if(this.pending)return this.pending;
    show('policy-content',false);show('policy-error',false);show('policy-loading');
    $('refresh-policy').disabled=true;$('policy-state').className='state-badge';text('policy-state','Reading gateway…');
    this.pending=(async()=>{
      try{
        const p=await api(`${this.base}/api/openshell-policy`);
        if(p.status!=='effective')throw Error('The gateway has not confirmed an effective policy.');
        this.render(p);
      }catch(e){$('policy-state').className='state-badge warning';text('policy-state','Readback unavailable');text('policy-error',e.message);show('policy-error');}
      finally{show('policy-loading',false);$('refresh-policy').disabled=false;this.pending=null;}
    })();
    return this.pending;
  }
  render(p){
    $('policy-state').className='state-badge good';text('policy-state',`Effective · revision ${p.active_version}`);
    text('policy-sandbox',p.sandbox);text('policy-gateway',p.gateway);
    text('policy-retrieved',new Date(p.fetched_at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})+(p.cached?' · cached up to 5 sec':''));
    text('policy-hash',p.gateway_hash);text('policy-config-revision',p.config_revision);
    const access=investigationAccess(p.policy,this.context()?.laneId);
    for(const [id,key] of [['policy-mcp-route','mcp'],['policy-model-route','model'],['policy-managed-route','alias'],
      ['policy-incident-namespace','namespace'],['policy-check-http','page'],['policy-check-pods','pods'],
      ['policy-check-proxy','proxy'],['policy-check-database','database'],['policy-check-logs','logs']])text(id,access[key]);
    text('policy-agent-route',p.sandbox);
    const destinations=$('policy-destinations');destinations.replaceChildren();
    for(const endpoint of p.destinations||[]){
      const item=node('li');item.append(node('code',`${endpoint.host}:${endpoint.port}`),node('span',`${endpoint.protocol} · ${endpoint.enforcement}`));destinations.append(item);
    }
    const files=p.policy.filesystem_policy||{};
    for(const [id,key] of [['policy-file-read','read_only'],['policy-file-write','read_write']]){
      const list=$(id);list.replaceChildren();for(const path of files[key]||[])list.append(node('code',path));
    }
    const process=p.policy.process||{};
    text('policy-process-user',process.run_as_user||'Not specified');text('policy-process-group',process.run_as_group||'Not specified');
    text('policy-landlock',p.policy.landlock?.compatibility||'Not specified');
    this.yaml=p.yaml;this.renderYaml();text('policy-redactions',p.redacted_fields?.length?'Credential and provider-binding fields are withheld in this display.':'No credential-bearing fields were included.');
    show('policy-content');
  }
}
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
})();
