import json, tempfile, unittest
from datetime import datetime
from pathlib import Path
from myops import careerscout as cs
from myops.engine import Blocked, Ctx, Engine, Retryable, Step

FACTS = [{"id": "py", "text": "Python 프로젝트를 구현했다.", "tags": ["python"]}]
JOB = {"id": "j1", "company": "가상회사", "title": "가상 인턴", "url": "https://example.com/j1",
       "required": ["python"], "deadline": "2099-01-01", "checked_at": datetime.now(cs.KST).replace(tzinfo=None).isoformat()}

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 1000.0
    def tearDown(self):
        self.tmp.cleanup()
    def engine(self, steps=cs.WORKFLOW, policy=cs.POLICY, fetch=None):
        tools = {"facts": lambda: FACTS, "files": cs.Files(self.root), "fetch": fetch}
        return Engine(self.root / "db", {"career_scout": steps}, tools, policy, clock=lambda: self.now)
    def run_job(self, engine, live=False, applied=(), **job):
        rid = engine.submit("career_scout", {"job": JOB | job, "live": live, "already_applied": list(applied)})
        engine.drain()
        return engine.get(rid)

class CareerScoutFailures(Base):
    def test_expired_not_recommended(self):
        self.assertEqual(self.run_job(self.engine(), deadline="2020-01-01")["state"], "blocked")
    def test_stale_snapshot_blocked(self):
        self.assertEqual(self.run_job(self.engine(), checked_at="2020-01-01T00:00:00")["state"], "blocked")
    def test_closed_page_blocked(self):
        r = self.run_job(self.engine(fetch=lambda u: (200, "가상 인턴 접수마감")), live=True)
        self.assertIn("마감", r["note"])
    def test_already_applied(self):
        self.assertEqual(self.run_job(self.engine(), applied=[["가상회사", "인턴"]])["state"], "blocked")
    def test_low_fit(self):
        self.assertEqual(self.run_job(self.engine(), required=["sap"])["state"], "blocked")
    def test_fabricated_sentence(self):
        for bad in ["- 3년간 AI 팀장을 했다. [F:py]", "- 없는 경력 [F:ghost]", "자유 문장", "## 사용자 100명"]:
            with self.assertRaises(Blocked):
                cs.check_grounding(bad, FACTS)
    def test_no_release_without_approval(self):
        r = self.run_job(self.engine())
        self.assertEqual(r["state"], "waiting_approval")
        self.assertFalse((self.root / "outbox").exists())
    def test_approve_releases_once(self):
        e = self.engine()
        r = self.run_job(e)
        e.decide(r["id"], "approve", r["context"]["approval_digest"])
        e.drain()
        self.assertEqual(e.get(r["id"])["state"], "succeeded")
        self.assertEqual(self.run_job(e)["id"], r["id"])  # 중복 실행 없음
        self.assertEqual(len(list((self.root / "outbox").iterdir())), 1)
    def test_edit_after_approval_requires_new_approval(self):
        e = self.engine()
        r = self.run_job(e)
        e.decide(r["id"], "approve", r["context"]["approval_digest"])
        Path(r["context"]["draft"]).write_text("# 바뀜\n", encoding="utf-8")
        e.drain()
        self.assertEqual(e.get(r["id"])["state"], "waiting_approval")
        self.assertFalse((self.root / "outbox").exists())
    def test_wrong_digest_refused(self):
        e = self.engine()
        r = self.run_job(e)
        with self.assertRaises(ValueError):
            e.decide(r["id"], "approve", "0" * 64)
    def test_permission_denied(self):
        self.assertIn("권한", self.run_job(self.engine(policy={}))["note"])

class Recovery(Base):
    def test_retry_then_success_and_limit(self):
        calls = []
        def flaky(ctx):
            calls.append(1)
            if len(calls) < 2:
                raise Retryable("timeout")
        e = self.engine(steps=[Step("a", flaky)])
        rid = e.submit("career_scout", {})
        e.drain()
        self.assertEqual(e.get(rid)["state"], "retry_wait")
        self.now += 31
        e.drain()
        self.assertEqual(e.get(rid)["state"], "succeeded")
        def down(ctx):
            raise Retryable("down")
        e = self.engine(steps=[Step("a", down, max_attempts=2)])
        rid = e.submit("career_scout", {"x": 1})
        e.drain(); self.now += 100; e.drain()
        self.assertEqual(e.get(rid)["state"], "failed")
    def test_crashed_run_resumes_without_repeating_done_steps(self):
        done = []
        class Crash(BaseException):
            pass
        def second(ctx):
            done.append("b")
            if done.count("b") == 1:
                raise Crash()
        steps = [Step("a", lambda c: done.append("a")), Step("b", second)]
        e = self.engine(steps=steps)
        rid = e.submit("career_scout", {})
        with self.assertRaises(Crash):
            e.work_once()
        self.assertIsNone(self.engine(steps=steps).work_once())  # lease 유효: 중복 실행 안 함
        self.now += 301
        self.engine(steps=steps).drain()
        self.assertEqual(done, ["a", "b", "b"])
        self.assertEqual(e.get(rid)["state"], "succeeded")

if __name__ == "__main__":
    unittest.main()
