/* Small shared WebRTC transport. Only sealed SDP enters the rendezvous. */
(function(root){
'use strict';
const utf8=new TextEncoder(), decode=new TextDecoder();
const MAX=16*1024*1024, CHUNK=16384;
const valid=s=>/^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{20}$/.test(s);
function pack(bytes){
 return btoa(String.fromCharCode(...bytes)).replaceAll('+','-').replaceAll('/','_').replaceAll('=','');
}
function unpack(text){
 return Uint8Array.from(atob(text.replaceAll('-','+').replaceAll('_','/')),x=>x.charCodeAt(0));
}
async function digest(s){return new Uint8Array(await crypto.subtle.digest('SHA-256',utf8.encode(s)))}
async function credentials(code){
 if(!valid(code))throw Error('code');
 const room=Array.from(await digest('tl/room/'+code),n=>n.toString(16).padStart(2,'0')).join('');
 const key=await crypto.subtle.importKey('raw',await digest('tl/key/'+code),'AES-GCM',false,['encrypt','decrypt']);
 function algorithm(type,iv){
  return {name:'AES-GCM',iv,additionalData:utf8.encode('tl/v1/'+room+'/'+type)};
 }
 async function seal(description){
  const iv=crypto.getRandomValues(new Uint8Array(12));
  const body=await crypto.subtle.encrypt(algorithm(description.type,iv),key,utf8.encode(description.sdp));
  if(body.byteLength>12276)throw Error('size');
  return pack(new Uint8Array([...iv,...new Uint8Array(body)]));
 }
 async function open(box,type){
  if(typeof box!=='string'||!/^[A-Za-z0-9_-]{80,16384}$/.test(box))throw Error('box');
  const a=unpack(box), bytes=await crypto.subtle.decrypt(algorithm(type,a.subarray(0,12)),key,a.subarray(12));
  const sdp=decode.decode(bytes);
  if(!sdp.startsWith('v=0')||!sdp.includes('m=application ')||/^m=(audio|video) /m.test(sdp)||/ typ relay\b/.test(sdp))throw Error('sdp');
  return {type,sdp};
 }
 return {room,seal,open};
}
function peer(){
 return new RTCPeerConnection({iceServers:[{urls:'stun:stun.l.google.com:19302'}]});
}
async function gather(pc,kind){
 const description=kind==='offer'?await pc.createOffer():await pc.createAnswer();
 await pc.setLocalDescription(description);
 if(pc.iceGatheringState!=='complete'){
  await new Promise(resolve=>{
   const finish=()=>{clearTimeout(timer);pc.removeEventListener('icegatheringstatechange',update);resolve()};
   const update=()=>{if(pc.iceGatheringState==='complete')finish()};
   const timer=setTimeout(finish,5400);
   pc.addEventListener('icegatheringstatechange',update);update();
  });
 }
 if(!pc.localDescription?.sdp.includes('a=candidate:'))throw Error('ice');
 return pc.localDescription;
}
async function write(channel,bytes,tag){
 if(!bytes.length||bytes.length>MAX)throw Error('size');
 channel.send(JSON.stringify({...tag,size:bytes.length}));
 for(let i=0;i<bytes.length;i+=CHUNK){
  const start=Date.now();
  while(channel.bufferedAmount>262144){
   if(channel.readyState!=='open'||Date.now()-start>25000)throw Error('delay');
   await new Promise(resolve=>setTimeout(resolve,40));
  }
  channel.send(bytes.subarray(i,i+CHUNK));
 }
 channel.send('end');
}
function buffer(header,max=MAX){
 if(!Number.isSafeInteger(header.size)||header.size<1||header.size>max)throw Error('size');
 let offset=0;
 const bytes=new Uint8Array(header.size);
 return part=>{
  if(part==='end'){
   if(offset!==bytes.length)throw Error('incomplete');
   return bytes;
  }
  if(!(part instanceof ArrayBuffer)||!part.byteLength||part.byteLength>CHUNK||offset+part.byteLength>bytes.length)throw Error('packet');
  bytes.set(new Uint8Array(part),offset);offset+=part.byteLength;
 };
}
root.TaxLensPeer={credentials,valid,gather,peer,write,buffer,MAX};
})(globalThis);
