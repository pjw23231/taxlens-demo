"""Continuous capture. Only geometry and a small layout signature survive a preview."""
from .records import Invalid
from .locate import preview


def measure(photo,box):
    import cv2
    import numpy as np
    l,t,r,b = (round(v*d/10000) for v,d in zip(box,photo.size*2))
    crop = np.asarray(photo.crop((l,t,r,b)).convert("L"))
    # Compare internal text detail. Sharp edges of the sheet itself are misleading.
    h,w = crop.shape
    inside = crop[h//9:h-h//9,w//9:w-w//9]
    gray = cv2.resize(inside,(240,360) if h>w else (360,240),interpolation=cv2.INTER_AREA)
    detail = cv2.Laplacian(cv2.GaussianBlur(gray,(3,3),.65),cv2.CV_32F)
    quality = float(np.mean(np.square(detail)))
    ink = cv2.absdiff(gray,cv2.blur(gray,(15,15)))
    layout = cv2.resize(ink,(12,16),interpolation=cv2.INTER_AREA).astype(np.float32)
    return quality,layout


def consistent(previous,box,layout):
    import numpy as np
    last,ink = previous
    # The paper and the printed pattern must both stand still.
    if max(abs(a-b) for a,b in zip(last,box)) > 480:
        return False
    return float(np.mean(np.abs(layout-ink))) < max(3.,float(ink.mean())*.50)


def clearly_different(previous,box,layout):
    """Screen for a changed layout before the more expensive feature check."""
    import numpy as np
    last,ink=previous
    def aspect(b):
        return (b[2]-b[0])/(b[3]-b[1])
    ratio=aspect(box)/aspect(last)
    # Similar-sized receipts require stronger evidence from the printed pattern.
    limit=.35 if .82<ratio<1.22 else .50
    a,b=layout-layout.mean(),ink-ink.mean()
    magnitude=float(np.linalg.norm(a)*np.linalg.norm(b))
    if magnitude<1:
        return False
    return float(np.sum(a*b))/magnitude<limit


def features(photo,box):
    """Keep a small set of local descriptors for a rotation-resistant duplicate check."""
    import cv2
    import numpy as np
    rect=tuple(round(v*d/10000) for v,d in zip(box,photo.size*2))
    gray=np.asarray(photo.crop(rect).convert("L"))
    orb=cv2.ORB_create(nfeatures=350,edgeThreshold=12,fastThreshold=12)
    return orb.detectAndCompute(gray,None)[1]


def unrelated(old,new):
    import cv2
    if old is None or new is None or min(len(old),len(new))<100:
        return False
    matches=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(old,new,k=2)
    return sum(m.distance<.73*n.distance for m,n in matches)<.03*min(len(old),len(new))


class Tracker:
    """Three stable views for a capture, two empty views to re-arm."""
    def __init__(self):
        self.locked = False
        self.previous = None
        self.marks = None
        self.empty = 0
        self.reset_run()

    def reset_run(self):
        self.first = None
        self.best = 0.
        self.count = 0

    def step(self,photo,boxes):
        def reply(stage,box=None,keep=False):
            return dict(stage=stage,box=box,keep=keep)
        if not boxes:
            self.reset_run()
            self.empty += 1
            if self.empty >= 2:
                self.locked = False
                self.previous = None
                self.marks = None
            return reply("remove" if self.locked else "waiting")
        self.empty = 0
        if len(boxes)>1:
            self.reset_run()
            return reply("remove" if self.locked else "multiple")
        box, = boxes
        l,t,r,b = box
        if min(l,t,10000-r,10000-b) < 65:
            self.reset_run()
            return reply("remove" if self.locked else "edge",box)
        if max(r-l,b-t)<4900 or min(r-l,b-t)<1450:
            self.reset_run()
            return reply("remove" if self.locked else "small",box)
        if min((r-l)*photo.width,(b-t)*photo.height)<960000:
            self.reset_run()
            return reply("remove" if self.locked else "small",box)
        quality,layout = measure(photo,box)
        if quality < 34:
            self.reset_run()
            return reply("remove" if self.locked else "blur",box)
        marks=None
        if self.locked:
            if clearly_different(self.previous,box,layout):
                marks=features(photo,box)
            if not unrelated(self.marks,marks):
                self.reset_run()
                return reply("remove",box)
        if self.first is not None and not consistent(self.first,box,layout):
            self.reset_run()
        if self.first is None:
            self.first = box,layout
        self.count += 1
        keep = quality > self.best
        self.best = max(quality,self.best)
        if self.count == 3:
            self.locked = True
            self.previous=box,layout
            self.marks=features(photo,box) if marks is None else marks
            self.reset_run()
            return reply("capture",box,keep)
        return reply("hold" if self.count==1 else "steady",box,keep)


def watch(app,work,raw,link=None,*,restart=False,recording=False):
    """A dedicated YOLO instance can locate the next sheet while OCR reads the last."""
    from .locate import build_locator
    app.db.profile(work)
    def valid():
        return link is None or (link is app.phone and link.work == work and link.valid())
    if not valid():
        raise Invalid("촬영 연결을 다시 열어 주세요.")
    image = preview(raw)
    with app.live_lock:
        if app.live_model is None:
            app.live_model = build_locator(refine=False)
        owner = link if link is not None else app
        if restart or owner.live_work != work or owner.live_tracker is None or (
                getattr(owner.live_tracker,"recording",False)!=recording):
            owner.live_work = work
            if recording:
                from .movie import MovieTracker
                owner.live_tracker = MovieTracker()
            else:
                owner.live_tracker = Tracker()
        boxes = app.live_model(image)
        if not valid():
            raise Invalid("촬영 연결이 끝났습니다.")
        if recording:
            import os
            if os.getenv("TAXLENS_VIDEO_FIELDS")=="yolo26n":
                return owner.live_tracker.with_support(image,boxes)
        return owner.live_tracker.step(image,boxes)


def scan(app,work,raw,link=None,*,clip=None):
    # A live capture never attests business use. Return only field names, never values.
    extra = {"clip":clip} if clip else {}
    results = app.scan(work,raw,False,link,region=True,**extra)
    missing = set()
    for result in results:
        for issue in result.get("issues",[]):
            for word,key in [("사업자등록번호","business"),("공급가액","supply"),("부가세 확인","vat")]:
                if word in issue:
                    missing.add(key)
    return dict(states=[r["status"] for r in results],missing=sorted(missing))
