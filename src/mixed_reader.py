"""여러 종류의 품목을 포함한 영수증에서 행을 대조한다."""
import re
from direct_reader import aligned, compact
from mixed_headers import filtered
from product_policy import gate, hint, iou
from industry_policy import extended
DOUBLE=re.compile(r"([1-9]\d{0,2})(?:\.,|,\.)(\d{3}(?:,\d{3})?)([*#]?)")


def check_row(it,raw):
    if it["gate"]!="price" or not extended(it["key"]) or it["score"]<.80:
        return False
    rect=[x*y for x,y in zip(it["b"],raw["orig"]*2)]
    overlap,j=max(((iou(rect,b),n) for n,b in enumerate(raw["rawboxes"])),default=(0,None))
    if overlap<.32:return False
    lines=raw["lines"]
    name=lines[j]
    if name["score"]<.80:return False
    b=name["b"]
    matches=[]
    for k,line in enumerate(lines):
        if line["score"]<.90 or line["b"][0]<b[2] or not aligned(b,line["b"]):continue
        m=DOUBLE.fullmatch(compact(line["t"]))
        if m:matches.append((k,m))
    if len(matches)!=1:return False
    k,m=matches[0]
    # Reapply the ordinary row, price, discount and exemption checks on an isolated OCR copy.
    clone=lines.copy()
    clone[k]={**lines[k],"t":m[1]+","+m[2]+m[3]}
    return next(gate({**raw,"lines":clone},[it]))=="use"


def prepare(f):
    cf,dropped=filtered(f)
    keep=[]
    restored=[]
    for j,it in enumerate(f["items"]):
        if j in dropped:continue
        if check_row(it,f["raw"]):
            restored.append(j)
            it={**it,"gate":"use"}
        keep.append(it)
    if restored:
        cf={**cf,"items":keep,"similar":hint(f["base"]["hint"],keep,"similar")}
    return cf,dropped,restored
