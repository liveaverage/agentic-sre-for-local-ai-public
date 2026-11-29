// One signal follows observed activity. This is a schematic, not a packet trace
// or an OpenShell policy-decision audit. All assets and animation run locally.
export class FlowMotion {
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
