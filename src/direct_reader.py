"""Read just the two printed amount labels. No balance, tax-rate or total calculation."""
import re
import unicodedata

FIELDS=("supply","vat")
SUPPLY=re.compile(r"공급가(?:액)?|(?:부가세)?과세(?:합(?:계)?|물품(?:가액|금액)?|금액|가액|표준|품|액)")
VAT=re.compile(r"(?:부가(?:가치)?세(?:액)?|세액)(?:VAT)?|VAT")
DIGIT=re.compile(r"(?:[₩￦Ww#])?([0-9]{1,13}|[0-9]{1,3}(?:[.,][0-9]{3}){1,4})원?")
MINUS="-−–—﹣"

def compact(s):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",s)).upper()

def heading(s):
    if re.search(r"[0-9%]|\bTOTAL\b",s):
        return None
    name=re.sub(r"[^가-힣A-Z]","",compact(s))
    if SUPPLY.fullmatch(name):
        return "supply"
    if VAT.fullmatch(name):
        return "vat"

def parse_number(s):
    m=DIGIT.fullmatch(compact(s))
    if m:
        v=re.sub(r"[,.]","",m[1])
        if len(v)<=13:
            return str(int(v))
    return ""

def aligned(a,b):
    return abs(a[1]+a[3]-b[1]-b[3])<=1.08*min(a[3]-a[1],b[3]-b[1])

def neighboring(a,b):
    """Consecutive rows with aligned left and right column ends."""
    h=max(a[3]-a[1],b[3]-b[1])
    dy=(b[1]+b[3]-a[1]-a[3])/2
    return .5*h<=dy<=1.6*h and abs(a[0]-b[0])<=h and abs(a[2]-b[2])<=h


def conflicting_supply(lines, chosen, vat):
    """Veto an ambiguous amount. Never infer an amount from a total or a tax rate."""
    if not chosen or not vat or chosen=="0" or vat=="0":
        return False
    amounts=[(parse_number(t["t"]),t["b"]) for t in lines]
    candidates=[]
    for t in lines:
        label=re.sub("[^가-힣]","",compact(t["t"]))
        if not (heading(t["t"])=="supply" or re.fullmatch(r"과세[가-힣]{1,3}가액",label)):
            continue
        left=t["b"]
        aligned_prices=[(value,box) for value,box in amounts if value not in ("","0")
                        and box[0]>left[2] and aligned(left,box)]
        if len(aligned_prices)==1:
            candidates.append(aligned_prices[0])
    # Distinct sections may both carry a tax-like label. A competing row just
    # above the recognized VAT makes copying the distant choice unsafe.
    for own,a in candidates:
        if own!=chosen:
            continue
        for other,b in candidates:
            if other==own or abs(a[1]-b[1])<3*max(b[3]-b[1],a[3]-a[1]):
                continue
            if any(value==vat and neighboring(b,box) for value,box in amounts):
                return True
    return False


def decorated_labels(lines):
    # Ignore dashes only on matching, stand-alone supply and VAT labels.
    # A minus in a separate OCR box or on the number still blocks the row.
    boxes={k:[] for k in FIELDS}
    for line in lines:
        s=compact(line["t"])
        if len(s)>2 and s[0] in MINUS and s[0]==s[-1] and not any(c in MINUS for c in s[1:-1]):
            key=heading(s[1:-1])
            if key:
                boxes[key].append(line["b"])
    return {tuple(v) for a in boxes["supply"] for b in boxes["vat"] if neighboring(a,b) for v in (a,b)}


def english_rows(lines):
    """Read printed Net/Tax amounts only for a matching pair of rates."""
    matches=[]
    for key,title in (("supply","NET"),("vat","TAX")):
        labels=[l["b"] for l in lines if compact(l["t"]).rstrip(":")==title]
        if len(labels)!=1:
            return
        a=labels[0]
        right=[l for l in lines if l["b"][0]>a[2] and aligned(a,l["b"])]
        if len(right)!=1:
            return
        m=re.fullmatch(r"(\d{1,2})%([0-9][0-9,.]*)",compact(right[0]["t"]))
        if not m or not parse_number(m[2]):
            return
        b=right[0]["b"]
        matches.append((m[1],key,parse_number(m[2]),[a[0],min(a[1],b[1]),b[2],max(a[3],b[3])],b))
    a,b=matches
    if a[0]==b[0] and (neighboring(a[3],b[3]) or neighboring(b[3],a[3])):
        yield a[1:]
        yield b[1:]


def pairs(lines, *, layout=True):
    """Look left from each price. Stop at any intervening price, not at the end of the paper."""
    decoration=decorated_labels(lines) if layout else set()
    if layout:
        yield from english_rows(lines)
    by_x=sorted(lines,key=lambda row:row["b"][2],reverse=True)
    for line in lines:
        word=compact(line["t"])
        box=line["b"]
        match=re.fullmatch(r"([^0-9%]+?)([0-9][0-9.,]*원?)",word)
        # An OCR line can contain both the label and the amount.
        if match and heading(match[1]) and any(c in word for c in MINUS):
            yield "negative","",box,box
            continue
        if match and heading(match[1]):
            value=parse_number(match[2])
            if value:
                yield heading(match[1]),value,box,box
            continue
        negative=word[:1] in MINUS and bool(word)
        value=parse_number(word[1:] if negative else word)
        if not value:
            continue
        title=""
        for tag in by_x:
            b=tag["b"]
            if tag is line or b[2]>box[0]+4 or not aligned(b,box):
                continue
            part=compact(tag["t"])
            if re.search(r"[0-9%]",part):
                break
            if (part in MINUS or part.endswith(tuple(MINUS))) and tuple(b) not in decoration:
                negative=True
            title=part+title
            if len(title)>22:
                break
            k=heading(title)
            if k:
                yield ("negative" if negative else k),value,[b[0],min(b[1],box[1]),box[2],max(b[3],box[3])],box
                break

def read_pair(lines, predict=None, *, layout=True):
    """Read only explicit printed amounts. The optional title classifier runs on unresolved rows."""
    hits={k:{} for k in FIELDS}
    for field,value,area,digit in pairs(lines,layout=layout):
        if field=="negative":
            return {},["음수 표기 · 원본 확인 후 보류하세요."]
        hits[field][value]=(area,digit)
    result,flags={},[]
    if layout and len(hits["supply"])==1 and len(hits["vat"])>1:
        anchor=next(iter(hits["supply"].values()))[0]
        near={v:p for v,p in hits["vat"].items() if neighboring(anchor,p[0])}
        earlier=[p[0] for v,p in hits["vat"].items() if v not in near]
        if len(near)==1 and all(b[3]<anchor[1]-(anchor[3]-anchor[1]) for b in earlier):
            hits["vat"]=near
            flags.append("부가세가 여러 번 인쇄됐습니다. 공급가액 바로 아래의 금액을 원본과 대조하세요.")
    for k,opts in hits.items():
        if len(opts)==1:
            value,(area,digit)=next(iter(opts.items()))
            result[k]={"value":value,"region":area,"digit":digit,"source":"text"}
        elif len(opts)>1:
            flags.append(("공급가액이" if k=="supply" else "부가세가")+" 여러 개입니다. 원본을 확인하세요.")
    missing=[k for k in FIELDS if not hits[k]]
    if predict and missing:
        entries=predict()
        for k in missing:
            matches=[e for e in entries if e["key"]==k and e["score"]>=.90]
            if len(matches)==1 and not matches[0]["negative"]:
                e=matches[0]
                result[k]=dict(value=e["value"],region=e["box"],digit=e["box"],source="cnn")
    if len(result)==2 and result["supply"]["digit"]==result["vat"]["digit"]:
        return {},["같은 숫자를 두 번 선택해 입력을 보류했습니다."]
    return result,flags
