"""Read printed tax columns and parenthesized VAT in corroborating movie frames."""
import re

from direct_reader import compact, heading, pairs, parse_number
from photo_layout import columns, included
from .orientation import NUMBER
from .records import id_ok


def _row_conflict(lines, key, amount, area, digit):
    """A clear same-row reading vetoes a different column value.

    In a tightly spaced payment section, a price may barely graze the VAT
    label on the next row. Disregard that specific overlap only if a closer
    label owns that price and the column amount is also printed again.
    """
    if area==digit:
        return True
    h=max(1,digit[3]-digit[1])
    def distance(b):
        return abs(b[1]+b[3]-digit[1]-digit[3])/(2*h)
    labels=[z for z in lines if z["b"][2]<=digit[0] and heading(z["t"])==key]
    if not labels:
        return True
    gap=min(distance(z["b"]) for z in labels)
    owner=any(z["b"][2]<=digit[0] and z["score"]>=.90 and
              distance(z["b"])<=.30 and heading(z["t"]) is None and
              re.search(r"카드|현금|결제",compact(z["t"])) for z in lines)
    # The entered number still needs two >=.95 column reads. A separate
    # printed copy can support the row assignment at >=.90.
    repeats=[z for z in lines if parse_number(z["t"])==amount and z["score"]>=.90]
    reprint=any(z["score"]>=.95 and z["b"][3]<other["b"][1] and
                other["b"][1]>=digit[3] for z in repeats for other in repeats)
    return not (key=="vat" and gap>.40 and owner and reprint)


def _offers(lines):
    options=[*columns(lines),*included(lines)]
    if len({v["field"] for v in options})!=len(options):
        return None
    return {v["field"]:v for v in options}


def _consistent_box(a,b):
    item,(w,h)=a
    other,(u,v)=b
    return all(abs(x/s-y/t)<=.055 for x,s,y,t in
               zip(item["box"],(w,h,w,h),other["box"],(u,v,u,v)))


def repeated_print(views, business):
    """Only the primary crop supplies display boxes. No totals or rates are used."""
    if not id_ok(business) or len(views)<2:
        return {}
    options=[_offers(lines) for lines,_ in views]
    if not options[0] or any(items is None for items in options):
        return {}
    confirmed=[]
    for lines,_ in views:
        ids={re.sub(r"\D","",m[0]) for z in lines if z["score"]>=.90
             for m in NUMBER.finditer(z["t"])}
        confirmed.append(business in ids and not any(id_ok(v) and v!=business for v in ids))
    if not confirmed[0] or sum(confirmed)<2:
        return {}
    for lines,_ in views:
        for k,amount,area,digit in pairs(lines):
            if k=="negative":
                return {}
            if k in options[0] and amount!=options[0][k]["value"] and _row_conflict(
                    lines,k,options[0][k]["value"],area,digit):
                return {}
    result={}
    for key,main in options[0].items():
        val=main["value"]
        if val in ("","0") or len(val)>10:
            return {}
        count=0
        for i,items in enumerate(options):
            if key not in items:
                continue
            alt=items[key]
            if alt["value"]!=val or alt["source"]!=main["source"]:
                return {}
            if confirmed[i] and _consistent_box((main,views[0][1]),(alt,views[i][1])):
                count+=1
        if count>=2:
            result[key]=main
    return result


def apply_printed(row, views, old, scale):
    """Populate only a literal amount. 'List price' is a review suggestion."""
    found=repeated_print(views,old["business"])
    if not found:
        return False
    hints=row.get("columnHints",{})
    for k,item in found.items():
        if any(v and v!=item["value"] for v in (old[k],hints.get(k))):
            return False
    added=[]
    manual=False
    for k,item in found.items():
        if old[k]:
            continue
        a,b=item["anchor"],item["box"]
        box=[min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])]
        row["regions"][k]=[round(x*s) for x,s in zip(box,scale)]
        if item["source"]=="list":
            manual=True
            row.setdefault("columnHints",{})[k]=item["value"]
            row.setdefault("movieHints",[]).append(k)
            row["flags"].append("정가 열의 금액은 대조 후보예요. 과세분 공급가액인지 확인하세요.")
        else:
            row["values"][k]=item["value"]
            hints.pop(k,None)
            added.append("공급가액" if k=="supply" else "부가세")
    if added:
        row["flags"].append("여러 컷에서 "+"·".join(added)+"를 읽었어요. 표시된 원문과 대조하세요.")
    return bool(added or manual)
