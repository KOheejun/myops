"""모델 라우팅: 개인 자료는 로컬(Ollama)만. 외부 API는 예산이 있을 때만이며 기본 예산은 0원(연결 안 함)."""
import json, os, re, urllib.request
from . import config

class LocalLLM:
    def __init__(self, model, url="http://127.0.0.1:11434/api/generate"):
        self.model, self.url = model, url

    def generate(self, prompt):
        body = json.dumps({"model": self.model, "prompt": prompt, "stream": False, "keep_alive": 0}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=240) as r:
            return json.loads(r.read())["response"]

def redact(text):
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[이메일]", text)
    return re.sub(r"01[016789][- ]?\d{3,4}[- ]?\d{4}", "[전화]", text)

class Router:
    """로컬 우선. 외부 모델은 공개 정보이고 남은 예산이 있을 때만 쓴다.
    external: model, price_krw(호출당 상한), generate(prompt)를 가진 객체."""
    def __init__(self, local=None, external=None, budget_krw=0, spent=lambda: 0.0):
        self.local, self.external, self.budget, self.spent = local, external, budget_krw, spent

    def generate(self, prompt, private=True):
        """(응답, 제공자, 비용)을 돌려준다."""
        try:
            if self.local:
                return self.local.generate(prompt), f"local:{self.local.model}", 0.0
        except OSError:
            if not self._external_allowed(private):
                raise
        if not self._external_allowed(private):
            raise RuntimeError("사용 가능한 모델 없음")
        text = self.external.generate(redact(prompt))
        return text, f"external:{self.external.model}", self.external.price_krw

    def _external_allowed(self, private):
        return bool(self.external) and not private and self.spent() + self.external.price_krw <= self.budget

def from_env():
    name = os.environ.get("MYOPS_OLLAMA_MODEL") or config.local().get("ollama_model")
    return Router(LocalLLM(name)) if name else None

def check_questions(text, required):
    """로컬 모델이 만든 면접 질문의 형식 검사(내용의 좋고 나쁨은 판정하지 않는다)."""
    lines = [l.strip() for l in text.splitlines() if l.strip().endswith("?")]
    return {"five_questions": len(lines) == 5,
            "korean": len(re.findall(r"[가-힣]", text)) > len(text) * 0.3,
            "mentions_skill": any(s.lower() in text.lower() for s in required)}
