"""Check printed tax summary rows. Never derive a missing number from a rate or total."""
import re
from direct_reader import aligned, compact, heading, neighboring, parse_number

EXEMPT = re.compile(r"면세(?:합계|물품(?:금액|가액)?|상품(?:금액)?|금액|가액|액|품목|품)?")
TOTAL = re.compile(r"(?:판매|결제|청구|총)?합계(?:금액)?|계|결제대상금액|총결제금액|받을금액|결제금액")


def letters(text):
    return re.sub(r"[^가-힣A-Z]", "", compact(text))


def union(boxes):
    return [fn(b[k] for b in boxes) for k,fn in enumerate((min,min,max,max))]


def priced_labels(lines):
    """Only an isolated printed price and a short label in the same row."""
    for price in lines:
        number = parse_number(price["t"])
        if not number or number=="0" or len(number)>10 or price.get("score",0)<.90:
            continue
        right=price["b"]
        left=sorted([l for l in lines if l["b"][2]<=right[0]+4 and l is not price and aligned(l["b"],right)],
                    key=lambda l:l["b"][0])
        if not 1<=len(left)<=6:
            continue
        raw="".join(compact(l["t"]) for l in left)
        if re.search(r"[\d%−–—-]",raw):
            continue
        title=letters(raw)
        if not title or len(title)>10:
            continue
        yield dict(title=title,label=union([l["b"] for l in left]),score=min(l.get("score",0) for l in left),
                   value=number,digit=right,box=union([left[0]["b"],right]))


def reread(ocr,patch,rect,accept):
    """Two tighter crops must give the same allowed label. Prices are never reinterpreted."""
    x,y,r,b=rect
    if b-y<12 or r<=x:
        return ""
    results=[]
    for trim in (.18,.09):
        cut=round((b-y)*trim)
        crop=patch.crop((max(0,x-3),y+cut,min(patch.width,r+3),b-cut))
        out=ocr(crop.resize((crop.width*2,crop.height*2)),use_det=False,use_cls=False)
        if not out.txts or len(out.txts)!=1 or not out.scores or float(out.scores[0])<.80:
            return ""
        if re.search(r"[\d%]",out.txts[0]):
            return ""
        title=letters(out.txts[0])
        if not accept(title):
            return ""
        results.append((title,float(out.scores[0])))
    return results[0][0] if results[0][0]==results[1][0] and max(t[1] for t in results)>=.89 else ""


def review_summary(lines,hits,flags,retry):
    """Mutate hits only for a successful supply label retry. Return optional visual evidence."""
    if flags or "supply" in hits:
        return {}
    labels=list(priced_labels(lines))
    if "vat" in hits:
        anchor=hits["vat"]["region"]
        candidates=[r for r in labels if r["title"].startswith("과세") and
                    not heading(r["title"]) and neighboring(r["box"],anchor)]
        if len(candidates)==1:
            row=candidates[0]
            if retry(row["label"],lambda t: t.startswith("과세") and heading(t)=="supply"):
                hits["supply"]=dict(value=row["value"],region=row["box"],digit=row["digit"],source="recrop")
        return {}
    # A VAT or taxable label with a missing price is not evidence of an exempt-only sale.
    for line in lines:
        word=letters(line["t"])
        if heading(line["t"]) or word.startswith(("과세","공급가","부가세","부가가치세","세액","VAT")):
            return {}
        if word in ("과","부가","공급"):
            if any(l["b"][0]>=line["b"][2]-4 and aligned(l["b"],line["b"])
                   and letters(l["t"]).startswith(("세","가")) for l in lines):
                return {}
    if any(r["title"].startswith(("부가","관세","과세","공급가")) for r in labels):
        return {}
    totals=[r for r in labels if TOTAL.fullmatch(r["title"]) and r["score"]>=.86]
    if not totals or len({t["value"] for t in totals})!=1:
        return {}
    matched=[]
    for row in labels:
        name=row["title"]
        if row in totals or not (EXEMPT.fullmatch(name) or name.startswith(("면","민세")) or
                                 (name.endswith("합계") and row["score"]<.85)):
            continue
        following=[r for r in totals if r['value']==row['value'] and
                   r["digit"][1]>row["digit"][1] and not aligned(row['digit'],r['digit']) and
                   abs(r["digit"][2]-row["digit"][2])<=max(15,row["digit"][3]-row["digit"][1])]
        if not following:
            continue
        if not (EXEMPT.fullmatch(name) and row["score"]>=.86) and not retry(row["label"],EXEMPT.fullmatch):
            continue
        total=min(following,key=lambda r:r["digit"][1])
        if total["box"][1]-row["box"][3] > 9*(row["box"][3]-row["box"][1]):
            continue
        matched.append((row,total))
    if len(matched)!=1 or any(EXEMPT.fullmatch(r["title"]) and r is not matched[0][0] for r in labels):
        return {}
    row,total=matched[0]
    return {"exemptRow":row["box"],"totalRow":total["box"]}
