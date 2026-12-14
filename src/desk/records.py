"""Local records. Candidate rows, pending review and transient skips are kept distinct."""
import base64
import ctypes
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import re
import secrets
import sqlite3
import threading
import time

from nacl.secret import SecretBox
from PIL import Image
import quickjs
from . import BASE


class Invalid(ValueError):
    pass


def protect(raw,opening=False):
    """Windows DPAPI, current user. No UI or machine-wide key."""
    from ctypes import wintypes as w
    class Blob(ctypes.Structure):
        _fields_=[("cbData",w.DWORD),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
    buf=(ctypes.c_ubyte*len(raw)).from_buffer_copy(raw)
    src=Blob(len(raw),buf)
    dst=Blob()
    dll=ctypes.windll.crypt32
    fn=dll.CryptUnprotectData if opening else dll.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,w.DWORD,ctypes.POINTER(Blob)]
    fn.restype=w.BOOL
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise OSError("Windows 사용자 키를 열 수 없습니다.")
    try:
        return ctypes.string_at(dst.pbData,dst.cbData)
    finally:
        free=ctypes.windll.kernel32.LocalFree
        free.argtypes=[ctypes.c_void_p]
        free.restype=ctypes.c_void_p
        free(dst.pbData)


def setup_key(folder):
    folder.mkdir(parents=True,exist_ok=True)
    key=folder/"user.key"
    if key.exists():
        return protect(key.read_bytes(),True)
    if (folder/"receipts.sqlite").exists():
        raise Invalid("기존 자료의 키가 없습니다. 새 키를 만들지 않았습니다.")
    raw=secrets.token_bytes(32)
    with key.open("xb") as f:
        f.write(protect(raw))
    return raw


RULES=(BASE/"web"/"vat_rules.js").read_text("utf8")


def rules():
    c=quickjs.Context()
    c.set_memory_limit(8*1024*1024)
    c.eval(RULES)
    return c


OPTIONS=json.loads(rules().eval("JSON.stringify({industries:VatRules.industries,taxes:VatRules.taxTypes,goods:VatRules.goods})"))


def screen(q):
    c=rules()
    return json.loads(c.eval("JSON.stringify(VatRules.screen("+json.dumps(q,ensure_ascii=True)+"))"))


def digits(text, business=False):
    t=str(text if text is not None else "").strip()
    if business:
        return t.replace("-","") if re.fullmatch(r"[0-9]{3}-?[0-9]{2}-?[0-9]{5}",t) else ""
    if not re.fullmatch(r"(?:[0-9]{1,13}|[0-9]{1,3}(?:,[0-9]{3}){1,4})",t):return ""
    t=t.replace(",","")
    return str(int(t)) if len(t)<=13 else ""


def id_ok(s):
    return (bool(re.fullmatch(r"[0-9]{10}",s)) and len(set(s))>1
            and (sum(int(a)*b for a,b in zip(s,(1,3,7,1,3,7,1,3,5,1)))+int(s[8])//2)%10==0)


def values(v):
    return {k:digits(v.get(k),k=="business") for k in ("business","supply","vat")}


def missing(v,*,invoice=False):
    issues=[]
    if not id_ok(v["business"]):issues.append("공급자 사업자등록번호 확인")
    if v["supply"] in ("","0"):issues.append("공급가액 확인" if invoice else "과세분 공급가액 확인")
    if v["vat"] in ("","0"):issues.append("부가세 확인")
    return issues


def invoice_values(raw, *, manual=False):
    """Keep signs and zero-rate text visible. Never treat the buyer as the supplier."""
    out={}
    for k in ("business","buyer","date","supply","vat"):
        s=str(raw[k] if raw.get(k) is not None else "").strip()
        if k in ("business","buyer"):
            v=digits(s,True)
        elif k=="date":
            v=re.sub(r"[.-]","",s) if re.fullmatch(r"[0-9]{4}([.-]?)[0-9]{2}\1[0-9]{2}",s) else ""
        elif k=="vat" and s=="영세율":
            v=s
        elif s.startswith("-"):
            number=digits(s[1:])
            v="-"+number if number else ""
        else:
            v=digits(s)
        if manual and s and not v:
            raise Invalid({"business":"공급자 번호 10자리를 확인하세요.","buyer":"공급받는 자 번호 10자리를 확인하세요.",
                           "date":"작성일은 연월일 8자리로 입력하세요."}.get(k,"금액 형식을 확인하세요."))
        out[k]=v
    return out


def invoice_checks(v):
    from datetime import date
    issues=missing(v,invoice=True)
    if not id_ok(v["buyer"]):issues.append("공급받는 자 등록번호 확인")
    if v["business"] and v["business"]==v["buyer"]:issues.append("두 등록번호가 같아요")
    try:
        s=v["date"]
        date(int(s[:4]),int(s[4:6]),int(s[6:]))
    except ValueError:
        issues.append("작성일 확인")
    if any(not v[k].isascii() or not v[k].isdecimal() or int(v[k])<=0 for k in ("supply","vat")):
        issues.append("양수 금액 두 항목 확인")
    return issues


def invoice_review(d):
    issues=list(d["alerts"])+invoice_checks(d["values"])
    if d.get("duplicate"):issues.insert(0,"같은 공급자·금액의 증빙 대조")
    issues.append("원본과 홈택스 반영 여부 확인")
    return list(dict.fromkeys(issues))


def grade_invoice(r):
    v=invoice_values(r["values"])
    flags=[s for s in r["flags"] if s not in ("양쪽 등록번호 확인 필요","작성일·요약 금액 확인 필요")]
    blocked=any(x in flag for flag in flags for x in ("수정 문서","영세율","음수"))
    blocked=blocked or v["vat"] in ("영세율","0") or any(v[k].startswith("-") for k in ("supply","vat"))
    if blocked:flags.append("수정·음수·영세율·세액 0원은 별도 검토")
    d=dict(kind="invoice",values=v,category="세금계산서",payment="매입 자료",
           label="원본 대조",reason="공급자와 공급받는 자를 구분하고 기존 신고 자료와 대조하세요.",
           status="review",verified=False,confirmed=False,reversal=False,blocked=blocked,
           alerts=flags,methods=r.get("methods",{}),evidence=r.get("evidence",{}))
    d["issues"]=invoice_review(d)
    return d

def packed(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()


def make_preview(photo,r):
    x,y,a,b=map(int,r["box"])
    pad=max(5,(a-x)//25)
    x,y=max(0,x-pad),max(0,y-pad)
    a,b=min(photo.width,a+pad),min(photo.height,b+pad)
    if a<=x or b<=y:raise Invalid("영수증 영역을 확인하세요.")
    crop=photo.crop((x,y,a,b))
    rects={}
    for k,box in r.get("regions",{}).items():
        if k in ("business","buyer","date","supply","vat") and box:
            l,t,u,v=box
            rects[k]=[(l-x)/(a-x),(t-y)/(b-y),(u-l)/(a-x),(v-t)/(b-y)]
    stream=io.BytesIO()
    crop.save(stream,"JPEG",quality=91)
    return stream.getvalue(),rects


def new_id():
    return secrets.token_hex(12)


class Store:
    def __init__(self,folder=None):
        self.lock=threading.RLock()
        self.transient={}
        self.demo=folder is None
        self.secret=SecretBox(secrets.token_bytes(32) if self.demo else setup_key(folder))
        self.db=sqlite3.connect(":memory:" if self.demo else folder/"receipts.sqlite",check_same_thread=False,timeout=10)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS work(id TEXT PRIMARY KEY, profile BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS slip(id TEXT PRIMARY KEY,work TEXT NOT NULL REFERENCES work(id),
              ver INTEGER NOT NULL, sig BLOB NOT NULL, data BLOB NOT NULL, image BLOB NOT NULL,
              UNIQUE(work,sig));
        """)
        if self.demo:
            self.add_work("시연용 IT 회사","예시 자료","desk","regular")
            self.add_work("시연용 음식점","예시 자료","food","regular")

    def close(self):
        with self.lock:self.db.close()

    def enc(self,obj):
        return bytes(self.secret.encrypt(packed(obj)))

    def dec(self,value):
        return json.loads(self.secret.decrypt(value))

    def digest(self,value):
        return hashlib.blake2b(value.encode(),key=bytes(self.secret),digest_size=24).digest()

    def add_work(self,name,period,industry,tax):
        if (not isinstance(name,str) or not 1<=len(name.strip())<=36
            or not isinstance(period,str) or not 1<=len(period.strip())<=28
            or not industry or industry not in OPTIONS["industries"] or not tax or tax not in OPTIONS["taxes"]):
            raise Invalid("작업명과 신고 기간, 업종, 과세유형을 모두 선택하세요.")
        w=dict(id=new_id(),name=name.strip(),period=period.strip(),industry=industry,tax=tax)
        with self.lock,self.db:
            for old in self.works():
                if (old["name"],old["period"])==(w["name"],w["period"]):
                    raise Invalid("같은 이름과 기간의 작업이 있습니다. 기존 작업을 열어 주세요.")
            self.db.execute("INSERT INTO work VALUES(?,?)",(w["id"],self.enc(w)))
        return w

    def works(self):
        with self.lock:
            return [self.dec(x[0]) for x in self.db.execute("SELECT profile FROM work ORDER BY rowid DESC")]

    def profile(self,w):
        with self.lock:
            row=self.db.execute("SELECT profile FROM work WHERE id=?",(w,)).fetchone()
            if not row:raise Invalid("신고 작업을 선택하세요.")
            return self.dec(row[0])

    def expire(self):
        now=time.monotonic()
        for i,x in list(self.transient.items()):
            if now>x[0]:self.transient.pop(i)

    def public(self,d):
        return {"kind":"receipt",**{k:v for k,v in d.items() if k not in ("approval","signature")}}

    def rows(self,w):
        with self.lock:
            self.profile(w)
            self.expire()
            saved=[self.public(self.dec(x[0])) for x in self.db.execute("SELECT data FROM slip WHERE work=? ORDER BY rowid",(w,))]
            return saved+[self.public(d) for _,d,_ in self.transient.values() if d["work"]==w]

    def preview(self,w,i):
        with self.lock:
            self.expire()
            if i in self.transient and self.transient[i][1]["work"]==w:
                return self.transient[i][2]
            r=self.db.execute("SELECT image FROM slip WHERE id=? AND work=?",(i,w)).fetchone()
            if not r:raise Invalid("사진을 찾지 못했습니다.")
            return self.secret.decrypt(r[0])

    def duplicate(self,w,d):
        v=d["values"]
        if not v["business"]:return None
        for row in self.db.execute("SELECT data FROM slip WHERE work=? AND id<>?",(w,d["id"])):
            old=self.dec(row[0])
            prev=old["values"]
            if prev["business"]!=v["business"]:continue
            if "invoice" in (old.get("kind"),d.get("kind")):
                # A receipt may evidence the same purchase. Require review, never merge it.
                if v.get("date") and prev.get("date") and v["date"]!=prev["date"]:continue
                if all(v[k] and v[k]==prev[k] for k in ("supply","vat")):return old
            elif d["approval"] and old["approval"]==d["approval"]:
                return old
        return None

    def grade(self,w,r,attested):
        if r.get("kind")=="invoice":
            return grade_invoice(r)
        v=values(r.get("values",{}))
        sig=r.get("vatSignals") or {}
        hint=r.get("expenseHint") or {}
        flags=list(r.get("flags",[]))
        if sig.get("reversal"):flags.insert(0,"취소·반품 표시 확인")
        if sig.get("payment") not in ("card","expense"):flags.append("결제 증빙 확인")
        if sig.get("exemptText") and not sig.get("exemptOnly"):flags.append("면세 표시와 과세 부분 대조")
        if r.get("mixedAlert"):flags.append("서로 다른 품목이나 비식품 단서 확인")
        checks=missing(v)
        q=dict(industry=w["industry"],tax=w["tax"],category=hint.get("category",""),signals=sig,
               supply=v["supply"],vat=v["vat"],warning=" · ".join(r.get("flags",[])),ready=False)
        rule=screen(q)
        hold=not sig.get("reversal") and not r.get("flags") and (
            w["tax"]=="exempt" or (rule["state"]=="exempt" and sig.get("exemptOnly")) or
            (rule["state"]=="zero" and v["vat"]=="0" and not sig.get("exemptText")))
        ok=rule["state"]=="likely" and not flags and not checks and w["tax"]=="regular"
        if not attested:flags.append("홈택스 미반영·업무용 증빙 확인")
        if rule["state"]!="likely" and not hold:flags.append("업종·사용 목적 확인")
        status="skip" if hold else "ready" if ok and attested else "review"
        return dict(kind="receipt",values=v,category=OPTIONS["goods"].get(q["category"] or "other","품목 미상"),
                    label=rule["label"],reason=rule["reason"],issues=[] if hold else list(dict.fromkeys(checks+flags)),
                    payment=rule["paymentLabel"],reversal=bool(sig.get("reversal")),status=status,
                    confirmed=bool(attested and status=="ready"),verified=False)

    def shelve(self,d,image):
        self.expire()
        if len(self.transient)>=80:
            self.transient.pop(next(iter(self.transient)))
        self.transient[d["id"]]=(time.monotonic()+1200,d,image)

    def insert(self,d,image):
        self.db.execute("INSERT INTO slip VALUES(?,?,?,?,?,?)",(d["id"],d["work"],d["version"],
            bytes.fromhex(d["signature"]),self.enc(d),bytes(self.secret.encrypt(image))))

    def ingest(self,w,page,attested=False):
        profile=self.profile(w)
        if not page["rows"]:return page.get("notices",[])
        buf=base64.b64decode(page["photo"].split(",",1)[1])
        photo=Image.open(io.BytesIO(buf)).convert("RGB")
        results=[]
        staged=[]
        with self.lock,self.db:
            self.expire()
            for r in page["rows"]:
                image,regions=make_preview(photo,r)
                signature=self.digest(w+"/"+r["signature"])
                old=self.db.execute("SELECT id FROM slip WHERE work=? AND sig=?",(w,signature)).fetchone()
                if old or any(x["signature"]==signature.hex() for _,x,_ in self.transient.values()):
                    results.append(dict(kind=r.get("kind","receipt"),status="duplicate",label="이미 받은 사진",issues=[]))
                    continue
                d=self.grade(profile,r,attested)
                if d["kind"]=="receipt" and d["status"]=="review" and r.get("columnHints"):
                    d["columnHints"]=r["columnHints"]
                    if r.get("movieHints"):d["movieHints"]=r["movieHints"]
                d.update(id=new_id(),version=1,work=w,stamp=datetime.now(timezone(timedelta(hours=9))).strftime("%m/%d %H:%M"),regions=regions,
                         signature=signature.hex(),approval=r.get("approvalKey",""),duplicate="",source="자동 판독")
                other=self.duplicate(w,d)
                if other:
                    d.update(status="review",confirmed=False,duplicate=other["id"])
                    d["issues"].insert(0,"같은 공급자·금액의 증빙 대조" if "invoice" in (other.get("kind"),d["kind"])
                                       else "같은 공급자·승인번호가 있습니다")
                if d["status"]=="skip":staged.append((d,image))
                else:self.insert(d,image)
                results.append(dict(kind=d["kind"],status=d["status"],label=d["label"],issues=d["issues"],
                                    category=d["category"],reason=d["reason"]))
        with self.lock:
            for d,image in staged:self.shelve(d,image)
        return results+page.get("notices",[])

    def edit(self,w,i,ver,op,data):
        with self.lock,self.db:
            profile=self.profile(w)
            self.expire()
            row=self.db.execute("SELECT * FROM slip WHERE id=? AND work=?",(i,w)).fetchone()
            if not row:
                x=self.transient.get(i)
                if not x or x[1]["work"]!=w or op!="restore" or x[1]["version"]!=ver:
                    raise Invalid("이미 변경되었거나 임시 보관 시간이 끝났습니다. 새로고침하세요.")
                d={**x[1],"status":"review","version":ver+1,"confirmed":False,
                   "issues":["입력 대상과 원본을 다시 확인하세요."]}
                if d.get("kind")=="invoice":d["issues"]=invoice_review(d)
                self.insert(d,x[2])
                self.transient.pop(i)
                return
            if row["ver"]!=ver:raise Invalid("다른 화면에서 변경됐습니다. 새로고침하세요.")
            d=self.dec(row["data"])
            invoice=d.get("kind")=="invoice"
            d["version"]+=1
            if op=="exclude":
                d.update(status="skip",confirmed=False,issues=["직접 입력 목록에서 제외했습니다."])
                self.shelve(d,self.secret.decrypt(row["image"]))
                self.db.execute("DELETE FROM slip WHERE id=?",(i,))
                return
            if op in ("check","draft"):
                if d["status"]!="review":raise Invalid("확인 필요 목록에서 검토하세요.")
                if invoice and d["blocked"]:
                    raise Invalid("수정·음수·영세율·세액 0원 표시는 별도로 검토하세요.")
                raw=data.get("values")
                if not isinstance(raw,dict):raise Invalid("입력값을 확인하세요.")
                if invoice:
                    if not d["values"].keys()<=raw.keys():raise Invalid("세금계산서의 다섯 항목을 전달하세요.")
                    v=invoice_values(raw,manual=True)
                    for k,value in v.items():
                        if d["values"][k]!=value:d["methods"][k]="직접 수정"
                else:
                    if op=="draft":raise Invalid("세금계산서에서만 검토 중인 값을 저장할 수 있습니다.")
                    v=values(raw)
                d.pop("movieHints",None)
                for k,suggested in d.pop("columnHints",{}).items():
                    if v.get(k)!=suggested:
                        d["regions"].pop(k,None)
                d["values"]=v
                other=self.duplicate(w,d)
                if op=="draft":
                    d.update(duplicate=other["id"] if other else "",verified=False,confirmed=False,source="검토 중")
                    d["issues"]=invoice_review(d)
                else:
                    issues=invoice_checks(v) if invoice else missing(v)
                    if issues:raise Invalid(" · ".join(issues))
                    if d["reversal"] or profile["tax"]=="exempt":
                        raise Invalid("취소·반품 표시 또는 면세 전용 작업입니다. 별도로 확인하세요.")
                    if data.get("confirm") is not True:raise Invalid("원본과 직접 입력 필요 여부를 먼저 확인하세요.")
                    if other and data.get("distinct") is not True:
                        raise Invalid("같은 공급자의 증빙이 있습니다. 서로 다른 거래인지 대조하세요.")
                    d.update(status="ready",issues=[],duplicate="",verified=True,confirmed=True,source="직접 확인")
            elif op=="recheck" and d["status"]=="ready":
                d.update(status="review",confirmed=False,verified=False,source="검토 중",
                         issues=invoice_review(d) if invoice else ["원본과 입력 항목을 확인하세요."])
            elif op=="done" and d["status"]=="ready" and d["confirmed"] and not missing(d["values"]):
                if invoice and (d["blocked"] or invoice_checks(d["values"]) or not d["verified"]):
                    raise Invalid("세금계산서를 다시 확인하세요.")
                d.update(status="done")
            elif op=="undo" and d["status"]=="done":
                d.update(status="ready")
            else:raise Invalid("현재 상태에서는 처리할 수 없습니다.")
            self.db.execute("UPDATE slip SET ver=?,data=? WHERE id=?",(d["version"],self.enc(d),i))
