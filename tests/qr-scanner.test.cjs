const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../web/assets/qr-scanner.js'),'utf8').replaceAll('export ','');
const origin='https://booth.example';
const key='A'.repeat(43),url=origin+'/join#key='+key;
function setup({camera,check=async()=>{},secure=true,frame}={}){
  const listeners={},timers=new Map(),requests=[],navigation=[];
  let stops=0,prompts=0,photoClicks=0;
  const stream={getTracks:()=>[{stop(){stops++;}}]};
  const dialog={open:false,showModal(){this.open=true;},close(){this.open=false;listeners.close?.();},addEventListener(n,f){listeners[n]=f;}};
  const video={hidden:true,readyState:0,pause(){},play:async()=>{},srcObject:null};
  const photo={click(){photoClicks++;}},status={},cameraButton={},photoButton={},closeButton={},buttons=[{}];
  const windowListeners={},documentListeners={};
  const objectURLs=[];
  class PhotoURL extends URL {
    static createObjectURL(){objectURLs.push('created');return 'blob:test-only';}
    static revokeObjectURL(){objectURLs.push('revoked');}
  }
  class PhotoImage {
    constructor(){this.naturalWidth=frame?.width;this.naturalHeight=frame?.height;}
    set src(value){queueMicrotask(()=>this.onload());}
  }
  const context=vm.createContext({URL:PhotoURL,URLSearchParams,Date,Image:PhotoImage,isSecureContext:secure,
    jsQR:frame?require('../web/assets/lib/qr/jsQR.js'):()=>null,
    navigator:{mediaDevices:{getUserMedia:async constraints=>{prompts++;requests.push(constraints);return camera?camera():stream;}}},
    document:{createElement:()=>({getContext:()=>({drawImage(){},getImageData:()=>frame})}),addEventListener(n,f){documentListeners[n]=f;}},
    window:{addEventListener(n,f){windowListeners[n]=f;}},
    setTimeout(fn){const id=timers.size+1;timers.set(id,fn);return id;},clearTimeout(id){timers.delete(id);}});
  vm.runInContext(code+'\nglobalThis.api={boothInvitation,setupQrScanner};',context);
  const scanner=context.api.setupQrScanner({dialog,video,status,photo,photoButton,cameraButton,closeButton,buttons,
    checkInvitation:async k=>{requests.push({key:k});await check(k);},navigate:u=>navigation.push(u),origin});
  return {scanner,dialog,video,status,cameraButton,photoButton,photo,buttons,requests,navigation,listeners,windowListeners,documentListeners,context,timers,objectURLs,
    get stops(){return stops;},get prompts(){return prompts;},get photoClicks(){return photoClicks;},parse:context.api.boothInvitation};
}
test('only an exact invitation for this booth can reach validation',()=>{
  const p=setup();assert.equal(p.parse(url,origin).key,key);
  for(const bad of ['javascript:alert(1)','/join#key='+key,'https://evil.example/join#key='+key,
    origin+'/admin#key='+key,origin+'/join?key='+key,origin+'/join#key='+key+'&key='+key,
    origin+'/join#key='+key+'&next=https://evil.example',origin+'/join#key=short',
    'https://booth.example@evil.example/join#key='+key,'http://booth.example/join#key='+key])
    assert.equal(p.parse(bad,origin),null,bad);
});
test('camera starts only on request, uses no audio and releases tracks on Cancel',async()=>{
  const p=setup();assert.equal(p.prompts,0);await p.buttons[0].onclick();
  assert.equal(p.prompts,1);assert.equal(p.requests[0].audio,false);
  assert.equal(p.requests[0].video.facingMode.ideal,'environment');
  p.listeners.cancel({preventDefault(){}});
  assert.equal(p.stops,1);assert.equal(p.dialog.open,false);assert.equal(p.video.srcObject,null);assert.equal(p.timers.size,0);
});
test('a validated scan stops capture and navigates without joining or repairing automatically',async()=>{
  const p=setup();await p.scanner.open();await p.scanner.found(url);
  assert.equal(p.requests.filter(r=>r.key).length,1);assert.equal(p.requests.find(r=>r.key).key,key);
  assert.deepEqual(p.navigation,['/join#key='+key]);assert.equal(p.stops,1);assert.equal(p.dialog.open,false);
});
test('off-origin or reused QR cannot navigate and repeated frames do not flood validation',async()=>{
  const p=setup({check:async()=>{throw Object.assign(Error('used'),{status:409});}});
  await p.scanner.open();await p.scanner.found('https://evil.example/join#key='+key);
  assert.equal(p.requests.filter(r=>r.key).length,0);
  await p.scanner.found(url);await p.scanner.found(url);
  assert.equal(p.requests.filter(r=>r.key).length,1);assert.equal(p.navigation.length,0);
  assert.match(p.status.textContent,/expired or was already used/);assert.equal(p.dialog.open,true);p.scanner.close();
});
test('camera denial leaves explicit photo fallback and does not launch it automatically',async()=>{
  const p=setup({camera:async()=>{throw Error('denied');}});await p.scanner.open();
  assert.match(p.status.textContent,/Camera access is unavailable/);assert.equal(p.cameraButton.hidden,false);
  assert.equal(p.photoClicks,0);p.photoButton.onclick();assert.equal(p.photoClicks,1);p.scanner.close();
});
test('unsupported live camera has a graceful fallback',async()=>{
  const p=setup({secure:false});await p.scanner.open();assert.equal(p.prompts,0);
  assert.match(p.status.textContent,/Live camera is unavailable/);p.scanner.close();
});
test('late camera permission after cancellation releases the stream',async()=>{
  let resolve,stops=0;const p=setup({camera:()=>new Promise(r=>resolve=r)});
  const opening=p.scanner.open();p.scanner.close();resolve({getTracks:()=>[{stop(){stops++;}}]});await opening;
  assert.equal(stops,1);assert.equal(p.video.srcObject,null);assert.equal(p.navigation.length,0);
});
test('late validation after closing cannot navigate',async()=>{
  let resolve;const p=setup({check:()=>new Promise(r=>resolve=r)});await p.scanner.open();
  const checking=p.scanner.found(url);p.scanner.close();resolve();await checking;
  assert.equal(p.navigation.length,0);assert.equal(p.stops,1);
});
test('leaving the page always stops camera capture',async()=>{
  const p=setup();await p.scanner.open();p.windowListeners.pagehide();assert.equal(p.stops,1);assert.equal(p.dialog.open,false);
});
test('the pinned decoder reads an actual QR image and its inverted version',()=>{
  const zlib=require('node:zlib');const meta=require('./fixtures/qr-invitation.json');
  const rgba=zlib.inflateSync(fs.readFileSync(path.join(__dirname,'fixtures/qr-invitation.rgba.zlib')));
  const jsQR=require('../web/assets/lib/qr/jsQR.js');
  assert.equal(jsQR(new Uint8ClampedArray(rgba),meta.width,meta.height,{inversionAttempts:'attemptBoth'}).data,meta.url);
  const inverted=new Uint8ClampedArray(rgba);for(let i=0;i<inverted.length;i+=4)for(let c=0;c<3;c++)inverted[i+c]=255-inverted[i+c];
  assert.equal(jsQR(inverted,meta.width,meta.height,{inversionAttempts:'attemptBoth'}).data,meta.url);
});
test('photo fallback locally decodes a real QR and only validates the invitation',async()=>{
  const zlib=require('node:zlib'),meta=require('./fixtures/qr-invitation.json');
  const frame={width:meta.width,height:meta.height,data:new Uint8ClampedArray(zlib.inflateSync(fs.readFileSync(path.join(__dirname,'fixtures/qr-invitation.rgba.zlib'))))};
  const p=setup({secure:false,frame});await p.scanner.open();
  p.photo.files=[{type:'image/png',size:1000}];await p.photo.onchange();
  assert.deepEqual(p.navigation,['/join#key='+key]);assert.equal(p.prompts,0);
  assert.equal(p.requests.length,1);assert.equal(p.requests[0].key,key);
  assert.deepEqual(p.objectURLs,['created','revoked']);assert.equal(p.dialog.open,false);
});
test('photo fallback rejects oversized files and SVG without reading them',async()=>{
  const p=setup({secure:false});await p.scanner.open();
  for(const file of [{type:'image/svg+xml',size:100},{type:'image/jpeg',size:16*1024*1024}]){
    p.photo.files=[file];await p.photo.onchange();assert.match(p.status.textContent,/under 15 MB/);
  }
  assert.equal(p.objectURLs.length,0);assert.equal(p.requests.length,0);assert.equal(p.navigation.length,0);p.scanner.close();
});
