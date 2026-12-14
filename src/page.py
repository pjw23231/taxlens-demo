"""검토용 화면의 이미지 크기와 좌표를 맞추고 거래별 비교 키를 만든다."""
import base64
import hashlib
import io
from PIL import ImageOps

def frame(photo,rows,seconds=0):
    """Scale image and all region coordinates together, stripping EXIF and file name."""
    shown=ImageOps.contain(photo,(min(1840,photo.width),min(2200,photo.height)))
    sx,sy=shown.width/photo.width,shown.height/photo.height
    scale=lambda b:[round(x*f) for x,f in zip(b,(sx,sy,sx,sy))]
    stream=io.BytesIO()
    shown.save(stream,"JPEG",quality=92)
    data=stream.getvalue()
    key=hashlib.sha256(data).hexdigest()
    items=[]
    for row in rows:
        items.append(dict(box=scale(row["box"]),values=row["values"].copy(),angle=row.get("angle",0),
            regions={k:scale(v) for k,v in row["regions"].items()},flags=row["flags"].copy(),
            recovered=row.get("recovered",[]).copy(),withheld=row.get("withheld",{}).copy(),
            approval=row.get("approval",""),image_key=(key,tuple(row["box"]))))
        if "added" in row:
            items[-1]["added"]=row["added"].copy()
    if not items:
        items.append(dict(box=[0,0,*shown.size],regions={},flags=["종이 미탐지 · 원본 직접 확인"],
                          values={},angle=0,approval="",image_key=(key,())))
    return dict(photo="data:image/jpeg;base64,"+base64.b64encode(data).decode("ascii"),
                rows=items,seconds=round(seconds,2),detected=len(rows))


def prepare_page(page):
    for r in page["rows"]:
        key,box=r.pop("image_key")
        ref=r.pop("approval","")
        r["signature"]=hashlib.sha256(f"{key}/{list(box)}".encode()).hexdigest()
        r["approvalKey"]=hashlib.sha256(str(ref).encode()).hexdigest() if ref else ""
        assert "answer" not in r and "explanation" not in r
    return page
