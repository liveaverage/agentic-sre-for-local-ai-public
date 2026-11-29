import {$,text,show,node,api} from './common.js';

export class PolicyView {
  constructor(base){this.base=base;this.pending=null;$('refresh-policy').onclick=()=>this.load();}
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
    text('policy-yaml',p.yaml);text('policy-redactions',p.redacted_fields?.length?'Credential and provider-binding fields are withheld in this display.':'No credential-bearing fields were included.');
    show('policy-content');
  }
}
