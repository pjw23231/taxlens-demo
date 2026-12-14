"""Run the existing photo reader. A second product pass can hold, never promote, a recommendation."""
import io
import base64
from PIL import Image, ImageOps, UnidentifiedImageError
from .records import Invalid

MAX=16*1024*1024


def decode(raw):
    try:
        with Image.open(io.BytesIO(raw)) as im:
            # Some phone JPEGs carry auxiliary frames. Read the primary photograph.
            if im.format=="MPO":
                im.seek(0)
            if im.format not in ("JPEG","MPO","PNG","WEBP","BMP") or im.width*im.height>32_000_000:
                raise Invalid("JPG, PNG, WebP 또는 BMP 사진을 3,200만 화소 이하로 선택하세요.")
            p=ImageOps.exif_transpose(im).convert("RGB")
            p.thumbnail((4608,4608))
            return p
    except (OSError,Image.DecompressionBombError,UnidentifiedImageError):
        raise Invalid("사진을 열 수 없습니다. JPG 또는 PNG로 다시 시도하세요.")


def table_suggestions(ocr,photo,area,scale,row):
    """A separate document-level check for two missing amounts. Never alter stored values."""
    from capture import read
    from reader import prepare
    from photo_layout import resolve
    from vat_hint import receipt_signals
    keys=("supply","vat")
    signals=row.get("vatSignals") or {}
    if (any(row["values"].get(k) or row["regions"].get(k) for k in keys) or
            signals.get("reversal") or signals.get("exemptOnly") or row["flags"] or
            row.get("documentClues",{}).get("table")):
        return
    sheet,restore,_=prepare(photo,area)
    lines=read(ocr,sheet)
    if receipt_signals(lines)["reversal"]:
        return
    view=dict(lines=lines,warning=False,gate="unchanged",
              out={k:dict(value="",box=None,source="") for k in keys})
    choice=resolve(dict(base=view,other=None,boxes=[area],retry=""),"layout")
    points=choice["out"]
    if (choice["stop"] or any(points[k]["source"]!="column" or not points[k]["value"]
                              or points[k]["value"]=="0" for k in keys)):
        return
    areas={}
    for k,t in points.items():
        a,b=t["anchor"],t["box"]
        position=restore([min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])])
        areas[k]=[round(v/s) for v,s in zip(position,scale*2)]
    row["regions"].update(areas)
    row["columnHints"]={k:points[k]["value"] for k in keys}


def label_confirmed(ocr,photo,box,key):
    """Read the printed heading left of the price with several small vertical offsets."""
    from direct_reader import heading,compact,MINUS
    from identifiers import strip
    x,y,_,b=box
    h=b-y
    if x<.50*photo.width or h<8:
        return False
    agrees=0
    for offset in (0,-.10,-.18):
        text=compact(strip(ocr,photo,round(.22*photo.width),(y+b)/2+offset*h,x-6,.33*h))
        if any(c in text for c in MINUS) or "면세" in text:
            return False
        title=heading(text)
        if title and title!=key:
            return False
        agrees+=int(title==key)
    return agrees>=2


def retry_printed_pair(ocr,photo,row,predict=None):
    """A contrast pass can merge neighbouring labels. Retry the unprocessed crop once."""
    from capture import read
    from direct_reader import read_pair,neighboring,parse_number
    from identifiers import strip
    from vat_hint import receipt_signals
    from .records import values
    old=values(row["values"])
    sig=row.get("vatSignals") or {}
    missing=[k for k in ("supply","vat") if not old[k]]
    if (not missing or row["flags"] or sig.get("reversal") or sig.get("exemptOnly")
            or row.get("documentClues",{}).get("table")):
        return
    if len(missing)==2 and not sig.get("payment"):
        return
    lines=read(ocr,photo)
    entries=[]
    def candidates():
        entries.extend(predict(photo,lines))
        return entries
    hits,flags=read_pair(lines,candidates if predict else None)
    raw=receipt_signals(lines)
    if flags or raw.get("reversal") or raw.get("exemptOnly"):
        return
    for k in ("supply","vat"):
        if k in hits:
            continue
        # A weak classification alone cannot fill a field. Require two exact title reads.
        possible=[e for e in entries if e["key"]==k and e["score"]>=.70]
        if len(possible)!=1 or possible[0]["negative"]:
            return
        e=possible[0]
        if not label_confirmed(ocr,photo,e["box"],k):
            return
        hits[k]=dict(value=e["value"],digit=e["box"],region=e["box"],source="cnn")
    if any(old[k] and hits[k]["value"]!=old[k] for k in hits):
        return
    if not neighboring(hits["supply"]["digit"],hits["vat"]["digit"]):
        return
    scores={tuple(line["b"]):line["score"] for line in lines}
    for key,hit in hits.items():
        score=scores.get(tuple(hit["digit"]),0)
        if score<.90 and (score<.80 or hit["source"]!="cnn" or not label_confirmed(ocr,photo,hit["digit"],key)):
            return
    # For two empty fields, or any model-derived heading, read each price independently.
    # A predicted heading may propose a row, never a new digit.
    if len(missing)==2 or any(hit["source"]=="cnn" for hit in hits.values()):
        for hit in hits.values():
            x,y,r,b=hit["digit"]
            if x<.50*photo.width or hit["value"]=="0":
                return
            votes=0
            for offset,radius in ((0,.36),(.09,.36),(0,.30),(0,.46)):
                crop=strip(ocr,photo,x-4,(y+b)/2+offset*(b-y),r+4,radius*(b-y))
                votes+=int(parse_number(crop)==hit["value"])
                if votes>=2:
                    break
            if votes<2:
                return
    # In single-scan mode the original frame fills the entire thumbnail.
    _,_,w,h=row["box"]
    for key in missing:
        hit=hits[key]
        row["values"][key]=hit["value"]
        region=list(hit["region"])
        if hit["source"]=="cnn":
            region[0]=round(.14*photo.width)
            row.setdefault("cnn",[]).append(key)
        row["regions"][key]=[round(x*s) for x,s in zip(region,(w/photo.width,h/photo.height)*2)]
    row["flags"].append("원본에서 금액을 다시 읽었어요. 두 줄을 대조하세요.")


def build_reader(ocr=None):
    from page import prepare_page
    from direct_run import make_direct
    from product_names import read_boxes
    from product_classifier import Heads
    from paths import MODEL
    from product_policy import analyze,hint
    from mixed_reader import prepare as refine
    from mixed_policy import clues
    from reader import prepare
    from capture import read,engine
    from ultralytics import YOLO
    readers={}
    net,heads=YOLO(MODEL),Heads()
    if ocr is None:ocr=engine()
    raw_models=None

    def raw_headings(photo,lines):
        nonlocal raw_models
        from multi_model import nets,predict
        if raw_models is None:
            raw_models=nets("cpu")
        return predict(photo,lines,raw_models)

    def scan(photo, *, region=False):
        # Keep the benchmark reader unchanged. A confirmed region already contains one sheet.
        if region not in readers:
            readers[region]=make_direct(document_clues=True,single_scan=region,ocr=ocr)
        page=prepare_page(readers[region](photo))
        if page["detected"]==1 and len(page["rows"])==1:
            row=page["rows"][0]
            if region:
                retry_printed_pair(ocr,photo,row,raw_headings)
            if not any(row["values"].get(k) for k in ("supply","vat")):
                with Image.open(io.BytesIO(base64.b64decode(page["photo"].split(",",1)[1]))) as thumb:
                    scale=(photo.width/thumb.width,photo.height/thumb.height)
                box=[round(v*s) for v,s in zip(row["box"],scale*2)]
                table_suggestions(ocr,photo,box,scale,row)
        for row in page["rows"]:
            # Only apply an additional check to actual receipt crops.
            old=row.get("expenseHint") or {}
            if not page["detected"] or old.get("category") not in ("food","office","material","product"):
                continue
            with Image.open(io.BytesIO(base64.b64decode(page['photo'].split(",",1)[1]))) as thumb:
                sy=photo.height/float(thumb.height)
                sx=photo.width/float(thumb.width)
            area=[round(x*s) for x,s in zip(row["box"],[sx,sy,sx,sy])]
            crop=photo.crop(area)
            patch,undo,_=prepare(crop,[0,0,*crop.size])
            lines=read(ocr,patch)
            raw=dict(lines=lines,orig=list(crop.size),rawboxes=[undo(l["b"]) for l in lines])
            items=analyze(heads,raw,read_boxes(net,crop,ocr))
            cf,removed,back=refine(dict(items=items,raw=raw,base=dict(hint=old),similar=hint(old,items,"similar")))
            evidence=clues(cf)
            food=any(x["food"] for x in evidence)
            outside=any(x["nonfood"] for x in evidence)
            row["mixedAlert"]=bool(outside and (food or old["category"]=="food"))
        return page
    return scan
