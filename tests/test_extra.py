import json, sys, tempfile, unittest
from pathlib import Path
from myops import app, models, notion
from tests.test_myops import Base

class Extra(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "ll/src").mkdir(parents=True)
        (self.d / "ll/src/notion_push.py").write_text(
            "import pathlib; p=pathlib.Path(__file__).parent/'calls'; p.write_text((p.read_text() if p.exists() else '')+'x')")
        (self.d / "note.md").write_text("# n", encoding="utf-8")
        self.e, self.load = app.build(self.d / "data", self.d / "rt", lecturelens=self.d / "ll")
        self.e.tools["notion"].python = sys.executable
    def tearDown(self):
        self.tmp.cleanup()
    def test_notion_needs_approval_and_sends_once(self):
        rid = notion.submit(self.e, self.d / "note.md")
        self.e.drain()
        calls = self.d / "ll/src/calls"
        self.assertFalse(calls.exists())
        self.assertIn("note", app.page(self.e, "t"))
        self.e.decide(rid, "approve", self.e.get(rid)["context"]["approval_digest"])
        self.e.drain()
        self.e.retry(rid); self.e.drain()
        self.assertEqual(calls.read_text(), "x")
        with self.assertRaises(ValueError):
            self.e.receipt(rid, self.d / "note.md")

class Receipt(Base):
    def test_submitted_only_with_evidence(self):
        e = self.engine()
        r = self.run_job(e)
        proof = self.root / "mail.eml"
        proof.write_text("ok")
        with self.assertRaises(ValueError):
            e.receipt(r["id"], proof)          # 승인 전
        e.decide(r["id"], "approve", r["context"]["approval_digest"]); e.drain()
        with self.assertRaises(ValueError):
            e.receipt(r["id"], self.root / "none")
        e.receipt(r["id"], proof)
        self.assertTrue(e.metrics()["runs"][0]["submitted"])

    def test_local_model_failure_does_not_block(self):
        class Down:
            model = "x"
            def generate(self, *a): raise OSError()
        e = self.engine()
        e.tools["local_llm"] = models.Router(Down())
        r = self.run_job(e)
        self.assertEqual((r["state"], r["context"]["advice_error"]), ("waiting_approval", "OSError"))

if __name__ == "__main__":
    unittest.main()
