"""CLI와 로컬 대시보드. python -m myops.app [run|serve|status]"""
import argparse, html, json, os, secrets, threading, time, traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs
from . import careerscout as cs
from . import journal, models, notion, quality
from . import transcription as tr
from .engine import Engine, digest

def build(data, runtime, tool_dir=None, lecturelens=None):
    data, runtime = Path(data), Path(runtime)
    runtime.mkdir(parents=True, exist_ok=True)
    load = lambda name, default: json.loads((data / name).read_text(encoding="utf-8")) if (data / name).exists() else default
    tools = {"fetch": cs.career_scout_fetch, "facts": lambda: load("facts.json", []), "files": cs.Files(runtime)}
    if tool_dir:
        tools["transcriber"] = tr.Transcriber(tool_dir)
    if models.from_env():
        tools["local_llm"] = models.from_env()
    if lecturelens:
        tools["notion"] = notion.Uploader(lecturelens, runtime)
    engine = Engine(runtime / "myops.db",
                    {"career_scout": cs.WORKFLOW, "transcription": tr.WORKFLOW, "notion": notion.WORKFLOW,
                     "journal": journal.WORKFLOW},
                    tools, cs.POLICY | {"transcription": tr.POLICY, "notion": notion.POLICY, "journal": journal.POLICY})
    return engine, load

def enqueue(engine, load, trigger, live=False):
    """같은 공고·사실·날짜(예약)는 한 번만 실행된다."""
    applied = load("applied.json", [])
    facts_hash = digest(load("facts.json", []))
    day = datetime.now(cs.KST).date().isoformat()
    ids = []
    for job in load("jobs.json", []):
        key = digest([job, facts_hash, live, day if trigger == "schedule" else ""])
        ids.append(engine.submit("career_scout", {"job": job, "already_applied": applied, "live": live}, trigger, key))
    return ids

def inbox(engine, load, data, live=False):
    """이벤트 실행: data/inbox에 공고 JSON을 넣으면 내용별로 한 번 실행한다."""
    for path in sorted(Path(data, "inbox").glob("*.json")):
        try:
            job = json.loads(path.read_text(encoding="utf-8-sig"))
            payload = {"job": job, "already_applied": load("applied.json", []), "live": live}
            engine.submit("career_scout", payload, "event", digest([job, live]))
        except (ValueError, OSError):
            print(f"inbox 파일 형식 오류: {path.name}")

def page(engine, token):
    m = engine.metrics()
    e = lambda x: html.escape(str(x))
    rows = ""
    for r in m["runs"]:
        inp, ctx = json.loads(r["input"]), json.loads(r["context"])
        if r["workflow"] == "transcription":
            rows += (f"<tr><td>녹음 전사<br>{e(Path(inp['path']).name)}<td>{e(r['state'])}<td>{e(ctx.get('result', '-'))}"
                     f"<td>-<td>{e(r['note'] or '')}")
            continue
        action = ""
        if r["state"] == "waiting_approval":
            source = inp["file"] if r["workflow"] == "notion" else ctx["draft"]  # journal·career_scout는 draft
            text = Path(source).read_text(encoding="utf-8-sig")
            action = f"<details><summary>초안 보기</summary><pre>{e(text)}</pre></details>"
            # 화면에 보인 내용의 digest를 함께 보낸다.
            action += (f"<form method=post action=/decide><input type=hidden name=token value={token}>"
                       f"<input type=hidden name=run value={r['id']}><input type=hidden name=digest value={ctx['approval_digest']}>"
                       "<button name=d value=approve>승인</button> <button name=d value=reject>거절</button></form>")
        if r["workflow"] in ("notion", "journal"):
            label = "Notion 업로드" if r["workflow"] == "notion" else "하루 기록"
            rows += f"<tr><td>{label}<br>{e(inp['title'])}<td>{e(r['state'])}<td>-<td>-<td>{e(r['note'] or '')}{action}"
            continue
        if ctx.get("advice"):
            action += f"<details><summary>면접 질문(로컬 모델, 미검증)</summary><pre>{e(ctx['advice'])}</pre></details>"
        if r["submitted"]:
            action += "<br><b>제출 완료(증빙 있음)</b>"
        rows += (f"<tr><td>{e(inp['job']['company'])}<br><a href='{e(inp['job']['url'])}' rel=noreferrer target=_blank>공고</a> {e(inp['job']['title'])}<td>{e(r['state'])}<br><small>{e(ctx.get('validity', ''))} · 마감 {e(inp['job'].get('deadline', '채용 시'))}</small><td>{e(ctx.get('fit','-'))}"
                 f"<td>{e(', '.join(ctx.get('gaps', [])) or '-')}<td>{e(r['note'] or '')}{action}")
    steps = "".join(f"<tr><td>{e(s['step'])}<td>{s['n']}<td>{s['ok']}<td>{s['errors']}<td>{s['avg_ms']}<td>{s['cost_krw']}" for s in m["steps"])
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>MyOps</title>"
            "<style>body{font:15px sans-serif;margin:16px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:6px;vertical-align:top}pre{white-space:pre-wrap}</style>"
            f"<h1>MyOps</h1><p>성공률 {m['success_rate']} · 사용자 개입 {m['human_interventions']} · 상태 {e(m['states'])}</p>"
            f"<table><tr><th>공고<th>상태<th>적합도<th>부족<th>메모·승인{rows}</table>"
            f"<h2>단계 기록</h2><table><tr><th>단계<th>실행<th>성공<th>오류<th>평균 ms<th>비용(원){steps}</table>")

def tick(engine, load, data, state, every, live, now):
    """예약·이벤트 실행 한 바퀴. state에는 다음 예약 시각이 남는다."""
    if every and now >= state.get("next_at", 0):
        enqueue(engine, load, "schedule", live)
        state["next_at"] = now + every * 60
    inbox(engine, load, data, live)
    journal.follow(engine)
    for workflow in ("career_scout", "notion", "journal"):
        engine.drain(only=workflow)

def serve(engine, load, data, port, every, live, transcriber=None, public=False):
    """public은 가상 자료 데모를 외부에 여는 모드(main에서 --demo만 허용)."""
    token = secrets.token_urlsafe(16)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed = lambda host: public or host in hosts
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body=""):
            self.send_response(code)
            if code == 303:
                self.send_header("Location", "/")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())
        def do_GET(self):
            if not allowed(self.headers.get("Host")):
                return self.send(403)
            self.send(200, page(engine, token)) if self.path == "/" else self.send(404)
        def do_POST(self):
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)).decode()).items()}
            if not allowed(self.headers.get("Host")) or not secrets.compare_digest(form.get("token", ""), token):
                return self.send(403)
            try:
                engine.decide(form["run"], form["d"], form["digest"])
            except (KeyError, ValueError) as exc:
                return self.send(409, html.escape(str(exc)))
            self.send(303)
        def log_message(self, *a):
            pass
    def loop():
        state = {}
        while True:
            try:
                tick(engine, load, data, state, every, live, time.time())
            except Exception:
                traceback.print_exc()
            time.sleep(2)
    def transcribe_loop():
        while True:
            try:
                tr.enqueue(engine, transcriber)
                engine.drain(only="transcription")
            except Exception:
                traceback.print_exc()
            time.sleep(10)
    threading.Thread(target=loop, daemon=True).start()
    if transcriber:      # 긴 전사가 지원 업무를 막지 않도록 별도 worker
        threading.Thread(target=transcribe_loop, daemon=True).start()
    print(f"http://127.0.0.1:{port}")
    ThreadingHTTPServer(("0.0.0.0" if public else "127.0.0.1", port), Handler).serve_forever()

def main():
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["run", "serve", "status", "retry", "receipt", "push", "journal", "eval"])
    p.add_argument("target", nargs="?", help="retry/receipt: 실행 ID, push: 올릴 md 파일")
    p.add_argument("evidence", nargs="?", help="receipt: 접수 확인 파일")
    p.add_argument("--srt", nargs="+", help="journal: 자막 파일들")
    p.add_argument("--public", action="store_true", help="--demo를 외부 접속 허용")
    p.add_argument("--lecturelens", metavar="DIR")
    p.add_argument("--demo", action="store_true", help="가상 자료만 사용")
    p.add_argument("--data", default="data")
    p.add_argument("--runtime", default=".runtime")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8780)))
    p.add_argument("--every", type=int, default=0, help="예약 실행 간격(분), 0=끔")
    p.add_argument("--live", action="store_true", help="공고 페이지를 실제로 다시 확인")
    p.add_argument("--transcribe", metavar="TOOL_DIR", help="rode-subtitles 폴더. 기존 감시기를 끄고 사용")
    a = p.parse_args()
    if a.command == "eval":
        return quality.main()
    if a.public and not a.demo:
        raise SystemExit("--public은 --demo(가상 자료)에서만 가능합니다")
    if a.demo:
        if a.public:
            enqueue(*build("demo", ".runtime-demo"), "manual")   # 방문자가 바로 볼 실행 만들기
        a.data, a.runtime, a.transcribe, a.lecturelens, a.live = "demo", ".runtime-demo", None, None, False
    engine, load = build(a.data, a.runtime, a.transcribe, a.lecturelens)
    if a.command == "serve":
        return serve(engine, load, a.data, a.port, a.every, a.live, engine.tools.get("transcriber"), a.public)
    if a.command == "retry":
        engine.retry(a.target)
        engine.drain()
    if a.command == "receipt":
        engine.receipt(a.target, a.evidence)
    if a.command == "push":
        if not a.lecturelens:
            raise SystemExit("--lecturelens 폴더가 필요합니다")
        notion.submit(engine, a.target)
        engine.drain(only="notion")
    if a.command == "journal":
        journal.submit(engine, a.srt or [], a.target)
        engine.drain(only="journal")
    if a.command == "run":
        enqueue(engine, load, "manual", a.live)
        engine.drain()
    for r in engine.metrics()["runs"]:
        inp = json.loads(r["input"])
        name = inp["job"]["company"] if "job" in inp else inp.get("title") or Path(inp["path"]).name
        print(f"{r['id']} {r['state']:17} {name} {r['note'] or ''}")

if __name__ == "__main__":
    main()
