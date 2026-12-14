"""품목별 단서를 모아 사용자가 검토할 수 있게 표시한다."""
import re
from industry_policy import aligned_text, extended
ACCESSORY = re.compile("이어폰|이어셋|헤드폰|헤드셋|오픈형|커널형|거치대|충전|스마트폰|휴대폰|워치|마우스|키보드|스피커|블루투스")


def clues(f):
    """Return categorical evidence by priced item, without copying raw strings."""
    rows = []
    for n, item in enumerate(f["items"], 1):
        if item["gate"] in ("other","exempt"):
            continue
        mark = dict(number=n, gate=item["gate"], food=False, nonfood=False, household=False,
                    accessory=False, discord=False, short=False)
        if item["gate"] == "use":
            key = item["key"]
            names = (key, aligned_text(item, f["raw"]))
            direct = {p[0] for s in names if (p := extended(s))}
            food = bool(direct & {"F", "I"}) or item["keyword"] == "F"
            outside = bool(direct & {"O", "M", "H"}) or item["keyword"] == "H"
            accessory = item["cnn"] == "H" and any(ACCESSORY.search(s) for s in names)
            # Conflicting readings on one line cannot establish two distinct products.
            mark.update(food=food and not outside and not accessory,
                        nonfood=(outside or accessory) and not food,
                        household=bool("H" in direct and not food),
                        accessory=accessory, discord=item["similar"]=="F" and item["cnn"]=="H",
                        short=2<=len(key)<=3 and not item["seen"] and not direct and item["keyword"]=="-"
                              and not accessory and all(len(s)<=3 for s in names))
        rows.append(mark)
    return rows
