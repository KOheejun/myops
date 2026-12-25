import json, sys, tempfile, unittest
from pathlib import Path
from myops import transcription as tr
from myops.app import page
from myops.engine import Engine

FAKE = '''import sys, pathlib
p = pathlib.Path(sys.argv[1])
if (p.parent / "fail").exists(): sys.exit(3)
p.with_suffix(".srt").write_text("1\\n00:00:00,000 --> 00:00:01,000\\nhi\\n", encoding="utf-8")
'''

class TranscriptionFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.d = Path(self.tmp.name)
        (d / "transcribe.py").write_text(FAKE)
        self.wav = d / "a.wav"
        self.wav.write_bytes(b"1234")
        (d / "state.json").write_text(json.dumps({"a": {"target": str(self.wav), "size": 4, "ticks": 1}}))
        (d / "subtitle-queue.json").write_text("{}")
        self.t = tr.Transcriber(d, root=d, python=sys.executable)
        self.now = 1000.0
        self.e = Engine(d / "db", {"transcription": tr.WORKFLOW}, {"transcriber": self.t},
                        {"transcription": tr.POLICY}, clock=lambda: self.now)
    def tearDown(self):
        self.tmp.cleanup()
    def state(self):
        rid, = tr.enqueue(self.e, self.t)
        self.e.drain()
        return rid, self.e.get(rid)

    def test_transcribes_once(self):
        rid, run = self.state()
        self.assertEqual((run["state"], run["context"]["cues"]), ("succeeded", 1))
        self.assertEqual(tr.enqueue(self.e, self.t), [])
        self.assertIn("a.wav", page(self.e, "x"))
    def test_failure_retries_then_recovers(self):
        (self.d / "fail").write_text("")
        rid, run = self.state()
        self.assertEqual(run["state"], "retry_wait")
        (self.d / "fail").unlink()
        self.now += 31
        self.e.drain()
        self.assertEqual(self.e.get(rid)["state"], "succeeded")
    def test_waits_while_other_transcriber_holds_lock(self):
        with tr.gpu_lock(self.d / "subtitle.lock"):
            _, run = self.state()
        self.assertEqual(run["state"], "retry_wait")
        self.assertFalse(self.wav.with_suffix(".srt").exists())
    def test_prior_recordings_skipped(self):
        (self.d / "subtitle-queue.json").write_text(json.dumps({str(self.wav): {"version": [4, "1"], "status": "prior"}}))
        self.assertEqual(self.t.pending(), [])
        (self.d / "subtitle-queue.json").unlink()
        self.assertEqual(self.t.pending(), [])

if __name__ == "__main__":
    unittest.main()
