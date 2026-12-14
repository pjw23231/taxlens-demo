"""사업자등록번호 검산과 인쇄 영역 재판독, 금액 문자열 정규화."""
import re
from PIL import ImageOps
from collections import Counter

def money(text):
    raw=re.sub(r"[\s₩원]","",text)
    if re.fullmatch(r"\d+|\d{1,3}(?:[,.]\d{3})+",raw):
        return re.sub(r"[,.]","",raw)
    return ""


BUSINESS = re.compile(r"(?<![0-9A-Za-z])([0-9A-Za-z]{3})[-· ]([0-9A-Za-z]{2})[-· ]([0-9A-Za-z]{5})(?![0-9A-Za-z])")
PRINTED_ID = re.compile(r"사업(?:자|장)?[가-힣]{0,3}(?:번호|NO|번)?[:.]?([0-9]{10})(?!\d)")


def checksum(value):
    """Detect transcription errors only. No registration status is inferred."""
    if not re.fullmatch(r"[0-9]{3}-?[0-9]{2}-?[0-9]{5}", value):
        return False
    digits = [int(c) for c in value if c.isdigit()]
    weights = (1, 3, 7, 1, 3, 7, 1, 3, 5, 1)
    return (sum(d*w for d, w in zip(digits, weights)) + digits[8]//2) % 10 == 0


def strip(ocr, patch, x, cy, r, radius):
    rect = (max(0, x), max(0, round(cy-radius)), min(patch.width, r), min(patch.height, round(cy+radius)))
    if rect[2] <= rect[0] or rect[3] <= rect[1]:
        return ""
    crop = ImageOps.expand(patch.crop(rect), 2, (255, 255, 255))
    out = ocr(crop.resize((2*crop.width, 2*crop.height)), use_cls=False, use_det=False)
    return out.txts[0].strip() if out.txts else ""


def printed_numbers(text):
    for m in BUSINESS.finditer(text.replace("–", "-")):
        digits = "".join(m.groups())
        if sum(c.isdigit() for c in digits) >= 9:
            yield digits
    yield from PRINTED_ID.findall(re.sub(r"[\s-]", "", text.upper()))


def retry_id(ocr, patch, lines):
    hits = {}
    for line in lines:
        initial = list(printed_numbers(line["t"]))
        if not initial:
            continue
        x, y, r, b = line["b"]
        h, cy = b-y, (y+b)/2
        for radius, offset in ((.55, 0), (.33, .08), (.4, 0)):
            text = strip(ocr, patch, x-6, cy+offset*h, r+6, radius*h)
            for d in printed_numbers(text):
                # A second read must actually contain ten digits. Never solve for a missing digit.
                if checksum(d) and any(sum(a != b for a, b in zip(s, d)) <= 1 for s in initial):
                    hits[f"{d[:3]}-{d[3:5]}-{d[5:]}"] = line["b"]
    return hits


def near_id(old, new):
    if len(old) == 10:
        return sum(a != b for a, b in zip(old, new)) <= 1
    if len(old) == 9:
        return any(new[:i]+new[i+1:] == old for i in range(10))
    return False


def verify_id(ocr, patch, lines, item):
    v = item["values"]
    if checksum(v["business"]) or "사업자등록번호 후보 충돌" in item["flags"]:
        return
    old = v["business"].replace("-", "")
    if old:
        v["business"] = ""
        item["withheld"]["business"] = "첫 번호의 검증 숫자 불일치"
    hits = {}
    for row in lines:
        s = re.sub(r"[\[\]\s-]", "", row["t"])
        digits = re.search(r"사업[가-힣]{0,6}[:.]?(\d{9,10})(?!\d)", s)
        if old and old in s:
            base = old
        elif not old and digits:
            base = digits[1]
        else:
            continue
        x, y, r, b = row["b"]
        h, cy = b-y, (y+b)/2
        votes = Counter()
        for scale in (.36, .45, .51, .60):
            # A phone number after a printed ID can confuse the last character.
            right = min(r+6, x+round(h*5)) if old and s.startswith(old) and scale == .51 else r+6
            reread = strip(ocr, patch, x-6, cy, right, scale*h)
            for d in set(printed_numbers(reread)):
                if checksum(d) and near_id(base, d):
                    votes[d] += 1
        for d, count in votes.items():
            if count >= 2:
                hits[f"{d[:3]}-{d[3:5]}-{d[5:]}"] = row["b"]
    if len(hits) == 1:
        v["business"], item["regions"]["business"] = next(iter(hits.items()))
        item["recovered"].append("business")
        item["withheld"].pop("business", None)
    elif hits:
        item["flags"].append("사업자등록번호 후보 충돌")


def amount(s):
    # Currency prefixes often resemble W or #. Never remove a minus sign.
    s = re.sub(r"\s", "", s)
    return money(re.sub(r"^[Ww#￦₩]", "", s))


def cy(b):
    return (b[1]+b[3])/2


def header_number(ocr,patch,lines):
    """Check a number at the start of a header row; do not guess incorrect digits."""
    found={}
    for l in lines:
        x,y,r,b=l["b"]
        m=re.match(r"^(\d{3}[-=· ]\d{2}[-=· ]\d{5}|\d{10})(?!\d)",l["t"])
        if not m or y>.32*patch.height:
            continue
        old=re.sub(r"\D","",m[1])
        if len(m[1])==10:
            contact=any(re.search(r"전화|TEL|대표|사업자|주소",z["t"].upper())
                        and abs(cy(z["b"])-cy(l["b"])) < 3.5*(b-y) for z in lines)
            if not contact or not checksum(old):
                continue
        counts=Counter()
        for radius in (.25,.32,.39,.46,.53):
            s=strip(ocr,patch,x-5,(y+b)/2,r+5,radius*(b-y))
            d=re.sub(r"\D","",s)
            if checksum(d) and sum(a!=c for a,c in zip(d,old))<=1:
                counts[d]+=1
        for d,n in counts.items():
            if n>=2:
                found[f"{d[:3]}-{d[3:5]}-{d[5:]}"]=l["b"]
    return next(iter(found.items())) if len(found)==1 else None
