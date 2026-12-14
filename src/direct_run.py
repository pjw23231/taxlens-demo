"""Lean photo path. Keep paper detection, registration number and approval for duplicate review."""
import re
import time
from direct_reader import read_pair, compact, neighboring, pairs
from vat_hint import expense_hint, receipt_signals
from receipt_totals import review_summary, reread


def identifiers(ocr,patch,lines):
    from identifiers import retry_id, PRINTED_ID
    from identifiers import verify_id
    from identifiers import header_number
    ids,refs={},set()
    for l in lines:
        text=l["t"].replace("–","-")
        for m in re.finditer(r"(?<!\d)(\d{3})[- ](\d{2})[- ](\d{5})(?!\d)",text):
            ids["-".join(m.groups())]=l["b"]
        for n in PRINTED_ID.findall(compact(text).replace("-","")):
            ids[f"{n[:3]}-{n[3:5]}-{n[5:]}"]=l["b"]
        for m in re.finditer(r"(?:승인번호|승인NO)[:.]?(\d{6,12})(?!\d)",compact(text)):
            refs.add(m[1])
    if not ids:
        ids=retry_id(ocr,patch,lines)
    number,box=next(iter(ids.items())) if len(ids)==1 else ("",None)
    if len(ids)<=1:
        item=dict(values={"business":number},regions={"business":box},flags=[],withheld={},recovered=[])
        verify_id(ocr,patch,lines,item)
        number,box=item["values"]["business"],item["regions"].get("business")
        if not number:
            number,box=header_number(ocr,patch,lines) or ("",None)
    return number,box,next(iter(refs)) if len(refs)==1 else ""


def whole_photo_pair(lines):
    """Leave the paper count and business ID untouched if no boundary was found."""
    matches=list(pairs(lines))
    if len(matches)!=2 or {m[0] for m in matches}!={"supply","vat"}:
        return {}
    matches.sort(key=lambda m:m[0])
    supply,vat=matches
    if not neighboring(supply[2],vat[2]):
        return {}
    # In an uncropped scene require distinct labels and clear numeric boxes.
    scores={tuple(l["b"]):l.get("score",0) for l in lines}
    if any(area==digit or scores.get(tuple(digit),0)<.90 for _,_,area,digit in matches):
        return {}
    if len(set(re.findall(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)"," ".join(l["t"] for l in lines))))>1:
        return {}
    return {k:dict(value=v,region=region) for k,v,region,_ in matches}


def make_direct(*,text_only=False,layout=True,single_scan=False,document_clues=False,ocr=None):
    from capture import engine, detect, read
    from reader import WEIGHTS,prepare
    from ultralytics import YOLO
    import torch
    from page import frame
    from multi_model import nets,predict
    if ocr is None:ocr=engine()
    paper=None if single_scan else YOLO(WEIGHTS)
    models=None if text_only else nets("cuda" if torch.cuda.is_available() else "cpu")

    def run(photo):
        start=time.perf_counter()
        rows=[]
        clues=[]
        def remember(lines):
            if document_clues:
                text="".join(compact(line["t"]) for line in lines)
                clues.append(dict(receipt=any(t in text for t in ("영수증","카드매출전표","신용카드매출","현금영수증")),
                                  order="주문서" in text or ("주문" in text and "배달비" in text),
                                  table="세금계산서" in text or "공급받는자" in text or
                                  (text.count("등록번호")>=2 and "공급가액" in text)))
        # A pre-separated scan is already a single page. Camera mode always detects paper.
        rectangles=[[0,0,*photo.size]] if single_scan else detect(paper,photo)
        for rect in rectangles:
            patch,undo,angle=prepare(photo,rect)
            lines=read(ocr,patch)
            remember(lines)
            hits,flags=read_pair(lines,None if text_only else lambda:predict(patch,lines,models),layout=layout)
            signals=receipt_signals(lines)
            evidence={}
            if layout and not signals["reversal"]:
                evidence=review_summary(lines,hits,flags,lambda box,accept:reread(ocr,patch,box,accept))
                if evidence:
                    signals["exemptOnly"]=True
                if hits.get("supply",{}).get("source")=="recrop":
                    signals["supplyRetried"]=True
            hint=expense_hint(lines,evidence)
            business,region,approval=identifiers(ocr,patch,lines)
            values=dict(business=business,supply="",vat="")
            regions={"business":undo(region)} if region else {}
            regions.update({k:undo(b) for k,b in evidence.items()})
            for key,h in hits.items():
                values[key]=h["value"]
                regions[key]=undo(h["region"])
            if document_clues:
                from direct_reader import conflicting_supply
                if conflicting_supply(lines,values["supply"],values["vat"]):
                    values["supply"]=""
                    regions.pop("supply",None)
                    hits.pop("supply",None)
                    flags.append("공급가액으로 보이는 두 줄의 숫자가 달라요. 부가세 바로 위의 항목을 원본과 대조하세요.")
            rows.append(dict(box=rect,angle=angle,approval=approval,flags=flags,expenseHint=hint,
                             vatSignals=signals,
                             values=values,regions=regions,cnn=[k for k,h in hits.items() if h["source"]=="cnn"]))
        detected=len(rows)
        if not rows and layout:
            thumb=photo.copy()
            thumb.thumbnail((1600,2000))
            lines=read(ocr,thumb)
            remember(lines)
            hits=whole_photo_pair(lines)
            if hits:
                sx,sy=photo.width/thumb.width,photo.height/thumb.height
                regions={k:[round(u*s) for u,s in zip(hit["region"],(sx,sy,sx,sy))]
                         for k,hit in hits.items()}
                rows.append(dict(box=[0,0,*photo.size],angle=0,approval="",cnn=[],regions=regions,
                                 flags=["종이 미탐지 · 전체 사진에서 읽은 후보입니다. 두 금액이 같은 영수증에 있는지 확인하고 사업자번호를 직접 입력하세요."],
                                 values=dict(business="",**{k:h["value"] for k,h in hits.items()})))
        page=frame(photo,rows,time.perf_counter()-start)
        page["detected"]=detected
        for i,r in enumerate(page["rows"]):
            r["guidance"]={}
            r["cnn"]=rows[i]["cnn"] if rows else []
            r["expenseHint"]=rows[i].get("expenseHint") if rows else None
            r["vatSignals"]=rows[i].get("vatSignals",{}) if rows else {}
            if document_clues:r["documentClues"]=clues[i] if clues else {}
        return page
    return run
