"""Post-hoc ablation. Filter only exact, high-confidence non-product headings."""
import re
from industry_policy import aligned_text
from product_policy import hint

HEADER = re.compile(
    r"(?:총)?(?:구매|판매|결제|거래|청구|받은|승인|매출|할인|주문|결재|공급|지불|카드|신용카드|현금|합계|과세|면세|비과세)(?:총)?(?:금액|가액|총액|합계|액|계)"
    r"|(?:과세|면세|비과세|부가세과세|부가세면세)(?:물품|상품|품목|물건)(?:가액|금액|합계|계|액)"
    r"|(?:부가세|부가가치세|부가세액|부가가치세액|공급가액|과세표준|소계|합계|총합계|거스름돈|거스름|잔돈|받은돈|포인트적립|적립포인트|결제내역|카드승인번호|승인번호|단가수량금액|상품명단가수량금액)"
)


def reject(item, raw):
    if item["score"] < .80 or not HEADER.fullmatch(item["key"]):
        return False
    second=aligned_text(item,raw)
    return not second or bool(HEADER.fullmatch(second))


def filtered(f):
    dropped=[j for j,it in enumerate(f["items"]) if reject(it,f["raw"])]
    keep=[x for j,x in enumerate(f["items"]) if j not in dropped]
    if not dropped:
        return f,[]
    return {**f,"items":keep,"similar":hint(f["base"]["hint"],keep,"similar")},dropped
