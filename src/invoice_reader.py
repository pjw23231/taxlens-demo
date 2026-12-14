"""Exploratory Korean tax invoice reader. A single, upright form only, for review."""
from dataclasses import dataclass
from datetime import date
from statistics import median
import re
import unicodedata

FIELDS = ("supplier", "buyer", "date", "supply", "vat")
DASHES = str.maketrans({c: "-" for c in "‐‑‒–—−﹣"})


def compact(s):
    return "".join(unicodedata.normalize("NFKC", s).translate(DASHES).split())


@dataclass(frozen=True)
class Word:
    text: str
    box: list

    @property
    def x(self):
        return (self.box[0] + self.box[2]) / 2

    @property
    def y(self):
        return (self.box[1] + self.box[3]) / 2


def join(words):
    x, y, r, b = zip(*(w.box for w in words))
    return Word("".join(w.text for w in words), [min(x), min(y), max(r), max(b)])


def rows(lines):
    words = [Word(compact(l["t"]), l["b"]) for l in lines if compact(l["t"])]
    if not words:
        return []
    tol = .46 * median(w.box[3] - w.box[1] for w in words)
    table = []
    for word in sorted(words, key=lambda w: w.y):
        if not table or word.y - median(w.y for w in table[-1]) > tol:
            table.append([])
        table[-1].append(word)
    return [sorted(row, key=lambda w: w.x) for row in table]


def label(row, text):
    """Korean headings can span several separately detected syllables."""
    for i in range(len(row)):
        for j in range(i + 1, min(i + len(text), len(row)) + 1):
            part = join(row[i:j])
            if part.text == text:
                return part


def parse_date(raw):
    m = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", raw)
    if m:
        try:
            return date(*map(int, m.groups())).strftime("%Y%m%d")
        except ValueError:
            pass
    return ""


def amount(raw):
    # Whole won only. An explicit sign belongs to the number, never infer a rate.
    if re.fullmatch(r"-?\d+(?:[,.]\d{3})*원?", raw):
        return str(int(re.sub("[,.원]", "", raw)))
    return ""


def grid(units, values, supply, vat):
    """Split the digit grid using printed place names. Exclude the blank-count cell."""
    blank = label(units, "공란수")
    day = [w for w in units if w.text == "일" and w.x < blank.x]
    markers = [w for w in units if w.x > blank.x and re.fullmatch(r"[십백천만억일1]+", w.text)]
    if not day or len(markers) < 6:
        return {}
    pitch = median(b.x - a.x for a, b in zip(markers, markers[1:]))
    center = (supply.x + vat.x) / 2
    boundary = [w for w in markers if w.text.endswith("일") and abs(w.x - center) < pitch]
    if len(boundary) != 1 or not markers[-1].text.endswith("일"):
        return {}
    split = boundary[0].x + pitch / 2
    stop = markers[-1].box[2] + pitch / 3
    day_end = (day[-1].x + blank.x) / 2
    stamp = [w for w in values if w.x < day_end]
    answer = {}
    if len(stamp) == 3:
        answer["date"] = (parse_date("-".join(w.text for w in stamp)), join(stamp).box)
    for key, left, right in [("supply", blank.box[2], split), ("vat", split, stop)]:
        digits = [w for w in values if left < w.x <= right]
        if not digits or any(not w.text.isdecimal() for w in digits):
            continue
        # Internal gaps and a missing rightmost digit can change the scale by 10x.
        if any(b.box[0] - a.box[2] > .94 * pitch for a, b in zip(digits, digits[1:])):
            continue
        if right - digits[-1].box[2] > pitch:
            continue
        block = join(digits)
        answer[key] = (amount(block.text), block.box)
    return answer


def amounts(table, flags):
    for i, row in enumerate(table[:-1]):
        if not (label(row, "작성일자") or label(row, "작성")):
            continue
        supply, vat = label(row, "공급가액"), label(row, "세액")
        # Only allow one common 액/역 error alongside two other exact headings.
        if label(row, "작성일자") and bool(supply) != bool(vat):
            supply = supply or label(row, "공급가역")
            vat = vat or label(row, "세역")
            if supply and vat:
                flags.append("금액 제목 오인식 후보")
        if not supply or not vat or supply.x >= vat.x:
            continue
        below = table[i + 1]
        if label(below, "공란수"):
            return "grid", grid(below, table[i + 2], supply, vat) if i + 2 < len(table) else {}
        # Only the row immediately under the summary headings. Do not search item rows.
        boundary = (supply.x + vat.x) / 2
        end = next((w.x for w in row if w.x > vat.box[2]), vat.x + (vat.x - supply.x))
        stamp_label = label(row, "작성일자") or label(row, "작성")
        start = (stamp_label.x + supply.x) / 2
        stamps = [w for w in below if w.x < start]
        if len(stamps) != 1 or not re.fullmatch(r".{2,4}[-./]\d{1,2}[-./]\d{1,2}", stamps[0].text):
            return "row", {}
        stamp = stamps[0]
        extracted = {"date": (parse_date(stamp.text), stamp.box)}
        for key, left, right in [("supply", start, boundary), ("vat", boundary, (end + vat.x) / 2)]:
            cell = [w for w in below if left < w.x <= right]
            if len(cell) == 1:
                w = cell[0]
                value = w.text if key == "vat" and w.text == "영세율" else amount(w.text)
                extracted[key] = (value, w.box)
        return "row", extracted
    return "unknown", {}


def read_invoice(lines, size):
    """No gold boxes, filenames, IDs, totals or dataset metadata are accepted."""
    width, height = size
    table = rows(lines)
    titles = [join(row).text for row in table if join(row).y < height * .24]
    title = next((t for t in titles if "세금계산서" in t), "")
    result = dict(detected=bool(title), layout="unknown", values={}, regions={}, flags=[])
    if not title:
        result["flags"].append("세금계산서 제목 미확인")
        return result
    if "수정" in title:
        result["flags"].append("수정 문서")
    ids = []
    for row in table:
        pair = [w for w in row if w.y < .35 * height and re.fullmatch(r"\d{3}-\d{2}-\d{5}", w.text)]
        if len(pair) == 2 and pair[0].x < width / 2 < pair[1].x:
            ids.append(pair)
    if len(ids) == 1 and ids[0][0].text != ids[0][1].text:
        for key, word in zip(("supplier", "buyer"), ids[0]):
            result["values"][key] = word.text.replace("-", "")
            result["regions"][key] = word.box
    else:
        result["flags"].append("양쪽 등록번호 확인 필요")
    result["layout"], fields = amounts(table, result["flags"])
    for k, (v, box) in fields.items():
        if v:
            result["values"][k] = v
            result["regions"][k] = box
    if not all(k in result["values"] for k in ("date", "supply", "vat")):
        result["flags"].append("작성일·요약 금액 확인 필요")
    if any(v.startswith("-") for v in result["values"].values()):
        result["flags"].append("음수 표기")
    if "영세율" in title or result["values"].get("vat") in ("0", "영세율"):
        result["flags"].append("영세율·0 표기 확인")
    return result


def scan(photo, ocr):
    """Supply capture.engine() and one upright RGB image, already separated."""
    from capture import read
    from reader import prepare

    image, restore, _ = prepare(photo, [0, 0, *photo.size])
    lines = [dict(t=w["t"], b=restore(w["b"])) for w in read(ocr, image)]
    return read_invoice(lines, photo.size)
