export const $ = (id) => document.getElementById(id);
export function text(id, value) { const e=$(id),s=String(value??''); if(e&&e.textContent!==s)e.textContent=s; }
export function show(id, visible=true) { const e=$(id); if(e)e.hidden=!visible; }
export function node(tag, value, className) { const e=document.createElement(tag); if(value!==undefined)e.textContent=value; if(className)e.className=className; return e; }
export async function api(path, {method='GET',body,csrf}={}) {
  const response=await fetch(path,{method,cache:'no-store',credentials:'same-origin',headers:{...(body!==undefined?{'Content-Type':'application/json'}:{}),...(csrf?{'X-CSRF-Token':csrf}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});
  let data; try{data=await response.json();}catch{data={detail:'The service did not return a valid response.'};}
  if(!response.ok){const e=new Error(typeof data.detail==='string'?data.detail:'Request rejected. Check the current session.');e.status=response.status;throw e;}
  return data;
}
export function stateLabel(status) { return ({app_available:'Available at last check',app_unavailable:'Unavailable at last check',app_unchecked:'Application check pending',agent_investigating:'Agent investigating',agent_proposed:'Agent proposal complete',agent_stopped:'Agent stopped for review',agent_idle:'Agent idle',unqualified:'Setup required',stopping:'Ending prior work',resetting:'Preparing baseline',ready:'Healthy baseline',incident_ready:'Procedure unavailable',investigating:'Investigating',awaiting_approval:'Awaiting approval',repairing:'Applying approved repair',resolved:'Recovery verified',needs_review:'Presenter review',blocked:'Not ready',ended:'Session ended'})[status]||status; }
export function badge(element,status){element.textContent=stateLabel(status);element.className='state-badge '+(['ready','resolved','app_available'].includes(status)?'good':['blocked','needs_review'].includes(status)?'error':'warning');}
export function error(id,e){text(id,e.message||String(e));show(id);}
export function activity(container,events,limit=5){container.replaceChildren();for(const event of events.slice(-limit).reverse()){const row=node('div',undefined,'activity-item');const time=node('time',new Date(event.at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}));row.append(time,node('p',event.message));container.append(row);}if(!events.length)container.append(node('div','Service evidence and approved tool activity will appear here.','empty-state'));}
export function followConversation(container,button){
  let following=true,unread=false;
  const update=()=>{button.hidden=following;button.textContent=unread?'New activity ↓':'Latest activity ↓';};
  container.addEventListener('scroll',()=>{following=container.scrollHeight-container.scrollTop-container.clientHeight<=24;if(following)unread=false;update();},{passive:true});
  button.onclick=()=>{following=true;unread=false;container.scrollTop=container.scrollHeight;update();container.focus({preventScroll:true});};
  container._resetFollow=()=>{following=true;unread=false;update();};
  container._syncFollow=changed=>{if(changed){if(following)container.scrollTop=container.scrollHeight;else unread=true;}update();};
  update();
}
export function conversation(container,events,key,phone=false){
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
