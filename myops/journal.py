"""네 번째 워크플로: 전사 자막(SRT) → 시간순 하루 기록 초안 → 승인 → 확정본.
LifeLog Journal(나의 여정) 웹앱의 '음성 → 초안 → 검수' 흐름을 로컬·모델 없이 잇는다. 요약하지 않고 원문을 옮긴다."""
import json, re
from pathlib import Path
from .engine import Blocked, Step, digest

CUE = re.compile(r"(\d\d:\d\d):\d\d,\d{3} --> .*\n((?:.+\n?)+)")

def build(ctx):
    lines = [f"# {ctx.input['title']}", ""]
    for name in ctx.input["files"]:
        path = Path(name)
        cues = CUE.findall(path.read_text(encoding="utf-8-sig").replace("\r\n", "\n"))
        if not cues:
            raise Blocked(f"자막 항목이 없음: {path.name}")
        lines.append(f"## {path.stem}")
        lines += [f"- {start} {' '.join(text.split())}" for start, text in cues]
        lines.append("")
    return {"draft": ctx.tool("files").save(ctx.run_id, "journal.md", "\n".join(lines))}

def approval_key(ctx):
    return digest(Path(ctx.data["draft"]).read_text(encoding="utf-8"))

def confirm(ctx):
    text = Path(ctx.data["draft"]).read_text(encoding="utf-8")
    return {"result": ctx.tool("files").publish(ctx.run_id, "journal.md", text)}

WORKFLOW = [Step("build", build, tools=("files",)), Step("confirm", confirm, tools=("files",), approval=approval_key)]
POLICY = {"build": ["files"], "confirm": ["files"]}

def follow(engine):
    """전사가 끝난 녹음은 하루 기록 초안까지 자동으로 만든다. 확정은 승인이 필요하다."""
    with engine.db() as db:
        rows = db.execute("SELECT id,input,context FROM runs WHERE workflow='transcription' AND state='succeeded'").fetchall()
    for row in rows:
        srt = Path(json.loads(row["input"])["path"]).with_suffix(".srt")
        if json.loads(row["context"]).get("result") == "done" and srt.is_file():
            engine.submit("journal", {"files": [str(srt.resolve())], "title": f"{srt.stem} 기록"}, "event",
                          digest(["journal-auto", row["id"]]))     # 전사 1건당 초안 1건

def submit(engine, files, title=None):
    paths = sorted(Path(f).resolve() for f in files)
    if not paths or not all(p.is_file() for p in paths):
        raise ValueError("SRT 파일이 없습니다")
    title = title or f"{paths[0].stem} 기록"
    key = digest(["journal", title, [p.read_text(encoding="utf-8-sig") for p in paths]])
    return engine.submit("journal", {"files": [str(p) for p in paths], "title": title}, "manual", key)
