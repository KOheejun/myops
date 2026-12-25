"""실측: 녹음 복사본 1건 GPU 전사 → 하루 기록 초안 → 로컬 모델 질문 생성. docs/trial.txt에 수치만 남긴다.
원본 녹음은 읽기만 하며, 전사 내용과 파일 이름은 보고서에 적지 않는다."""
import json, os, shutil, struct, subprocess, time, urllib.request
from datetime import datetime
from pathlib import Path
from . import config, journal, models, transcription as tr
from .engine import Engine
from .careerscout import Files

ROOT = Path(__file__).resolve().parent.parent
MODEL = "qwen2.5:7b"

def wav_seconds(path):
    with open(path, "rb") as f:
        if f.read(12)[8:] != b"WAVE":
            return None
        rate = None
        while len(head := f.read(8)) == 8:
            name, size = head[:4], struct.unpack("<I", head[4:])[0]
            if name == b"fmt ":
                rate = struct.unpack("<I", f.read(size + size % 2)[8:12])[0]
            elif name == b"data":
                return size / rate if rate else None
            else:
                f.seek(size + size % 2, 1)

def samples(root, low=10_000_000, high=120_000_000, limit=5):
    """몇 분 분량의 최근 녹음 후보. 무음이면 다음 것을 시도한다."""
    found = [p for p in root.rglob("*") if p.suffix.lower() in tr.AUDIO and ".venv" not in p.parts
             and low <= p.stat().st_size <= high]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]

def transcription_trial(cfg, work, out):
    sources = samples(tr.ROOT)
    if not sources:
        out.append("[전사] 조건에 맞는 녹음 없음(10~120MB)")
        return
    audio = work / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    tool = Path(cfg["rode_tool"]).expanduser()
    engine = Engine(work / "myops.db", {"transcription": tr.WORKFLOW, "journal": journal.WORKFLOW},
                    {"transcriber": tr.Transcriber(tool, root=audio), "files": Files(work)},
                    {"transcription": tr.POLICY, "journal": journal.POLICY})
    for n, source in enumerate(sources, 1):
        copy = audio / f"sample{n}{source.suffix.lower()}"
        copy.with_suffix(".srt").unlink(missing_ok=True)
        shutil.copy2(source, copy)
        started = time.perf_counter()
        rid = engine.submit("transcription", {"path": str(copy), "size": copy.stat().st_size, "ticks": "trial"}, "manual",
                            f"trial-{n}-{time.time()}")
        engine.drain()
        took = time.perf_counter() - started
        run = engine.get(rid)
        seconds = wav_seconds(copy)
        out.append(f"[전사 {n}] 상태 {run['state']} / 음성 {round(seconds) if seconds else '?'}초 / 처리 {took:.0f}초(모델 로드 포함)"
                   f" / 결과 {run['context'].get('result')} / 자막 {run['context'].get('cues', 0)}개")
        print(out[-1], flush=True)
        if run["note"]:
            out.append("  메모: " + run["note"][-300:])
        if run["state"] == "succeeded" and copy.with_suffix(".srt").is_file():
            jid = journal.submit(engine, [copy.with_suffix(".srt")], "전사 실험 기록")
            engine.drain()
            out.append(f"[하루 기록] 상태 {engine.get(jid)['state']}")
            return

def ollama_up():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:
            return [m["name"] for m in json.load(r)["models"]]
    except OSError:
        return None

def llm_trial(out):
    names = ollama_up()
    if names is None:
        exe = shutil.which("ollama") or str(Path(os.environ.get("LOCALAPPDATA", ""), "Programs/Ollama/ollama.exe"))
        if Path(exe).is_file():
            subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(8)
            names = ollama_up()
    if not names or MODEL not in names:
        out.append(f"[로컬 모델] 사용 불가 (서버 {'없음' if names is None else '실행 중'}, {MODEL} 없음)")
        return
    jobs = json.loads((ROOT / "demo/jobs.json").read_text(encoding="utf-8"))
    job = jobs[0]
    started = time.perf_counter()
    try:
        text = models.LocalLLM(MODEL).generate(
            f"{job['title']} 직무 면접 예상 질문 5개를 한국어로. 요구 역량: {', '.join(job['required'])}")
    except OSError as exc:
        out.append(f"[로컬 모델] 호출 실패 {type(exc).__name__}")
        return
    (ROOT / ".runtime-trial/llm.txt").write_text(text, encoding="utf-8")
    out.append(f"[로컬 모델] {MODEL} / {time.perf_counter() - started:.0f}초 / 형식 검사 {models.check_questions(text, job['required'])}")
    path = ROOT / "data/local.json"
    path.write_text(json.dumps(config.local() | {"ollama_model": MODEL}, ensure_ascii=False, indent=1), encoding="utf-8")

def main():
    cfg, work = config.local(), ROOT / ".runtime-trial"
    work.mkdir(exist_ok=True)
    out = [f"실측 시각: {datetime.now():%Y-%m-%d %H:%M}"]
    for step in (lambda: transcription_trial(cfg, work, out), lambda: llm_trial(out)):   # GPU 작업은 차례로
        try:
            step()
        except Exception as exc:
            out.append(f"[오류] {type(exc).__name__}: {str(exc)[:300]}")
        print(out[-1], flush=True)
    (ROOT / "docs/trial.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))

if __name__ == "__main__":
    main()
