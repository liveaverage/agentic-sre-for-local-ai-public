const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/assets/policy-view.js'),'utf8').split('\n').slice(1).join('\n').replaceAll('export ','');
function setup(){
 const elements=new Map();const $=id=>{if(!elements.has(id))elements.set(id,{textContent:'',setAttribute(k,v){this[k]=v;}});return elements.get(id);};
 const ctx=vm.createContext({$,text:(id,s)=>$(id).textContent=s});
 vm.runInContext(source+'\nglobalThis.testAPI={commentedPolicy,PolicyView,investigationAccess};',ctx);return {...ctx.testAPI,$};
}
const raw='filesystem_policy:\n  include_workdir: true\n  read_only:\n  - /usr\n  read_write:\n  - /sandbox\nlandlock:\n  compatibility: best_effort\nnetwork_policies:\n  mcp_bridge_sre:\n    endpoints: []\nprocess:\n  run_as_user: sandbox\n  run_as_group: sandbox\n';
test('display commentary preserves every gateway YAML line and explains separate controls',()=>{
 const {commentedPolicy}=setup();const shown=commentedPolicy(raw);
 assert.equal(shown.split('\n').filter(s=>!s.trim().startsWith('#')).join('\n').trim(),raw.trim());
 assert.match(shown,/gateway policy itself is unchanged/);assert.match(shown,/single-use human approval/);
 assert.match(shown,/not an executable-command allowlist/);assert.match(shown,/not proof that every denial path was tested/);
});
test('raw toggle returns exact sanitized gateway YAML without altering it',()=>{
 const {$,PolicyView}=setup();const view=new PolicyView('');view.yaml=raw;view.renderYaml();
 assert.match($('policy-yaml').textContent,/# DISPLAY COMMENTS/);
 $('policy-annotations').onclick();assert.equal($('policy-yaml').textContent,raw);
 assert.equal($('policy-annotations')['aria-pressed'],'false');assert.equal(view.yaml,raw);
 $('policy-annotations').onclick();assert.match($('policy-yaml').textContent,/# DISPLAY COMMENTS/);
});
test('investigation guide uses effective destinations and the selected scenario scope',()=>{
 const {investigationAccess}=setup();
 const p={network_policies:{mcp_bridge_sre:{endpoints:[{host:'10.20.30.40',port:9443,path:'/mcp'}]},native_hosted_inference:{endpoints:[{host:'10.20.30.40',port:9444}]},managed_inference:{endpoints:[{host:'inference.local',port:443}]}}};
 const guide=investigationAccess(p,'lane-2');
 assert.equal(guide.mcp,'10.20.30.40:9443/mcp');assert.equal(guide.model,'10.20.30.40:9444');
 assert.equal(guide.alias,'inference.local:443');assert.equal(guide.namespace,'sre-lane-2');
 assert.match(guide.page,/127\.0\.0\.1:18190\/en\/operations\/network-equipment-maintenance/);
 assert.equal(guide.logs,'kubectl --namespace sre-lane-2 logs deployment/wiki --tail=50');
 assert.match(guide.database,/deployment\/db -- pg_isready -U wiki -d wiki$/);
 assert.match(guide.proxy,/deployment\/proxy -- cat \/etc\/nginx\/conf.d\/default.conf$/);
});
test('missing policy grants and unknown scenario scope are never replaced with invented destinations',()=>{
 const {investigationAccess}=setup();const guide=investigationAccess({},'lane-2; arbitrary-command');
 assert.equal(guide.mcp,'Not granted by the effective policy');assert.equal(guide.model,'Not granted by the effective policy');
 assert.equal(guide.namespace,'sre-lane-N (assigned incident)');assert.doesNotMatch(guide.logs,/arbitrary-command/);
});
