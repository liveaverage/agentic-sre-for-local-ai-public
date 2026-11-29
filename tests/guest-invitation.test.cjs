// Run with: node --test tests/guest-invitation.test.cjs
// Execute the shipped bundle; only the DOM, storage and HTTP boundary are test doubles.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../web/assets/guest.bundle.js'), 'utf8');
const key = 'test-only-invitation-' + 'x'.repeat(32);

async function boot({hash = '', storage = new Map(), checkStatus = 200, joinStatus = 201,
                     storageBlocked = false, local = new Map(), guestStatus = 401, guestState = null, outcome = null, receiptStatus = 401, receipt = {status:'resolved',lane:'lane-1',events:[]}} = {}) {
  const elements = new Map();
  const fakeElement = () => ({hidden:false,disabled:false,open:false,textContent:'',value:'',dataset:{},children:[],_listeners:{},
    replaceChildren(...items){this.children=[...items];},append(...items){this.children.push(...items);},
    addEventListener(k,fn){this._listeners[k]=fn;},focus(){this.focused=true;},
    showModal(){this.open=true;},close(){this.open=false;this._listeners.close?.();},
    setAttribute(k,v){this[k]=v;},querySelector(){return null;}});
  const element = id => {
    if (!elements.has(id)) {const e=fakeElement();if(id==='join-form')e.querySelector=()=>element('join-button');elements.set(id,e);}
    return elements.get(id);
  };
  const requests = [], listeners = {};
  let currentGuestStatus = guestStatus, currentGuestState=guestState, interval;
  const location = {hash, pathname: '/join', search: '', reload() { this.reloaded = true; }};
  const context = vm.createContext({
    URLSearchParams, Date, console,
    document: {getElementById: element, createElement: fakeElement},
    location, history: {replaceState(_a, _b, target) { location.hash = target.includes('#') ? target.slice(target.indexOf('#')) : ''; }},
    sessionStorage: {
      getItem(k) { if (storageBlocked) throw Error('Storage unavailable'); return storage.get(k) ?? null; },
      setItem(k, v) { if (storageBlocked) throw Error('Storage unavailable'); storage.set(k, v); },
      removeItem(k) { if (storageBlocked) throw Error('Storage unavailable'); storage.delete(k); },
    },
    localStorage: {getItem(k){if(storageBlocked)throw Error('blocked');return local.get(k)??null;},setItem(k,v){if(storageBlocked)throw Error('blocked');local.set(k,v);},removeItem(k){local.delete(k);}},
    window: {addEventListener(name, handler) { listeners[name] = handler; }},
    setInterval(fn) {interval=fn;},
    fetch: async (url, options) => {
      requests.push({url, options});
      if(url==='/api/guest/outcome')return {ok:!!outcome,status:outcome?200:401,json:async()=>outcome||{}};
      if(url==='/api/guest/state'&&currentGuestState)return {ok:currentGuestStatus===200,status:currentGuestStatus,json:async()=>currentGuestState};
      if(url==='/api/guest/receipt')return {ok:receiptStatus===200,status:receiptStatus,json:async()=>receipt};
      const status = url === '/api/invitation/check' ? checkStatus : url === '/api/join' ? joinStatus : currentGuestStatus;
      if (url === '/api/join' && status === 201) currentGuestStatus = 200;
      return {ok: status < 400, status, json: async () => status < 400
        ? {status: url === '/api/invitation/check' ? 'ready' : 'pending', expires_in: 45, csrf: 'test-csrf'}
        : {detail: status === 403 ? 'Remote participation is paused.' : 'Invitation was claimed or expired. Scan the current QR.'}};
    },
  });
  vm.runInContext(source, context);
  const settle = async () => { for (let i=0; i<8; i++) await new Promise(setImmediate); };
  await settle();
  return {element, requests, location, storage, local, settle, listeners, async update(state,status=200){currentGuestState=state;currentGuestStatus=status;interval();await settle();}};
}

test('an unclaimed scanned invitation survives refresh without entering the request URL', async () => {
  const first = await boot({hash: '#key=' + key});
  assert.equal(first.element('join-button').disabled, false);
  const refreshed = await boot({storage: first.storage});
  assert.equal(refreshed.element('join-button').disabled, false, 'refresh must preserve an unclaimed QR');
  assert.equal(first.location.hash, '');
  assert.ok(refreshed.requests.every(r => !r.url.includes(key)));
  assert.equal(JSON.parse(refreshed.requests.find(r => r.url === '/api/invitation/check').options.body).key, key);
});

test('a missing invitation explains the secure-link rescan instead of showing a dead form', async () => {
  const page = await boot();
  assert.equal(page.element('join-form').hidden, true);
  assert.match(page.element('invitation-status').textContent, /sign.in[\s\S]*scan[\s\S]*again/i);
});

test('the server still decides whether a saved invitation has expired or been claimed', async () => {
  const initial = await boot({hash: '#key=' + key});
  const expired = await boot({storage: initial.storage, checkStatus: 409});
  assert.equal(expired.element('join-form').hidden, true);
  assert.equal(expired.element('join-button').disabled, true);
  assert.equal(expired.storage.size, 0);
  assert.match(expired.element('invitation-status').textContent, /claimed or expired/i);
});

test('claiming an invitation clears it from tab storage', async () => {
  const page = await boot({hash: '#key=' + key});
  page.element('display-name').value = 'UI test';
  await page.element('join-form').onsubmit({preventDefault() {}, submitter: page.element('join-button')});
  await page.settle();
  assert.equal(page.storage.size, 0);
  assert.equal(page.element('pending-section').hidden, false);
  assert.equal(JSON.parse(page.requests.find(r => r.url === '/api/join').options.body).key, key);
});

test('a fresh scan replaces a saved old invitation', async () => {
  const old = await boot({hash: '#key=' + key});
  const replacement = key + '-new';
  const fresh = await boot({hash: '#key=' + replacement, storage: old.storage});
  assert.equal(JSON.parse(fresh.requests.find(r => r.url === '/api/invitation/check').options.body).key, replacement);
});

test('blocked tab storage retains the fragment until the invitation is claimed', async () => {
  const page = await boot({hash: '#key=' + key, storageBlocked: true});
  assert.equal(page.element('join-button').disabled, false);
  assert.equal(page.location.hash, '#key=' + key);
});

test('a paused booth offers a retry without consuming the invitation', async () => {
  const page = await boot({hash: '#key=' + key, checkStatus: 403});
  assert.equal(page.element('join-form').hidden, true);
  assert.equal(page.element('retry-invitation').hidden, false);
  assert.match(page.element('invitation-status').textContent, /paused/i);
  assert.equal(page.requests.some(r => r.url === '/api/join'), false);
});

test('a rolling static update keeps the old controller atomic Join authoritative', async () => {
  const page = await boot({hash: '#key=' + key, checkStatus: 404, joinStatus: 409});
  assert.equal(page.element('join-button').disabled, false);
  page.element('display-name').value = 'UI test';
  await page.element('join-form').onsubmit({preventDefault() {}, submitter: page.element('join-button')});
  await page.settle();
  assert.equal(page.element('join-form').hidden, true);
  assert.equal(page.storage.size, 0);
  assert.match(page.element('invitation-status').textContent, /claimed or expired/i);
});

test('refreshing an ended turn restores only its immutable completion receipt', async () => {
  const page=await boot({guestStatus:401,receiptStatus:200});
  assert.equal(page.element('ended-section').hidden,false);
  assert.equal(page.element('phone-title').textContent,'Back online.');
  assert.equal(page.element('active-section').hidden,true);
  assert.equal(page.requests.some(r=>r.options.method!=='GET'),false);
});

test('completed recovery explanation and document preview never regain agent authority', async () => {
  const page=await boot({receiptStatus:200,receipt:{status:'resolved',lane:'lane-2',events:[],
    scenario:{title:'Proxy routing'},page_available:true,steps:[{title:'You approved this change',detail:'Restore proxy port.'}]}});
  assert.equal(page.element('phone-intro').textContent,'Proxy routing incident');
  assert.equal(page.element('recovered-preview').src,'/api/guest/recovered-page');
  assert.equal(page.element('recovery-steps').children.length,1);
  page.element('recovery-explanation').hidden=true;
  const before=page.requests.length;
  page.element('completion-explain').onclick();
  assert.equal(page.element('recovery-explanation').hidden,false);
  assert.equal(page.element('completion-explain')['aria-expanded'],'true');
  page.element('completion-explain').onclick();
  assert.equal(page.element('recovery-explanation').hidden,true);
  assert.equal(page.requests.length,before);
  assert.equal(page.requests.some(r=>r.options.method!=='GET'),false);
});

const working={status:'active',csrf:'test-csrf',lane:'lane-1',scenario_status:'investigating',events:[],
  action:{state:'working',title:'Finishing the investigation',detail:'No action needed.'},
  inspection:[{state:'fault'}],timing:{turn_remaining_seconds:110,idle_paused:true}};
test('a draft never renders an approval card or invites an unusable click',async()=>{
  const page=await boot({guestStatus:200,guestState:{...working,proposal:{id:'draft',status:'draft'}}});
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.element('approve-button').disabled,true);
  assert.equal(page.element('next-step-title').textContent,'Finishing the investigation');
  assert.match(page.element('explain-button').textContent,/optional/);
  const prior=page.requests.length;await page.element('approve-button').onclick();
  assert.equal(page.requests.length,prior);
});
test('published repair and your-turn cue become actionable in the same update',async()=>{
  const page=await boot({guestStatus:200,guestState:working});
  await page.update({...working,scenario_status:'awaiting_approval',proposal:{id:'test-only-published-proposal',status:'pending',summary:'Restore the wiki address',rationale:'Observed drift.'},
    action:{state:'approve',title:'Your turn: review and approve',detail:'Review the change.',remaining_seconds:90}});
  assert.equal(page.element('phone-proposal').open,true);
  assert.equal(page.element('approve-button').hidden,false);
  assert.equal(page.element('approve-button').disabled,false);
  assert.equal(page.element('phone-status').textContent,'Your input is needed');
  assert.match(page.element('approval-countdown').textContent,/1:30/);
  await page.element('approve-button').onclick();
  const approval=page.requests.find(r=>r.url==='/api/guest/approve');
  assert.equal(JSON.parse(approval.options.body).proposal_id,'test-only-published-proposal');
  // The fake endpoint still returns the old pending snapshot after accepting the POST.
  // That models a delayed GET arriving after the approval acknowledgment.
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.element('approval-activity').hidden,true);
  assert.equal(page.element('approve-button').disabled,true);
});
test('an expired or reset turn gives the server reason instead of disappearing',async()=>{
  const page=await boot({guestStatus:200,guestState:working,outcome:{reason:'presenter_reset',message:'The presenter reset this incident.'}});
  await page.update({},401);
  assert.equal(page.element('ended-section').hidden,false);
  assert.equal(page.element('completion-detail').textContent,'The presenter reset this incident.');
});

const review={...working,scenario_status:'awaiting_approval',
  proposal:{id:'test-only-published-proposal',status:'pending',summary:'Restore the wiki address',rationale:'Observed drift.'},
  action:{state:'approve',title:'Your turn: review and approve',detail:'Review the change.',remaining_seconds:90}};
test('dismissed approval stays available in activity without approving or reopening on each poll',async()=>{
  const page=await boot({guestStatus:200,guestState:review});
  assert.equal(page.element('phone-proposal').open,true);
  page.element('close-approval').onclick();
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.element('approval-activity').hidden,false);
  assert.equal(page.element('review-approval').focused,true);
  await page.update(review);
  assert.equal(page.element('phone-proposal').open,false);
  page.element('review-approval').onclick();
  assert.equal(page.element('phone-proposal').open,true);
  page.element('phone-proposal')._listeners.click({target:page.element('phone-proposal')});
  assert.equal(page.element('phone-proposal').open,false);
  page.element('review-approval-top').onclick();
  assert.equal(page.element('phone-proposal').open,true);
  page.element('phone-proposal')._listeners.cancel({preventDefault(){}});
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.requests.some(r=>r.url==='/api/guest/approve'),false);
});
test('expired approval and ended turns close the modal and disable stale controls',async()=>{
  const page=await boot({guestStatus:200,guestState:review});
  await page.update({...review,action:{...review.action,remaining_seconds:0}});
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.element('approval-activity').hidden,true);
  assert.equal(page.element('review-approval-top').hidden,true);
  page.element('review-approval').onclick();
  await page.element('approve-button').onclick();
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.requests.some(r=>r.url==='/api/guest/approve'),false);
  await page.update({...review,proposal:{...review.proposal,id:'a-new-proposal'}});
  assert.equal(page.element('phone-proposal').open,true);
  await page.update({},401);
  assert.equal(page.element('phone-proposal').open,false);
  assert.equal(page.element('approve-button').disabled,true);
});


test('a successful verified receipt remembers only a canonical incident id across scans',async()=>{
  const local=new Map();
  await boot({local,receiptStatus:200,receipt:{status:'resolved',lane:'lane-2',events:[],scenario:{id:'proxy_port'},verification:{ok:true}}});
  const saved=JSON.parse(local.get('sre.completed-incidents.v1'));
  assert.deepEqual(saved.completed,['proxy_port']);
  assert.equal(Object.keys(saved).sort().join(','),'completed,expires');
  const next=await boot({local,hash:'#key='+key});
  next.element('display-name').value='Repeat guest';
  await next.element('join-form').onsubmit({preventDefault(){},submitter:next.element('join-button')});
  assert.deepEqual(JSON.parse(next.requests.find(r=>r.url==='/api/join').options.body).completed_scenarios,['proxy_port']);
});
test('missing, expired, corrupt and blocked browser history fall back to normal admission',async()=>{
  for(const value of ['invalid',JSON.stringify({completed:['proxy_port'],expires:Date.now()-1}),JSON.stringify({completed:['shell-command'],expires:Date.now()+60000})]){
    const local=new Map([['sre.completed-incidents.v1',value]]);
    const page=await boot({local,hash:'#key='+key});
    await page.element('join-form').onsubmit({preventDefault(){},submitter:page.element('join-button')});
    assert.deepEqual(JSON.parse(page.requests.find(r=>r.url==='/api/join').options.body).completed_scenarios,[]);
  }
  const page=await boot({storageBlocked:true,hash:'#key='+key});
  await page.element('join-form').onsubmit({preventDefault(){},submitter:page.element('join-button')});
  assert.deepEqual(JSON.parse(page.requests.find(r=>r.url==='/api/join').options.body).completed_scenarios,[]);
});
test('a pending returning guest is told to wait for a different incident',async()=>{
  const page=await boot({guestStatus:200,guestState:{status:'pending',csrf:'test',auto_accept:true,waiting_for_untried:true}});
  assert.match(page.element('pending-heading').textContent,/different incident/);
  assert.match(page.element('pending-detail').textContent,/haven.t tried/);
});
test('reading earlier activity survives unchanged polls and new events until explicitly resumed',async()=>{
  const event={id:'e1',at:1,kind:'investigation',message:'Checking the original request.'};
  const page=await boot({guestStatus:200,guestState:{...working,events:[event]}});
  const feed=page.element('phone-events'),latest=page.element('latest-activity');
  feed.scrollHeight=1500;feed.clientHeight=400;feed.scrollTop=300;feed._listeners.scroll();
  await page.update({...working,events:[event]});
  assert.equal(feed.scrollTop,300);
  await page.update({...working,events:[event,{...event,id:'e2',message:'Read the local runbook.'}]});
  assert.equal(feed.scrollTop,300);
  assert.equal(latest.hidden,false);assert.match(latest.textContent,/New activity/);
  latest.onclick();assert.equal(feed.scrollTop,1500);assert.equal(latest.hidden,true);
  // Even at the bottom, an unchanged poll must not write the scroll position.
  feed.scrollTop=1100;feed._listeners.scroll();
  await page.update({...working,events:[event,{...event,id:'e2'}]});
  assert.equal(feed.scrollTop,1100);
  feed.scrollHeight=1800;
  await page.update({...working,events:[event,{...event,id:'e2'},{...event,id:'e3'}]});
  assert.equal(feed.scrollTop,1800);
});
