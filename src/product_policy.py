"""Apply the same spatial/price checks to each candidate classifier. No label access."""
import re
from direct_reader import compact
from vat_hint import marker_key,item_price,NOTICE
from product_classifier import HEADS
METHODS=("base",*HEADS,"agree")
BAG=re.compile(r"재사용|소비자봉|종량|종이봉투|에누리|쿠폰|할인|포장봉투|배달[료비]|봉투$")

def iou(a,b):
    w=max(0,min(a[2],b[2])-max(a[0],b[0]))
    h=max(0,min(a[3],b[3])-max(a[1],b[1]))
    return w*h/max(1e-12,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-w*h)

def gate(raw,items):
    rows=sorted([(compact(l["t"]),l["b"]) for l in raw['lines'] if l['score']>=.80],key=lambda p:(p[1][1],p[1][0]))
    exempt,discount=marker_key(rows)
    barriers=[l["b"] for l in raw['lines'] if re.search("[가-힣]{2}",compact(l['t']))]
    for item in items:
        key=item['key']
        if len(key)<2 or item["score"]<.60:
            yield 'ocr'
            continue
        rect=[x*y for x,y in zip(item['b'],raw['orig']*2)]
        overlap,j=max(((iou(rect,b),j) for j,b in enumerate(raw['rawboxes'])),default=(0,None))
        if overlap<.22:
            yield 'align'
            continue
        line=raw["lines"][j]
        s,b=compact(line['t']),line['b']
        if NOTICE.search(s) or BAG.search(s) or BAG.search(key):
            yield 'other'
            continue
        price=item_price(b,rows,barriers)
        if not price:
            yield 'price'
            continue
        marks=set(re.findall("[*#]",re.match(r"^\d{0,3}[*#]*",s)[0]+price[0]))
        if marks&exempt.keys():
            yield 'exempt'
        elif marks-discount.keys():
            yield 'unclear'
        else:
            yield 'use'

def analyze(heads,raw,items):
    records=[]
    for item,why in zip(items,gate(raw,items),strict=True):
        cl=heads.predict(item["key"])
        positives=list(cl.values())
        # A conservative extra experiment, with a non-food or meal signal acting as a veto.
        cl["agree"]=("H" if "H" in positives else "A" if "A" in positives else
                     "F" if positives.count("F")>=2 else "-")
        records.append(dict(**item,gate=why,seen=item["key"] in heads.train,**cl))
    return records

def hint(old,items,method):
    """Only change a hint. All existing amount, ID, warning and industry logic stays intact."""
    if method=="base":return old
    before=(old or {}).get("category","")
    if before in ("vehicle","restricted","stay","assorted"):return old
    groups={r[method] for r in items if r["gate"]=="use"}-{"-"}
    if not groups:return old
    # Treat any disagreement with a specific category as requiring review.
    prior={"food":"F","meal":"A","household":"H","equipment":"H","office":"H","material":"H"}.get(before)
    if prior:groups.add(prior)
    if len(groups)>1:return dict(category="assorted",word="서로 다른 품목 단서")
    if prior:return old
    k=next(iter(groups))
    return dict(category={"F":"food","H":"household","A":"meal"}[k],word={"F":"식품류","H":"비식품류","A":"외식류"}[k])
