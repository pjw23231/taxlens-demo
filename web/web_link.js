/* PC side of the optional direct connection. Only sealed signaling goes to the frame. */
(function(){
'use strict';
const el=id=>document.getElementById(id);
const peer=window.TaxLensPeer;
let current=null;
function display(text,bad=false){
 el('webStatus').textContent=text;el('webStatus').dataset.bad=bad?'yes':'no';
}
function cleanup(){
 const prev=current;current=null;
 if(prev)prev.end();
 el('webCode').hidden=true;el('webFallback').open=false;
 el('webRetry').hidden=true;
 el('webQr').removeAttribute('src');el('webPin').textContent='';
 el('webPreview').onclick=null;el('netOptions').hidden=false;el('simulate').hidden=false;
}
async function start(session,callback){
 cleanup();
 const pc=peer.peer(), frame=document.createElement('iframe'), channel=pc.createDataChannel('taxlens-v1');
 let hello=false,offer='',keys,answered=false,online=false,ended=false,signaler;
 let watchdog,transfer=false,receive=null,checked=false,locating=false,region=false;
 let liveOp='',liveId=0;
 const notify=(msg,bad=false)=>{if(!ended){display(msg,bad);callback(msg,bad)}};
 function detach(){frame.remove();window.removeEventListener('message',receiveSignal)}
 function finish(){
  if(ended)return;
  ended=true;detach();clearTimeout(watchdog);clearTimeout(expiry);
  receive=null;channel.close();pc.close();
 }
 function failed(text){
  if(ended)return;
  el('webSteps').hidden=true;el('webRetry').hidden=false;
  el('pairNote').textContent='기존 전표는 유지돼요. 새 QR을 읽고 다시 연결하세요.';
  notify(text+' 새 QR을 만들거나 PC에서 사진을 가져오세요.',true);finish();
 }
 function sendSignal(){
  if(!ended&&hello&&offer)signaler.postMessage({kind:'tl-offer',room:keys.room,box:offer},session.origin);
 }
 async function receiveSignal(e){
  if(ended||answered||!e.source||e.origin!==session.origin)return;
  // Community Cloud renders the component inside one same-origin wrapper.
  if(e.source!==frame.contentWindow&&e.source.parent!==frame.contentWindow)return;
  const msg=e.data;
  if(msg?.kind==='tl-hello'){
   signaler=e.source;hello=true;sendSignal();
   if(offer)display('연결 준비 완료 · 휴대폰으로 QR을 읽어 주세요.');
   return;
  }
  if(e.source!==signaler||!keys||msg?.room!==keys.room)return;
  if(msg.kind==='tl-fail'){failed('연결 정보를 교환하지 못했어요.');return}
  if(msg.kind!=='tl-answer')return;
  answered=true;
  try{
   const answer=await keys.open(msg.box,'answer');
   if(ended)return;
   await pc.setRemoteDescription(answer);
   if(ended)return;
   detach();clearTimeout(watchdog);
   watchdog=setTimeout(()=>{if(!online)failed('두 기기 사이의 직접 연결이 막혔어요.')},35000);
   display('휴대폰이 응답했어요. 연결 상태를 확인하고 있어요.');
  }catch{failed('연결 코드가 일치하지 않아요.')}
 }
 const expiry=setTimeout(()=>failed('15분의 연결 시간이 끝났어요.'),session.seconds*1000);
 current={end:finish,ended:()=>ended};
 el('webCode').hidden=false;el('webSteps').hidden=false;
 el('netOptions').hidden=true;el('simulate').hidden=true;el('code').hidden=true;
 el('webQr').src=session.code;el('webManual').textContent=session.origin+' 에서 아래 코드를 입력하세요.';
 el('webPin').textContent=session.pin.match(/.{4}/g).join(' ');
 el('webPreview').onclick=()=>window.open(session.preview,'_blank','noopener,noreferrer');
 display('연결을 준비하고 있어요. 휴대폰으로 QR을 읽어 주세요.');
 channel.binaryType='arraybuffer';
 channel.onopen=async()=>{
  try{
   await peer.write(channel,new TextEncoder().encode(session.model),{type:'guide',locate:1,live:1});
  }catch{failed('촬영 안내 모델을 전달하지 못했어요.')}
 };
 channel.onclose=()=>failed('휴대폰 연결이 종료됐어요.');
 pc.onconnectionstatechange=()=>{if(pc.connectionState==='failed')failed(online?'휴대폰과 연결이 끊겼어요.':'직접 연결을 맺지 못했어요.')};
 async function direct(op,data){
  const r=await deskFetch('direct/'+session.token+'/'+op,{
   method:'POST',headers:{'X-TaxLens':'1','Content-Type':'image/jpeg'},body:data
  });
  const answer=await r.json();
  if(!r.ok)throw Error(answer.error||'사진을 판독하지 못했어요.');
  return answer;
 }
 const enqueue=TaxLensLive.queue(data=>direct('snap',data),(id,result)=>{
  if(ended||channel.readyState!=='open')return;
  channel.send(JSON.stringify({type:'read',id,...result}));
  notify('연속 스캔 '+id+'번 · '+TaxLensLive.describe(result));
 });
 async function submit(data){
  transfer=true;
  if(!liveOp)notify(locating?'YOLO로 영수증 위치를 찾고 있어요.':'휴대폰에서 사진을 받았어요. 작업대에서 판독하고 있어요.');
  try{
   if(liveOp){
    const reply=liveOp==='snap'?enqueue(liveId,data):await direct(liveOp,data);
    if(ended)return;
    channel.send(JSON.stringify({type:'live',...reply}));
    if(liveOp==='snap')notify('연속 스캔 '+liveId+'번 확보 · 다음 장을 촬영해도 됩니다.');
    return;
   }
   const operation=locating?'locate':(region?'region':'')+Number(checked);
   const answer=await direct(operation,data);
   if(ended)return;
   if(locating){
    channel.send(JSON.stringify({type:'locations',boxes:answer.boxes}));
    notify('영수증 후보 '+answer.boxes.length+'개 · 휴대폰에서 범위를 확인하세요. 아직 저장하지 않았어요.');
    return;
   }
   channel.send(JSON.stringify({type:'result',states:answer.states}));
   const labels={review:'확인 필요',ready:'우선 입력',skip:'임시 제외',retry:'다시 촬영',separate:'별도 확인',duplicate:'중복 사진 · 저장 안 함'};
   notify('휴대폰 수신 · '+answer.states.map(s=>labels[s]||'PC 확인').join(' / '));
  }catch(e){
   if(!ended){
    notify(e.message||'PC 수신 내역을 확인하세요.',true);
    if(channel.readyState==='open')channel.send('{"type":"error"}');
   }
  }finally{transfer=false}
 }
 channel.onmessage=e=>{
  if(ended)return;
  try{
   if(!online&&e.data==='ready'){
    online=true;clearTimeout(watchdog);el('webSteps').hidden=true;
    notify('휴대폰 연결됨 · 라이브 스캔을 시작하거나 사진을 선택하세요.');
    return;
   }
   if(!online||transfer)throw Error('state');
   if(!receive){
    if(typeof e.data!=='string'||e.data.length>128)throw Error('header');
    const x=JSON.parse(e.data);
    liveOp=x.type==='live'&&['watch','begin','snap'].includes(x.op)?x.op:'';
    if(liveOp){
     liveId=x.id;
     receive=peer.buffer(x,liveOp==='snap'?peer.MAX:2*1024*1024);return;
    }
    locating=x.type==='locate';
    region=x.type==='photo'&&x.region===true;
    if(!locating&&(x.type!=='photo'||typeof x.checked!=='boolean'))throw Error('type');
    checked=!locating&&x.checked;
    receive=peer.buffer(x,locating?2*1024*1024:peer.MAX);return;
   }
   const bytes=receive(e.data);
   if(bytes){receive=null;submit(bytes)}
  }catch{failed('사진을 온전히 받지 못했어요.')}
 };
 window.addEventListener('message',receiveSignal);
 frame.setAttribute('aria-hidden','true');frame.setAttribute('tabindex','-1');
 frame.setAttribute('title','TaxLens 연결 정보 교환');
 frame.referrerPolicy='no-referrer';
 frame.style.cssText='position:fixed;left:-600px;top:0;width:420px;height:250px;border:0;pointer-events:none';
 frame.src=session.origin+'/?embed=true&desk=1';
 document.body.append(frame);
 watchdog=setTimeout(()=>{if(!hello)display('Streamlit 앱 시작이 지연돼요. 잠시 기다리거나 앱을 직접 열어 주세요.',true)},22000);
 try{
  keys=await peer.credentials(session.pin);
  offer=await keys.seal(await peer.gather(pc,'offer'));
  if(!ended&&hello){sendSignal();display('연결 준비 완료 · 휴대폰으로 QR을 읽어 주세요.')}
 }catch{failed('브라우저에서 직접 연결을 시작하지 못했어요.')}
}
window.addEventListener('pagehide',cleanup);
window.TaxLensWeb={start,cleanup,active:()=>!!current&&!current.ended(),interrupted:()=>!!current&&current.ended()};
})();
