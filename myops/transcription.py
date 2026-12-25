"""두 번째 워크플로: 기존 rode-subtitles 도구의 transcribe.py를 그대로 실행한다(원본 수정 없음)."""
import json, re, subprocess, sys
from contextlib import contextmanager
from pathlib import Path
from . import config
from .engine import Blocked, Retryable, Step, digest

ROOT = Path(config.local().get("audio_root", "recordings"))
AUDIO = (".wav", ".wave", ".bwf")

@contextmanager
def gpu_lock(path):
    """기존 감시기와 같은 잠금 파일을 써서 GPU 전사가 겹치지 않게 한다."""
    with open(path, "a+b") as f:
        f.seek(0)
        try:
            try:
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except ImportError:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Retryable("다른 전사 프로세스(기존 감시기 포함)가 실행 중")
        yield

class Transcriber:
    def __init__(self, tool_dir, root=ROOT, python=None):
        self.tool, self.root = Path(tool_dir), Path(root)
        self.python = str(python or config.local().get("whisper_python", sys.executable))

    def pending(self):
        """검증된 백업 중 기존 큐가 처리하지 않은 것. 큐가 없으면 과거 녹음을 몰아서 처리하지 않는다."""
        state, queue = self.tool / "state.json", self.tool / "subtitle-queue.json"
        if not state.exists() or not queue.exists():
            return []
        done = json.loads(queue.read_text(encoding="utf-8-sig"))
        out = []
        for row in json.loads(state.read_text(encoding="utf-8-sig")).values():
            path = Path(row["target"])
            if not path.is_relative_to(self.root) or ".." in path.parts or path.suffix.lower() not in AUDIO:
                continue
            old = done.get(str(path))
            if old and old.get("version") == [row["size"], str(row["ticks"])] and old.get("status") != "pending":
                continue
            if not path.with_suffix(".srt").exists():
                out.append({"path": str(path), "size": row["size"], "ticks": str(row["ticks"])})
        return out

    def run(self, path, size):
        with gpu_lock(self.tool / "subtitle.lock"):
            try:
                r = subprocess.run([self.python, str(self.tool / "transcribe.py"), path, str(size)],
                                   capture_output=True, timeout=6 * 3600,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise Retryable(f"전사 실행 실패: {type(exc).__name__}")
        if r.returncode:
            raise Retryable(f"전사 오류 {r.returncode}: {r.stderr[-300:].decode(errors='replace')}")
        return "No speech detected" in r.stdout.decode(errors="replace")

def check(ctx):
    path = Path(ctx.input["path"])
    if not path.is_file():
        raise Retryable("녹음 파일에 접근할 수 없음(드라이브 확인)")
    if path.stat().st_size != ctx.input["size"]:
        raise Blocked("백업 크기 불일치")
    return {}

def transcribe(ctx):
    path = Path(ctx.input["path"])
    if path.with_suffix(".srt").exists():
        return {"result": "existing"}          # 사람이 고친 자막을 덮어쓰지 않는다
    silent = ctx.tool("transcriber").run(str(path), ctx.input["size"])
    ctx.provider = "local:faster-whisper large-v3"
    return {"result": "no_speech" if silent else "done"}

TIME = re.compile(r"(\d\d):(\d\d):(\d\d),(\d{3}) --> (\d\d):(\d\d):(\d\d),(\d{3})")

def check_srt(ctx):
    """형식 검사. 글자 정확도는 정답셋이 없어 측정하지 않는다."""
    if ctx.data["result"] == "no_speech":
        return {}
    srt = Path(ctx.input["path"]).with_suffix(".srt")
    if not srt.is_file():
        raise Blocked("SRT가 생성되지 않음")
    last, cues = 0, 0
    for m in TIME.finditer(srt.read_text(encoding="utf-8-sig")):
        v = [int(x) for x in m.groups()]
        start, end = (((v[i] * 60 + v[i+1]) * 60 + v[i+2]) * 1000 + v[i+3] for i in (0, 4))
        if start < last or end <= start:
            raise Blocked("자막 시간 순서 오류")
        last, cues = end, cues + 1
    if not cues:
        raise Blocked("자막 항목이 없음")
    return {"cues": cues}

WORKFLOW = [Step("check", check), Step("transcribe", transcribe, tools=("transcriber",), max_attempts=8),
            Step("check_srt", check_srt)]
POLICY = {"transcribe": ["transcriber"]}

def enqueue(engine, transcriber):
    return [engine.submit("transcription", item, "event", digest(["transcription", item]))
            for item in transcriber.pending()]
