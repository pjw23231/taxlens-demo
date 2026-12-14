"""영수증 경계 모델을 고르고 영역을 자른 뒤 기울기를 보정한다."""
import os
from paths import MODELS, BASE
from math import atan, degrees
import cv2
import numpy as np
from PIL import Image

PAPER_MODEL = os.environ.get("TAXLENS_PAPER_MODEL", "yolo26n")
WEIGHTS = {
    "yolo26n": MODELS / "receipt_yolo26n.pt",
    "yolo11n": BASE / "training" / "runs" / "phone" / "weights" / "best.pt",
}[PAPER_MODEL]


def slope(gray):
    """Find the slope that best lines up text components, excluding paper edges."""
    h,w=gray.shape
    if min(h,w)<80:
        return 0.
    small=cv2.resize(gray,(500,round(500*h/w)),interpolation=cv2.INTER_AREA)
    binary=cv2.adaptiveThreshold(small,255,cv2.ADAPTIVE_THRESH_MEAN_C,cv2.THRESH_BINARY_INV,21,14)
    _,_,stats,_=cv2.connectedComponentsWithStats(binary)
    pts=[(x+sw*.5,y+sh*.5) for x,y,sw,sh,area in stats[1:]
         if 3<=sw<45 and 5<=sh<35 and area>13 and 32<x<451]
    if len(pts)<36:
        return 0.
    x,y=np.array(pts).T
    def objective(m):
        counts=np.bincount(np.rint((y-x*m+130)/3).astype(int)).astype(float)
        return np.sum(counts**2)+np.sum(counts[1:]*counts[:-1])
    m=max(np.arange(-.22,.221,.004),key=objective)
    return round(degrees(atan(m)),2) if objective(m)>1.028*objective(0.) else 0.


def prepare(photo,box):
    x,y,r,b=box
    pad=max(8,int((r-x)*.035))
    x,y=max(0,x-pad),max(0,y-pad)
    cut=photo.crop((x,y,min(photo.width,r+pad),min(photo.height,b+pad)))
    cut.thumbnail((960,2400))
    gray=np.array(cut.convert("L"))
    k=max(9,cut.width//35)
    background=cv2.dilate(gray,cv2.getStructuringElement(cv2.MORPH_RECT,(k,k)))
    background=cv2.blur(background,(k,k))
    norm=cv2.divide(gray,background,scale=255)
    angle=slope(norm)
    contrast=np.percentile(norm[::3,::3],5)
    gain=min(2.5,max(1.,160/max(255-contrast,1)))
    clean=np.clip(255-(255-norm.astype(np.float32))*gain,0,255).astype('uint8')
    w,h=cut.size
    mat=cv2.getRotationMatrix2D((w/2,h/2),angle,1.)
    W,H=np.ceil(np.abs(mat[:,:2])@[w,h]).astype(int)
    mat[:,2]+=((W-w)/2,(H-h)/2)
    fixed=cv2.warpAffine(clean,mat,(W,H),borderValue=255)
    inverse=cv2.invertAffineTransform(mat)
    sx,sy=(min(photo.width,r+pad)-x)/w,(min(photo.height,b+pad)-y)/h

    def restore(rect):
        l,t,u,v=rect
        pts=np.array([[l,t,1],[l,v,1],[u,t,1],[u,v,1]])@inverse.T
        pts=np.clip(pts*[sx,sy]+[x,y],[0,0],photo.size)
        return np.rint(np.r_[pts.min(0),pts.max(0)]).astype(int).tolist()
    return Image.fromarray(fixed).convert("RGB"),restore,angle
