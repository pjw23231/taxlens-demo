"""Geometric rules for print layouts, with separate manual hints. No document IDs or labels."""
from itertools import product
import re
from direct_reader import aligned,compact,heading,parse_number,MINUS
from direct_reader import FIELDS


BLOCK={"warning","minus","overlap","peer_conflict"}
TITLES={"column":"제목 아래 금액","included":"괄호 안 부가세","sharp":"선명화 후 재판독",
        "full":"전체 사진 재판독","paired":"과세·면세·부가세 세 줄","prior":"기존 판독",
        "alias":"원문 확인","list":"정가 열 확인"}


def name(t):
    return compact(t["t"]).strip("[]: ")


def height(t):
    return t["b"][3]-t["b"][1]


def mid(t,axis):
    b=t["b"]
    return (b[axis]+b[axis+2])/2


def neg(t):
    return any(c in compact(t["t"]) for c in MINUS+"+")


def token(t):
    return parse_number(t["t"])


def val(t,key,source,label=None,slot="base"):
    d=dict(value=token(t),box=t["b"],source=source,view=slot,field=key)
    if label:
        d.update(label=label["t"],anchor=label["b"])
    return d


def blocked(v):
    return v is not None and (v["warning"] or v.get("reversal") or v["gate"] in BLOCK)


def same_line(t,lines):
    return [z for z in lines if z is not t and aligned(t["b"],z["b"])]


def right(t,lines):
    row=same_line(t,lines)
    if any(neg(a) for a in row):
        return None
    p=[a for a in row if a["b"][0]>=t["b"][2]-2]
    p.sort(key=lambda a:a["b"][0])
    if len(p)==2 and name(p[1])=="원" and 0<=p[1]["b"][0]-p[0]["b"][2]<height(t)*.5:
        p=p[:1]
    return p[0] if len(p)==1 else None


def below(t,h):
    d=(mid(h,1)-mid(t,1))/max(height(t),height(h),1)
    return .55<=d<=1.46 and abs(t["b"][0]-h["b"][0])<max(height(h),height(t))*1.2


def stack(titles,digits):
    if any(not below(t,u) for t,u in zip(titles,titles[1:])):
        return False
    return all(abs(t["b"][2]-u["b"][2])<=max(height(t),height(u))*.58 for t,u in zip(digits,digits[1:]))


def columns(lines):
    """A VAT column and a separate amount and total must form one unambiguous table."""
    for tax in lines:
        if heading(tax["t"])!="vat" or neg(tax) or tax["score"]<.90:
            continue
        others=same_line(tax,lines)
        amounts=[z for z in others if heading(z["t"])=="supply" or name(z)=="정가"]
        totals=[z for z in others if name(z) in {"합계","합계금액","총합계"}]
        if len(amounts)!=1 or len(totals)!=1 or len([a for a in others if heading(a["t"])=="vat"]):
            continue
        amount,total=amounts[0],totals[0]
        labels=sorted([tax,amount,total],key=lambda a:a["b"][0])
        if (total is not labels[-1] or min(a["score"] for a in labels)<.90
                or any(neg(a) or token(a) for a in others)
                or any(p["b"][2]>q["b"][0]+2 for p,q in zip(labels,labels[1:]))):
            continue
        h=height(tax)
        if h<9:
            continue
        row=[a for a in lines if .53*h<=mid(a,1)-mid(tax,1)<=1.43*h]
        if any(neg(a) or re.search(r"[()]",compact(a["t"])) for a in row):
            continue
        nums=sorted([a for a in row if token(a)],key=lambda a:a["b"][0])
        if (len(nums)!=3 or any(a["score"]<.80 or a["b"][0]<0 for a in nums)
                or any(re.search(r"\d",a["t"]) and not token(a) and not re.fullmatch(r"\d+%",name(a)) for a in row)
                or any(not aligned(p["b"],q["b"]) or p["b"][2]>=q["b"][0] for p,q in zip(nums,nums[1:]))):
            continue
        if any(min(z["b"][2],d["b"][2])-max(z["b"][0],d["b"][0])<.22*min(
                z["b"][2]-z["b"][0],d["b"][2]-d["b"][0]) for z,d in zip(labels,nums)):
            continue
        manual=name(amount)=="정가"
        if manual and (not any(name(z)=="부가세율" and z["b"][2]<tax["b"][0] for z in others)
                       or not any(re.fullmatch(r"\d+%",name(z)) and z["b"][2]<nums[0]["b"][0] for z in row)):
            continue
        # A second numeric row could represent another tax category.
        more=[z for z in lines if token(z) and 1.44*h<mid(z,1)-mid(tax,1)<2.6*h]
        if len(more)>1:
            continue
        for title,d in zip(labels,nums):
            if title is total or d["score"]<.95:
                continue
            k="vat" if title is tax else "supply"
            yield val(d,k,"list" if manual and title is amount else "column",title)


def included(lines):
    """Treat parentheses as part of a matched inclusion label only."""
    for t in lines:
        if name(t) not in {"(부가세포함)","(부가가치세포함)","(VAT포함)"} or t["score"]<.92:
            continue
        z=right(t,lines)
        if not z or z["score"]<.95 or not re.fullmatch(r"\([0-9][0-9,.]*원?\)",name(z)):
            continue
        neighbors=[p for p in lines if name(p) in {"결제금액","합계금액","결제합계"} and below(p,t)]
        if len(neighbors)!=1 or any(heading(a["t"])=="vat" for a in lines):
            continue
        total=right(neighbors[0],lines)
        if (total and token(total) and total["score"]>=.90 and stack([neighbors[0],t],[total,z])
                and parse_number(name(z)[1:-1])):
            yield val(dict(z,t=name(z)[1:-1]),"vat","included",t)


def rows(view):
    """One uncertain internal syllable needs both neighboring rows. No generic '금액'."""
    lines=view["lines"]
    vat=view["out"]["vat"]
    if not vat["value"] or not vat["box"]:
        return
    taxes=[p for p in lines if heading(p["t"])=="vat" and p["score"]>=.90 and not neg(p)]
    for t in taxes:
        v=right(t,lines)
        if not v or v["score"]<.94 or token(v)!=vat["value"] or iou(v["b"],vat["box"])<.6:
            continue
        for p in lines:
            if not below(p,t) or neg(p):
                continue
            d=right(p,lines)
            if not d or not token(d) or d["score"]<.95 or not stack([p,t],[d,v]):
                continue
            if name(p) in {"판매금액","순매출","부분합"} and p["score"]>=.60:
                yield val(d,"supply","alias",p)
            elif re.fullmatch(r"과세[가-힣]품가액",name(p)) and p["score"]>=.85 and len(taxes)==1:
                if any(heading(a["t"])=="supply" for a in lines if a is not p):
                    continue
                above=[a for a in lines if re.fullmatch(r"면세[가-힣]품가액",name(a))
                       and a["score"]>=.85 and below(a,p)]
                if len(above)!=1:
                    continue
                u=right(above[0],lines)
                if u and token(u) and u["score"]>=.95 and stack([above[0],p,t],[u,d,v]):
                    yield val(d,"supply","paired",p)


def proposals(v):
    if v is None or blocked(v):
        return []
    lines=v["lines"]
    return [*columns(lines),*included(lines),*rows(v)]


def image_offers(item):
    alt,base=item["other"],item["base"]
    if not alt or blocked(alt) or blocked(base):
        return []
    vals=alt["out"]
    if base and any(x["value"] and vals[k]["value"] and x["value"]!=vals[k]["value"]
                    for k,x in base["out"].items()):
        return []
    result=[]
    for k,s in vals.items():
        if not s["value"] or not s["box"]:
            continue
        digits=[a for a in alt["lines"] if token(a)==s["value"] and a["score"]>=.95
                and iou(s["box"],a["b"])>=.65]
        if len(digits)!=1:
            continue
        d=digits[0]
        if any(neg(z) for z in same_line(d,alt["lines"])):
            continue
        if item["retry"]=="sharp":
            # Require the same numeric token at the same position before sharpening.
            prior=[a for a in base["lines"] if iou(d["b"],a["b"])>=.65]
            if len(prior)!=1 or token(prior[0])!=s["value"] or prior[0]["score"]<.90:
                continue
            if any(neg(z) for z in same_line(prior[0],base["lines"])):
                continue
        elif item["retry"]!="full" or s["source"]!="text":
            continue
        result.append(val(d,k,item["retry"],slot="other"))
    return result


def conflict(existing,options):
    for x in options:
        k=x["field"]
        if existing.get(k,{}).get("value","") not in ("",x["value"]):
            return True
        if any(y["field"]==k and y["value"]!=x["value"] for y in options):
            return True
        for other,known in existing.items():
            if (other!=k and known["value"] and known["box"] and x["source"]!="full"
                    and iou(x["box"],known["box"])>.2):
                return True
    for x,y in product(options,repeat=2):
        if x["field"]!=y["field"] and x["view"]==y["view"] and iou(x["box"],y["box"])>.2:
            return True
    return False


def resolve(item,mode="both"):
    if mode not in {"old","image","layout","both"}:
        raise ValueError(mode)
    base=item["base"]
    out={k:dict(value="",box=None,source="",view="base") for k in FIELDS}
    if base:
        out={k:dict(v,view="base",source="prior" if v["value"] else "") for k,v in base["out"].items()}
    result=dict(out=out,hints={},add=[],stop="")
    if len(item["boxes"])>1 or (not item["boxes"] and item["retry"]!="full"):
        result["stop"]="paper"
        return result
    if mode=="old":
        return result
    if blocked(base):
        result["stop"]="warning"
        return result
    options=proposals(base) if mode in ("both","layout") else []
    if mode in ("both","image"):
        alt=item["other"]
        if blocked(alt):
            result["stop"]="warning"
            return result
        if base and alt and any(base["out"][k]["value"] and alt["out"][k]["value"]
                and base["out"][k]["value"]!=alt["out"][k]["value"] for k in FIELDS):
            result["stop"]="conflict"
            return result
        options.extend(image_offers(item))
    # Context hints never become entries, even if there is no stronger proposal.
    options=[x for x in options if x["value"] and len(x["value"])<=10]
    if conflict(out,options):
        result["stop"]="conflict"
        return result
    manual={x["field"] for x in options if x["source"] in {"alias","list"}}
    for x in options:
        k=x["field"]
        if out[k]["value"]:
            continue
        if x["source"] in {"alias","list"}:
            result["hints"][k]=x
            continue
        if k in manual:
            continue
        out[k]=x
        result["add"].append(k)
        result["hints"].pop(k,None)
    return result


def iou(a,b):
    w=max(0,min(a[2],b[2])-max(a[0],b[0]))
    h=max(0,min(a[3],b[3])-max(a[1],b[1]))
    size=lambda b:(b[2]-b[0])*(b[3]-b[1])
    return w*h/(size(a)+size(b)-w*h)
