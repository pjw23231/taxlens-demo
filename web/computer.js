'use strict';
const $=id=>document.getElementById(id);
const launch=new URLSearchParams(location.hash.slice(1));
const session=launch.get('session');
const autoScan=location.hash==='#scan'||launch.get('scan')==='1';
if(session)history.replaceState(null,'',location.pathname);
async function deskFetch(path,options={}){
 if(!session || path==='practice.mp4')return fetch(path,options);
 // Community Cloud filters custom headers. Put the session in the POST body,
 // never in a query string or a URL in proxy logs. This also applies to photos.
 const body=new Blob(['TL1/'+session+'\n',options.body??''],{type:'application/octet-stream'});
 const r=await fetch(path,{method:'POST',body,redirect:'error',mode:'same-origin',cache:'no-store'});
 if(!r.ok)throw Error('서버에 연결하지 못했어요. 잠시 후 작업대를 다시 열어 주세요.');
 if(r.headers.get('Content-Type')?.startsWith('application/json')){
  const info=await r.clone().json();
  if(info._desk_status)throw Error(info.error||'작업대 연결을 확인하세요.');
 }
 return r;
}
// Keep the key out of the photo URL as well as access logs and referrers.
const proofs=new WeakMap();
async function showPhoto(img,path){
 if(!session){img.src=path;return}
 clearPhoto(img);
 const pending={};proofs.set(img,pending);
 try{
  const res=await deskFetch(path);
  if(!res.ok)throw Error('사진을 불러오지 못했어요.');
  const data=await res.blob();
  if(proofs.get(img)!==pending)return;
  pending.url=URL.createObjectURL(data);img.src=pending.url;
 }catch(e){if(proofs.get(img)===pending)fail(e)}
}
function clearPhoto(img){
 const last=proofs.get(img);
 if(last?.url)URL.revokeObjectURL(last.url);
 proofs.delete(img);img.removeAttribute('src');
}
const labels={ready:'우선 입력',review:'확인 필요',done:'입력 완료',skip:'임시 제외'};
const names={business:'공급자 사업자등록번호',supply:'과세분 공급가액',vat:'부가세'};
const invoiceNames={business:names.business,buyer:'공급받는 자 등록번호',date:'작성일',supply:'공급가액',vat:'세액'};
const fieldsOf=d=>d.kind==='invoice'?invoiceNames:names;
const kinds={all:'전체',receipt:'영수증',invoice:'세금계산서'};
let kind='all';
const filtered=()=>rows.filter(d=>kind==='all'||d.kind===kind);
const say=(message,err=false)=>{$('notice').textContent=message;$('notice').classList.toggle('error',err)};
const node=(tag,text,cls='')=>{const n=document.createElement(tag);n.className=cls;n.textContent=text;return n};
const btn=(text,fn,cls='')=>{const b=node('button',text,cls);b.type='button';b.onclick=fn;return b};
function options(menu,data){
 menu.replaceChildren(...Object.entries(data).map(([k,v])=>new Option(v,k)));
}
let settings,work='',rows=[],tab='ready',active='',shown='',timer,loading=0,connection=0,editing=false,importing=false;
const profile=()=>settings.works.find(x=>x.id===work);
const explain=w=>settings.options.industries[w.industry]+' · '+settings.options.taxes[w.tax];
async function post(op,data={}){
 const file=data instanceof File;
 const r=await deskFetch(op,{method:'POST',headers:{'X-TaxLens':'1',...file?{}:{'Content-Type':'application/json'}},
  body:file?data:JSON.stringify(data)});
 const json=await r.json();
 if(!r.ok)throw Error(json.error||'연결 상태를 확인하고 다시 열어 주세요.');
 return json;
}
function fail(e){if(session&&e instanceof TypeError){say('연결을 확인해 주세요. 세션이 종료됐다면 새로고침하세요.',true);return}say(e instanceof TypeError?'작업대 연결을 확인하세요. 종료했다면 실행 파일로 다시 열어 주세요.':e.message,true)}
function amount(n){return n==='영세율'?n:n?Number(n).toLocaleString('ko-KR'): '—'}
function dateText(n){return n?n.replace(/^(\d{4})(\d\d)(\d\d)$/,'$1.$2.$3'):'작성일 확인'}
function business(n){return n?n.replace(/^(\d{3})(\d{2})(\d{5})$/,'$1-$2-$3'):'번호 확인 필요'}
function describe(w){
 return w.name+' · '+w.period+' · '+explain(w);
}
function goTab(next,id=''){
 tab=next;active=id;$('search').value='';draw();
}
$('exportChecked').onclick=async()=>{
 const key=work;
 try{
  const reply=await deskFetch('export-checked',{method:'POST',headers:{'X-TaxLens':'1','Content-Type':'application/json'},body:JSON.stringify({work:key})});
  if(!reply.ok)throw Error((await reply.json()).error||'자료를 확인하세요.');
  const blob=await reply.blob();
  if(key!==work)return;
  // A nested frame may be denied an automatic download. Leave the user
  // a real, clickable download action. It never contains a server session URL.
  const sig=new Uint8Array(await blob.slice(0,4).arrayBuffer());
  if(key!==work)return;
  if(sig.join(',')!=='80,75,3,4')throw Error('엑셀 파일을 준비하지 못했어요. 다시 시도하세요.');
  const url=URL.createObjectURL(blob),a=document.createElement('a');
  const kst=new Date(Date.now()+9*3600000).toISOString().replace(/\D/g,'').slice(0,14);
  a.href=url;a.download='TaxLens_'+kst+'.xlsx';
  a.textContent='엑셀 파일 직접 내려받기';
  a.style.cssText='font-weight:700;text-decoration:underline;color:inherit';
  const n=rows.filter(x=>x.confirmed&&x.verified&&['ready','done'].includes(x.status)&&!x.blocked).length;
  say('확인한 자료 '+n+'건의 엑셀 파일을 준비했어요. 다운로드가 시작되지 않으면 여기를 누르세요. ');
  $('notice').append(a);
  a.click();
  // Some embedded browsers cannot save a blob URL created in another frame.
  // The manual fallback is self-contained and never requests a public file.
  if(session && blob.size<=1024*1024){
   const embedded=new FileReader();
   embedded.onload=()=>{if(a.isConnected&&key===work)a.href=embedded.result};
   embedded.readAsDataURL(blob);
  }
  setTimeout(()=>{
   URL.revokeObjectURL(url);
   if(a.isConnected)say('파일이 더 필요하면 확인한 자료 엑셀 저장을 다시 누르세요.');
  },120000);
 }catch(e){fail(e)}
};
function draw(){
 $('exportChecked').disabled=!work||!rows.some(d=>d.confirmed&&d.verified&&['ready','done'].includes(d.status)&&!d.blocked);
 if(!work)return;
 const subset=filtered();
 $('kinds').replaceChildren(...Object.entries(kinds).map(([key,label])=>{
  const b=btn(label,()=>{
   kind=key;const set=filtered();
   goTab(set.some(x=>x.status===tab)?tab:Object.keys(labels).find(k=>set.some(x=>x.status===k))||'ready');
  });
  b.setAttribute('aria-pressed',String(key===kind));b.append(node('b',key==='all'?rows.length:rows.filter(x=>x.kind===key).length));return b;
 }));
 $('filterNote').textContent=kind==='invoice'?'두 등록번호와 작성일, 공급가액, 세액을 확인하세요.':'영수증과 세금계산서를 사진으로 구분합니다.';
 const counts=Object.fromEntries(Object.keys(labels).map(k=>[k,subset.filter(d=>d.status===k).length]));
 $('tabs').replaceChildren(...Object.entries(labels).map(([key,label])=>{
  const b=btn(label,()=>goTab(key),tab===key?'selected':'');
  b.append(node('b',counts[key]));b.setAttribute('aria-pressed',String(key===tab));return b;
 }));
 $('title').textContent=labels[tab]+' 목록';
 const query=$('search').value.replace(/[\s.-]/g,'');
 const list=subset.filter(d=>d.status===tab&&[d.values.business,d.values.buyer,d.values.date,d.category,kinds[d.kind]].some(t=>(t||'').replace(/[\s.-]/g,'').includes(query)));
 let selected=list.find(d=>d.id===active)||list[0];active=selected?.id||'';
 const all=list.map(d=>{
  const b=btn('',()=>{active=d.id;draw()},d===selected?'slip selected':'slip');
  const head=node('div','','between'),sub=node('div','','between');
  head.append(node('b',business(d.values.business)),node('small',d.source==='직접 확인'?'확인함':d.stamp));
  if(d.kind==='invoice')sub.append(node('span','세금계산서','docTag'),node('span',dateText(d.values.date)));
  else sub.append(node('span',d.category),node('span','세액 '+amount(d.values.vat)));
  b.append(head,sub);return b;
 });
 $('rows').replaceChildren(...(all.length?all:[node('p',query?'검색 결과가 없습니다.':'증빙이 없습니다.','hint')]));
 $('blank').hidden=!!selected;$('card').hidden=!selected;
 $('blankHint').textContent=query?'다른 검색어를 입력해 보세요.':{
  ready:counts.review?'확인 필요 목록을 열어 원본과 누락 항목을 대조해 보세요.':'휴대폰을 연결하거나 PC에서 사진을 가져오세요.',
  review:'판독이 불확실하거나 미반영 여부를 확인하지 않은 사진이 여기에 모입니다.',
  done:'홈택스에서 저장 후 입력 완료를 누른 전표가 여기에 모입니다.',
  skip:'제외한 전표는 20분간 최대 80장까지 임시 보관합니다. 종료 시 사라집니다.'
 }[tab];
 const next=selected?selected.id+'-'+selected.version:'';
 if(next!==shown){
  shown=next;
  if(selected)detail(selected);
  else{$('picture').removeAttribute('src');$('fields').replaceChildren()}
 }
}
async function copy(d,k,b,input){
 if(active!==d.id||tab!=='ready'||!d.values[k])return;
 const value=d.values[k];
 try{await navigator.clipboard.writeText(value)}
 catch{
  const temp=document.createElement('textarea');temp.value=value;temp.className='clip';
  document.body.append(temp);temp.select();
  let copied=false;try{copied=document.execCommand('copy')}catch{}
  temp.remove();
  if(!copied){input.value=value;input.focus();input.select();say('선택한 숫자를 Ctrl+C로 복사해 주세요.',true);return}
 }
 if(active!==d.id)return;
 b.textContent='복사됨 ✓';b.classList.add('copied');
 say(fieldsOf(d)[k]+' 숫자를 복사했습니다. '+(settings.demo?'아래 붙여넣기 연습 칸에서 대조하세요.':'홈택스 해당 칸에 붙여넣으세요.'));
}
function outline(d,k){
 const box=d.regions[k];$('rect').hidden=!box;
 if(!box)return;
 ['left','top','width','height'].forEach((x,i)=>$('rect').style[x]=box[i]*100+'%');
 const pane=$('scroller');
 pane.scrollTop=(box[1]+box[3]/2)*$('paper').offsetHeight-pane.clientHeight/2;
}
function snippet(d,k,parent){
 const area=d.regions[k];if(!area)return;
 const pic=$('picture'),img=node('canvas','','snippet');
 img.setAttribute('aria-label',fieldsOf(d)[k]+' 판독 부위');
 parent.append(img);
 const paint=()=>{
  if(!img.isConnected||active!==d.id||!pic.naturalWidth)return;
  const [l,t,w,h]=area,W=pic.naturalWidth,H=pic.naturalHeight;
  const x=Math.max(0,l*W-4),y=Math.max(0,t*H-4);
  const width=Math.min(W-x,w*W+8),height=Math.min(H-y,h*H+8);
  if(width<=0||height<=0)return;
  img.width=Math.ceil(width*2);img.height=Math.ceil(height*2);
  img.getContext('2d').drawImage(pic,x,y,width,height,0,0,img.width,img.height);
 };
 if(pic.complete&&pic.naturalWidth)queueMicrotask(paint);else pic.addEventListener('load',paint,{once:true});
}
function candidate(d,k,inp,group){
 const hint=d.evidence?.[k];if(!hint||!hint.pattern)return;
 const suggestions=hint.low.map(i=>{
  const c=hint.candidates[i-1];return i+'번째 '+(c.digit?c.digit+' ('+c.score.toFixed(3)+')':'불명확');
 });
 const wrap=node('div','','hintRow');
 const button=btn(hint.pattern+' 대조',()=>{
  inp.value=hint.pattern;
  inp.oninput();inp.focus();
  const pos=inp.value.indexOf('?');
  if(pos>=0)inp.setSelectionRange(pos,pos+1);else inp.select();
 },'useHint');
 button.setAttribute('aria-label',fieldsOf(d)[k]+' 손글씨 대조');
 wrap.append(button,node('small',suggestions.join(' · ')||(hint.check===false?'검증 숫자 불일치':'원본과 확인')));
 group.append(wrap);
}

function detail(d){
 const ready=d.status==='ready',review=d.status==='review';
 const invoice=d.kind==='invoice',editable=review&&!d.blocked;
 $('receipt').textContent=invoice?'세금계산서 · '+dateText(d.values.date):'영수증 · '+d.category;
 $('proofTitle').textContent=kinds[d.kind]+' 대조';
 $('proofHint').textContent=invoice?'칸을 선택하면 문서에서 읽은 위치가 표시됩니다. 종이 원본과 함께 대조하세요.':'항목을 선택하면 원본에서 해당 위치를 표시합니다. 과세합과 면세합을 구분해 주세요.';
 $('verification').textContent=invoice?'두 등록번호, 작성일, 공급가액과 세액을 원본과 대조했습니다. 업무용 증빙과 공급자 요건을 확인했고, 홈택스에 미반영되어 직접 입력합니다.':'원본의 세 항목, 업무용 증빙과 공급자 요건, 홈택스 미반영을 확인했습니다. 이 금액을 직접 입력합니다.';
 $('badge').textContent=d.verified?'직접 확인':d.label;
 $('badge').className='pill '+d.status;
 const why=$('why');
 why.replaceChildren(node('p',d.payment+' · '+d.reason));
 if(d.issues.length)why.append(node('p',d.issues.join(' · '),'warn'));
 const twin=rows.find(x=>x.id===d.duplicate);
 if(twin)why.append(btn('기존 전표 사진 보기 · '+labels[twin.status],()=>{
  showPhoto($('big'),'photo/'+work+'/'+twin.id);$('large').showModal();
 }));
 $('picture').onload=()=>{if(active===d.id)outline(d,'business')};
 showPhoto($('picture'),'photo/'+work+'/'+d.id);$('rect').hidden=true;$('scroller').scrollTop=0;
 $('zoom').onclick=()=>{$('big').src=$('picture').src;$('large').showModal()};
 $('fields').replaceChildren();
 $('verify').checked=$('distinct').checked=false;
 $('distinctLabel').hidden=!twin;$('checkarea').hidden=!editable;
 for(const [key,name] of Object.entries(fieldsOf(d))){
  const group=node('div','','field'),label=node('label',name),line=node('div','','row');
  const inp=document.createElement('input');inp.id='v_'+key;label.htmlFor=inp.id;
  const id=key==='business'||key==='buyer';
  inp.type='text';inp.inputMode='numeric';inp.autocomplete='off';inp.readOnly=!editable;
  inp.value=editable?d.values[key]:id?business(d.values[key]):key==='date'?dateText(d.values[key]):amount(d.values[key]);
  inp.maxLength=id?12:key==='date'?10:17;
  inp.placeholder=id?'숫자 10자리':key==='date'?'연월일 8자리':'원 단위';
  inp.oninput=()=>{$('verify').checked=false;$('distinct').checked=false};
  inp.onfocus=()=>outline(d,key);
  line.append(inp);group.append(label);
  if(invoice){
   if(d.methods[key])label.append(node('small',d.methods[key],'method'));
   if(review)snippet(d,key,group);
  }else if(key==='supply'||key==='vat'){
   if(key==='supply')group.append(node('small','과세합·과세물품가액 등 과세분만 대조하세요. 면세합은 포함하지 않습니다.','taxHelp'));
   snippet(d,key,group);
  }
  group.append(line);
  if(invoice&&editable)candidate(d,key,inp,group);
  if(!invoice&&editable&&d.columnHints?.[key]&&!d.values[key]){
   const found=d.columnHints[key],wrap=node('div','','hintRow');
   const text=id?business(found):amount(found)+'원';
   const use=btn(text+' 대조',()=>{
    if(inp.value.trim()&&inp.value!==found){
     inp.focus();say('직접 입력한 값을 유지했어요. 후보를 쓰려면 먼저 칸을 비워 주세요.');return;
    }
    inp.value=found;inp.oninput();inp.focus();inp.select();
   },'useHint');
   use.setAttribute('aria-label',name+' 후보 '+text+' 대조');
   const guide=d.movieHints?.includes(key)?'여러 컷에서 일치 · 원본 확인':
      (id?'항목명 없는 번호 · 공급자 번호인지 확인':'제목 아래 금액 · 원본 확인');
   wrap.append(use,node('small',guide));group.append(wrap);
  }
  if(ready){
   const b=btn('복사',()=>{outline(d,key);copy(d,key,b,inp)},'copy');
   b.setAttribute('aria-label',name+' 복사');line.append(b);
    if(settings.practice){
     const paste=document.createElement('input');
     paste.autocomplete='off';paste.inputMode='numeric';
     paste.placeholder='붙여넣기 연습  Ctrl+V';
     paste.setAttribute('aria-label',name+' 붙여넣기 연습');
     const feedback=node('small','연습 칸은 저장되지 않습니다.');
     paste.oninput=()=>{
      const ok=paste.value===d.values[key];
      feedback.textContent=!paste.value?'연습 칸은 저장되지 않습니다.':ok?'✓ 복사한 숫자가 일치합니다.':'원본 숫자와 다릅니다.';
      feedback.style.color=ok?'#00694f':'#8a3c22';
     };
     group.append(paste,feedback);
    }
  }
  $('fields').append(group);
 }
 const actions=$('actions');actions.replaceChildren();
 const action=(text,op,cls='')=>actions.append(btn(text,()=>edit(d,op),cls));
 if(ready){action('입력 완료 →','done','primary');action('다시 확인','recheck')}
 if(editable&&invoice)action('수정 내용 저장','draft');
 if(editable)action('확인 후 우선 입력으로','check','primary');
 if(d.status==='done')action('완료 취소','undo');
 if(d.status==='skip')action('확인 필요로 복원','restore');
 if(ready||review)action('입력 제외','exclude','plain');
 $('tip').textContent={
  ready:'세 항목을 원본과 대조하세요. 복사만으로 완료 처리되지 않습니다.',
  review:'틀린 숫자를 고친 뒤 확인하세요. 이미 반영된 거래는 입력 제외를 누르세요.',
  done:'이 작업대에서 완료로 표시한 전표입니다. 홈택스 저장 결과와 연동되지 않습니다.',
  skip:'제외 내역은 PC 메모리에 20분간 최대 80장까지 보관합니다. 종료하면 사라집니다.'
 }[d.status];
 if(invoice&&ready)$('tip').textContent='복사한 숫자는 구분 기호가 없습니다. 완료 표시는 PC에만 남습니다.';
 if(d.blocked&&review)$('tip').textContent='별도 검토 대상입니다. 이 화면에서는 우선 입력으로 보내지 않습니다.';
 if(invoice&&editable)$('tip').textContent='수정 내용 저장은 확인 필요 목록에 남깁니다. 손글씨의 물음표를 원본과 대조해 입력하세요.';
 $('editNote').textContent='';
}
async function edit(d,op){
 if(editing||active!==d.id)return;
 const data={work,id:d.id,version:d.version,op};
 if(op==='check'||op==='draft'){
  data.values=Object.fromEntries(Object.keys(fieldsOf(d)).map(k=>[k,$('v_'+k).value]));
  data.confirm=$('verify').checked;data.distinct=$('distinct').checked;
 }
 editing=true;
 try{
  const index=filtered().filter(x=>x.status===tab).findIndex(x=>x.id===d.id);
  await post('edit',data);
  if(work!==data.work)return;
  const dest={restore:'review',draft:'review',recheck:'review',undo:'ready',check:'ready',exclude:'skip',done:'done'}[op];
  if(active===d.id){
   if(op==='done'||op==='exclude'){
    const siblings=filtered().filter(x=>x.status===tab&&x.id!==d.id);
    active=siblings[Math.min(index,siblings.length-1)]?.id||'';
   }else{tab=dest;active=d.id;$('search').value=''}
  }
  await refresh(true);
  if(op==='draft'){
   const msg=settings.demo?'시연용 작업에 수정했습니다. 종료하면 사라집니다.':'수정 내용을 이 PC에 저장했습니다. 확인 필요 목록에 남아 있습니다.';
   if(active===d.id)$('editNote').textContent=msg;
   say(msg);return;
  }
  say(labels[dest]+' 목록으로 옮겼습니다.'+(op==='exclude'?' 20분 이내에 임시 제외에서 복원할 수 있습니다.':''));
 }catch(e){if(e.message.includes('같은 공급자'))$('distinctLabel').hidden=false;if(active===d.id)$('editNote').textContent=e.message;fail(e)}
 finally{editing=false}
}
async function refresh(force=false){
 if(!work)return;
 const req=++loading,prev=rows;
 const res=await post('rows',{work});
 if(loading!==req)return;
 connection=TaxLensWeb.interrupted()?0:res.seconds;
 if(TaxLensWeb.active()&&!res.internet)TaxLensWeb.cleanup();
 $('profile').textContent=explain(profile())+(connection?'  ·  촬영 연결 중 '+Math.ceil(connection/60)+'분 남음':'')+(res.scanning?'  ·  판독 중':'');
 $('stop').disabled=!connection&&!TaxLensWeb.interrupted();
 if(!connection)$('code').hidden=true;
 rows=res.rows;
 if(force||rows.length!==prev.length||rows.some((d,i)=>d.id!==prev[i].id||d.version!==prev[i].version)){
  if(!force&&!importing&&rows.length>prev.length){
   const fresh=rows.filter(d=>!prev.some(p=>p.id===d.id));
   say('새 증빙을 받았습니다. '+fresh.map(d=>kinds[d.kind]+' · '+labels[d.status]).join(' / '));
  }
  draw();
 }
}
async function choose(id){
 if(work&&id!==work){await post('disconnect');TaxLensWeb.cleanup();$('code').hidden=true}
 work=id;active=shown='';rows=[];tab='ready';kind='all';$('search').value='';
 $('work').replaceChildren(...settings.works.map(w=>new Option(w.name+' · '+w.period,w.id)));
 $('work').value=id;
 for(const k of ['upload','connect','work','openLive'])$(k).disabled=!work;
 $('welcome').hidden=!!work;$('desk').hidden=!work;

 if(!work){say('첫 작업을 만들면 사진을 받을 수 있습니다.');return}
 say(settings.cloud?'사진과 영상 장면은 서버에서 판독합니다. 작업 종료 시 기록이 사라지니 필요한 자료는 먼저 엑셀로 저장하세요.':settings.demo?'시연용 작업은 종료하면 사라집니다. 직접 받은 증빙은 원문과 대조하세요.':
     '직접 입력이 필요한 거래만 우선 입력으로 모으세요. 불확실한 전표는 확인 필요에서 검토하세요.');
 await refresh(true);
 if(!rows.some(d=>d.status==='ready')&&rows.some(d=>d.status==='review'))goTab('review');
}
$('new').onclick=$('first').onclick=()=>{$('createForm').reset();$('createError').textContent='';$('creation').showModal()};
$('createForm').onsubmit=async e=>{
 e.preventDefault();
 try{
  const w=await post('add',Object.fromEntries(['name','period','industry','tax'].map(k=>[k,$(k).value])));
  settings.works.unshift(w);$('creation').close();await choose(w.id);
 }catch(e){$('createError').textContent=e.message}
};
$('work').onchange=()=>choose($('work').value).catch(fail);
$('search').oninput=draw;
$('refresh').onclick=()=>refresh(true).catch(fail);
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close());
$('large').onclose=()=>clearPhoto($('big'));
let liveWork='';
async function liveSend(op,bytes){
 const r=await deskFetch('upload/'+liveWork+'/'+op,{
  method:'POST',headers:{'X-TaxLens':'1','Content-Type':op==='clip'?'application/octet-stream':'image/jpeg'},body:bytes
 });
 if(!r.ok)throw Error('scan');
 return await r.json();
}
const enqueueLive=TaxLensLive.queue(bytes=>liveSend(bytes instanceof Blob?'clip':'snap',bytes),(id,result)=>{
 deskLive.settle(id,result);
 refresh().catch(fail);
});
const deskLive=TaxLensLive.create($('liveDialog'),
 (op,bytes,id)=>op==='snap'?enqueueLive(id,bytes):liveSend(op,bytes),
 busy=>{$('closeLive').disabled=busy;$('trialVideo').disabled=busy},{fileBatch:true});
$('trialVideo').onclick=async()=>{
 if(!settings.practice||deskLive.busy())return;
 $('trialVideo').disabled=true;
 try{
  const res=await deskFetch('practice.mp4');
  if(!res.ok)throw Error('practice');
  const blob=await res.blob();
  if($('liveDialog').open&&!deskLive.busy()){
   const dt=new DataTransfer();
   dt.items.add(new File([blob],'TaxLens_practice.mp4',{type:'video/mp4'}));
   $('lvFile').files=dt.files;
   $('lvFile').dispatchEvent(new Event('change'));
  }
 }catch{
  $('lvGuide').textContent='연습 영상이 없습니다. 동영상 선택에서 파일을 골라 주세요.';
 }finally{$('trialVideo').disabled=deskLive.busy()}
};
$('openLive').onclick=()=>{
 liveWork=work;deskLive.clear();
 $('trialVideo').hidden=!settings.practice;
 $('liveDialog').querySelector('.where').textContent=describe(profile());
 $('lvPrivacy').textContent=settings.cloud?'영상의 축소 화면과 영수증별 최대 3컷을 Streamlit 서버로 보내요. 영상 파일과 음성은 보내지 않아요. 민감한 정보는 가려 주세요.':'동영상은 이 PC에서만 처리해요. 한 장당 2~3컷을 비교하고 대표 사진 한 컷을 남겨요. 잘린 부분과 후보는 원본에서 확인하세요.';
 $('liveDialog').showModal();
};
$('liveDialog').oncancel=e=>{if(deskLive.busy()){e.preventDefault();deskLive.stop()}};
$('liveDialog').onclose=async()=>{
 deskLive.stop();
 if(work===liveWork){await refresh();if(rows.some(x=>x.status==='review'))goTab('review')}
};
function summaryOf(result){
 const state={...labels,duplicate:'중복 사진',retry:'재촬영',separate:'별도 확인'};
 const counts=Object.entries(state).map(([key,title])=>{
  const n=result.filter(d=>d.status===key).length;
  return n?title+' '+n+'건':'';
 }).filter(Boolean);
 const messages=new Set(result.filter(d=>['retry','separate'].includes(d.status)).map(d=>d.reason));
 return [...counts,...messages].join(' · ');
}
function openFresh(before){
 const fresh=rows.filter(d=>!before.has(d.id));
 if(!fresh.length)return;
 const d=fresh.find(x=>x.kind==='invoice')||fresh[0];
 kind=fresh.every(x=>x.kind===d.kind)?d.kind:'all';goTab(d.status,d.id);
}
$('upload').onclick=()=>{
 $('attest').checked=false;$('files').value='';$('selection').textContent='JPG · PNG · WebP · BMP, 장당 최대 16MB';
 $('progress').textContent='';$('go').disabled=true;
 $('importer').querySelector('.where').textContent=describe(profile());$('importer').showModal();
};
$('files').onchange=()=>{$('selection').textContent=$('files').files.length+'장 선택';$('go').disabled=!$('files').files.length};
$('importer').oncancel=e=>{if(importing)e.preventDefault()};
$('go').onclick=async()=>{
 const files=Array.from($('files').files),res=[],errors=[],attested=$('attest').checked;
 const before=new Set(rows.map(d=>d.id));
 if(!files.length||importing)return;
 importing=true;for(const k of ['go','importClose','files','attest'])$(k).disabled=true;
 try{
  for(const [i,f] of files.entries()){
   $('progress').textContent=(i+1)+' / '+files.length+'장 판독 중입니다. 첫 판독은 시간이 더 걸립니다.';
   try{
    if(f.size>16777216)throw Error('16MB 이하로 선택하세요.');
    res.push(...await post('upload/'+work+'/'+Number(attested),f));
   }catch(e){errors.push((i+1)+'번 '+e.message)}
  }
  await refresh(true);
  openFresh(before);
  const summary=summaryOf(res);
  say(summary+(errors.length?' · 실패 '+errors.length+'장':''),!!errors.length);
  if(!errors.length)$('importer').close();
  else $('progress').textContent=summary+' / '+errors.join(' · ');
 }catch(e){$('progress').textContent=e.message}
 finally{importing=false;for(const k of ['go','importClose','files','attest'])$(k).disabled=false}
};
$('connect').onclick=async()=>{
 try{
  const x=await post('init');
  const list=Object.fromEntries(Object.entries(x.adapters).map(([k,v])=>[k,v+' · '+k]));
  const none=!Object.keys(list).length;
  $('pairing').querySelector('.where').textContent=describe(profile());
  $('pair').hidden=$('interfaces').hidden=$('pair').disabled=none;options($('address'),list);
  $('help').textContent=none?'같은 사설망으로 연결할 주소가 없어요. 위의 인터넷 연결이나 아래의 PC 촬영 화면을 이용하세요.':'기본 연결은 HTTP로 촬영 페이지를 전달합니다. 신뢰하는 개인 네트워크에서만 사용하세요.';
  $('pairNote').textContent=connection?'새 연결을 열면 이전 촬영 화면은 연결이 끊깁니다.':'';
  if(TaxLensWeb.active())$('pairNote').textContent='현재 작업으로만 연결돼 있어요. 닫기를 눌러도 연결은 유지돼요.';
  if(TaxLensWeb.interrupted())$('pairNote').textContent='기존 전표는 유지돼요. 새 QR을 읽고 다시 연결하세요.';
  $('pairing').showModal();
 }catch(e){fail(e)}
};
async function link(simulate){
 const popup=simulate?window.open('','_blank'):null;
 if(popup)popup.opener=null;
 $('simulate').disabled=$('pair').disabled=true;
 try{
  const x=await post('connect',{work,host:simulate?'127.0.0.1':$('address').value});
  $('code').hidden=simulate;
  $('pairNote').textContent='15분 동안 전송할 수 있습니다. 새 연결을 만들면 이전 연결은 종료됩니다.';
  if(simulate){
   if(popup){popup.location.replace(x.preview);$('pairing').close()}
   else{
    const a=node('a','촬영 화면 열기');a.href=x.preview;a.target='_blank';a.rel='noreferrer';
    $('pairNote').replaceChildren(a);
   }
  }else $('qr').src=x.code;
  await refresh();
 }catch(e){if(popup)popup.close();$('pairNote').textContent=e.message}
 finally{$('simulate').disabled=false;$('pair').disabled=$('interfaces').hidden}
}
$('internet').onclick=async()=>{
 if(!window.RTCPeerConnection||!crypto.subtle){$('pairNote').textContent='이 브라우저에서 직접 연결을 지원하지 않아요.';return}
 for(const k of ['internet','simulate','pair','stop'])$(k).disabled=true;
 try{
  const w=work,x=await post('internet',{work});
  if(work!==w)return;
  $('pairNote').textContent='작업대 탭을 열어 두세요. 닫기를 눌러도 연결은 유지돼요.';
  await TaxLensWeb.start(x,say);await refresh();
 }catch(e){$('pairNote').textContent=e.message}
 finally{$('internet').disabled=$('simulate').disabled=false;$('pair').disabled=$('interfaces').hidden;$('stop').disabled=!connection}
};
$('webRetry').onclick=()=>{if(!$('internet').disabled)$('internet').click()};
$('pair').onclick=()=>link(false);$('simulate').onclick=()=>link(true);
$('stop').onclick=async()=>{
 try{await post('disconnect');TaxLensWeb.cleanup();$('code').hidden=true;$('pairNote').textContent='촬영 연결을 종료했습니다.';await refresh()}
 catch(e){$('pairNote').textContent=e.message}
};
$('quit').onclick=async()=>{
 if(!window.confirm('촬영 연결과 작업대를 종료할까요? '+(settings.demo?'시연 기록은 모두 사라집니다.':'임시 제외 내역은 사라집니다.')))return;
 try{
  await post('quit');TaxLensWeb.cleanup();clearInterval(timer);document.body.replaceChildren(node('main',session?'작업대를 종료했습니다. 새 작업은 페이지를 새로고침해 주세요.':'작업대를 종료했습니다. 이 창을 닫아 주세요.'));
 }catch(e){fail(e)}
};
(async()=>{
 settings=await post('init');
 if(settings.cloud){
  $('lanOnly').hidden=$('simulate').hidden=true;
  $('cloudPhone').hidden=$('cloudPhotos').hidden=false;
  $('liveTitle').textContent='동영상 · 카메라 판독';
  $('upload').textContent='사진 가져오기';
  $('webHint').textContent='사진은 Streamlit에서 판독합니다. 작업 종료 전에 결과를 저장하세요.';
 }
 $('mode').textContent=(settings.cloud?'클라우드 · 임시 보관':settings.demo?'시연용 · 저장 안 함':'이 PC에 저장')+' · '+(settings.detector==='yolo26n'?'YOLO26n':'YOLO11n');
 options($('industry'),settings.options.industries);options($('tax'),settings.options.taxes);
 await choose(settings.works[0]?.id||'');
 // The slide opens the chooser. Scanning still needs the presenter's click.
 if(settings.demo && settings.practice && work && autoScan){
  history.replaceState(null, '', location.pathname);
  $('openLive').click();
 }
 timer=setInterval(()=>{if(!editing&&!importing&&work)refresh().catch(fail)},2500);
})().catch(fail);
