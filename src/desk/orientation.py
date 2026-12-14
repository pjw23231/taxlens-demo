"""Orientation and review suggestions for the single receipt selected on the phone."""
import base64
import io
import re

from PIL import Image

from .records import id_ok


WORDS = re.compile("영수증|사업자|합계|부가세|부가가치세|과세|승인|금액|공급가액|카드|가맹점|거래|면세|결제|상품명|수량|세액|품명|단가|현금|매출")
NUMBER = re.compile(r"(?<!\d)\d{3}[- ]?\d{2}[- ]?\d{5}(?!\d)")


def direction_score(lines):
    # Some OCR engines recognise a sideways line even when the box is vertical.
    # Only horizontal text can serve as evidence for the row-based field reader.
    words = set()
    hits = 0
    for line in lines:
        x, y, r, b = line["b"]
        if line["score"] < .75 or r-x < 1.25*(b-y):
            continue
        found = WORDS.findall("".join(line["t"].split()))
        if found:
            words.update(found)
            hits += 1
    return min(len(words), hits)


def orient(photo, read_lines):
    """Only rotate a wide crop when the direction is unambiguous."""
    if photo.width < 1.25*photo.height:
        return photo, 0
    thumb = photo.copy()
    thumb.thumbnail((1080,1080))
    turns = (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270)
    scores = [direction_score(read_lines(thumb.transpose(turn))) for turn in turns]
    best = max(scores)
    if best < 3 or best-min(scores) < 2:
        return photo, 0
    if best-direction_score(read_lines(thumb)) < 2:
        return photo, 0
    index = scores.index(best)
    return photo.transpose(turns[index]), (90,270)[index]


def header_suggestion(lines):
    """Unlabelled IDs are hints only. Require a nearby receipt title and supplier layout."""
    titles = [i for i,line in enumerate(lines) if "영수증" in "".join(line["t"].split())
              and line["score"] >= .75]
    if len(titles) != 1:
        return None
    ids, candidates = set(), []
    for i,line in enumerate(lines):
        s = line["t"].strip()
        for match in NUMBER.finditer(s):
            num = re.sub(r"\D", "", match[0])
            if not id_ok(num):
                continue
            ids.add(num)
            if not (0 < i-titles[0] <= 4 and line["score"] >= .95 and match[0] == num):
                continue
            left, right = s[:match.start()].strip(), s[match.end():].strip()
            if re.search("고객|주문|승인|카드|회원|단말|휴대|연락|전화|포인트|거래|예약|배송|구매자|공급받", s):
                continue
            # Two common receipt headers: number next to a separate telephone label
            # or a number flanked by store and representative names.
            if ((not left and re.match(r"TE[LI1]\s*[:.]",right,re.I)) or
                    (re.fullmatch(r"[가-힣A-Za-z ]{2,25}/",left) and
                     re.fullmatch(r"/[가-힣]{2,5}",right))):
                candidates.append((num,line["b"]))
    return candidates[0] if len(ids) == len(candidates) == 1 else None


def printed_header(lines):
    """Only a single, printed 3-2-5 number in a supplier header qualifies."""
    found=[]
    for line in lines:
        text=line["t"].replace("–","-")
        for m in re.finditer(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)",text):
            s="".join(text.split())
            num=m[0].replace("-","")
            if (line["score"]<.88 or not id_ok(num)
                    or not re.search(r"사업자|대표|등록번호|공급자",s)
                    or re.search("구매자|공급받|고객|카드|승인|회원|주문",s)):
                return None
            found.append((num,line["b"]))
    return found[0] if len(found)==1 else None


def retry_supplier(ocr,patch,lines):
    from capture import read
    h=round(patch.height*.35)
    top=patch.crop((0,0,patch.width,h))
    matches=[]
    for factor in (1.5,2):
        im=top.resize((round(top.width*factor),round(h*factor)),Image.Resampling.LANCZOS)
        match=printed_header(read(ocr,im))
        if not match:
            return None
        num,rect=match
        matches.append((num,[round(v/factor) for v in rect]))
    if matches[0][0]!=matches[1][0]:
        return None
    num,area=matches[0]
    if abs(area[1]-matches[1][1][1])>max(5,(area[3]-area[1])*.6):
        return None
    # Do not choose between competing registration numbers elsewhere on the sheet.
    for line in lines:
        for m in NUMBER.finditer(line["t"]):
            other=re.sub(r"\D","",m[0])
            if id_ok(other) and other!=num:
                return None
    return num,area


def suggest_business(ocr, photo, page):
    """Retry a printed supplier header. Keep unlabelled numbers as optional hints."""
    from capture import read
    from reader import prepare
    row, = page["rows"]
    if row["values"].get("business") or row["regions"].get("business"):
        return
    with Image.open(io.BytesIO(base64.b64decode(page["photo"].split(",",1)[1]))) as shown:
        scale = (photo.width/shown.width,photo.height/shown.height)*2
    box = [round(v*s) for v,s in zip(row["box"],scale)]
    patch, restore, _ = prepare(photo,box)
    lines=read(ocr,patch)
    suggestion = header_suggestion(lines)
    if not suggestion:
        if not any(re.search("대표|사업자|등록번호|공급자",line["t"]) and line["b"][1]<patch.height*.35
                   for line in lines):
            return
        verified=retry_supplier(ocr,patch,lines)
        if verified:
            number,area=verified
            row["values"]["business"]=number
            row["regions"]["business"]=[round(v/s) for v,s in zip(restore(area),scale)]
            row["flags"].append("상단에서 공급자 번호를 다시 읽었어요. 원문과 대조하세요.")
        return
    number, area = suggestion
    original = header_suggestion(read(ocr,photo))
    if not original or original[0] != number:
        return
    row.setdefault("columnHints",{})["business"] = number
    row["regions"]["business"] = [round(v/s) for v,s in zip(restore(area),scale)]
