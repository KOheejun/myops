"""PC마다 다른 경로·모델 이름은 git에 올리지 않는 data/local.json에 둔다."""
import json
from pathlib import Path

def local():
    path = Path(__file__).resolve().parent.parent / "data/local.json"
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
