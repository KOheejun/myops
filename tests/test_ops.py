import json, tempfile, unittest
from pathlib import Path
from myops import app, journal, models, quality

class Quality(unittest.TestCase):
    def test_eval_cases_all_pass(self):
        for name, r in quality.evaluate().items():
            self.assertEqual(r["failed"], [], name)

class Triggers(unittest.TestCase):
    def test_schedule_once_per_interval_and_event_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp, "data"); (data / "inbox").mkdir(parents=True)
            job = {"id": "a", "company": "가상", "title": "인턴", "url": "https://example.com", "required": ["x"],
                   "checked_at": "2099-01-01T00:00:00"}
            (data / "jobs.json").write_text(json.dumps([job]), encoding="utf-8")
            e, load = app.build(data, Path(tmp, "rt"))
            state = {}
            for now in (0, 1, 90):
                app.tick(e, load, data, state, 1, False, now)
            self.assertEqual(len(e.metrics()["runs"]), 1)   # 같은 날 같은 공고는 한 번
            (data / "inbox/new.json").write_text(json.dumps(job | {"id": "b"}), encoding="utf-8")
            app.tick(e, load, data, state, 0, False, 100)
            app.tick(e, load, data, state, 0, False, 102)
            self.assertEqual(sorted(r["trigger"] for r in e.metrics()["runs"]), ["event", "schedule"])

class Routing(unittest.TestCase):
    class External:
        model, price_krw, seen = "fake", 10, None
        def generate(self, prompt):
            self.seen = prompt
            return "ok"
    class Down:
        model = "d"
        def generate(self, prompt):
            raise OSError()

    def test_private_and_budget_block_external(self):
        ext = self.External()
        for router, private in [(models.Router(self.Down(), ext, 100), True), (models.Router(self.Down(), ext, 0), False),
                                (models.Router(self.Down(), ext, 100, lambda: 95), False)]:
            with self.assertRaises(OSError):
                router.generate("p", private)
        self.assertIsNone(ext.seen)
        out = models.Router(self.Down(), ext, 100).generate("a@b.com 010-1234-5678", private=False)
        self.assertEqual(out, ("ok", "external:fake", 10))
        self.assertEqual(ext.seen, "[이메일] [전화]")

class Questions(unittest.TestCase):
    def test_retries_until_checks_pass(self):
        good = json.dumps({"questions": ["Python을 설명해 주세요."] * 5}, ensure_ascii=False)
        bad = json.dumps({"questions": ["Python 经验을 말해 주세요."] * 5}, ensure_ascii=False)
        class Fake:
            model, out = "f", [bad, good]
            def generate(self, prompt, schema=None):
                return self.out.pop(0)
        text, _, _, checks, tries = models.questions(models.Router(Fake()), "인턴", ["Python"])
        self.assertEqual((tries, all(checks.values()), len(text.splitlines())), (2, True, 5))
    def test_polite_requests_count_and_chinese_fails(self):
        text = "1. Python을 설명해 주세요.\n2. API란?\n3. 설명해 보세요.\n4. 무엇인가요?\n5. 경험을分享"
        checks = models.check_questions(text, ["Python"])
        self.assertTrue(checks["five_questions"])
        self.assertFalse(checks["no_chinese_or_japanese"])

class AutoJournal(unittest.TestCase):
    def test_finished_transcription_makes_one_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp, "a.wav")
            wav.with_suffix(".srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n안녕\n", encoding="utf-8")
            e, load = app.build(Path(tmp, "data"), Path(tmp, "rt"))
            rid = e.submit("transcription", {"path": str(wav)}, "event")
            with e.db() as db:
                db.execute("UPDATE runs SET state='succeeded', context=? WHERE id=?", ('{"result": "done"}', rid))
            for now in (0, 1):
                app.tick(e, load, Path(tmp, "data"), {}, 0, False, now)
            runs = [r for r in e.metrics()["runs"] if r["workflow"] == "journal"]
            self.assertEqual([r["state"] for r in runs], ["waiting_approval"])

class Journal(unittest.TestCase):
    def test_srt_to_approved_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            srt = Path(tmp, "rec1.srt")
            srt.write_text("1\n00:00:01,000 --> 00:00:02,000\n첫 문장\n\n2\n00:01:00,000 --> 00:01:02,000\n둘째\n", encoding="utf-8")
            e, _ = app.build(Path(tmp, "data"), Path(tmp, "rt"))
            rid = journal.submit(e, [srt])
            e.drain()
            run = e.get(rid)
            self.assertEqual(run["state"], "waiting_approval")
            self.assertIn("- 00:01 둘째", Path(run["context"]["draft"]).read_text(encoding="utf-8"))
            self.assertIn("하루 기록", app.page(e, "t"))
            e.decide(rid, "approve", run["context"]["approval_digest"]); e.drain()
            self.assertTrue(Path(e.get(rid)["context"]["result"]).is_file())

if __name__ == "__main__":
    unittest.main()
