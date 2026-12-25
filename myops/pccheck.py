"""이 PC에서 실제로 되는지 확인해 docs/pc-check.txt에 남긴다. 파일 이름·개인 자료 내용은 적지 않는다."""
import json, os, platform, shutil, subprocess, sys, time, urllib.request
from datetime import datetime
from pathlib import Path
from . import config, transcription as tr

ROOT = Path(__file__).resolve().parent.parent

def run(cmd, timeout=300):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=timeout,
                           env=os.environ | {"PYTHONUTF8": "1"})
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, type(exc).__name__

def serve_check():
    proc = subprocess.Popen([sys.executable, "-m", "myops.app", "serve", "--demo", "--port", "8799"], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ | {"PYTHONUTF8": "1"})
    try:
        for _ in range(20):
            time.sleep(0.5)
            try:
                with urllib.request.urlopen("http://127.0.0.1:8799", timeout=5) as r:
                    return f"HTTP {r.status}"
            except OSError:
                pass
        return "응답 없음"
    finally:
        proc.terminate()

def main():
    home = Path.home()
    codex = Path(config.local().get("rode_tool", "rode-subtitles")).expanduser()
    venv = Path(config.local().get("whisper_python", "none"))
    out = [f"확인 시각: {datetime.now():%Y-%m-%d %H:%M}", f"Python {platform.python_version()} / {platform.system()} {platform.release()}"]
    for title, args in [("단위 테스트", ["-m", "unittest", "discover", "-s", "tests", "-t", "."]), ("품질 평가", ["-m", "myops.app", "eval"])]:
        code, text = run([sys.executable, *args])
        out += [f"\n[{title}] {'통과' if code == 0 else '실패'}", text[-2000:]]
    out += ["\n[대시보드] " + serve_check()]
    live = run([sys.executable, "-m", "myops.app", "run", "--live", "--runtime", ".runtime-check"])
    out += ["\n[공고 실시간 확인]", live[1][-2000:]]
    out += ["\n[GPU] " + run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])[1][:200],
            "[Ollama] " + (run(["ollama", "list"])[1][:500] if shutil.which("ollama") else "설치 안 됨"),
            f"[전사 도구] 폴더 {codex.is_dir()} / venv {venv.is_file()} / 녹음 드라이브 {tr.ROOT.is_dir()}",
            f"[LectureLens] venv {(home / 'lecturelens/.venv/Scripts/python.exe').is_file()} / .env {(home / 'lecturelens/.env').is_file()}"]
    path = ROOT / "docs/pc-check.txt"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))
    print(f"\n저장: {path}")

if __name__ == "__main__":
    main()
