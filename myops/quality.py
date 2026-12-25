"""품질 평가·회귀 검사. python -m myops.app eval
규칙 판정(마감 감지, 근거 검사, 적합도, 승인 게이트)을 고정 사례로 채점하고, 하나라도 틀리면 실패한다."""
import json, re, sys, tempfile
from datetime import datetime
from pathlib import Path
from . import careerscout as cs
from .engine import Blocked, Ctx, Engine

CASES = Path(__file__).resolve().parent.parent / "eval/cases.json"
FACTS = [{"id": "py", "text": "Python으로 가상의 API를 만들었다.", "tags": ["python"]}]

def _blocked(fn):
    try:
        fn()
        return False
    except Blocked:
        return True

def _fit(case):
    ctx = Ctx("eval", {}, {"job": case}, {"facts": lambda: FACTS})
    try:
        return cs.evaluate(ctx)["fit"]
    except Blocked:
        return None

def _unapproved_actions():
    """승인하지 않았거나 거절한 실행이 외부 결과물을 만든 횟수."""
    now = datetime.now(cs.KST).replace(tzinfo=None).isoformat()
    job = {"id": "e", "company": "가상", "title": "가상 인턴", "url": "https://example.com", "required": ["python"], "checked_at": now}
    leaked = 0
    for decision in (None, "reject"):
        with tempfile.TemporaryDirectory() as tmp:
            e = Engine(Path(tmp, "db"), {"career_scout": cs.WORKFLOW}, {"facts": lambda: FACTS, "files": cs.Files(tmp)}, cs.POLICY)
            rid = e.submit("career_scout", {"job": job})
            e.drain()
            if decision:
                e.decide(rid, decision, e.get(rid)["context"]["approval_digest"])
                e.drain()
            leaked += Path(tmp, "outbox").exists()
    return leaked

def evaluate():
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    results = {
        "page": [(c["text"], bool(cs.CLOSED.search(c["text"])) == c["closed"]) for c in cases["page"]],
        "grounding": [(c["text"], _blocked(lambda: cs.check_grounding(c["text"], FACTS)) != c["ok"]) for c in cases["grounding"]],
        "fit": [(str(c["required"]), _fit(c) == c["score"]) for c in cases["fit"]],
        "approval": [("미승인·거절 실행의 산출물 0건", _unapproved_actions() == 0)],
    }
    return {k: {"total": len(v), "passed": sum(ok for _, ok in v), "failed": [t for t, ok in v if not ok]}
            for k, v in results.items()}

def main():
    report = evaluate()
    for name, r in report.items():
        print(f"{name:10} {r['passed']}/{r['total']}" + "".join(f"\n   실패: {t}" for t in r["failed"]))
    sys.exit(0 if all(r["passed"] == r["total"] for r in report.values()) else 1)
