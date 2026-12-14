"""Persistent DAG executor. All state lives in the database so a restart loses nothing."""
import json, os, socket, threading, time, traceback, uuid
from . import db
from .config import data_dir, redact

LEASE = 60
MAX_RECOVERIES = 10


class NodeError(Exception):
    """permanent=True: retrying cannot help (bad input, missing configuration)."""
    def __init__(self, msg, permanent=False):
        super().__init__(msg)
        self.permanent = permanent


def parents_of(graph):
    p = {n["id"]: set() for n in graph["nodes"]}
    for a, b in graph["edges"]:
        p[b].add(a)
    return p


def validate_graph(graph, registry):
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list) or not 0 < len(nodes) <= 100:
        raise ValueError("graph harus berisi nodes dan edges (maks 100 node)")
    ids = set()
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"].isidentifier() or n["id"] in ids:
            raise ValueError("id node tidak valid atau ganda")
        if n.get("type") not in registry:
            raise ValueError(f"tipe node tidak dikenal: {n.get('type')}")
        cfg = n.get("config", {})
        if not isinstance(cfg, dict) or set(cfg) - set(registry[n["type"]].get("config", {})) - {"max_attempts", "retry_delay"}:
            raise ValueError(f"config node {n['id']} tidak valid")
        for k in ("max_attempts", "retry_delay"):
            if k in cfg:
                float(cfg[k])
        ids.add(n["id"])
    if len({n["type"] for n in nodes}) != len(nodes):
        raise ValueError("setiap tipe node hanya boleh sekali per workflow")
    for e in edges:
        if not (isinstance(e, list) and len(e) == 2 and e[0] in ids and e[1] in ids and e[0] != e[1]):
            raise ValueError("edge tidak valid")
    par, done = parents_of(graph), set()
    while len(done) < len(ids):
        ready = [i for i in ids - done if par[i] <= done]
        if not ready:
            raise ValueError("workflow tidak boleh melingkar")
        done.update(ready)
    return par


def descendants(graph, start):
    out, todo = set(), [start]
    while todo:
        cur = todo.pop()
        for a, b in graph["edges"]:
            if a == cur and b not in out:
                out.add(b)
                todo.append(b)
    return out


def create_run(workflow_id, run_input, registry):
    wf = db.one("SELECT * FROM workflows WHERE id=?", workflow_id)
    if not wf:
        raise ValueError("workflow tidak ditemukan")
    graph = json.loads(wf["graph"])
    validate_graph(graph, registry)
    now = time.time()
    with db.db(write=True) as c:
        rid = c.execute("INSERT INTO runs(workflow_id,graph,input,status,created,updated) VALUES(?,?,?,?,?,?)",
                        (workflow_id, wf["graph"], json.dumps(run_input), "queued", now, now)).lastrowid
        for n in graph["nodes"]:
            c.execute("INSERT INTO node_runs(run_id,node_id,type,status) VALUES(?,?,?,'pending')",
                      (rid, n["id"], n["type"]))
    return rid


def _refresh_run(c, run_id):
    run = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if run["status"] in ("paused", "cancelled"):
        return
    par = parents_of(json.loads(run["graph"]))
    st = {r["node_id"]: dict(r) for r in c.execute("SELECT * FROM node_runs WHERE run_id=?", (run_id,))}
    values = [s["status"] for s in st.values()]
    status = "running"
    if all(v == "success" for v in values):
        status = "success"
    elif "failed" in values:
        status = "failed"
    elif "running" not in values:
        ready = [i for i, s in st.items() if s["status"] == "pending"
                 and all(st[p]["status"] == "success" for p in par[i])]
        if ready and all(st[i]["type"] == "approval" for i in ready):
            status = "waiting_approval"
    c.execute("UPDATE runs SET status=?, updated=? WHERE id=?", (status, time.time(), run_id))


def recover(now=None):
    """Return jobs whose worker died (expired lease) to the queue."""
    now = now or time.time()
    with db.db(write=True) as c:
        rows = c.execute("SELECT * FROM node_runs WHERE status='running' AND lease_until<?", (now,)).fetchall()
        for r in rows:
            crashes = c.execute("SELECT COUNT(*) FROM attempts WHERE run_id=? AND node_id=? AND status='interrupted'",
                                (r["run_id"], r["node_id"])).fetchone()[0]
            status = "failed" if crashes >= MAX_RECOVERIES else "pending"
            c.execute("UPDATE node_runs SET status=?, worker=NULL WHERE run_id=? AND node_id=?",
                      (status, r["run_id"], r["node_id"]))
            c.execute("UPDATE attempts SET status='interrupted', finished=? WHERE run_id=? AND node_id=? "
                      "AND status='running'", (now, r["run_id"], r["node_id"]))
            c.execute("INSERT INTO logs(run_id,node_id,ts,level,message) VALUES(?,?,?,?,?)",
                      (r["run_id"], r["node_id"], now, "warn", "Worker terhenti; job dipulihkan"))
            _refresh_run(c, r["run_id"])
    return len(rows)


def claim(worker):
    now = time.time()
    with db.db(write=True) as c:
        runs = c.execute("SELECT * FROM runs WHERE status IN ('queued','running','waiting_approval') ORDER BY id").fetchall()
        for run in runs:
            graph = json.loads(run["graph"])
            par = parents_of(graph)
            st = {r["node_id"]: dict(r) for r in c.execute("SELECT * FROM node_runs WHERE run_id=?", (run["id"],))}
            for node in graph["nodes"]:
                s = st[node["id"]]
                if s["status"] != "pending" or node["type"] == "approval" or s["next_at"] > now:
                    continue
                if not all(st[p]["status"] == "success" for p in par[node["id"]]):
                    continue
                n = s["attempts"] + 1
                c.execute("UPDATE node_runs SET status='running', attempts=?, worker=?, lease_until=?, started=?, "
                          "error=NULL WHERE run_id=? AND node_id=?", (n, worker, now + LEASE, now, run["id"], node["id"]))
                c.execute("INSERT INTO attempts(run_id,node_id,attempt,status,started) VALUES(?,?,?,'running',?)",
                          (run["id"], node["id"], n, now))
                _refresh_run(c, run["id"])
                return dict(run), node, n
    return None


class Ctx:
    def __init__(self, run, node):
        self.run_id = run["id"]
        self.node_id = node["id"]
        self.config = node.get("config", {})
        self.input = json.loads(run["input"])
        self.dir = data_dir() / "runs" / str(run["id"])
        self.dir.mkdir(parents=True, exist_ok=True)

    def log(self, msg, level="info"):
        db.log(self.run_id, self.node_id, level, msg)

    def outputs(self):
        return {r["type"]: json.loads(r["output"] or "{}") for r in
                db.q("SELECT type,output FROM node_runs WHERE run_id=? AND status='success'", self.run_id)}

    def need(self, node_type):
        o = self.outputs()
        if node_type not in o:
            raise NodeError(f"butuh output node '{node_type}': hubungkan node itu sebelum node ini", permanent=True)
        return o[node_type]


def step(registry, worker):
    job = claim(worker)
    if not job:
        return False
    run, node, attempt = job
    ctx = Ctx(run, node)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(LEASE / 4):
            db.x("UPDATE node_runs SET lease_until=? WHERE run_id=? AND node_id=? AND worker=? AND status='running'",
                 time.time() + LEASE, run["id"], node["id"], worker)

    threading.Thread(target=heartbeat, daemon=True).start()
    ctx.log(f"Mulai (percobaan {attempt})")
    output, error, permanent = None, None, False
    try:
        output = registry[node["type"]]["fn"](ctx) or {}
        json.dumps(output)
    except NodeError as e:
        error, permanent = str(e), e.permanent
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        ctx.log(traceback.format_exc()[-1500:], "debug")
    finally:
        stop.set()

    now = time.time()
    max_attempts = max(1, min(int(float(ctx.config.get("max_attempts", 3))), 10))
    with db.db(write=True) as c:
        cur = c.execute("SELECT * FROM node_runs WHERE run_id=? AND node_id=?", (run["id"], node["id"])).fetchone()
        if cur["worker"] != worker or cur["status"] != "running" or cur["attempts"] != attempt:
            return True  # recovered elsewhere: discard the stale result
        if error is None:
            status = "success"
            c.execute("UPDATE node_runs SET status='success', output=?, finished=? WHERE run_id=? AND node_id=?",
                      (json.dumps(output), now, run["id"], node["id"]))
        else:
            error = redact(error)[:1000]
            status = "failed" if permanent or attempt >= max_attempts else "pending"
            delay = min(300, float(ctx.config.get("retry_delay", 5)) * 2 ** (attempt - 1))
            c.execute("UPDATE node_runs SET status=?, error=?, next_at=?, finished=? WHERE run_id=? AND node_id=?",
                      (status, error, now + delay, now, run["id"], node["id"]))
        c.execute("UPDATE attempts SET status=?, error=?, finished=? WHERE run_id=? AND node_id=? AND attempt=? "
                  "AND status='running'", ("success" if error is None else "failed", error, now,
                                           run["id"], node["id"], attempt))
        _refresh_run(c, run["id"])
    ctx.log("Selesai" if error is None else f"Gagal: {error}" + (" (akan dicoba lagi)" if status == "pending" else ""),
            "info" if error is None else "error")
    return True


def set_state(run_id, action):
    with db.db(write=True) as c:
        run = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not run:
            raise ValueError("run tidak ditemukan")
        if action == "pause" and run["status"] in ("queued", "running", "waiting_approval"):
            new = "paused"
        elif action == "resume" and run["status"] == "paused":
            new = "running"
        elif action == "cancel" and run["status"] not in ("success", "cancelled"):
            new = "cancelled"
        else:
            raise ValueError(f"tidak bisa {action} pada status {run['status']}")
        c.execute("UPDATE runs SET status=?, updated=? WHERE id=?", (new, time.time(), run_id))
        if new == "running":
            _refresh_run(c, run_id)


def retry_from(run_id, node_id):
    """Re-execute one node and everything downstream (debugging / manual retry)."""
    with db.db(write=True) as c:
        run = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not run:
            raise ValueError("run tidak ditemukan")
        graph = json.loads(run["graph"])
        types = {n["id"]: n["type"] for n in graph["nodes"]}
        if node_id not in types:
            raise ValueError("node tidak ditemukan")
        targets = {node_id} | descendants(graph, node_id)
        reset_types = {types[t] for t in targets}
        up = c.execute("SELECT video_id FROM uploads WHERE run_id=?", (run_id,)).fetchone()
        if up and up["video_id"] and reset_types & {"render", "approval"}:
            raise ValueError("video run ini sudah diunggah; buat run baru untuk mengubah isinya")
        if c.execute("SELECT 1 FROM node_runs WHERE run_id=? AND status='running'", (run_id,)).fetchone():
            raise ValueError("tunggu node yang sedang berjalan selesai")
        for t in targets:
            c.execute("UPDATE node_runs SET status='pending', attempts=0, output=NULL, error=NULL, next_at=0 "
                      "WHERE run_id=? AND node_id=?", (run_id, t))
        if reset_types & {"approval", "render"}:
            c.execute("DELETE FROM approvals WHERE run_id=?", (run_id,))
        c.execute("UPDATE runs SET status='running', updated=? WHERE id=?", (time.time(), run_id))
        _refresh_run(c, run_id)


def approve(run_id, approved, note, video_sha, override_qc, publish_at):
    with db.db(write=True) as c:
        run = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not run or run["status"] != "waiting_approval":
            raise ValueError("run tidak sedang menunggu persetujuan")
        node = c.execute("SELECT * FROM node_runs WHERE run_id=? AND type='approval' AND status='pending'",
                         (run_id,)).fetchone()
        now = time.time()
        decision = "approve" if approved else "reject"
        c.execute("INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?,?)",
                  (run_id, decision, note, video_sha, int(override_qc), publish_at, now))
        c.execute("UPDATE node_runs SET status=?, output=?, error=?, finished=? WHERE run_id=? AND node_id=?",
                  ("success" if approved else "failed", json.dumps({"decision": decision, "note": note}),
                   None if approved else "Ditolak: " + note, now, run_id, node["node_id"]))
        _refresh_run(c, run_id)


def worker_loop(registry, stop: threading.Event):
    worker = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    while not stop.is_set():
        try:
            recover()
            if not step(registry, worker):
                stop.wait(1)
        except Exception as e:
            print("worker error:", redact(e))
            stop.wait(5)
