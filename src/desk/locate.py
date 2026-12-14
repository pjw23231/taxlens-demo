"""Receipt detection for a downscaled whole frame. No OCR or record creation."""
from .records import Invalid
from .scan import decode

MAX_PREVIEW = 2 * 1024 * 1024
MAX_SIDE = 1280
MAX_BOXES = 40


def preview(data):
    if len(data) > MAX_PREVIEW or not data.startswith(b"\xff\xd8\xff"):
        raise Invalid("탐지용 JPEG 크기를 확인하세요.")
    photo = decode(data)
    if max(photo.size) > MAX_SIDE or min(photo.size) < 16:
        raise Invalid("탐지용 사진 크기를 확인하세요.")
    return photo


def reading_order(boxes):
    """Return disjoint candidate identities in approximate row, then column order."""
    pending = sorted(boxes, key=lambda b: b[1]+b[3])
    result = []
    while pending:
        anchor = pending[0]
        same, rest = [], []
        for b in pending:
            delta = abs(anchor[1]+anchor[3]-b[1]-b[3])
            height = min(anchor[3]-anchor[1], b[3]-b[1])
            (same if delta <= .85*height else rest).append(b)
        result.extend(sorted(same, key=lambda b: b[0]+b[2]))
        pending = rest
    return result


def detail_window(photo,boxes):
    """Use image detail, not the first proposal alone, so a missed neighbour stays in frame."""
    import cv2
    import numpy as np
    gray=np.asarray(photo.convert("L"))
    edges=cv2.Canny(gray,45,115)
    y,x=np.nonzero(edges)
    if len(x)<100:return None
    w,h=photo.size
    l,r=np.quantile(x,[.002,.998])
    t,b=np.quantile(y,[.002,.998])
    for a,c,d,e in boxes:
        l,t=min(l,a*w/10000),min(t,c*h/10000)
        r,b=max(r,d*w/10000),max(b,e*h/10000)
    pad=max(8,round(.07*max(r-l,b-t)))
    l,t=max(0,round(l)-pad),max(0,round(t)-pad)
    r,b=min(w,round(r)+pad+1),min(h,round(b)+pad+1)
    if max(r-l,b-t)>.84*max(w,h) or min(r-l,b-t)<30:return None
    return l,t,r,b


def project(boxes,window,size):
    l,t,r,b=window
    w,h=size
    return [[round((l*10000+x*(r-l))/w),round((t*10000+y*(b-t))/h),
             round((l*10000+a*(r-l))/w),round((t*10000+d*(b-t))/h)]
            for x,y,a,d in boxes]


def distinct(boxes):
    for i,(l,t,r,b) in enumerate(boxes):
        for x,y,u,v in boxes[:i]:
            overlap=max(0,min(r,u)-max(l,x))*max(0,min(b,v)-max(t,y))
            if overlap>.25*min((r-l)*(b-t),(u-x)*(v-y)):return False
    return True


def build_locator(*,refine=True):
    from reader import WEIGHTS
    from ultralytics import YOLO
    model = YOLO(WEIGHTS)
    if model.names.get(0) != "receipt":
        raise Invalid("영수증 위치 모델을 확인하세요.")

    def predict(photo,side):
        try:
            result = model.predict(photo, imgsz=side, conf=.35, iou=.35, classes=[0],
                                   max_det=MAX_BOXES, verbose=False, save=False)[0]
            coords = result.boxes.xyxyn.cpu().tolist()
        finally:
            # The predictor caches the last image and prediction by default.
            if model.predictor is not None:
                model.predictor.results = model.predictor.batch = model.predictor.dataset = None
        boxes = []
        for row in coords:
            l,t,r,b = [min(10000,max(0,round(k*10000))) for k in row]
            if l<r and t<b:
                boxes.append([l,t,r,b])
        return boxes

    def locate(photo):
        boxes=predict(photo,512)
        if refine:
            window=detail_window(photo,boxes)
            if window:
                zoom=photo.crop(window)
                candidates=project(predict(zoom,512),window,photo.size)
                if len(candidates)>len(boxes) and distinct(candidates):
                    boxes=candidates
            if len(boxes)<=1:
                # Large paper groups may span the whole image. Retry at a finer scale.
                candidates=predict(photo,640)
                if len(candidates)>len(boxes) and distinct(candidates):
                    boxes=candidates
        return reading_order(boxes)
    return locate
