"""Handwritten registration rows and dates on a specific ruled tax-invoice layout."""
from datetime import date
import re

import cv2
import numpy as np

from invoice_digits import WIDTH, center_ink, contours_of_cells, probabilities
from invoice_reader import compact


def header_hints(words, size):
    """Keep only registration label positions and compact date runs near the left edge."""
    w, h = size
    labels, dates = [], []
    for word in words:
        s = compact(word["t"])
        box = list(map(int, word["b"]))
        l, t, r, b = box
        if "등록번호" in s and (t+b)/2 < .34*h:
            labels.append(box)
        if (r < .29*w and .30*h < (t+b)/2 < .67*h
                and re.fullmatch(r"[0-9]{6,8}", s)):
            dates.append(dict(text=s, box=box))
    return dict(labels=labels, dates=dates)


def registration_row(rects, labels, height):
    """Require two printed labels, a wide writing area, then a 3-2-5 ruled strip."""
    hits = []
    for x, y, w, h in rects:
        if not (.1*WIDTH < x < .29*WIDTH and .24*WIDTH < w < .39*WIDTH
                and .07*height < y < .30*height and .035*height < h < .095*height):
            continue
        cells = [(l,t,a,b) for l,t,a,b in rects if .55*WIDTH < l and 21 <= a <= 45
                 and abs(t-y) < h*.20 and .48*h <= b <= 1.18*h]
        if len(cells) != 12:
            continue
        starts = np.array([c[0] for c in cells])
        pitch = np.median(np.diff(starts))
        if not 24 <= pitch <= 43 or max(abs(np.diff(starts)-pitch)) > .18*pitch:
            continue
        if not all(any(abs(r-start) < .85*pitch and abs((t+b)/2-y-h/2) < .36*h
                       for l,t,r,b in labels) for start in (x,starts[0])):
            continue
        row_height = int(np.median([b for l,t,a,b in cells]))
        if not .78*h <= row_height <= 1.15*h:
            continue
        right = [(l,t,l+a,t+row_height) for l,t,a,b in cells]
        hits.append(((x,y,x+w,y+h), right))
    return hits[0] if len(hits) == 1 else None


def date_row(rects, first):
    """Find year, month, day, spacer just before the 21 amount cells."""
    x, y, r, b = first
    pitch, height = r-x, b-y
    boxes = []
    end = x
    # Handwriting touching the year rule can shorten its closed contour.
    for lo, hi, min_h in [(1.05,1.65,.78),(.78,1.2,.48),(.78,1.2,.48),(1.23,2.2,.40)]:
        hits = [(l,t,l+w,t+height) for l,t,w,h in rects if abs(l+w-end) <= .17*pitch
                and lo*pitch < w < hi*pitch and abs(t-y) < .15*height and min_h*height < h < 1.18*height]
        if len(hits) != 1:
            return None
        end = hits[0][0]
        boxes.append(hits[0])
    return boxes[::-1][:3]


def patch_from_ink(part, cutoff):
    if not part.size:
        return None
    high = float(np.percentile(part, 90))
    span = high - float(np.percentile(part, 2))
    if span < 32:
        return None
    ink = np.clip((high-part.astype(np.float32))/(span+1), 0, 1)
    mask = (ink > cutoff).astype("uint8")
    x,y,w,h = cv2.boundingRect(mask)
    if mask.sum() < 10 or mask.mean() > .65 or h < max(6, .22*part.shape[0], .30*w):
        return None
    patch = np.clip((ink-cutoff*.6)*1.4, 0, 1)[y:y+h, x:x+w]
    return center_ink(patch)


def freehand(channel, rect):
    """Separate dark strokes from the printed rules. Never force a split to get ten digits."""
    l,t,r,b = rect
    dx, dy = round(.018*(r-l)), round(.07*(b-t))
    area = channel[t+dy:b-dy, l+dx:r-dx]
    level = cv2.threshold(area, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[0]
    _, labels, stats, _ = cv2.connectedComponentsWithStats((area < .75*level).astype("uint8"))
    parts = sorted((int(x),int(y),int(w),int(h),i)
                   for i,(x,y,w,h,n) in enumerate(stats) if i and n >= 12
                   and .19*(b-t) < h < .95*(b-t) and w < min(2.5*h, .1*(r-l)))
    if len(parts) != 10:
        return []
    result = []
    for x,y,w,h,i in parts:
        a,c = max(0,x-2),max(0,y-2)
        patch = area[c:y+h+2,a:x+w+2]
        ids = labels[c:y+h+2,a:x+w+2]
        # Keep antialiased edges but suppress strokes belonging to adjacent digits.
        patch = np.where((ids==i) | (ids==0), patch, 255)
        box = (l+dx+a,t+dy+c,l+dx+x+w+2,t+dy+y+h+2)
        result.append((box, patch_from_ink(patch, .45)))
    return result


def inside(channel, box):
    l,t,r,b = box
    return channel[t+3:b-3,l+2:r-2]


def classify(items, scale):
    from invoice_net import MIN_SCORE
    cells = [dict(box=[round(z/scale) for z in box], digit="", score=None, state="ambiguous")
             for box, patch in items]
    used = [(i,p) for i,(_,p) in enumerate(items) if p is not None]
    if used:
        for (i,_), p in zip(used, probabilities([p for _,p in used])):
            best = int(p.argmax())
            cells[i].update(digit=str(best), score=round(float(p[best]),5),
                            state="digit" if p[best] >= MIN_SCORE else "uncertain")
    return cells


def registration(cells, box):
    from desk.records import id_ok
    low = [i+1 for i,c in enumerate(cells) if c["state"] != "digit"]
    raw = "".join(c["digit"] for c in cells)
    check = id_ok(raw) if len(raw)==10 else None
    value = raw if check and not low else ""
    return dict(box=box, cells=cells, low=low, check=check, value=value,
                status="candidate" if value else "review")


def reconcile_date(run, month, day):
    """Require exact agreement before adding zero padding. Never guess a missing year."""
    if not re.fullmatch(r"[0-9]{4}", run[:4]) or not all(
            re.fullmatch("[0-9]{1,2}", s) for s in (month,day)):
        return ""
    if run[4:] != month+day:
        return ""
    try:
        d = date(int(run[:4]), int(month), int(day))
    except ValueError:
        return ""
    return d.isoformat().replace("-", "")


def date_parts(part):
    """One glyph, or two with a clear vertical gap between them."""
    hi, lo = np.percentile(part, (90,2))
    if hi-lo < 32:
        return []
    mask = (part < hi-(hi-lo)*.55).astype("uint8")
    # A single dark pixel from a rule can otherwise look like an extra digit.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    noise = (labels != 0) & (stats[labels,cv2.CC_STAT_AREA] < 4)
    mask[noise] = 0
    part = np.where(noise, int(hi), part)
    x,y,w,h = cv2.boundingRect(mask)
    if w < 5 or h < 6:
        return []
    empty = np.where(mask[:,x:x+w].sum(0) == 0)[0]
    splits = [s for s in empty if .28*w < s < .72*w]
    if splits:
        cut = x+int(np.median(splits))
        return [patch_from_ink(p, .55) for p in (part[:,:cut],part[:,cut:])]
    return [patch_from_ink(part, .55)]


def read_date(channel, boxes, hints, scale):
    l,t,_,_ = boxes[0]
    _,_,r,b = boxes[2]
    runs = [v["text"] for v in hints if abs(v["box"][0]*scale-l) < (r-l)*.22
            and abs(v["box"][2]*scale-r) < (r-l)*.22
            and t < (v["box"][1]+v["box"][3])*scale/2 < b]
    run = runs[0] if len(runs) == 1 else ""
    parts, cells = [], []
    for box in boxes[1:]:
        row = classify([(box,p) for p in date_parts(inside(channel,box))], scale)
        parts.append("".join(c["digit"] for c in row) if all(c["state"]=="digit" for c in row) else "")
        cells.extend(row)
    value = reconcile_date(run, *parts)
    return dict(box=[round(z/scale) for z in (l,t,r,b)], run=run, parts=parts, cells=cells,
                value=value, status="candidate" if value else "review")


def propose_hand(sheet, ocr, grid):
    """Return review evidence separately. Preserve all existing OCR and amount results."""
    if not sheet or not grid or grid["conflicts"] or not ocr or ocr.get("kind") != "invoice":
        return None
    values = ocr["values"]
    hints = ocr.get("header_hints", {})
    if not hints.get("labels") or all(k in values for k in ("supplier","buyer","date")):
        return None
    scale = WIDTH/sheet.width
    resized = sheet.convert("RGB").resize((WIDTH, round(sheet.height*scale)))
    gray = np.asarray(resized.convert("L"))
    rects = sorted(cv2.boundingRect(c) for c in contours_of_cells(gray))
    labels = [[z*scale for z in box] for box in hints["labels"]]
    form = registration_row(rects,labels,len(gray))
    if not form:
        return None
    left, right = form
    channel = np.asarray(resized).max(2)  # reduce the contrast of blue or red rules
    fields = {}
    if "supplier" not in values:
        fields["supplier"] = registration(classify(freehand(channel,left), scale),
                                          [round(z/scale) for z in left])
    if "buyer" not in values:
        items = [(box,patch_from_ink(inside(channel,box),.55))
                 for i,box in enumerate(right) if i not in (3,6)]
        box = [right[0][0],min(b[1] for b in right),right[-1][2],max(b[3] for b in right)]
        fields["buyer"] = registration(classify(items,scale),[round(z/scale) for z in box])
    if "date" not in values:
        first = grid["fields"]["supply"]["cells"][0]["box"]
        boxes = date_row(rects,[round(z*scale) for z in first])
        if boxes:
            fields["date"] = read_date(channel,boxes,hints.get("dates",[]),scale)
    extra = {k:f["value"] for k,f in fields.items() if f["value"]}
    if extra.get("supplier",values.get("supplier")) == extra.get("buyer",values.get("buyer")):
        for key in ("supplier","buyer"):
            if key in extra:
                extra.pop(key)
                fields[key].update(value="", status="review", duplicate=True)
    return dict(fields=fields,extra=extra) if fields else None
