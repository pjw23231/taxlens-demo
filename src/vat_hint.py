"""Suggest a purchase category from OCR. Never infer the buyer's activity or use."""
import re
import unicodedata
from direct_reader import aligned, compact, parse_number
from receipt_totals import union

# Return a word from this allowlist only, never a receipt line or a name.
TERMS = {
    "vehicle": ("주유소", "주유량", "휘발유", "자동차정비", "차량정비", "경유리터", "세차장", "주유금액", "렌터카"),
    "restricted": ("철도승차권", "승차권", "항공권", "택시요금", "택시운송", "입장권", "미용실", "이용원", "목욕장"),
    "stay": ("숙박비", "숙박료", "객실료", "호텔", "모텔"),
    "office": ("복사용지", "복사지", "프린터", "문구점", "사무용품", "토너", "볼펜", "문구센터"),
    "material": ("시멘트", "석고보드", "합판", "철근", "목재", "건축용", "전기자재", "배관자재"),
    "food": ("식자재", "우유", "밀가루", "원두", "계란", "식용유", "라면", "생수", "과자", "설탕", "두부", "요거트",
             "식빵", "초코", "초콜릿", "쿠키", "케이크", "감자칩", "요구르트", "탄산음료", "커피믹스", "시리얼", "콜라", "주스"),
    "meal": ("아메리카노", "카페라떼", "카페라테", "에스프레소", "김치찌개", "된장찌개", "비빔밥", "국밥", "김밥",
             "한식당", "음식점", "식사대", "치킨", "피자", "햄버거", "AMERICANO", "ESPRESSO", "LATTE", "커피전문점"),
    "store": ("이마트", "롯데마트", "홈플러스", "HOMEPLUS", "하나로마트", "슈퍼마켓", "세븐일레븐",
              "편의점", "GS25", "미니스톱", "CUAGAIN", "다이소", "백화점", "할인마트", "슈퍼마트", "한국마트"),
}


def normalized(lines):
    return [re.sub(r"\s+", "", unicodedata.normalize("NFKC", line["t"])).upper()
            for line in lines if line.get("score", 0) >= .80]


def receipt_signals(lines):
    """Clues only. Never assert a supplier's tax status or a buyer's intent."""
    texts = normalized(lines)
    def has(expr):
        return any(re.search(expr, t) for t in texts)

    # Ignore notices about returns, cash receipts or loyalty points in the footer.
    texts = [t for t in texts if not re.search(r"안내|문의|가능|신청|부탁|해주|교환|바랍|하시|기한|적립|일이내", t)]
    card = has(r"신용카드|체크카드|카드(번호|승인|매출|결제|일시불)|^(신한|삼성|롯데|국민|현대|비씨|우리|하나|NH|KB)카드|일시불")
    cash = has(r"^현금([:원₩\d]|$)|^거스름돈|^받은현금|^현금결제|^현금영수증")
    business = has(r"지출증빙(용)?|사업자증빙")
    consumer = has(r"소득공제용|개인소득공제")
    types = [k for k, present in (("card",card), ("expense",business), ("consumer",consumer),
                                  ("cash",cash and not (business or consumer))) if present]
    payment = types[0] if len(types)==1 else "mixed" if types else ""
    return dict(payment=payment,
                reversal=has(r"^(승인취소|취소전표|취소매출|반품전표|환불전표|카드취소|취소영수증)"),
                exemptText=has(r"^면세(금액|물품|품목|매출|액|합계|상품)"))


PRODUCTS = {
    "food": ("우유케이크", "케이크", "케익", "페이스트리", "페스트리", "시나몬번", "요플레",
             "크리미플레인", "웨하스", "와퍼밀크", "아몬드", "새우", "청피망") + TERMS["food"],
    "household": ("섬유유연제", "빨래건조대", "세제", "물티슈", "키친타월", "롤클리너", "건전지",
                  "쿠킹호일", "치실", "샴푸", "트리트먼트", "바디로션", "양말", "깔창", "화장지"),
    "equipment": ("박스테이프", "스패너", "드라이버세트", "망치", "펜치", "포장테이프"),
    "office": TERMS["office"],
    "material": TERMS["material"],
    "meal": TERMS["meal"],
}
NOTICE = re.compile(r"표시상품|환불|교환|포인트|적립|지참|문의|안내|결제|영수증|사은품|증정|유효기간|승인|고객|반품")


def marker_key(rows):
    """Read the legend on this slip. An asterisk can mean a discount, too."""
    exempt,discount={},{}
    for s,b in rows:
        m=re.match(r"^[\[(]?([*#])[\])]?[:.]?(.*)",s)
        if not m:
            continue
        sign,tail=m.groups()
        box=b
        if tail.startswith("표시상품"):
            for t,a in rows:
                if a[0]>=b[2]-4 and aligned(a,b) and t.startswith("면세"):
                    tail+=t
                    box=union([b,a])
        if re.match(r"(?:표시상품[은는]?(?:부가세)?)?면세(?:물품|상품|품목|품|금액)",tail):
            exempt[sign]=box
        if tail.startswith("할인"):
            discount[sign]=box
    for sign in exempt.keys() & discount.keys():
        del exempt[sign],discount[sign]
    return exempt,discount


def item_price(name,rows,barriers):
    """Find a price in the same row or in a detail row beneath the product."""
    h=name[3]-name[1]
    options=[]
    for s,b in rows:
        dy=(b[1]+b[3]-name[1]-name[3])/2
        if b[0]<name[2]-4 or not -.60*h<=dy<=1.55*h:
            continue
        digits=parse_number(s.rstrip("*#"))
        if not digits or not 50<=int(digits)<=9999999:
            continue
        # Do not borrow the next item's or the summary's price.
        if dy>.60*h and any(a[0]<b[0] and a[1]>name[1]+.60*h and aligned(a,b)
                            for a in barriers):
            continue
        options.append((dy,s,b))
    if options:
        d=min(abs(dt) for dt,_,_ in options)
        return max(((s,b) for dt,s,b in options if abs(dt)<=d+.48*h),key=lambda pair:pair[1][2])


def purchase_evidence(lines,regions):
    rows=sorted(((compact(l["t"]),l["b"]) for l in lines if l.get("score",0)>=.80 and l.get("b")),
                key=lambda p:(p[1][1],p[1][0]))
    exempt,discount=marker_key(rows)
    # Low-confidence text can still mean the next row belongs to a different item.
    barriers=[l["b"] for l in lines if l.get("b") and re.search("[가-힣]{2}",compact(l["t"]))]
    start=next((b[1] for t,b in rows if t in ("상품명","품명","품목명","상품명단가수량금액")),0)
    grocery=any(w in t for t,_ in rows for w in ("홈플러스","HOMEPLUS","이마트","롯데마트","슈퍼마켓"))
    found,skipped={},{}
    for s,b in rows:
        if b[1]<start or NOTICE.search(s):
            continue
        match=next(((k,w) for k,words in PRODUCTS.items() for w in words if w in s),None)
        if not match:
            continue
        price=item_price(b,rows,barriers)
        if not price:
            continue
        category,word=match
        if grocery and category=="meal" and word in ("치킨","피자","김밥"):
            category="food"
        number,amount=price
        marks=set(re.findall("[*#]",re.match(r"^\d{0,3}[*#]*",s)[0]+number))
        box=union([b,amount])
        if marks & exempt.keys():
            skipped.setdefault(word,box)
            regions.setdefault("exemptLegend",exempt[sorted(marks & exempt.keys())[0]])
        elif not marks-discount.keys():
            if marks and category not in found:
                regions.setdefault("discountLegend",discount[sorted(marks)[0]])
            found.setdefault(category,(word,box))
    if not found and not skipped:
        return None
    words=[]
    for n,(word,box) in enumerate(list(found.values())[:3]):
        words.append(word)
        regions[f"item{n}"]=box
    hint=dict(category="assorted" if len(found)>1 else next(iter(found),""),
              word=" · ".join(words))
    if skipped:
        hint["skipped"]=list(skipped)[:3]
        regions["skippedItem"]=next(iter(skipped.values()))
    return hint


def expense_hint(lines,regions=None):
    snippets = normalized(lines)
    spatial=any(l.get("b") for l in lines)
    if spatial:
        hint=purchase_evidence(lines,regions if regions is not None else {})
        if hint:
            return hint
    hits = {}
    for key, keywords in TERMS.items():
        if spatial and key in PRODUCTS:
            keywords=tuple(w for w in keywords if w in ("문구점","문구센터","한식당","음식점","식사대","커피전문점"))
        for word in keywords:
            if any(word in text and not NOTICE.search(text) for text in snippets):
                hits[key] = word
                break
    if len(hits) > 1:
        hits.pop("store", None)
    if len(hits) != 1:
        return None
    category, word = next(iter(hits.items()))
    return {"category": category, "word": word}
