"""Route local photos by visual evidence. Public labels and filenames never enter this path."""
import hashlib

from .scan import build_reader
from .orientation import orient, suggest_business


def union(boxes):
    l,t,r,b = zip(*boxes)
    return [min(l),min(t),max(r),max(b)]


def invoice_page(photo, sheet, ocr):
    """Map invoice fields to the common record, retaining evidence for the two roles."""
    from page import prepare_page
    from page import frame
    from invoice_digits import proposals
    from invoice_hand import propose_hand
    flags = list(ocr["flags"])
    grid = hand = None
    try:
        grid = proposals(sheet,ocr)
        hand = propose_hand(sheet,ocr,grid)
    except FileNotFoundError:
        flags.append("숫자 CNN을 불러오지 못해 OCR만 사용했어요.")
    raw = dict(ocr["values"])
    regions = dict(ocr["regions"])
    sources = {k:"OCR" for k in raw}
    if grid:
        if grid["conflicts"]:
            flags.append("OCR과 CNN의 금액 불일치")
        for key,v in grid["extra"].items():
            raw[key] = v
            sources[key] = "CNN"
            regions[key] = union([c["box"] for c in grid["fields"][key]["cells"] if c["state"]=="digit"])
    evidence = {}
    if hand:
        for key,f in hand["fields"].items():
            regions[key] = f["box"]
            if key in hand["extra"]:
                raw[key] = hand["extra"][key]
                sources[key] = "OCR + CNN" if key=="date" else "CNN"
            if key in ("supplier","buyer") and f["cells"]:
                # Low scores are suggestions only. They never fill in a stored identifier.
                evidence[key] = dict(low=f["low"],check=f["check"],
                    pattern="".join(c["digit"] if c["state"]=="digit" else "?" for c in f["cells"]),
                    candidates=[dict(digit=c["digit"],score=c["score"]) for c in f["cells"]])
    rename = lambda d: {("business" if k=="supplier" else k):v for k,v in d.items()}
    row = dict(box=[0,0,*sheet.size],values=rename(raw),regions=rename(regions),flags=flags)
    page = prepare_page(frame(sheet,[row]))
    # Use the same signature for a retransmission even if the OCR output changes.
    sig = hashlib.sha256(str(photo.size).encode()+photo.tobytes()).hexdigest()
    page["rows"][0].update(kind="invoice",signature="invoice/"+sig,methods=rename(sources),
                           evidence=rename(evidence))
    page["kind"] = "invoice"
    return page


def rejected(kind, message):
    return dict(kind=kind, rows=[], notices=[dict(kind=kind, status="separate" if kind=="bill" else "retry", label="저장 안 함",
                category="", reason=message, issues=[])])


def receipt_route(page, has_title, reason):
    """An empty paper rectangle alone is insufficient to store a receipt."""
    accepted, skipped = [], 0
    for row in page["rows"]:
        clues = row.get("documentClues",{})
        payment = (row.get("vatSignals") or {}).get("payment")
        fields = row.get("values",{})
        marked = clues.get("receipt") or row.get("approvalKey") or (
            payment and any(fields.get(k) for k in ("business","supply","vat")))
        if clues.get("order") and not (row.get("approvalKey") or clues.get("receipt") or fields.get("vat")):
            marked = False
            reason = "주문 정보만 확인됐어요. 결제 영수증을 다시 촬영해 주세요."
        if clues.get("table") or not (marked or (has_title and len(page["rows"])==1)):
            skipped += 1
            continue
        row["kind"] = "receipt"
        accepted.append(row)
    if not accepted:
        return rejected("unknown", reason or "문서 종류를 확인하지 못했어요. 제목과 네 모서리가 보이게 다시 찍어 주세요.")
    page.update(kind="receipt",rows=accepted)
    if skipped:
        page["notices"] = rejected("unknown","종류를 확인하지 못한 부분은 따로 촬영해 주세요.")["notices"]
    return page


def build_document_reader():
    """Use the single-sheet reader first. Only load the receipt models on first use."""
    from invoice_camera import process
    from capture import engine
    ocr = receipt = None

    def get_engine():
        nonlocal ocr
        if ocr is None:
            ocr = engine()
        return ocr

    def read(photo, *, region=False):
        nonlocal receipt
        angle = 0
        if region:
            from capture import read as lines
            photo, angle = orient(photo,lambda p: lines(get_engine(),p))
        geometry, sheet, result = process(photo,get_engine)
        kind = result["kind"] if result else "unknown"
        if kind=="invoice":
            return invoice_page(photo,sheet,result)
        if kind=="bill":
            return rejected("bill","일반 계산서 제목을 찾았어요. 세금계산서와 구분해 별도로 확인하세요.")
        if receipt is None:
            # One OCR engine per desk. Application.scan_lock serializes its use.
            receipt = build_reader(get_engine())
        # Touch-selected strips can include a large margin above/below a rotated slip.
        # Refine the paper boundary but never split a confirmed region into extra rows.
        if angle:
            page = receipt(photo)
            if page["detected"] > 1:
                return rejected("unknown","선택한 영역에 종이가 여러 장 보여요. 한 장씩 나눠 선택해 주세요.")
            if not page["detected"]:
                page = receipt(photo,region=True)
        else:
            page = receipt(photo,region=True) if region else receipt(photo)
        page = receipt_route(page,kind=="receipt",
                             geometry["reason"] if geometry["mode"]=="retry" else "")
        if region and len(page["rows"]) == 1:
            if angle:
                page["rows"][0]["flags"].append("사진 회전 보정 · 원문과 금액 대조")
            suggest_business(get_engine(),photo,page)
        return page
    def read_lines(photo):
        from capture import read as lines
        return lines(get_engine(),photo)
    read.read_lines=read_lines
    field_net=None
    def movie_models():
        nonlocal field_net
        if field_net is None:
            from .movie_recovery import field_model
            field_net=field_model()
        return field_net,get_engine()
    read.movie_models=movie_models
    return read
