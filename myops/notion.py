"""세 번째 워크플로: LectureLens의 notion_push.py를 승인 후에만 실행한다."""
import subprocess
from pathlib import Path
from .engine import Blocked, Step, digest

class Uploader:
    def __init__(self, lecturelens_dir, runtime, python=None):
        self.dir, self.runtime = Path(lecturelens_dir), Path(runtime)
        venv = self.dir / ".venv/Scripts/python.exe"
        self.python = str(python or (venv if venv.exists() else "python"))

    def push(self, run_id, file, title):
        marker = self.runtime / "sent" / run_id
        marker.parent.mkdir(parents=True, exist_ok=True)
        # Notion 페이지 생성은 멱등하지 않으므로, 한 번 시도한 실행은 자동으로 다시 보내지 않는다.
        try:
            marker.open("x").close()
        except FileExistsError:
            raise Blocked("이미 업로드를 시도함: Notion에서 확인하세요")
        r = subprocess.run([self.python, str(self.dir / "src/notion_push.py"), "--file", file, "--title", title],
                           capture_output=True, timeout=300)
        if r.returncode:
            raise Blocked("업로드 실패(일부만 올라갔을 수 있음): " + r.stderr[-300:].decode(errors="replace"))

def approval_key(ctx):
    return digest([Path(ctx.input["file"]).read_text(encoding="utf-8-sig"), ctx.input["title"]])

def upload(ctx):
    ctx.tool("notion").push(ctx.run_id, ctx.input["file"], ctx.input["title"])
    return {"result": "uploaded"}

WORKFLOW = [Step("upload", upload, tools=("notion",), approval=approval_key, max_attempts=1)]
POLICY = {"upload": ["notion"]}

def submit(engine, file, title=None):
    path = Path(file).resolve()
    if not path.is_file():
        raise ValueError("파일이 없습니다")
    title = title or path.stem
    return engine.submit("notion", {"file": str(path), "title": title}, "manual",
                         digest(["notion", path.read_text(encoding="utf-8-sig"), title]))
