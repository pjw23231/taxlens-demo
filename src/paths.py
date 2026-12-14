"""실행 위치와 무관하게 압축을 푼 폴더에서 가중치를 찾는다."""
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
MODELS = BASE / "models"
PRODUCTS = MODELS / "products"
MODEL = MODELS / "product_names.pt"
