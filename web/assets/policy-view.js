import {$,text,show,node,api} from './common.js';

// Effective endpoint data is separate from this demo's fixed host-side wiring guide.
export function investigationAccess(policy, laneId){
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
export function commentedPolicy(yaml){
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

export class PolicyView {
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
