"""Single-sheet geometry for the invoice experiment. No labels or templates used at runtime."""
import cv2
import numpy as np
from PIL import Image

from invoice_reader import compact, join, rows, read_invoice

RETAKE = "네 모서리가 모두 보이게 어두운 바탕에 한 장만 놓고 찍어 주세요."


def ordered(points):
    """Order a convex polygon clockwise starting at the edge nearest the upper left."""
    p = np.asarray(points, np.float32).reshape(-1, 2)
    offset = p - p.mean(axis=0)
    p = p[np.argsort(np.arctan2(offset[:, 1], offset[:, 0]))]
    return np.roll(p, -int(np.argmin(p.sum(axis=1))), axis=0)


def lengths(corners):
    q = np.asarray(corners, np.float32)
    return np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1)


def locate(photo):
    """Propose the visible extent, separately decide whether all four edges are usable."""
    w, h = photo.size
    answer = dict(mode="retry", reason=RETAKE, corners=[], outline=[], box=None)
    if min(w, h) < 80:
        answer["reason"] = "사진 해상도가 낮아요. 더 크게 찍어 주세요."
        return answer
    ratio = min(1, 1300/max(w, h))
    small = photo.resize((round(w*ratio), round(h*ratio)), Image.Resampling.BILINEAR) if ratio<1 else photo
    rgb = np.asarray(small.convert("RGB"))
    H, W = rgb.shape[:2]
    scale = np.array([w/W, h/H])
    smoothed = cv2.GaussianBlur(rgb, (7,7), 1.6)
    gray = cv2.cvtColor(smoothed, cv2.COLOR_RGB2GRAY)
    if gray.std() < 4:
        answer["reason"] = "문서와 글자가 보이지 않아요. 초점과 밝기를 확인해 주세요."
        return answer
    # A pre-cropped scan may have no surrounding desk at all. Never count it as a detection.
    # A thin printed frame can be the outermost pixel of a crop.
    margin = max(1, round(.025*min(W,H)))
    rim = np.concatenate([gray[:margin].ravel(), gray[-margin:].ravel(),
                          gray[:, :margin].ravel(), gray[:, -margin:].ravel()])
    if (gray > 215).mean() > .65 and (rim > 210).mean() > .55:
        answer.update(mode="direct", reason="배경이 거의 없는 밝은 이미지라 원본 전체를 읽었어요.")
        return answer
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    side = max(3, int(.018 * min(H,W)) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(side,side)))
    outlines = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    candidates = sorted([c for c in outlines if cv2.contourArea(c) > .105*W*H],
                        key=cv2.contourArea, reverse=True)
    if not candidates:
        return answer
    c = candidates[0]
    x,y,bw,bh = cv2.boundingRect(c)
    area = cv2.contourArea(c)
    if area > .975*W*H or min(bw,bh) < .24 * min(W,H):
        return answer
    outline = cv2.approxPolyDP(c, .005*cv2.arcLength(c, True), True)
    answer.update(box=np.rint(np.array([x,y,x+bw,y+bh])*np.tile(scale,2)).astype(int).tolist(),
                  outline=np.rint(outline[:,0,:]*scale).astype(int).tolist())
    if len(candidates)>1:
        answer["reason"] = "종이 후보가 여러 개예요. 한 장씩 분리해서 찍어 주세요."
        return answer
    hull = cv2.convexHull(c)
    poly = cv2.approxPolyDP(hull, .015*cv2.arcLength(hull,True),True)
    if len(poly) != 4 or area/cv2.contourArea(hull) < .95:
        answer["reason"] = "종이가 겹쳤거나 모서리가 가려졌어요. " + RETAKE
        return answer
    q = ordered(poly)
    # A corner may touch a border. A long edge coinciding with the border implies clipping.
    border = np.zeros_like(mask)
    cv2.drawContours(border,[c],-1,255,cv2.FILLED)
    if max(np.count_nonzero(edge)/len(edge) for edge in (border[0],border[-1],border[:,0],border[:,-1])) > .15:
        answer["reason"] = "문서가 사진 가장자리에서 잘린 것 같아요. 한 걸음 물러서 주세요."
        return answer
    d = lengths(q)
    unit = (np.roll(q,-1,axis=0)-q)/d[:,None]
    if (d.min() < .19*min(W,H) or d.max()/d.min() > 3.5 or
        np.max(np.abs((unit*np.roll(unit,1,axis=0)).sum(axis=1))) > .62 or
        abs(cv2.contourArea(q)/area-1) > .09):
        answer["reason"] = "촬영 각도가 너무 크거나 문서 외곽이 불분명해요. " + RETAKE
        return answer
    if min(w,h)<340 or d.min()/ratio < 280:
        answer["reason"] = "종이는 보이지만 글자가 너무 작아요. 가까이에서 다시 찍어 주세요."
        return answer
    answer.update(mode="warp", corners=np.rint(q*scale).astype(int).tolist(),
                  reason="종이 네 모서리로 원근을 보정했어요.")
    return answer


def rectify(photo, geometry):
    if geometry["mode"] == "retry":
        return None
    if geometry["mode"] == "direct":
        return photo
    q = np.asarray(geometry["corners"], np.float32)
    edges = lengths(q)
    if sum(edges[1::2]) > sum(edges[::2]):
        q = np.roll(q, -1, axis=0)
        edges = lengths(q)
    size = np.array([max(edges[::2]),max(edges[1::2])])
    w,h = np.rint(size*min(1.,2200/size[0])).astype(int)
    dest = np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]])
    trans = cv2.getPerspectiveTransform(q,dest)
    rect = cv2.warpPerspective(np.asarray(photo), trans, (int(w),int(h)), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(rect)


def read_document(photo, ocr):
    from capture import read
    from reader import prepare
    image, restore, _ = prepare(photo,[0,0,*photo.size])
    words = [dict(t=w["t"], b=restore(w["b"])) for w in read(ocr,image)]
    result = read_invoice(words, photo.size)
    text = "".join(compact(w["t"]) for w in words)
    if result["detected"]:
        kind = "invoice"
    elif any("계산서" in join(row).text for row in rows(words) if join(row).y < photo.height*.24):
        kind = "bill"
    elif any(t in text for t in ("영수증","카드매출전표","신용카드매출","현금영수증")):
        kind = "receipt"
    else:
        kind = "unknown"
    result["kind"] = kind
    if kind == "invoice" and not all(k in result["values"] for k in ("supplier","buyer","date")):
        from invoice_hand import header_hints
        result["header_hints"] = header_hints(words,photo.size)
    return result


def process(photo, get_engine):
    """Call the lazy OCR factory only when a page can be read. No DB writes."""
    geometry = locate(photo)
    sheet = rectify(photo,geometry)
    if sheet is None:
        return geometry, None, None
    ocr = get_engine()
    result = read_document(sheet,ocr)
    if result["kind"] == "unknown":
        flipped = sheet.transpose(Image.Transpose.ROTATE_180)
        other = read_document(flipped,ocr)
        if other["kind"] != "unknown":
            sheet, result = flipped, other
            geometry["reason"] += " 180도 돌려 제목을 확인했어요."
    return geometry, sheet, result
