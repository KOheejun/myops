"""Career Scout 워크플로: 수집 → 유효성 → 적합도 → 근거 기반 초안 → 승인 → 제출 패키지."""
import json, os, re, shutil, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .engine import Blocked, Retryable, Step, digest
from . import models

KST = timezone(timedelta(hours=9))
# "접수 마감일/기한"처럼 앞으로의 마감 안내는 제외한다(eval/cases.json).
CLOSED = re.compile(
    r"(접수|채용|지원|모집)(이|가)?\s*(마감|종료)(?!\s*(일|기한|시간|예정|임박|전|까지|될|되면|시|:|：|\d|D-))"
    r"|마감(된|되었|됐)\s*(공고|채용|포지션|습니다)|마감되었|마감됐"
    r"|no longer (accepting|available)|position (has been )?filled", re.I)

def career_scout_fetch(url):
    """기존 Career Scout의 SSRF 방어 HTTP 클라이언트를 재사용한다(원본은 읽기만)."""
    root = os.environ.get("CAREER_SCOUT_DIR")
    if not root or not Path(root, "app", "network.py").is_file():
        raise Blocked("CAREER_SCOUT_DIR를 설정해야 실시간 확인이 가능합니다.")
    sys.dont_write_bytecode = True
    if root not in sys.path:
        sys.path.append(root)
    from app.network import PublicHTTP, RemoteError
    try:
        r = PublicHTTP().request("GET", url)
    except RemoteError as exc:
        if exc.category in ("timeout", "network", "dns"):
            raise Retryable(exc.category)
        raise Blocked(exc.category)
    if r.status == 429 or r.status >= 500:
        raise Retryable(f"HTTP {r.status}")
    return r.status, r.text

def collect(ctx):
    job = ctx.input["job"]
    for key in ("id", "company", "title", "url", "required"):
        if not job.get(key):
            raise Blocked(f"공고 필드 누락: {key}")
    if any(a in job["company"] and b in job["title"] for a, b in ctx.input.get("already_applied", [])):
        raise Blocked("이미 지원한 포지션")
    return {"job": job}

def verify(ctx, now=None):
    job, now = ctx.data["job"], now or datetime.now(KST)
    if job.get("deadline"):
        end = datetime.fromisoformat(job["deadline"])
        if len(job["deadline"]) == 10:
            end = end.replace(hour=23, minute=59, second=59)
        if end.replace(tzinfo=KST) < now:
            raise Blocked(f"마감 지난 공고: {job['deadline']}")
    if ctx.input.get("live"):
        status, text = ctx.tool("fetch")(job["url"])
        if status in (404, 410):
            raise Blocked("공고 페이지 없음")
        if status >= 400:
            raise Blocked(f"공고 확인 불가 HTTP {status}")
        if CLOSED.search(text):
            raise Blocked("페이지에 마감 표시")
        # 제목이 안 보이면(JS 페이지 등) 열려 있다고 간주하지 않고 사람이 확인하게 한다.
        if job["title"] not in text:
            return {"validity": "unverified", "checked_at": now.isoformat()}
        return {"validity": "open", "checked_at": now.isoformat()}
    checked = job.get("checked_at")
    if not checked or now - datetime.fromisoformat(checked).replace(tzinfo=KST) > timedelta(hours=72):
        raise Blocked("공고 확인 기록이 없거나 72시간이 지남: 다시 확인 필요")
    return {"validity": "open(snapshot)", "checked_at": checked}

def evaluate(ctx):
    facts = ctx.tool("facts")()
    job = ctx.data["job"]
    def hits(tag):
        return [f["id"] for f in facts if tag in f["tags"]]
    matched = {t: hits(t) for t in job["required"] + job.get("preferred", [])}
    gaps = [t for t in job["required"] if not matched[t]]
    preferred = job.get("preferred", [])
    missing = [t for t in preferred if not matched[t]]
    base = (len(job["required"]) - len(gaps)) / len(job["required"])
    bonus = (len(preferred) - len(missing)) / len(preferred) if preferred else base
    score = round(100 * (0.8 * base + 0.2 * bonus))
    if score < ctx.input.get("min_score", 50):
        raise Blocked(f"적합도 미달 {score}점, 부족: {', '.join(gaps)}")
    return {"fit": score, "gaps": gaps + [f"우대:{t}" for t in missing], "matched": matched}

def render(job, facts, ids):
    by = {f["id"]: f for f in facts}
    return "\n".join([f"# 지원 근거 초안 — {job['company']} {job['title']}", "", "## 확인된 경험"]
                     + [f"- {by[i]['text']} [F:{i}]" for i in ids]) + "\n"

def check_grounding(text, facts):
    """제목을 뺀 모든 줄은 등록된 사실 문장과 정확히 같아야 한다."""
    by = {f["id"]: f["text"] for f in facts}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            if line.startswith("#") and re.search(r"\d+\s*(년|개월|명|%|배|위)", line):
                raise Blocked(f"제목에 수치: {line}")
            continue
        m = re.fullmatch(r"- (.+) \[F:([\w-]+)\]", line)
        if not m or by.get(m[2]) != m[1]:
            raise Blocked(f"근거 없는 문장: {line[:80]}")

def draft(ctx):
    facts = ctx.tool("facts")()
    ids = list(dict.fromkeys(i for v in ctx.data["matched"].values() for i in v))
    text = render(ctx.data["job"], facts, ids)
    check_grounding(text, facts)
    path = ctx.tool("files").save(ctx.run_id, "draft.md", text)
    return {"draft": path}

def advise(ctx):
    """선택: 로컬 모델로 면접 예상 질문. 지원 문서에는 넣지 않고, 실패해도 흐름은 계속한다."""
    llm = ctx.granted.get("local_llm")
    if not llm:
        return {}
    job = ctx.data["job"]
    try:
        text, ctx.provider, ctx.cost_krw = llm.generate(
            f"{job['company']} {job['title']} 직무 면접 예상 질문 5개를 한국어로. 요구 역량: {', '.join(job['required'])}",
            private=False)
    except Exception as exc:
        return {"advice_error": type(exc).__name__}
    return {"advice": text[:3000], "advice_checks": models.check_questions(text, job["required"])}

def approval_key(ctx):
    return digest([Path(ctx.data["draft"]).read_text(encoding="utf-8"), ctx.data["job"], ctx.data["validity"]])

def release(ctx, now=None):
    """승인된 초안을 outbox에 확정한다. 제출은 사람이 직접 한다."""
    text = Path(ctx.data["draft"]).read_text(encoding="utf-8")
    check_grounding(text, ctx.tool("facts")())      # 승인 화면 이후 편집도 다시 검사
    job = ctx.data["job"]
    if job.get("deadline") and job["deadline"][:10] < (now or datetime.now(KST)).date().isoformat():
        raise Blocked("승인 대기 중 마감됨")
    clean = re.sub(r" \[F:[\w-]+\]", "", text)
    return {"package": ctx.tool("files").publish(ctx.run_id, "application.md", clean),
            "submission": "미제출 (접수 확인 근거 필요)"}

class Files:
    def __init__(self, root):
        self.root = Path(root)
    def _write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return str(path)
    def save(self, run_id, name, text):
        return self._write(self.root / "drafts" / run_id / name, text)
    def publish(self, run_id, name, text):
        return self._write(self.root / "outbox" / run_id / name, text)

WORKFLOW = [
    Step("collect", collect),
    Step("verify", verify, tools=("fetch",)),
    Step("evaluate", evaluate, tools=("facts",)),
    Step("draft", draft, tools=("facts", "files")),
    Step("advise", advise, tools=("local_llm",)),
    Step("release", release, tools=("facts", "files"), approval=approval_key),
]
POLICY = {"career_scout": {"verify": ["fetch"], "evaluate": ["facts"], "draft": ["facts", "files"],
                           "advise": ["local_llm"],
                           "release": ["facts", "files"]}}
