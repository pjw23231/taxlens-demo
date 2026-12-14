"""Read a ruled 11 + 10 amount grid. Return review candidates, never inferred totals."""
from functools import lru_cache
import cv2
import numpy as np

WIDTH=1200
COUNTS={"supply":11,"vat":10}


def fit_grid(group):
    # Estimate the repeated pitch, then refit from all observed columns.
    g=np.asarray(sorted(group),float)
    if len(g)<17:
        return
    x,y,w,h=g.T
    height=np.median(h)
    mid=x+w/2
    pitch=np.median(np.diff(mid))
    if not 25<=pitch<=47:
        return
    column=20-np.rint((mid[-1]-mid)/pitch).astype(int)
    ok=(column>=0)&(column<21)&(abs(h/height-1)<.22)&(abs(w/pitch-1)<.24)
    observed=column[ok]
    if len(observed)<17 or len(np.unique(observed))!=len(observed) or not {0,20}.issubset(observed):
        return
    slope,base=np.polyfit(observed,mid[ok],1)
    if np.max(abs(mid[ok]-(base+slope*observed)))>.24*slope:
        return
    if not (.145*WIDTH<base<.29*WIDTH and .75*WIDTH<base+20*slope<.92*WIDTH):
        return
    tilt,top=np.polyfit(observed,y[ok],1)
    if abs(tilt)>.09*slope or np.max(abs(y[ok]-(top+tilt*observed)))>.2*height:
        return
    centers=base+slope*np.arange(21)
    centers[observed]=mid[ok]
    edges=np.r_[centers[0]-slope/2,(centers[1:]+centers[:-1])/2,centers[-1]+slope/2]
    boxes=[[edges[i],top+i*tilt,edges[i+1],top+i*tilt+height] for i in range(21)]
    return dict(score=len(observed)*height,observed=int(len(observed)),
                boxes=np.rint(boxes).astype(int).tolist())


def contours_of_cells(gray):
    # Close dotted rules before finding the cells bounded by lines.
    binary=cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,39,13)
    closed=cv2.morphologyEx(binary,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
    return cv2.findContours(closed,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[0]


def find_grid(gray):
    possible=[]
    for c in contours_of_cells(gray):
        x,y,w,h=cv2.boundingRect(c)
        if (21<=w<=51 and 27<=h<=84 and .30*len(gray)<y<.64*len(gray)
                and .14*WIDTH<x<.92*WIDTH and cv2.contourArea(c)>.72*w*h):
            possible.append((x,y,w,h))
    rows=[]
    for item in sorted(possible,key=lambda z:z[1]):
        if not rows or item[1]-rows[-1][0][1]>13:
            rows.append([])
        rows[-1].append(item)
    hits=[hit for group in rows if (hit:=fit_grid(group))]
    return max(hits,key=lambda p:p["score"],default=None)


def normalize(cell):
    """Distinguish whitespace, ambiguous marks and digits. Return white ink on black."""
    h,w=cell.shape
    y=max(2,round(.10*h))
    x=max(2,round(.10*w))
    inner=cell[y:h-y,x:w-x].astype(np.float32)
    level=float(np.percentile(inner,85))
    dark=np.maximum(0,level-inner)
    peak=float(np.percentile(dark,98.5))
    if peak<24 and dark.max()<45:
        return "blank",None
    mask=(dark>max(22,peak*.32)).astype("uint8")
    _,components,stats,_=cv2.connectedComponentsWithStats(mask,8)
    valid=[i for i,(_,_,a,b,count) in enumerate(stats) if i and count>=4 and
           not (b>=inner.shape[0]*.92 and a<=3) and not (a>=inner.shape[1]*.95 and b<=2)]
    if not valid:
        return ("ambiguous" if peak>=40 else "blank"),None
    foreground=np.isin(components,valid).astype("uint8")
    l,t,a,b=cv2.boundingRect(foreground)
    if (b<.15*h or b<.24*a or a*b<.025*h*w or b>inner.shape[0]*.97
            or foreground.sum()<10 or foreground.mean()>.65):
        return "ambiguous",None
    margin=cv2.dilate(foreground,np.ones((3,3),np.uint8))
    ink=np.clip((dark-peak*.13)/max(1,peak*.82),0,1)*margin
    out=center_ink(ink[t:t+b,l:l+a])
    return ("digit",out) if out is not None else ("ambiguous",None)


def center_ink(patch):
    b,a=patch.shape
    fac=20/max(a,b)
    scaled=cv2.resize(patch,(max(1,round(a*fac)),max(1,round(b*fac))),interpolation=cv2.INTER_LINEAR)
    # Match the centering convention of the training digits.
    moments=cv2.moments(scaled)
    if moments["m00"]<=0:
        return None
    dx=round(13.5-moments["m10"]/moments["m00"])
    dy=round(13.5-moments["m01"]/moments["m00"])
    out=np.zeros((28,28),np.float32)
    ph,pw=scaled.shape
    dx=max(1,min(27-pw,dx))
    dy=max(1,min(27-ph,dy))
    out[dy:dy+ph,dx:dx+pw]=scaled
    return out


@lru_cache(maxsize=1)
def load_model():
    import torch
    from invoice_net import digit_net, WEIGHTS
    model=digit_net()
    model.load_state_dict(torch.load(WEIGHTS,map_location="cpu",weights_only=True))
    return model.eval()


def probabilities(patches):
    import torch
    inputs=torch.from_numpy(np.stack(patches))[:,None]
    with torch.inference_mode():
        return load_model()(inputs).softmax(1).numpy()


def assemble(cells):
    """Require a contiguous right-aligned number. Never fill gaps with zeros."""
    used=list(cells)
    while used and used[0]["state"]=="blank":
        used.pop(0)
    if not used:
        return "", "blank"
    if any(c["state"]!="digit" for c in used):
        return "", "review"
    if len(used)>1 and used[0]["digit"]=="0":
        return "", "review"
    return "".join(c["digit"] for c in used),"candidate"


def infer(photo):
    if photo.width<400 or not 1.1<=photo.width/photo.height<=2.25:
        return
    resized=photo.convert("L").resize((WIDTH,round(WIDTH*photo.height/photo.width)))
    gray=np.asarray(resized)
    grid=find_grid(gray)
    if not grid:
        return
    cells=[]
    patches=[]
    positions=[]
    for rect in grid["boxes"]:
        x,y,r,b=rect
        state,img=normalize(gray[y:b,x:r])
        if img is not None:
            positions.append(len(cells))
            patches.append(img)
        cells.append(dict(box=[round(z*photo.width/WIDTH) for z in rect],state=state,digit="",score=None))
    if patches:
        from invoice_net import MIN_SCORE
        prob=probabilities(patches)
        for j,p in zip(positions,prob):
            best=int(p.argmax())
            cells[j].update(digit=str(best),score=round(float(p[best]),5),
                            state="digit" if float(p[best])>=MIN_SCORE else "uncertain")
    data=dict(observed=grid["observed"],fields={})
    head=0
    for key,n in COUNTS.items():
        blocks=cells[head:head+n]
        value,status=assemble(blocks)
        data["fields"][key]=dict(cells=blocks,value=value,status=status)
        head+=n
    return data


def proposals(sheet, ocr):
    """Preserve all OCR evidence and attach optional, non-authoritative suggestions."""
    if sheet is None or not ocr or not ocr.get("detected"):
        return None
    if any("수정" in flag or "영세율" in flag or "음수" in flag for flag in ocr["flags"]):
        return None
    if any(str(v).startswith("-") or v=="영세율" for v in ocr["values"].values()):
        return None
    grid=infer(sheet)
    if not grid:
        return None
    grid["extra"]={}
    grid["conflicts"]=[]
    for key,field in grid["fields"].items():
        value=field["value"]
        original=ocr["values"].get(key)
        if original and value and original!=value:
            grid["conflicts"].append(key)
        elif value and not original:
            grid["extra"][key]=value
    if grid["conflicts"]:
        grid["extra"].clear()
    return grid
