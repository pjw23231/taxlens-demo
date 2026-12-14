"""금액 옆 제목을 세 CNN으로 읽어 분류 확률을 평균한다."""
from paths import MODELS
from identifiers import amount
import cv2
from torch import nn
import re
import torch
import numpy as np

RUN = MODELS / "headings"
KEYS = ("supply", "vat", "total", "exempt", "discount", "other")


HEIGHT,WIDTH=48,320
SEEDS=(12,42,77)


def heading(size,box):
    x,y,r,b=box
    margin=round((b-y)*.24)
    return [0,max(0,y-margin),x,min(size[1],b+margin)]


def pixels(gray,box):
    # Always exclude the anchor amount. The crop can include other columns and fragments of adjacent lines.
    x,y,r,b=heading((gray.shape[1],gray.shape[0]),box)
    raw=gray[y:b,x:r]
    return 255-cv2.resize(raw,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA)


def block(a,b):
    return nn.Sequential(nn.Conv2d(a,b,3,padding=1,bias=False),nn.BatchNorm2d(b),nn.SiLU(),
                         nn.Conv2d(b,b,3,padding=1,bias=False),nn.BatchNorm2d(b),nn.SiLU(),
                         nn.MaxPool2d(2))


class HeadingNet(nn.Module):
    def __init__(self,classes=1):
        super().__init__()
        self.layers=nn.Sequential(block(1,12),block(12,20),block(20,32),
            nn.Conv2d(32,48,3,padding=1,bias=False),nn.BatchNorm2d(48),nn.SiLU(),
            nn.AdaptiveMaxPool2d((2,1)),nn.Flatten(),nn.Dropout(.2),nn.Linear(96,classes))

    def forward(self,x):
        return self.layers(x).squeeze(1)


def discount_magnitude(text):
    # A printed minus sign denotes a reduction. This value is never subtracted automatically.
    token = re.sub(r"\s", "", text)
    return amount(re.sub(r"^([Ww₩￦#]?)[−–-]", r"\1", token))


def candidates(im,lines):
    seen=set()
    for l in lines:
        x,y,r,b=l["b"]
        value=discount_magnitude(l["t"])
        if not re.fullmatch(r"[0-9]{1,13}",value) or x<.20*im.width or r<.4*im.width:
            continue
        if min(b-y,r-x)<4 or (x,y,r,b) in seen:
            continue
        seen.add((x,y,r,b))
        yield dict(box=[x,y,r,b],value=value,negative=not bool(amount(l["t"])))


def nets(device):
    result=[]
    for seed in SEEDS:
        net=HeadingNet(len(KEYS))
        net.load_state_dict(torch.load(RUN/f"{seed}.pt",map_location=device,weights_only=True))
        result.append(net.to(device).eval())
    return result


@torch.inference_mode()
def predict(im,lines,models):
    entries=list(candidates(im,lines))
    if not entries:
        return []
    gray=np.asarray(im.convert("L"))
    X=np.stack([pixels(gray,e["box"]) for e in entries])
    x=torch.tensor(X,device=next(models[0].parameters()).device)[:,None].float()/255
    scores=torch.stack([net(x).softmax(1) for net in models],0).mean(0).cpu().tolist()
    for e,s in zip(entries,scores,strict=True):
        e["key"]=KEYS[int(np.argmax(s))]
        e["score"]=max(s)
        e["scores"]=s
    return entries
