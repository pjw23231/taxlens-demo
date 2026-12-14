"""Optional YOLO26n recording pass. Only fill review suggestions on existing receipts."""
import re
from . import BASE
from .movie import header_number,price_rows,zero_service,compare_views
from .orientation import NUMBER
from .records import values,id_ok
from direct_reader import aligned,compact,parse_number
from vat_hint import receipt_signals

MODEL=BASE/'models/fields_yolo26n.pt'
COLUMNS=('business','supply','vat')
PRICES=('supply','vat')
FORBIDDEN=re.compile('구매자|공급받|회원|고객|주문번호|승인번호|카드번호|단말기|포인트')
SALE=re.compile('[가-힣]매금액|매출금액|순매출')
CANCEL=re.compile('취소전표|승인취소|취소매출|반품전표|환불전표|영수증취소|카드취소')
ID_WARNING='영상에서 서로 다른 번호를 읽었어요. 원본 한 장씩 대조하세요.'


def field_model():
    from ultralytics import YOLO
    net=YOLO(MODEL)
    if list(net.names.values())!=[*COLUMNS,'total']:
        raise ValueError('영수증 숫자 위치 모델의 항목을 확인하세요.')
    return net


def ids(lines):
    return {s for line in lines for m in NUMBER.finditer(line["t"])
            if id_ok(s:=re.sub(r'\D','',m[0]))}


def isolated_footer(views,number):
    """A card terminal's reference can accidentally pass a 10-digit check.

    All views must show the same existing merchant number. An exception for a
    single ID-labelled footer permits only printed price hints. Keep the warning.
    """
    if not id_ok(number) or len(views)<2:
        return None
    foreign=[]
    labelled=False
    for pic,lines in views:
        if number not in ids(lines):
            return None
        for line in lines:
            b=line['b']
            left=[compact(a['t']) for a in lines if a['b'][2]<=b[0]+3 and aligned(a['b'],b)]
            for m in NUMBER.finditer(line['t']):
                digits=re.sub(r'\D','',m[0])
                if not id_ok(digits):
                    continue
                if digits==number:
                    labelled|=any('사업자' in word and not FORBIDDEN.search(word) for word in left)
                    continue
                prefix=compact(line['t'][:m.start()])
                if (b[1]<.65*pic.height or not re.fullmatch(
                        r'(?:[가-힣]{1,5}NO|TID|VAN|MID|POS|REF|TERM|TRX)[:.]',prefix)
                        or re.search('사업|공급|법인|등록|대표|세금|사업장|가맹|고객|구매',prefix)
                        or not any(re.search('ID[:.]',word) for word in left)
                        or any(re.search('사업자|등록번호|공급자|대표',word) for word in left)):
                    return None
                foreign.append(digits)
    return foreign[0] if labelled and len(foreign)==1 else None


def explicit_taxable(lines,hit,price):
    """Recognize a printed taxable row between a zero-exempt row and a VAT row."""
    if hit['source']!='same' or price=='0':
        return False
    b=hit['box']
    h=b[3]-b[1]
    def match(pattern,lo,hi,expected):
        for label in lines:
            box=label['b']
            dy=(box[1]+box[3]-b[1]-b[3])/2
            if (label['score']<.85 or box[2]>b[0] or not lo*h<=dy<=hi*h
                    or not re.fullmatch(pattern,compact(label['t']))):
                continue
            nums=[parse_number(t['t']) for t in lines if t['score']>=.88
                  and abs(t['b'][2]-b[2])<h and aligned(t['b'],box) and parse_number(t['t'])]
            if len(nums)==1 and (nums[0]==expected if expected is not None else nums[0]!='0'):
                return True
        return False
    return (match('면세[가-힣]{0,3}(?:가액|금액)',-1.65,-.45,'0')
            and match('과세[가-힣]{0,3}(?:가액|금액)',-.4,.4,price)
            and match('부가(?:가치)?세(?:액)?',.45,1.65,None))


def sale_heading(ocr,image,labels,digit):
    """Read the left label again. Price digits never come from this retry."""
    from identifiers import strip
    x,y,_,b=digit
    h=b-y
    if not labels or h<8:
        return False
    left=max(0,min(l['b'][0] for l in labels)-round(h*.22))
    right=min(x-2,max(l['b'][2] for l in labels)+round(h*.22))
    if right<=left:
        return False
    words=[compact(strip(ocr,image,left,(y+b)/2+h*dy,right,.37*h)) for dy in (0,-.10,-.15)]
    return (not any(re.search('합계|결제|면세|취소|할인|승인|카드|총액|[-−–]',v) for v in words)
            and sum(bool(SALE.fullmatch(v)) for v in words)>=2)


def card_pair(ocr,image,lines,restore):
    """Narrow retry for a card slip with two consecutive prices and a printed zero below."""
    pair=price_rows(lines,image.width,min_score=.90)
    if not pair or pair[2] not in ('sale','uncertain'):
        return None
    amounts,areas,kind=pair
    if any(len(v)>10 for v in amounts) or int(amounts[0])<=int(amounts[1]):
        return None
    digits=[]
    for value,area in zip(amounts,areas):
        prices=[z for z in lines if z['b'][0]>=image.width*.5 and aligned(z['b'],area)
                and z['score']>=.90 and parse_number(z['t'])]
        if len(prices)!=1 or parse_number(prices[0]['t'])!=value:
            return None
        digits.append(prices[0])
    a,v=[z['b'] for z in digits]
    labels=[z for z in lines if aligned(z['b'],a) and z['b'][2]<=a[0]+3]
    name=compact(''.join(z['t'] for z in labels))
    if re.search('공제|승인|카드|합계|취소|상품|할인|면세|입금|받은|결제|정산|청구|총액|공급받|[-−–]',name):
        return None
    h=v[3]-v[1]
    # A tightly spaced total can also fall inside the search window. Use the
    # nearest following row only. Two possible values on that row veto it.
    distance=lambda l:(sum(l['b'][1::2])-sum(v[1::2]))/2
    next_row=sorted((l for l in lines if abs(l['b'][2]-v[2])<h
                    and .45*h<distance(l)<1.65*h and parse_number(l['t'])),key=distance)
    if (not next_row or next_row[0]['score']<.90 or parse_number(next_row[0]['t'])!='0'
            or len(next_row)>1 and distance(next_row[1])-distance(next_row[0])<.45*h):
        return None
    sale=kind=='sale' or zero_service(lines,pair) or sale_heading(ocr,image,labels,a)
    return dict(amounts=amounts,boxes=[restore(b) for b in areas],
                clear=all(z['score']>=.95 for z in digits),sale=sale)


def same_location(a,size,b,other):
    return max(abs(x/w-y/h) for x,w,y,h in zip(a,size*2,b,other*2))<=.065


def repeated_pair(frames):
    """Unprocessed and normalized OCR of the same pixels have one vote in total."""
    hits=[(i,p) for i,f in enumerate(frames) for p in f['pairs']]
    if (not hits or hits[0][0]!=0 or len({i for i,p in hits})<2 or
            len({p['amounts'] for _,p in hits})!=1 or not any(p['clear'] for _,p in hits)
            or not any(p['sale'] for _,p in hits)):
        return None
    ref=hits[0][1]
    for i,hit in hits:
        if not all(same_location(a,frames[0]['size'],b,frames[i]['size'])
                   for a,b in zip(ref['boxes'],hit['boxes'])):
            return None
    return ref


def read_frame(net,ocr,photo,lines,targets,card):
    from reader import prepare
    from capture import read
    from field_regions import select
    from field_regions import proposals
    from field_regions import recognize
    clean,restore,_=prepare(photo,(0,0,*photo.size))
    text=read(ocr,clean)
    # Select only real YOLO boxes. Keep any separate OCR-only support distinguishable.
    boxes=proposals(net,clean,.001)
    selected=select(text,clean.size,boxes)['guided']
    found={k:[] for k in targets}
    for key,hit in selected.items():
        if key not in found:
            continue
        if key=='business' and any(FORBIDDEN.search(compact(l['t'])) and
                aligned(l['b'],hit['box']) for l in text):
            continue
        val=values({key:recognize(ocr,clean,key,hit['box'])[0]})[key]
        if val and (key!='business' or id_ok(val)):
            found[key].append((val,restore(hit['box']),'yolo_ocr'))
    signals=[receipt_signals(t) for t in (lines,text)]
    revision=any(s.get('reversal') for s in signals) or any(
        CANCEL.fullmatch(compact(l['t'])) for t in (lines,text) for l in t)
    exempt=any(s.get('exemptText') for s in signals)
    pairs=[]
    for pic,view,undo in ((photo,lines,list),(clean,text,restore)):
        if 'business' in found:
            hit=header_number(view,pic.height)
            if hit and id_ok(hit[0]):
                found['business'].append((hit[0],undo(hit[1]),'header_ocr'))
        if card and not revision and not exempt:
            pair=card_pair(ocr,pic,view,undo)
            if pair:
                pairs.append(pair)
    taxable=bool(found.get('supply') and explicit_taxable(text,selected['supply'],found['supply'][0][0]))
    return dict(fields=found,numbers=ids(lines)|ids(text),pairs=pairs,size=photo.size,taxable=taxable,
                reversal=revision,exempt=exempt)


def decide(row,frames,footer=None):
    """Every offer needs a primary-frame highlight. Do not alter values or prior hints."""
    if len(frames)<2 or row.get('kind')!='receipt':
        return {}
    signals=row.get('vatSignals',{})
    if signals.get('reversal') or any(f['reversal'] for f in frames):
        return {}
    old=values(row['values'])
    prior=values(row.get('columnHints',{}))
    known={k:old[k] or prior[k] for k in COLUMNS}
    seen=set().union(*(f['numbers'] for f in frames))
    if known['business']:
        seen.add(known['business'])
    seen.update(val for f in frames for val,_,_ in f['fields'].get('business',[]))
    # Preserve the original warning. Never resolve a competing supplier by majority.
    auxiliary=(footer and footer!=old['business'] and seen=={footer,old['business']}
               and row['flags']==[ID_WARNING] and signals.get('payment')=='card'
               and all(old['business'] in f['numbers'] for f in frames)
               and sum(footer in f['numbers'] for f in frames)==1)
    if len(seen)>1 and not auxiliary:
        return {}
    exempt=signals.get('exemptOnly') or signals.get('exemptText') or any(f['exempt'] for f in frames)
    suggestions={}
    for k in COLUMNS:
        if known[k] or auxiliary:
            continue
        hits=[(i,v,b,m) for i,f in enumerate(frames) for v,b,m in f['fields'].get(k,[])]
        if (not hits or hits[0][0] or len({i for i,*_ in hits})<2
                or len({v for _,v,_,_ in hits})!=1):
            continue
        _,v,b,method=hits[0]
        if k=='business' and not id_ok(v):
            continue
        if k in PRICES and exempt and not (k=='vat' and v=='0'):
            if (k!='supply' or signals.get('exemptOnly') or not frames[0].get('taxable')
                    or sum(bool(f.get('taxable')) for f in frames)<2):
                continue
        if k=='business' and method=='header_ocr':
            if not all(same_location(b,frames[0]['size'],other,frames[i]['size'])
                       for i,_,other,src in hits if src=='header_ocr'):
                continue
        suggestions[k]=(v,b,method)
    if (signals.get('payment')=='card' and not exempt and id_ok(old['business'])
            and not any(known[k] for k in PRICES) and (not row.get('flags') or auxiliary)):
        pair=repeated_pair(frames)
        if pair and all(other==v for k,v in zip(PRICES,pair['amounts']) for f in frames
                        for other,_,_ in f['fields'].get(k,[])):
            for k,v,box in zip(PRICES,pair['amounts'],pair['boxes']):
                suggestions[k]=(v,box,'card_rows')
    return suggestions


def apply_hints(row,frames,footer=None):
    offers=decide(row,frames,footer)
    width,height=frames[0]['size']
    _,_,w,h=row['box']
    for key,(number,box,source) in offers.items():
        row.setdefault('columnHints',{})[key]=number
        row.setdefault('movieHints',[]).append(key)
        row['regions'][key]=[round(v*s) for v,s in zip(box,(w/width,h/height)*2)]
    if any(method=='card_rows' for _,_,method in offers.values()):
        row['flags'].append('판매금액으로 보이는 줄과 부가세 줄을 찾았어요. 판매금액이 과세분 공급가액인지 원본을 확인하세요.')
    return {k:m for k,(_,_,m) in offers.items()}


def review(page,photo,clip,read_lines,models):
    """Run the current desk first. Reuse its OCR lines and distinct captured views."""
    views=[]
    def collect(image):
        lines=read_lines(image)
        views.append((image,lines))
        return lines
    compare_views(page,photo,*clip,collect)
    if len(views)<2:
        return {}
    row=page['rows'][0]
    old=values(row['values'])
    prior=values(row.get('columnHints',{}))
    targets=[k for k in COLUMNS if not old[k] and not prior[k]]
    if not targets or row.get('vatSignals',{}).get('reversal'):
        return {}
    footer=isolated_footer(views,old['business']) if row['flags']==[ID_WARNING] else None
    if ID_WARNING in row['flags'] and not footer:
        return {}
    card=(row.get('vatSignals',{}).get('payment')=='card' and id_ok(old['business'])
          and all(k in targets for k in PRICES) and (not row['flags'] or footer is not None))
    net,ocr=models()
    evidence=[read_frame(net,ocr,pic,lines,targets,card) for pic,lines in views]
    return apply_hints(row,evidence,footer)
