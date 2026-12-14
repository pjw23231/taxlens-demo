"""PC recordings. Use multiple views only for one tracked sheet, never across cuts."""
import re
import struct
import numpy as np
from .live import Tracker,measure,features,unrelated,clearly_different
from .records import Invalid,id_ok
from .scan import decode

# Box coordinates are relative to the frame, in ten-thousandths.
EDGE = 65
NEAR_EDGE = 2 * EDGE
PARTIAL_QUALITY = 80


def long_end(photo,box,margin):
    """Which end of a tall receipt is near the frame? Never bridge a side cut."""
    l,t,r,b=box
    if l<EDGE or 10000-r<EDGE or (t<margin)==(10000-b<margin):
        return None
    w=(r-l)*photo.width/10000
    h=(b-t)*photo.height/10000
    if b-t<7500 or h<1.65*w or w<150:
        return None
    return "top" if t<margin else "bottom"


def similarity(a,b):
    a,b=a-a.mean(),b-b.mean()
    scale=float(np.linalg.norm(a)*np.linalg.norm(b))
    return float(np.sum(a*b))/scale if scale>1 else 0.


def same_sheet(old,new,clipped=False):
    """Repeated, distinctive printed details must agree even if the camera moved."""
    import cv2
    if old is None or new is None or min(len(old),len(new))<80:
        return False
    matches=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(old,new,k=2)
    # With an end missing there is no third view to rule out motion or a fold.
    minimum=.30 if clipped else .08
    return sum(m.distance<.73*n.distance for m,n in matches)>=minimum*min(len(old),len(new))


class MovieTracker(Tracker):
    """Follow printed content in recorded files. The live camera still asks for full edges."""
    recording=True

    def __init__(self, *, allow_gap=True):
        super().__init__()
        self.allow_gap=allow_gap

    def reset_run(self):
        super().reset_run()
        self.gap=False

    def with_support(self,photo,boxes):
        """Allow ONE following recording frame to corroborate a partial capture.

        The normal tracker consumes it once even if it is the next receipt.
        The extra image is never a new capture or a substitute for the primary.
        """
        check=getattr(self,"support_next",False)
        self.support_next=False
        out=self.step(photo,boxes)
        if out["stage"]=="capture" and out.get("clipped"):
            out["checkNext"]=self.support_next=True
        elif check and out["stage"]=="remove" and self.locked and len(boxes)==1:
            box=boxes[0]
            last,ink=self.previous
            end=long_end(photo,box,NEAR_EDGE)
            if (end and long_end(photo,last,NEAR_EDGE)==end and
                    max(abs(x-y) for x,y in zip(box,last))<=950):
                quality,layout=measure(photo,box)
                if (quality>=PARTIAL_QUALITY and similarity(ink,layout)>=.73 and
                        same_sheet(self.marks,features(photo,box),True)):
                    out["support"]=True
        return out

    def _same_end_strip(self,photo,boxes):
        """A second box can be an end fragment. Never crop this ambiguous frame."""
        if (not self.allow_gap or self.gap or self.count!=1 or len(boxes)!=2
                or not self.end or self.best<PARTIAL_QUALITY):
            return False
        main,strip=sorted(boxes,key=lambda b:b[3]-b[1],reverse=True)
        if long_end(photo,main,NEAR_EDGE)!=self.end:
            return False
        l,t,r,b=main
        x,y,u,v=strip
        if not (0<v-y<=.12*(b-t) and .65*(r-l)<=u-x<=r-l and x>=l and u<=r):
            return False
        if (y if self.end=="top" else 10000-v)>=EDGE or min(b,v)-max(t,y)<.90*(v-y):
            return False
        last,ink=self.first
        if max(abs(p-q) for p,q in zip(last,main))>500:
            return False
        quality,layout=measure(photo,main)
        return (quality>=PARTIAL_QUALITY and similarity(ink,layout)>=.85
                and same_sheet(self.anchor,features(photo,main),True))

    def step(self,photo,boxes):
        if len(boxes)!=1:
            if self._same_end_strip(photo,boxes):
                self.gap=True
                # The PC sampler retains its prior crop on a steady reply with no box.
                return dict(stage="steady",keep=False,skipped=True)
            return super().step(photo,boxes)
        self.empty=0
        box,=boxes
        l,t,r,b=box
        w,h=(r-l)*photo.width/10000,(b-t)*photo.height/10000
        edge=min(l,t,10000-r,10000-b)<EDGE
        end=long_end(photo,box,EDGE if edge else NEAR_EDGE)
        clipped=edge and end is not None
        def reject(stage):
            self.reset_run()
            return dict(stage="remove" if self.locked else stage,box=box,keep=False)
        if edge and not clipped:
            return reject("edge")
        small=max(r-l,b-t)<4900
        if max(r-l,b-t)<4000 or min(r-l,b-t)<1450 or min(w,h)<(145 if small else 96):
            return reject("small")
        quality,layout=measure(photo,box)
        if quality<(PARTIAL_QUALITY if clipped else 55 if small else 34):
            return reject("blur")
        marks=features(photo,box)
        if self.locked:
            if not clearly_different(self.previous,box,layout) or not unrelated(self.marks,marks):
                return reject("remove")
        if self.first is not None:
            last,ink=self.first
            # At the border, a few pixels of box jitter can toggle the cut flag.
            # Allow a two-view pair only at the SAME end with at least one
            # genuinely clipped view. Both must satisfy all partial-view checks.
            partial=self.clipped or clipped
            matching_end=(self.count==1 and end is not None and self.end==end
                          and min(self.best,quality)>=PARTIAL_QUALITY)
            if ((self.gap and not partial) or (partial and not matching_end)
                    or max(abs(a-b) for a,b in zip(last,box))>(500 if self.gap else 950)
                    or similarity(ink,layout)<(.85 if self.gap else .73 if partial else .68)
                    or not same_sheet(self.anchor,marks,partial)):
                self.reset_run()
            else:
                clipped=partial
        if self.first is None:
            self.first=box,layout
            self.clipped=clipped
            self.end=end
            self.anchor=marks
        self.count+=1
        keep=quality>self.best
        self.best=max(quality,self.best)
        # Partial views are short. Require two strong, matching views, plus an explicit warning.
        if self.count>=(2 if clipped else 3):
            self.locked=True
            self.previous=box,layout
            self.marks=marks
            self.reset_run()
            return dict(stage="capture",box=box,keep=keep,clipped=clipped)
        return dict(stage="hold" if self.count==1 else "steady",box=box,keep=keep)


def unpack(raw):
    """One byte indicating a clipped end, then two or three length-prefixed JPEG crops."""
    if not raw or raw[0] not in (0,1):
        raise Invalid("영상 묶음을 확인하세요.")
    pos=1
    frames=[]
    while pos+4<=len(raw) and len(frames)<3:
        size=struct.unpack_from(">I",raw,pos)[0]
        pos+=4
        if not 2<size<=len(raw)-pos or raw[pos:pos+3]!=b"\xff\xd8\xff":
            raise Invalid("영상 컷을 확인하세요.")
        frames.append(raw[pos:pos+size])
        pos+=size
    if pos!=len(raw) or len(frames)<2:
        raise Invalid("연속된 영상 컷이 필요합니다.")
    return frames[0],(bool(raw[0]),[f for f in frames[1:] if f!=frames[0]])


def header_number(lines,height):
    """Read a checksum-valid number only in a supplier-like header, as a hint."""
    from .orientation import header_suggestion,NUMBER
    standard=header_suggestion(lines)
    if standard:
        return standard
    found=[]
    for line in lines:
        s=line["t"]
        for m in NUMBER.finditer(s):
            number=re.sub(r"\D","",m[0])
            if not id_ok(number):
                continue
            # A bare 10-digit number next to TEL may be a registration number.
            if (line["b"][1]>.30*height or line["score"]<.9 or s[:m.start()].strip()
                    or not re.match(r"\s*TE[L1I]\s*[:.]",s[m.end():],re.I)
                    or re.search("고객|구매자|공급받|주문|승인|카드|회원",s)):
                return None
            found.append((number,line["b"]))
    return found[0] if len(found)==1 else None


def price_rows(lines,width,*,min_score=.93):
    """Find adjacent, aligned numeric rows. No total, rate or calculated amount."""
    from direct_reader import aligned,compact,parse_number,neighboring,heading,MINUS
    prices=[]
    for line in lines:
        box=line["b"]
        value=parse_number(line["t"])
        if not value or value=="0" or line["score"]<min_score or box[0]<width*.5:
            continue
        labels=sorted([u for u in lines if u["b"][2]<=box[0]+3 and aligned(u["b"],box)],
                      key=lambda u:u["b"][0])
        text=compact("".join(u["t"] for u in labels))
        if any(c in text for c in MINUS) or re.search(r"\d|면세|할인|취소|반품|총액|합계|할부|결제|승인|청구|공제|합산|과세제외",text):
            continue
        name=re.sub("[^가-힣A-Z]","",text)
        left=labels[0]["b"][0] if labels else round(width*.12)
        prices.append((value,box,name,[left,box[1],box[2],box[3]]))
    pairs=[]
    for a in prices:
        for b in prices:
            if not neighboring(a[1],b[1]):
                continue
            # A fuzzy heading alone never populates an input. Both printed values must
            # occur in a second view with the same layout and a matching VAT heading.
            if not (heading(b[2])=="vat" or re.fullmatch("부[가-힣]{1,3}세I?",b[2])):
                continue
            strong=heading(a[2])=="supply" or a[2].endswith("과세물품가액")
            sale=bool(re.fullmatch("[가-힣]매금액|매출금액|순매출",a[2]))
            # Card slips often have a third row for service. Keep a damaged sales
            # heading only as a comparison possibility, never as a taxable amount.
            weak=bool(re.fullmatch("[가-힣]{1,2}금액",a[2]))
            if not (strong or sale or weak or not a[2]):
                continue
            tag="supply" if strong else "sale" if sale else "uncertain" if weak else ""
            pairs.append(((a[0],b[0]),(a[3],b[3]),tag))
    return pairs[0] if len(pairs)==1 else None


def zero_service(lines,pair):
    from direct_reader import aligned,compact,parse_number
    if not pair:
        return False
    x,y,r,b=pair[1][1]
    for u in lines:
        box=u["b"]
        if (parse_number(u["t"])=="0" and u["score"]>=.9 and abs(box[2]-r)<b-y
                and .45*(b-y)<(box[1]+box[3]-y-b)/2<1.65*(b-y)):
            if any("봉사" in compact(label["t"]) and label["b"][2]<box[0]
                   and aligned(label["b"],box) for label in lines):
                return True
    return False


def compare_views(page,photo,clipped,other_images,read_lines):
    """Recheck printed amounts in one tracked sheet. Never approve or create a row."""
    from vat_hint import receipt_signals
    from .records import values
    if len(page["rows"])!=1 or page["rows"][0].get("kind")!="receipt":
        return
    row=page["rows"][0]
    flags=row["flags"]
    blocked=bool(flags)
    if clipped:
        flags.append("긴 영수증의 끝이 잘렸어요. 영상 원본에서 제목과 금액을 확인하세요.")
    old=values(row["values"])
    if all(old.values()) or row.get("documentClues",{}).get("table"):
        return
    # Avoid using region coordinates from a rotated or multi-sheet view.
    if photo.width>=1.25*photo.height or row["box"][:2]!=[0,0]:
        return
    views=[(read_lines(photo),photo.size)]
    for raw in dict.fromkeys(other_images):
        alt=decode(raw)
        views.append((read_lines(alt),alt.size))
    if len(views)<2:
        return
    from .orientation import NUMBER
    seen={re.sub(r"\D","",m[0]) for lines,_ in views for line in lines
          for m in NUMBER.finditer(line["t"])}
    if len({v for v in seen if id_ok(v)} | ({old["business"]} if old["business"] else set()))>1:
        flags.append("영상에서 서로 다른 번호를 읽었어요. 원본 한 장씩 대조하세요.")
        return
    ids=[header_number(lines,size[1]) for lines,size in views]
    _,_,w,h=row["box"]
    def suggest(key,number,box):
        if old[key] or key in row.get("columnHints",{}):
            return
        row.setdefault("columnHints",{})[key]=number
        row["regions"][key]=[round(v*s) for v,s in zip(box,(w/photo.width,h/photo.height)*2)]
        row.setdefault("movieHints",[]).append(key)
    if ids[0] and sum(bool(v) for v in ids)>=2 and len({v[0] for v in ids if v})==1:
        suggest("business",*ids[0])
    signals=[row.get("vatSignals",{})]+[receipt_signals(lines) for lines,_ in views]
    if (blocked or (old["supply"] and old["vat"]) or
            any(sig.get("reversal") or sig.get("exemptOnly") or sig.get("exemptText") for sig in signals)):
        return
    from .movie_layout import apply_printed
    if apply_printed(row,views,old,(w/photo.width,h/photo.height)*2):
        return
    pairs=[price_rows(lines,size[0]) for lines,size in views]
    supported=[p for p in pairs if p]
    if not pairs[0] or len(supported)<2 or len({p[0] for p in supported})!=1:
        return
    labels={p[2] for p in supported if p[2]}
    sale=bool(labels and labels<={"sale","uncertain"} and signals[0].get("payment")=="card"
              and ("sale" in labels or any(zero_service(v[0],p) for v,p in zip(views,pairs))))
    if labels!={"supply"} and not sale:
        return
    amounts,regions,_=pairs[0]
    keys=("supply","vat")
    if any((old[k] or row.get("columnHints",{}).get(k)) not in ("",None,v) for k,v in zip(keys,amounts)):
        return
    for k,v,area in zip(keys,amounts,regions):
        suggest(k,v,area)
    flags.append("판매금액이나 순매출이 과세분인지 확인하세요. 반복된 금액은 대조 후보예요." if sale else
                 "금액 제목이 흐려요. 여러 컷에서 같은 숫자를 찾았으니 원본과 대조하세요.")
