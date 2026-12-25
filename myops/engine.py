"""영속 Workflow 엔진: 상태 저장, 재시도, 중복 방지, 중단 복구, 승인, 도구 권한, 실행 기록."""
import hashlib, json, sqlite3, threading, time, uuid
from pathlib import Path
from contextlib import contextmanager
from dataclasses import dataclass, field

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, workflow TEXT, idem TEXT UNIQUE, trigger TEXT, input TEXT,
 state TEXT, step INTEGER DEFAULT 0, context TEXT DEFAULT '{}', attempts INTEGER DEFAULT 0, next_at REAL DEFAULT 0,
 owner TEXT, lease REAL DEFAULT 0, note TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS step_log(id INTEGER PRIMARY KEY, run_id TEXT, step TEXT, outcome TEXT, ms REAL,
 cost_krw REAL, provider TEXT, detail TEXT, at REAL);
CREATE TABLE IF NOT EXISTS receipts(run_id TEXT PRIMARY KEY, sha TEXT, file TEXT, at REAL);
CREATE TABLE IF NOT EXISTS approvals(run_id TEXT, step TEXT, digest TEXT, decision TEXT, at REAL,
 PRIMARY KEY(run_id,step,digest));
"""

class Retryable(Exception): pass
class Blocked(Exception): pass  # 업무 규칙 위반: 재시도하지 않음

@dataclass
class Step:
    name: str
    run: object                 # fn(ctx: Ctx) -> dict
    tools: tuple = ()
    approval: object = None     # fn(context) -> 승인 대상 내용의 digest
    max_attempts: int = 3

@dataclass
class Ctx:
    run_id: str
    input: dict
    data: dict
    granted: dict
    cost_krw: float = 0.0
    provider: str = "rules"
    def tool(self, name):
        if name not in self.granted:
            raise Blocked(f"도구 권한 없음: {name}")
        return self.granted[name]

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

class Engine:
    def __init__(self, db_path, workflows, tools, policy, clock=time.time, lease_seconds=300, backoff=30):
        self.path, self.workflows, self.tools, self.policy = str(db_path), workflows, tools, policy
        self.clock, self.lease_seconds, self.backoff = clock, lease_seconds, backoff
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=20)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def submit(self, workflow, payload, trigger="manual", idem=None):
        if workflow not in self.workflows:
            raise ValueError("알 수 없는 workflow")
        idem = idem or digest([workflow, payload])
        now = self.clock()
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO runs(id,workflow,idem,trigger,input,state,created,updated)"
                       " VALUES(?,?,?,?,?,'queued',?,?)",
                       (uuid.uuid4().hex[:12], workflow, idem, trigger, json.dumps(payload, ensure_ascii=False), now, now))
            return db.execute("SELECT id FROM runs WHERE idem=?", (idem,)).fetchone()["id"]

    def get(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return dict(row) | {"context": json.loads(row["context"]), "input": json.loads(row["input"])} if row else None

    def _claim(self, owner, only=None):
        now = self.clock()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM runs WHERE ((state='queued') OR (state='retry_wait' AND next_at<=?)"
                             " OR (state='running' AND lease<?)) AND (? IS NULL OR workflow=?)"
                             " ORDER BY created LIMIT 1", (now, now, only, only)).fetchone()
            if row:
                db.execute("UPDATE runs SET state='running',owner=?,lease=?,updated=? WHERE id=?",
                           (owner, now + self.lease_seconds, now, row["id"]))
        return row["id"] if row else None

    def _save(self, run_id, owner, **values):
        values["updated"] = self.clock()
        cols = ",".join(f"{k}=?" for k in values)
        with self.db() as db:
            cur = db.execute(f"UPDATE runs SET {cols} WHERE id=? AND owner=?", (*values.values(), run_id, owner))
        return cur.rowcount == 1

    @contextmanager
    def _heartbeat(self, run_id, owner):
        """긴 step(전사 등)이 도는 동안 lease를 갱신해 다른 worker가 가져가지 않게 한다."""
        stop = threading.Event()
        def beat():
            while not stop.wait(self.lease_seconds / 3):
                self._save(run_id, owner, lease=self.clock() + self.lease_seconds)
        t = threading.Thread(target=beat, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()

    def _log(self, run_id, step, outcome, started, ctx=None, detail=""):
        with self.db() as db:
            db.execute("INSERT INTO step_log(run_id,step,outcome,ms,cost_krw,provider,detail,at) VALUES(?,?,?,?,?,?,?,?)",
                       (run_id, step, outcome, (time.perf_counter() - started) * 1000,
                        ctx.cost_krw if ctx else 0, ctx.provider if ctx else "", detail[:500], self.clock()))

    def _approved(self, run_id, step, key):
        with self.db() as db:
            row = db.execute("SELECT decision FROM approvals WHERE run_id=? AND step=? AND digest=?",
                             (run_id, step, key)).fetchone()
        return row["decision"] if row else None

    def work_once(self, only=None):
        owner = uuid.uuid4().hex
        run_id = self._claim(owner, only)
        if not run_id:
            return None
        run = self.get(run_id)
        steps, data, attempts = self.workflows[run["workflow"]], run["context"], run["attempts"]
        for i in range(run["step"], len(steps)):
            step, started = steps[i], time.perf_counter()
            allowed = set(self.policy.get(run["workflow"], {}).get(step.name, []))
            ctx = Ctx(run_id, run["input"], data, {n: self.tools[n] for n in step.tools if n in allowed and n in self.tools})
            try:
                if step.approval:
                    key = step.approval(ctx)
                    decision = self._approved(run_id, step.name, key)
                    if decision != "approve":
                        state = "rejected" if decision == "reject" else "waiting_approval"
                        self._save(run_id, owner, state=state, step=i, lease=0,
                                   context=json.dumps(data | {"approval_digest": key}, ensure_ascii=False))
                        self._log(run_id, step.name, state, started)
                        return run_id
                with self._heartbeat(run_id, owner):
                    output = step.run(ctx) or {}
            except Retryable as exc:
                attempts += 1
                state = "failed" if attempts >= step.max_attempts else "retry_wait"
                self._save(run_id, owner, state=state, step=i, attempts=attempts, lease=0, note=str(exc),
                           next_at=self.clock() + self.backoff * 2 ** (attempts - 1))
                self._log(run_id, step.name, state, started, ctx, str(exc))
                return run_id
            except Exception as exc:
                state = "blocked" if isinstance(exc, Blocked) else "failed"
                note = str(exc) if isinstance(exc, Blocked) else f"{type(exc).__name__}: {exc}"
                self._save(run_id, owner, state=state, step=i, lease=0, note=note)
                self._log(run_id, step.name, state, started, ctx, note)
                return run_id
            data.update(output)
            attempts = 0
            self._log(run_id, step.name, "ok", started, ctx)
            if not self._save(run_id, owner, step=i + 1, attempts=0, context=json.dumps(data, ensure_ascii=False),
                              lease=self.clock() + self.lease_seconds):
                return run_id  # 다른 worker가 인수함
        self._save(run_id, owner, state="succeeded", lease=0, note=None)
        return run_id

    def drain(self, limit=100, only=None):
        for _ in range(limit):
            if not self.work_once(only):
                break

    def decide(self, run_id, decision, shown_digest):
        """화면에서 본 내용(digest)에 대해서만 승인된다."""
        if decision not in ("approve", "reject"):
            raise ValueError("approve 또는 reject")
        run = self.get(run_id)
        if not run or run["state"] != "waiting_approval" or run["context"].get("approval_digest") != shown_digest:
            raise ValueError("승인 대기 상태가 아니거나 내용이 바뀌었습니다.")
        step = self.workflows[run["workflow"]][run["step"]]
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?)",
                       (run_id, step.name, shown_digest, decision, self.clock()))
            db.execute("UPDATE runs SET state='queued',updated=? WHERE id=?", (self.clock(), run_id))

    def retry(self, run_id):
        with self.db() as db:
            db.execute("UPDATE runs SET state='queued',attempts=0,note=NULL WHERE id=? AND state IN ('failed','blocked')",
                       (run_id,))

    def receipt(self, run_id, evidence):
        """접수 확인 화면·메일 파일이 있어야만 '제출 완료'가 된다."""
        run, path = self.get(run_id), Path(evidence)
        if not run or run["workflow"] != "career_scout" or run["state"] != "succeeded":
            raise ValueError("승인·패키지까지 끝난 지원 실행만 제출 기록이 가능합니다.")
        if not path.is_file() or not path.stat().st_size:
            raise ValueError("접수 증빙 파일이 없습니다.")
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO receipts VALUES(?,?,?,?)",
                       (run_id, hashlib.sha256(path.read_bytes()).hexdigest(), str(path.resolve()), self.clock()))

    def metrics(self):
        with self.db() as db:
            states = dict(db.execute("SELECT state,COUNT(*) FROM runs GROUP BY state").fetchall())
            steps = [dict(r) for r in db.execute(
                "SELECT step, COUNT(*) n, SUM(outcome='ok') ok, ROUND(AVG(ms),1) avg_ms, SUM(cost_krw) cost_krw,"
                " SUM(outcome IN ('failed','retry_wait')) errors FROM step_log GROUP BY step")]
            human = db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
            runs = [dict(r) for r in db.execute(
                "SELECT runs.*, receipts.run_id IS NOT NULL submitted FROM runs LEFT JOIN receipts ON receipts.run_id=runs.id"
                " ORDER BY created DESC LIMIT 100")]
        done = states.get("succeeded", 0)
        ended = done + states.get("failed", 0)
        return {"states": states, "steps": steps, "human_interventions": human,
                "success_rate": round(done / ended, 3) if ended else None, "runs": runs}
