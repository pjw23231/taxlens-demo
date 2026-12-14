"""품목명 위치를 찾고 OCR 결과를 정규화한다."""
import re, unicodedata


def namekey(s):
    # No prices, units after a number, identifiers, or per-document features.
    s=unicodedata.normalize("NFKC",s).upper()
    s=re.sub(r"\d+(?:[.,]\d+)?\s*(?:ML|MM|CM|KG|EA|MG|PCS|L|G|M|개입|개|입|매|팩|봉|구|병|통|캔|장|세트|인분)\b","",s)
    return "".join(re.findall("[가-힣A-Z]",s))[:30]


def recognize(im,b,ocr):
    x,y,r,t=[u*v for u,v in zip(b,im.size*2)]
    pad=(t-y)*.1
    box=(max(0,int(x-pad)),max(0,int(y-1)),min(im.width,round(r+pad)),min(im.height,round(t+1)))
    if box[2]-box[0]<5 or box[3]-box[1]<5:return "",0
    strip=im.crop(box)
    out=ocr(strip,use_det=False,use_cls=False)
    if out.txts is None or len(out.txts)!=1:return "",0
    return namekey(out.txts[0]),round(float(out.scores[0]),3)


def predict_boxes(net,im):
    pred=net.predict(im,imgsz=832,conf=.25,iou=.5,verbose=False)[0].boxes
    boxes=[(a,round(float(c),4)) for a,c in zip(pred.xyxyn.cpu().tolist(),pred.conf.cpu().tolist())]
    return sorted(boxes,key=lambda t:t[0][1])


def read_boxes(net,im,ocr):
    out=[]
    for b,conf in predict_boxes(net,im):
        key,score=recognize(im,b,ocr)
        out.append(dict(b=b,det=conf,key=key,score=score))
    return out
