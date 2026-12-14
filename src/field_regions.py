"""영수증 안의 네 종류 숫자 상자를 찾고 제목 위치에 맞춰 영역을 선택한다."""
from collections import Counter
from PIL import ImageOps
from direct_reader import compact,heading
from identifiers import checksum,money
import re,math
CLASSES=('business','supply','vat','total')
CONF=.25

def iou(a,b):
    w=max(0,min(a[2],b[2])-max(a[0],b[0]))
    h=max(0,min(a[3],b[3])-max(a[1],b[1]))
    size=lambda b:(b[2]-b[0])*(b[3]-b[1])
    return w*h/(size(a)+size(b)-w*h)

def amount(s):
    # Currency prefixes often resemble W or #. Never remove a minus sign.
    s = re.sub(r"\s", "", s)
    return money(re.sub(r"^[Ww#￦₩]", "", s))


def number(s):
    found = set()
    for m in re.finditer(r"(?<!\d)(\d{3})[-–·. ]?(\d\d)[-–·. ]?(\d{5})(?!\d)", s):
        x = "-".join(m.groups())
        if checksum(x):
            found.add(x)
    return next(iter(found)) if len(found)==1 else ""


def recognize(ocr, patch, key, box, *, parse_amount=amount):
    x,y,r,b = box
    w,h = r-x,b-y
    if min(w,h)<4:
        return "",0
    votes = []
    for margin,height in ((.08, .96),(.02,.76),(.13,1.15)):
        dx,dy = round(w*margin), round(h*(height-1)/2)
        cut = patch.crop((max(x-dx,0),max(y-dy,0),min(patch.width,r+dx),min(patch.height,b+dy)))
        cut = ImageOps.expand(cut,3,"white")
        raw = ocr(cut.resize((cut.width*2,cut.height*2)), use_det=False, use_cls=False)
        if raw.txts:
            value = number(raw.txts[0]) if key=="business" else parse_amount(raw.txts[0])
            if value:
                votes.append(value)
        if len(votes)==2 and votes[0]==votes[1]:
            break
    if not votes:
        return "",0
    value, n = Counter(votes).most_common(1)[0]
    return (value,n) if n>1 or len(votes)==1 else ("",0)


def field(s):
    t = compact(s)
    if re.fullmatch(r"(?:공급가액?|과세(?:물품가액|물품|합계|금액)|판매금액|순매출|정가)", t):
        return "supply"
    if re.fullmatch(r"(?:부가세(?:VAT)?|부가가치세|VAT|세액)", t):
        return "vat"
    if re.fullmatch(r"(?:(?:결제|판매|총|매출)?합계(?:금액|카드)?|총합[계제]|결제금액|총결제금액)",t):
        return "total"
    return None

def proposals(net, patch, threshold=CONF, undo=list):
    pred = net.predict(patch, imgsz=800, conf=threshold, iou=.5, verbose=False)[0]
    out = []
    for x,y,u,v,s,c in pred.boxes.data.cpu().tolist():
        box = [round(a) for a in (x,y,u,v)]
        k = pred.names[int(c)]
        assert k in CLASSES
        out.append(dict(key=k, score=s, box=box, original=undo(box)))
    return sorted(out, key=lambda p:-p["score"])


KEYS = ('business','supply','vat')
MODES = ('plain','anchor','guided','backoff','snapped')
BIZ = re.compile(r'(?<!\d)(\d{3})[-·. –]?(\d{2})[-·. –]?(\d{5})(?!\d)')
AMOUNT = re.compile(r'(?<!\d)(?:[₩￦W#]?\s*)?(\d(?:[.,\d ]*\d)?)\s*원?(?!\d)')
HEAD = re.compile(r"사업자(?:등록)?(?:번호)?|등록번호|사업장번호|사업자NO",re.I)


def subbox(line, start, end):
    """Estimate the digit span when OCR joins a label, price or phone to one line."""
    def units(text):
        return sum(1.72 if ord(c)>255 else .55 if not c.isalnum() else 1. for c in text)
    t = line['t']
    l,y,r,b = line['b']
    unit = (r-l)/max(.1,units(t))
    return [max(l,round(l+unit*(units(t[:start])-.38))),y,
            min(r,round(l+unit*(units(t[:end])+.38))),b]


def kind(text):
    key=heading(text) or field(text)
    if key in KEYS:
        return key
    t=re.sub('[^가-힣A-Z]','',compact(text))
    if re.fullmatch(r'(?:부가)?과세[가-힣]{0,3}(?:가액|가맥|금액|합계)|공급가액|과세표준',t):
        return 'supply'
    if re.fullmatch(r'(?:부가(?:가치)?세|VAT)(?:액|포함|포함액)?',t):
        return 'vat'
    if HEAD.fullmatch(t):
        return 'business'


def line_cost(title, digit):
    l,y,r,b=title
    x,t,u,v=digit
    h=max(1,(b-y+v-t)/2)
    dy=((v+t)-(y+b))/(2*h)
    if x>=r-.16*h and abs(dy)<=.82:
        return .83*abs(dy)+.012*(x-r)/h
    if .60<dy<2.15 and min(r,u)>max(l,x):
        return .24+.34*abs(dy-1.2)+.16*abs((l+r-x-u)/(2*h))
    return None


def anchors(lines, size):
    """OCR text is used only to localize a target. No OCR value is copied into the CNN."""
    width,height=size
    candidates={k:[] for k in KEYS}
    titles=[]
    numbers=[]
    for j,line in enumerate(lines):
        text=line['t']
        s=compact(text)
        rect=line['b']
        if min(rect[2]-rect[0],rect[3]-rect[1])<4:
            continue
        if not re.search('승인|구매자|공급받|고객|회원|주문|카드|계좌|전화번호',s):
            for m in BIZ.finditer(text):
                digits=''.join(m.groups())
                punct=bool(re.search(r'\d{3}\D\d{2}\D\d{5}',m.group()))
                labeled=bool(HEAD.search(s))
                if labeled or punct or (rect[1]<height*.4 and checksum(digits)):
                    strength=1.0+.50*labeled+.42*punct+.37*checksum(digits)-.28*(rect[1]/height)
                    candidates['business'].append((strength,subbox(line,*m.span())))
        key=kind(s)
        if key and not re.search(r'[-−–%0-9]',s):
            soft=key=='supply' and s in ('정가','순매출','판매금액')
            titles.append((key,rect,.27 if soft else 0.))
        m=AMOUNT.search(text)
        if not m or re.search(r'[-−–%+]',text) or len(re.sub(r'\D','',m[1]))>12:
            continue
        prefix=text[:m.start()].strip()
        suffix=text[m.end():].strip()
        if not prefix.strip('(:[※* ') and not suffix.strip(')] '):
            numbers.append((subbox(line,*m.span(1)),len(re.sub(r'\D','',m[1]))))
        else:
            tag=kind(prefix)
            if tag and not suffix.strip(')] '):
                candidates[tag].append((1.66,subbox(line,*m.span(1))))
    for tag,rect,pen in titles:
        for box,length in numbers:
            if (tag=='business' and length!=10) or (tag!='business' and length>10):
                continue
            cost=line_cost(rect,box)
            if cost is not None:
                candidates[tag].append((1.45-cost-pen,box))
    return {k:sorted(values,key=lambda kv:-kv[0]) for k,values in candidates.items()}


def unique(chosen):
    """One printed number cannot fill different fields at once."""
    chosen=dict(chosen)
    for j,k in enumerate(KEYS):
        for f in KEYS[j+1:]:
            if k in chosen and f in chosen and iou(chosen[k]['box'],chosen[f]['box'])>.68:
                winner=max((k,f),key=lambda a:chosen[a]['rank'])
                del chosen[f if winner==k else k]
    return chosen


def select(lines, size, ranked):
    labels=anchors(lines,size)
    base={}
    raw={}
    guided={}
    snapped={}
    fallback={}
    for key in KEYS:
        top=next((p for p in ranked if p['key']==key and p['score']>=.25),None)
        if top:
            base[key]=dict(box=top['box'],rank=top['score'],source='top')
        if labels[key]:
            w,a=labels[key][0]
            raw[key]=dict(box=a,rank=w,source='heading')
        matches=[]
        for strength,anchor in labels[key]:
            for p in ranked:
                if key=='business' and p['key']!='business':
                    continue
                if key!='business' and p['key']=='business':
                    continue
                b=p['box']
                overlap=iou(anchor,b)
                if overlap<.30:
                    continue
                # Keep plausible weak boxes only when a matching title supports them.
                agree=p['key']==key
                score=strength+.60*overlap+.30*math.sqrt(p['score'])+.12*agree
                matches.append((score,b,anchor,p))
        if matches:
            score,b,a,p=max(matches,key=lambda x:x[0])
            source='same' if p['key']==key else 'retagged'
            hit=dict(box=b,rank=score,source=source)
            guided[key]=hit
            snapped[key]=dict(hit,box=a)
            fallback[key]=hit
        else:
            if top:
                guided[key]=base[key]
            if key in raw:
                fallback[key]=raw[key]
                snapped[key]=raw[key]
            elif top:
                fallback[key]=snapped[key]=base[key]
    return dict(plain=base,anchor=unique(raw),guided=unique(guided),backoff=unique(fallback),
                snapped=unique(snapped))
