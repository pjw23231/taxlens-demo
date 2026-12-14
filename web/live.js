/* Shared camera and local-file sampler. Only still JPEGs go to the desktop. */
(function(root){
'use strict';
const labels={
 waiting:'영수증 한 장을 화면에 넣어 주세요.',
 small:'영수증이 작아요. 조금 더 가까이 가세요.',
 edge:'가장자리가 잘려요. 카메라를 조금 멀리 두세요.',
 multiple:'영수증이 여러 장 보여요. 한 장만 남겨 주세요.',
 blur:'글자가 흐려요. 조명을 밝히고 초점을 맞춰 주세요.',
 hold:'한 장 찾았어요. 잠시 그대로 유지하세요.',
 steady:'조금만 더 멈춰 주세요.',
 remove:'한 장 확보 · 종이를 치워 바닥을 잠시 보여 주세요.'
};
const names={business:'사업자번호',supply:'공급가액',vat:'부가세'};
const states={review:'확인 필요',skip:'임시 제외',retry:'다시 촬영',duplicate:'중복 사진',separate:'별도 확인',ready:'우선 입력'};
function describe(answer){
 if(!answer?.states?.length)return '결과 미확인 · 작업대 목록을 확인하세요.';
 const missing=(answer.missing||[]).map(k=>names[k]).filter(Boolean);
 return answer.states.map(s=>states[s]||'작업대 확인').join(' / ')+(missing.length?' · '+missing.join('·')+' 대조':'');
}
// Desktop only. Never delay the next YOLO preview for an OCR job.
function queue(process,done){
 let tail=Promise.resolve(),n=0;
 return (id,bytes)=>{
  if(!Number.isSafeInteger(id)||id<=0||n>=5)throw Error('capacity');
  ++n;
  tail=tail.then(async()=>{
   let result;
   try{result=await process(bytes)}catch{result={states:[]}}
   --n;done(id,result);
  }).catch(()=>{});
  return {queued:id};
 };
}
function canvas(w,h){
 const c=document.createElement('canvas');c.width=w;c.height=h;return c;
}
function jpeg(c,quality){
 return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(Error('jpeg')),'image/jpeg',quality));
}
function crop(source,box){
 const [x,y,r,b]=box.map((v,i)=>Math.round(v*(i%2?source.height:source.width)/10000));
 const pad=Math.round(.045*Math.min(r-x,b-y));
 const l=Math.max(0,x-pad),top=Math.max(0,y-pad);
 const w=Math.min(source.width,r+pad)-l,h=Math.min(source.height,b+pad)-top;
 const c=canvas(w,h);c.getContext('2d').drawImage(source,l,top,w,h,0,0,w,h);
 return c;
}
function create(scope,send,onChange,{fileBatch=false}={}){
 const $=id=>scope.querySelector('#'+id);
 const video=$('lvVideo'),box=$('lvBox'),log=$('lvLog');
 const camera=!!(root.isSecureContext&&navigator.mediaDevices?.getUserMedia);
 const pending=new Map();
 let active=false,blocked=false,version=0,stream=null,url='',timer=0,saved=null,sequence=0,openRequest=false;
 let frame=null,thumb=null,cancelWait=null,startedAt=0,lastClear=0,views=[],held=null;
 const busy=()=>active||openRequest||pending.size>0;
 const say=(s,warn=false)=>{
  if($('lvGuide').textContent!==s)$('lvGuide').textContent=s;
  $('lvGuide').dataset.warn=warn?'yes':'no';
 };
 function controls(){
  $('lvStart').hidden=!camera;
  $('lvStart').disabled=$('lvFile').disabled=blocked||busy();
  $('lvActions').hidden=active;$('lvStop').hidden=!active;
  $('lvCount').hidden=!sequence;
  $('lvTaken').textContent='확보 '+sequence+'장';
  $('lvPending').textContent=pending.size?'판독 중 '+pending.size+'장':'대기 없음';
  $('lvLog').hidden=!sequence;
  $('lvMode').textContent=active?(url?'동영상 분석 중':'라이브'):(pending.size?'판독 중':'한 장씩 자동 촬영');
 }
 function changed(){controls();onChange(busy())}
 function settle(id,answer){
  const row=pending.get(id);if(!row)return;
  clearTimeout(row.timer);pending.delete(id);
  row.item.textContent=id+'번  ·  '+describe(answer);
  changed();
 }
 function release(){
  for(const track of stream?.getTracks()||[]){track.onended=null;track.stop()}
  stream=null;video.pause();video.srcObject=null;video.removeAttribute('src');video.load();
  if(url)URL.revokeObjectURL(url);
  url='';saved=frame=thumb=held=null;views=[];
  $('lvStage').hidden=true;box.hidden=true;
 }
 function stop(note,warn=false){
  if(!active)return;
  ++version;active=false;clearTimeout(timer);cancelWait?.();release();
  say(note||(sequence>startedAt?'스캔을 마쳤어요. 작업대에서 결과를 대조하세요.':'이번에 확보한 영수증이 없어요. 밝은 곳에서 한 장씩 보여 주세요.'),warn);
  changed();
 }
 function clear(){
  stop();lastClear=++version;for(const row of pending.values())clearTimeout(row.timer);
  pending.clear();sequence=0;log.replaceChildren();say('');changed();
 }
 function waitEvent(event,t){
  return new Promise((resolve,reject)=>{
   const end=ok=>{
    clearTimeout(id);video.removeEventListener(event,yes);video.removeEventListener('error',no);cancelWait=null;
    ok&&t===version?resolve():reject(Error('media'));
   };
   const yes=()=>end(true),no=()=>end(false),id=setTimeout(no,12000);
   cancelWait=no;video.addEventListener(event,yes);video.addEventListener('error',no);
  });
 }
 async function seekFile(position,t){
  // A seek can resolve while the canvas still sees the preceding decoded frame.
  // Observe presentation before sampling. Older decoders may not signal a new frame
  // for repeated stills, so retain the seeked path with a bounded fallback.
  let callback,finish,timeout;
  const presented=new Promise(resolve=>{finish=resolve});
  const check=(_now,meta)=>{
   if(t!==version||Math.abs(meta.mediaTime-position)<.15)finish();
   else callback=video.requestVideoFrameCallback(check);
  };
  try{
   if(fileBatch&&video.requestVideoFrameCallback)callback=video.requestVideoFrameCallback(check);
   const seek=waitEvent('seeked',t);
   video.currentTime=position;
   await seek;
   if(callback!==undefined){
    timeout=setTimeout(finish,250);
    await presented;
   }
  }finally{
   clearTimeout(timeout);
   if(callback!==undefined)video.cancelVideoFrameCallback(callback);
  }
 }
 function show(reply){
  const {stage,box:b}=reply;
  box.hidden=!b;
  if(b){
   const [l,t,r,d]=b;
   Object.assign(box.style,{left:l/100+'%',top:t/100+'%',width:(r-l)/100+'%',height:(d-t)/100+'%'});
   box.dataset.fine=['hold','steady','capture','remove'].includes(stage)?'yes':'no';
  }
  if(stage!=='capture')say(labels[stage]||'영수증을 확인 중이에요.', ['edge','small','blur','multiple'].includes(stage));
 }
 async function submit(t,ordered,batch,clipped){
  say('선명한 장면을 작업대로 보내고 있어요.');
  let data;
  if(batch){
   const photos=await Promise.all(ordered.map(c=>jpeg(c,.96)));
   const parts=[Uint8Array.of(clipped?1:0)];
   for(const photo of photos){
    const length=new DataView(new ArrayBuffer(4));length.setUint32(0,photo.size);
    parts.push(length,photo);
   }
   data=new Blob(parts,{type:'application/octet-stream'});
  }else{
   data=new Uint8Array(await (await jpeg(ordered[0],.96)).arrayBuffer());
  }
  if(t!==version)return;
  const id=sequence+1;
  const answer=await send('snap',data,id);
  if(answer.queued!==id)throw Error('queue');
  if(t<lastClear)return;
  sequence=id;
  const item=document.createElement('li');
  item.textContent=id+'번  ·  판독 중';log.prepend(item);
  pending.set(id,{item,timer:setTimeout(()=>settle(id,null),180000)});
  if(t!==version){say('마지막으로 보낸 장은 판독하고 있어요.');return}
  say(url?'한 장 확보 · 다음 영수증을 찾고 있어요.':labels.remove);changed();
 }
 async function tick(t,position,first){
  if(t!==version)return;
  if(pending.size>=5){
   say('5장을 읽는 중이에요. 잠시 기다려 주세요.');
   timer=setTimeout(()=>tick(t,position,first),350);return;
  }
  openRequest=true;
  try{
   if(url){
    if(position>=video.duration){stop();return}
    await seekFile(position,t);
    $('lvProgress').value=position/video.duration;
   }
   if(t!==version)return;
   const start=performance.now();
   const w=video.videoWidth,h=video.videoHeight;
   if(!(w&&h)||video.readyState<2)throw Error('media');
   const ratio=Math.min(1,2400/Math.max(w,h)),small=Math.min(1,864/Math.max(w,h));
   const W=Math.round(w*ratio),H=Math.round(h*ratio);
   if(!frame||frame.width!==W||frame.height!==H){
    frame=canvas(W,H);thumb=canvas(Math.round(w*small),Math.round(h*small));saved=null;first=true;
   }
   frame.getContext('2d').drawImage(video,0,0,W,H);
   thumb.getContext('2d').drawImage(frame,0,0,thumb.width,thumb.height);
   const sample=new Uint8Array(await (await jpeg(thumb,.84)).arrayBuffer());
   if(t!==version)return;
   const batch=fileBatch&&!!url;
   const reply=await send((batch?'clip-':'')+(first?'begin':'watch'),sample);
   if(t!==version)return;
   if(held){
    const prior=held;held=null;
    if(reply.stage==='remove'&&reply.support&&reply.box)prior.push(crop(frame,reply.box));
    await submit(t,prior,true,true);
    if(t!==version)return;
   }
   show(reply);
   if(!['hold','steady','capture'].includes(reply.stage)){
    saved=null;views=[];
   }else if(batch&&reply.box){
    if(reply.stage==='hold'){views=[];saved=null}
    const view=crop(frame,reply.box);
    if(views.length>=3)throw Error('tracking');
    views.push(view);
    if(reply.keep)saved=view;
   }else if(reply.keep&&reply.box)saved=crop(frame,reply.box);
   if(reply.stage==='capture'){
    if(!saved)throw Error('frame');
    const ordered=[saved,...views.filter(c=>c!==saved)];
    saved=null;views=[];
    if(batch&&reply.clipped&&reply.checkNext&&ordered.length===2&&position+.32<video.duration){
     held=ordered;
     say('긴 영수증의 다음 장면을 한 번 더 대조하고 있어요.');
    }else await submit(t,ordered,batch,reply.clipped);
    if(t!==version)return;
   }
   const delay=url?0:Math.max(30,320-(performance.now()-start));
   timer=setTimeout(()=>tick(t,position+.32,false),delay);
  }catch(e){
   if(t===version&&held){
    const prior=held;held=null;
    try{await submit(t,prior,true,true)}catch(_){/* report failed scan below */}
   }
   if(t===version)stop(e.message==='media'?'영상을 읽지 못했어요. 다른 영상이나 카메라로 시도하세요.':'스캔이 중단됐어요. 작업대에 들어온 장수를 먼저 확인하세요.',true);
  }finally{openRequest=false;changed()}
 }
 async function start(file){
  if(blocked||busy())return;
  const t=++version;active=true;startedAt=sequence;
  $('lvProgress').hidden=!file;$('lvProgress').value=0;
  $('lvStage').hidden=false;
  say(file?'영상 준비 중':'카메라 사용을 허용해 주세요.');changed();
  try{
   if(file){
    url=URL.createObjectURL(file);video.muted=true;controls();
    const loaded=waitEvent('loadedmetadata',t);video.src=url;await loaded;
    if(!Number.isFinite(video.duration)||video.duration<=0)throw Error('media');
   }else{
    const media=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1920},height:{ideal:1440}}});
    if(t!==version||document.hidden){media.getTracks().forEach(s=>s.stop());if(t===version)stop();return}
    stream=media;for(const track of stream.getTracks())track.onended=()=>stop('카메라 연결이 끝났어요.',true);
    video.srcObject=stream;video.muted=true;await video.play();
    if(t!==version)return;
    if(video.readyState<2)await waitEvent('loadeddata',t);
   }
   if(t!==version)return;
   const resize=()=>{
    if(video.videoHeight)video.parentElement.style.width=Math.min(460,Math.round(root.innerHeight*.44*video.videoWidth/video.videoHeight))+'px';
   };
   video.onresize=resize;resize();say('첫 화면에서 영수증을 찾고 있어요.');
   tick(t,.04,true);
  }catch{if(t===version)stop(file?'재생할 수 없는 영상이에요. MP4 파일이나 라이브 스캔을 이용하세요.':'카메라 권한을 확인하거나 동영상을 선택하세요.',true)}
 }
 $('lvStart').onclick=()=>start(null);
 $('lvFile').onchange=e=>{const f=e.target.files[0];e.target.value='';if(f)start(f)};
 $('lvStop').onclick=()=>stop();
 const pause=()=>{if(active)stop('화면을 벗어나 스캔을 멈췄어요. 이미 전송한 장은 작업대에서 확인하세요.')};
 document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
 root.addEventListener('pagehide',pause);
 if(!camera)say('이 브라우저에서는 동영상 선택을 사용하세요.');
 controls();
 return {stop,clear,settle,busy,disable:b=>{blocked=b;controls()}};
}
root.TaxLensLive={create,describe,queue};
})(globalThis);
