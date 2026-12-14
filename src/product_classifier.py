"""품목명 키워드, 유사도와 문자 CNN을 결합한다."""
from paths import PRODUCTS as ROOT
import hashlib
import csv, math, json, unicodedata
from collections import Counter, defaultdict
import torch
from torch import nn
from vat_hint import PRODUCTS

LEDGER = ROOT / "product_labels.csv"


def digest(x):
    return hashlib.sha256(x).hexdigest()


Y="FHA"
HEADS=("keyword","similar","cnn")
WEIGHTS=ROOT/"product_cnn.pt"
PLAN=ROOT/"fit.json"


def labels():
    groups={"train":{},"val":{}}
    with LEDGER.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            g,key,c=r["group"],r["key"],r["category"]
            assert key not in groups[g] and c in "FHABU"
            groups[g][key]=c
    for g,d in groups.items():
        raw=json.loads((ROOT/f"{g}_names.json").read_text("utf8"))
        assert {r["key"] for r in raw}==set(d)
    a,b=groups.values()
    assert all(a[k]==b[k] for k in set(a)&set(b)),[(k,a[k],b[k]) for k in a.keys()&b.keys() if a[k]!=b[k]]
    return {k:c for k,c in a.items() if c in Y}, {k:c for k,c in b.items() if k not in a and c in Y}


def kw(key):
    for t,words in PRODUCTS.items():
        if any(w in key for w in words):
            return {"food":"F","meal":"A"}.get(t,"H")
    return "-"


def jamo(s):
    return unicodedata.normalize('NFD',s)


def grams(s):
    return Counter((mode,w[i:i+n]) for mode,w,k in [(1,s,(1,2)),(2,jamo(s),(2,3,4))]
                   for n in k for i in range(len(w)-n+1))


def feature_id(feature):
    return digest((str(feature[0]) + ":" + feature[1]).encode("utf8"))[:32]


class Near:
    """Cosine retrieval with IDF learned on training strings only."""
    def __init__(self,train):
        self.hashed=False
        self.train=train
        self.df=Counter(t for s in train for t in grams(s))
        self.index=defaultdict(list)
        for s in train:
            for t,w in self.vec(s).items():
                self.index[t].append((s,w))
    def inference_weights(self):
        # Store only feature IDs, category outputs and fitted weights in the demo.
        rows={key:i for i,key in enumerate(self.train)}
        return dict(classes=list(self.train.values()), features={
            feature_id(t):[[rows[k],w] for k,w in values] for t,values in self.index.items()})
    @classmethod
    def from_weights(cls,params):
        obj=cls.__new__(cls)
        obj.hashed=True
        obj.train=params["classes"]
        obj.index=params["features"]
        obj.df=Counter({t:len(entries) for t,entries in obj.index.items()})
        return obj
    def vec(self,s):
        features=grams(s)
        if self.hashed:
            features={feature_id(t):w for t,w in features.items()}
        vec={t:(1+math.log(c))*(1+math.log((1+len(self.train))/(1+self.df[t]))) for t,c in features.items()}
        norm=math.sqrt(sum(w*w for w in vec.values())) or 1.
        return {t:w/norm for t,w in vec.items()}
    def __call__(self,s):
        score=Counter()
        for t,w in self.vec(s).items():
            for neighbor,v in self.index.get(t,()):
                score[neighbor]+=w*v
        if not score:return "-",0.
        match,val=score.most_common(1)[0]
        return self.train[match],min(1.,val)


def encode(xs,vocab):
    return torch.tensor([([vocab.get(c,1) for c in (s+"|"+jamo(s))][:120]+[0]*120)[:120] for s in xs],dtype=torch.long)


class TextCNN(nn.Module):
    def __init__(self,v):
        super().__init__()
        self.emb=nn.Embedding(v+2,48,padding_idx=0)
        self.convs=nn.ModuleList([nn.Conv1d(48,48,k) for k in (1,2,3,5)])
        self.fc=nn.Sequential(nn.Dropout(.35),nn.Linear(192,3))
    def forward(self,x):
        if self.training:
            x=torch.where((torch.rand_like(x,dtype=torch.float32)<.08)&(x>1),1,x)
        h=self.emb(x).transpose(1,2)
        return self.fc(torch.cat([c(h).relu().amax(-1) for c in self.convs],dim=1))


@torch.inference_mode()
def score(net,vocab,x):
    y=net.eval()(encode(x,vocab)).softmax(1)
    return [(Y[i],p) for i,p in zip(y.argmax(1).tolist(),y.amax(1).tolist())]


class Heads:
    def __init__(self):
        public=ROOT/"similarity.json"
        self.cfg=json.loads((public if public.is_file() else PLAN).read_text("utf8"))
        assert digest(WEIGHTS.read_bytes())==self.cfg['weights']
        if public.is_file():
            self.train={}
            self.near=Near.from_weights(self.cfg.pop("model"))
        else:
            assert digest(LEDGER.read_bytes())==self.cfg['labels']
            self.train,_=labels()
            self.near=Near(self.train)
        ck=torch.load(WEIGHTS,map_location="cpu",weights_only=True)
        self.vocab=ck["vocab"]
        self.net=TextCNN(len(self.vocab))
        self.net.load_state_dict(ck["state"])
    def predict(self,s):
        out=dict(keyword=kw(s))
        for h,(k,p) in [("similar",self.near(s)),("cnn",score(self.net,self.vocab,[s])[0])]:
            out[h]=k if len(s)>=2 and p>=self.cfg[h]["threshold"] else "-"
        return out
