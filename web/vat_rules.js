// Conservative screening of Korean purchase slips. No tax-rate or total inference.
const VatRules=(()=>{
 const industries={
   '':'업종 선택',food:'음식점·카페',trade:'도소매업',factory:'제조업',build:'건설업',
   desk:'IT·전문서비스',transport:'운수업',cars:'자동차 판매업',rental:'자동차 임대업',
   drive:'운전학원업',guard:'기계경비업',other:'그 밖의 업종'
 };
 const taxTypes={'':'과세유형 선택',regular:'일반과세',simple:'간이과세',exempt:'면세사업만',both:'과세·면세 겸영'};
 const goods={
   '':'구매 항목 선택',food:'식품·식재료',meal:'외식·카페',office:'사무용품·비품',
   material:'원자재·부품',product:'상품·판매 물품',store:'소매점 (품목 미확인)',
   household:'생활·위생용품',equipment:'포장재·공구',assorted:'여러 종류의 품목',
   vehicle:'차량 구입·임차·유지·주유',stay:'숙박비',restricted:'승차권·입장권·미용 등',
   mixed:'개인용·사업용 등 혼합',other:'그 밖의 지출'
 };
 const proofTypes={
   '':'공급자·증빙 미확인',card:'적격 공급자 · 카드전표 · 부가세 별도',
   cash:'적격 공급자 · 지출증빙용 현금영수증 · 부가세 별도',
   excluded:'이 전표의 공급자가 공제 제외 대상임을 확인',
   simple:'간이영수증·거래명세표만 있음',invoice:'세금계산서 별도 수취',
   mixed:'과세·면세 또는 공급자 구분 불명확'
 };
 const cars={'':'차종·용도 확인 필요',ordinary:'개소세 대상 · 일반 업무용',direct:'개소세 대상 · 해당 업종의 직접 영업용',
             outside:'개소세 대상 아님 · 사업 전용'};
 const tradeCars={transport:'운송 영업에 직접 쓰는 차량',cars:'판매용 자동차',rental:'고객에게 임대하는 차량',
                  drive:'운전 교육에 직접 쓰는 차량',guard:'법정 기계경비 출동차량'};
 const core={
   food:{food:'메뉴 재료',trade:'재판매할 식품',factory:'식품 제조 원료'},
   product:{trade:'재판매할 상품'},
   material:{factory:'제품 제조용 자재',build:'공사 현장 자재',trade:'재판매할 자재'},
   office:{trade:'재판매할 사무용품',desk:'업무용 사무기기·소모품'}
 };
 function purposes(industry,category){
   const uses={'':'사용 목적 선택'};
   const specific=core[category]?.[industry];
   if(specific)uses.core=specific;
   if(category==='vehicle')uses.vehicle='사업용 차량 지출';
   if(category==='office'&&!uses.core)uses.office='사업장 사무용품';
   if(category==='office'&&industry==='trade')uses.office='매장 자체 사용';
   if(['food','meal'].includes(category))uses.staff='직원 공통 식사·간식';
   if(category==='stay')uses.trip='업무 출장 숙박';
   if(category==='meal')uses.solo='대표자 본인 식사';
   return Object.assign(uses,{work:'그 밖의 업무 목적',private:'개인·가족용',client:'거래처 접대·기업업무추진비',
      exempt:'면세사업 전용',shared:'과세·면세 공통 사용',part:'업무·개인 혼용 또는 일부만 업무용'});
 }
 const statuses={likely:'조건부 후보',review:'추가 확인',exempt:'면세 추정',no:'불공제 사유',zero:'표시세액 0원',possible:'공제 후보'};
 const payments={card:'카드 결제 표기',cash:'현금 결제 표기',expense:'지출증빙 문구',consumer:'소득공제용 문구',mixed:'결제 표기 혼재','':'결제수단 미확인'};
 // A suggestion is never written into purpose, proof, car or the original verification fields.
 function screen(data){
   const {industry,tax,category,purpose,proof,car,signals={},supply,vat,warning,block}=data;
   const {payment='',reversal,exemptText}=signals;
   const manual=!!(purpose||proof||car||data.editedCategory);
   const use=purposes(industry,category);
   const auto=(state,reason,basis='',suggestion='')=>({state,label:statuses[state],reason,basis,suggestion});
   const ask=(reason,basis='',suggestion='')=>auto('review',reason,basis,suggestion);
   function run(){
     if(block)return ask(block);
     if(reversal)return ask('취소·반품 문구가 있습니다. 원거래와 대조하세요.');
     if(!industry||!Object.hasOwn(industries,industry)||!tax||!Object.hasOwn(taxTypes,tax))
       return ask('위에서 신고자 업종과 과세유형을 선택하면 모든 영수증을 자동 분류합니다.');
     if(tax==='exempt'||purpose==='private'||purpose==='client'||purpose==='exempt'||proof==='excluded'||car==='ordinary')return decide(data);
     if(warning&&!data.ready)return ask(warning);
     if(signals.exemptOnly&&(vat??'')===''&&(supply??'')===''&&!manual)
       return auto('exempt','면세액과 결제 합계가 같고 과세 항목을 찾지 못했습니다. 공급가액과 부가세는 비워 뒀습니다. 원본의 면세 표시를 확인하세요.');
     if(!vat&&vat!==0&&exemptText)return ask('면세 표기가 있고 부가세가 비어 있습니다. 면세만 있는지 확인하세요. 빈칸을 0원으로 바꾸지 않습니다.','법 제42조');
     if(!/^\d{1,13}$/.test(vat??'')||Number(vat)===0||!/^\d{1,13}$/.test(supply??'')||Number(supply)===0||
         tax==='simple'||purpose||proof||car||category==='mixed'||category==='restricted')return decide(data);
     if(tax==='both')return ask('과세사업 전용인지, 과세·면세 공통 지출인지 구분이 필요합니다.','법 제40조');
     if(payment==='consumer'||payment==='mixed')return ask('사업용 지출증빙 여부와 전표 종류가 불분명합니다. 결제 내역을 확인하세요.','법 제46조 제3항');
     if(category==='vehicle'){
       const special=tradeCars[industry];
       return ask(special?industries[industry]+' 지출입니다. '+special+'인지와 차종을 확인하세요.':
         '차종과 운행 목적을 알 수 없습니다. 개별소비세 대상 차량의 일반 업무용 유지비는 불공제 사유가 됩니다.',
         '법 제39조 제1항 제5호·시행령 제19·78조',special||'');
     }
     if(category==='store')return ask('소매점 상호만 읽었습니다. 실제 구입 품목에 따라 결과가 달라집니다.');
     if(category==='assorted')return ask('서로 다른 종류의 품목이 있습니다. 각 품목의 용도를 확인하고 사업용으로 쓴 부분을 구분하세요.');
     if(category==='household'||category==='equipment')return ask(goods[category]+' 구매 내역입니다. 사업장에서 썼는지 개인용인지 확인하세요.');
     if(category==='meal')return ask('외식비는 직원 공통 식사, 개인 식사, 거래처 접대에 따라 판단이 달라집니다.','법 제38·39조');
     if(category==='stay')return ask('출장 숙박인지 개인 숙박인지 확인이 필요합니다.','법 제38·39조');
     if(category==='food'&&industry==='factory')return ask('식품 제조용 원료인지 일반 식비인지 확인이 필요합니다.','법 제38·39조');
     const suggestion=use.core||(category==='office'?'사업장 사무용품':'');
     if(!suggestion){
       return ask(category==='food'?industries[industry]+'의 식품 구입입니다. 직원 공동 간식과 개인용을 구분할 정보가 없습니다.':
         '품목과 사업의 관련성을 추정할 단서가 부족합니다. 구입한 물품을 확인하세요.','법 제38·39조');
     }
     const basis='법 제38·39·46조';
     if(payment==='cash')return ask(suggestion+' 용도로 추정됩니다. 현금 결제만 표기되어 지출증빙용 현금영수증이 필요합니다.',basis,suggestion);
     return auto('likely',industries[industry]+'에서 '+suggestion+' 용도로 썼을 가능성이 있습니다. 과세사업에 사용한 부분만 적격 증빙이 있을 때 공제 검토 대상입니다.',basis,suggestion);
   }
   let outcome=run();
   const supplier=data.supplier;
   if(supplier?.risk&&['likely','possible'].includes(outcome.state)){
     outcome=ask(supplier.risk,'법 제46조 제3항·시행령 제88조',outcome.suggestion);
   }
   return {...outcome,manual,paymentLabel:payments[payment]||payments['']};
 }
 function decide({industry,tax,category,purpose,proof,car,supply,vat,block='',ready=true}){
   const result=(state,reason,basis='')=>({state,label:statuses[state],reason,basis});
   const ask=(s,b)=>result('review',s,b), no=(s,b)=>result('no',s,b);
   const uses=purposes(industry,category);
   if(block)return ask(block);
   if(purpose==='private')return no('개인·가족용 지출은 사업과 직접 관련이 없습니다.','법 제39조 제1항 제4호');
   if(purpose==='client')return no('거래처 접대 등 기업업무추진비로 입력했습니다.','법 제39조 제1항 제6호');
   if(tax==='exempt'||purpose==='exempt')return no('면세사업에만 사용한 매입입니다.','법 제39조 제1항 제7호');
   if(proof==='excluded')return no('공급자가 제외 대상이라고 확인한 전표입니다. 다른 증빙은 따로 검토하세요.','법 제46조 제3항·시행령 제88조');
   if(category==='vehicle'&&car==='ordinary')return no('개별소비세 대상 자동차의 일반 업무용 구입·임차·유지비로 입력했습니다.','법 제39조 제1항 제5호');
   if(!/^\d{1,13}$/.test(vat??''))return ask('부가세가 없거나 불명확합니다. 빈칸을 0원으로 처리하지 않습니다.');
   if(Number(vat)===0)return result('zero','이 전표에 표시된 부가세가 0원입니다. 면세 농산물 등 의제매입 특례는 별도 확인하세요.','법 제42조');
   if(!/^\d{1,13}$/.test(supply??'')||Number(supply)===0)return ask('공급가액을 원본에서 확인하세요. 합계로 역산하지 않습니다.');
   if(!industry||!industries[industry]||!tax||!taxTypes[tax])return ask('영수증을 제출한 사업자의 업종과 과세유형을 선택하세요.');
   if(tax==='simple')return ask('간이과세자는 공제 계산 방식이 달라 따로 검토해야 합니다.','법 제63조');
   if(purpose==='shared')return ask('과세와 면세에 공통으로 썼다면 실제 귀속과 안분 기준을 확인하세요.','법 제40조');
   if(category==='mixed'||purpose==='part')return ask('개인용과 사업용 등 사용처별로 분리한 뒤 사업 관련 부분만 검토하세요.','법 제38·39조');
   if(category==='assorted')return ask('여러 종류의 품목을 한꺼번에 분류할 수 없습니다. 품목별 사용처를 먼저 확인하세요.');
   if(!category||!goods[category]||category==='store')return ask('상호만으로 용도를 알기 어렵습니다. 실제 구매 항목을 선택하세요.');
   if(category==='restricted')return ask('승차권·입장권·미용 등은 전표 공제 제외 업종과 예외를 확인하세요.','시행령 제88조 제5항');
   if(!purpose||!Object.hasOwn(uses,purpose))return ask('이 영수증의 과세 품목 전부를 어디에 썼는지 선택하세요.');
   if(category==='vehicle'){
     if(!car||!cars[car])return ask('개별소비세 대상 자동차인지와 실제 운행 목적을 확인하세요.','법 제39조 제1항 제5호');
     if(car==='direct'&&!Object.hasOwn(tradeCars,industry))return ask('선택 업종의 영업용 예외를 자동 판단할 수 없습니다. 법정 업종과 직접 사용 여부를 따로 확인하세요.','시행령 제19·78조');
   }
   if(purpose==='solo')return ask('대표자 개인 식사인지 사업에 직접 필요한 지출인지 확인하세요.','법 제38·39조');
   if(purpose==='work'||category==='other')return ask('선택 업종과 이 지출의 업무 관련성을 보여 주는 내역을 확인하세요.','법 제38·39조');
   if(tax==='both')return ask('겸영사업자는 과세사업 전용인지, 공통 매입으로 안분할지 별도 검토하세요.','법 제40조');
   if(proof==='invoice')return ask('세금계산서로 별도 검토하세요. 같은 거래가 두 번 반영되지 않도록 확인하세요.','법 제38·46조');
   if(!['card','cash'].includes(proof))return ask(industries[industry]+' · '+uses[purpose]+' 용도로 선택했습니다. 공급자 자격과 부가세가 구분된 카드전표 또는 지출증빙용 현금영수증을 확인하세요.','법 제46조 제3항·시행령 제88조');
   if(!ready)return ask('사업자번호와 두 금액을 원본과 대조한 뒤 아래 확인란에 체크하세요.');
   const use=category==='vehicle'&&car==='direct'?tradeCars[industry]:uses[purpose];
   return result('possible',industries[industry]+' · '+use+' 지출로 검토했습니다. 수령명세서 제출과 증빙 보관 요건도 확인하세요.',
      category==='vehicle'?'법 제38·39·46조·시행령 제19·78조':'법 제38·39·46조');
 }
 return {industries,taxTypes,goods,proofTypes,cars,tradeCars,purposes,statuses,decide,screen};
})();
