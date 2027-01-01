from 實驗 import *
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, Event
from collections import Counter
import traceback, sqlite3, re, subprocess


def write(path, data):
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
    temp.replace(path)


def read(path):
    return json.loads(path.read_text())


def detail(folder, arm, w):
    if arm not in list("ABCDE") or not 1 <= int(w) <= 52:
        raise ValueError("week")
    with gzip.open(folder / f"{arm}{int(w)}.gz", "rt") as f:
        return json.load(f)


class Jobs:
    def __init__(self, f, root=HERE / "快取"):
        self.root = root
        self.f = f
        self.jobs = {}
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(1)
        root.mkdir(exist_ok=True)
        self.build = fingerprint(
            [x.read_text() for x in [HERE / "週期.py", HERE / "實驗.py"]]
        )

    def folder(self, k):
        if not re.fullmatch("[a-f0-9]{20}", k):
            raise ValueError("id")
        return self.root / k

    def submit(self, raw, sync=False):
        p = profile(raw)
        k = fingerprint([self.build, V, self.f.hash, p])[:20]
        d = self.folder(k)
        with self.lock:
            if (d / "result.json").exists():
                return dict(id=k, state="done", cached=True)
            if k in self.jobs and self.jobs[k]["state"] in ("queued", "running"):
                return dict(id=k, state=self.jobs[k]["state"])
            job = self.jobs[k] = dict(id=k, state="queued", progress=0, event=Event())

        def worker():
            def check():
                if job["event"].is_set():
                    raise InterruptedError

            def update(v, a, w):
                job.update(progress=v, arm=a, week=w)

            try:
                job.update(state="running")
                check()
                result = run(self.f, p, d, update, check)
                check()
                result["code"] = self.build
                write(d / "result.json", result)
                job.update(state="done")
            except InterruptedError:
                job.update(state="cancelled")
            except Exception as e:
                traceback.print_exc()
                job.update(
                    state="error",
                    error=str(e) if isinstance(e, ValueError) else "error",
                )

        if sync:
            worker()
        else:
            self.pool.submit(worker)
        return dict(id=k, state=job["state"], cached=False)

    def status(self, k):
        if (self.folder(k) / "result.json").exists():
            return dict(id=k, state="done", progress=1)
        return {
            a: v
            for a, v in self.jobs.get(k, {"state": "interrupted"}).items()
            if a != "event"
        }

    def review(self, k, data=None):
        folder = self.folder(k)
        with self.lock, sqlite3.connect(self.root / "回饋.sqlite") as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY,run,ref,entry)"
            )
            if data:
                a = data["arm"]
                w = int(data["week"])
                sku = data["sku"]
                row = next((x for x in detail(folder, a, w) if x["sku"] == sku), None)
                if not row or not row["review"] or row["sales"] is None:
                    raise ValueError("sku")
                qty = data["qty"]
                reason = str(data["reason"]).strip()
                if (
                    type(qty) != int
                    or not 0 <= qty <= 100000000
                    or (qty != row["units"] and not reason)
                ):
                    raise ValueError("reason")
                ref = f"{k}-{a}-{w}-{sku}"
                r = read(folder / "result.json")
                inputs = {
                    j: row[j]
                    for j in (
                        "date",
                        "supplier",
                        "coo",
                        "opening",
                        "received",
                        "scheduled",
                        "open",
                        "prior",
                        "fc",
                        "safety",
                        "pack",
                        "lead",
                        "basic",
                        "blocked",
                        "model",
                    )
                }
                post = dict(
                    recommendationID=ref,
                    decisionTimestamp=row["date"] + "T00:00:00+08:00",
                    recorded=now(),
                    snapshot=inputs,
                    modelVersion=r["modelVersion"],
                    assumptionVersion=r["assumptions"],
                    forecast=row["fc"],
                    recommendedQty=row["units"],
                    recommendedSupplier=row["supplier"],
                    recommendedDate=row["date"] if row["units"] else None,
                    adjustment=qty - row["units"],
                    reason=reason,
                    approvedDecision=qty if data.get("approved") is True else None,
                    observedSales=row["sales"],
                    actualPO=None,
                    actualArrival=None,
                    actualCost=None,
                    simulation=True,
                )
                con.execute(
                    "INSERT INTO reviews(run,ref,entry) VALUES(?,?,?)",
                    (k, ref, json.dumps(post)),
                )
            by = {}
            for id, ref, entry in con.execute(
                "SELECT id,ref,entry FROM reviews WHERE run=? ORDER BY id", (k,)
            ):
                by[ref] = dict(json.loads(entry), revision=id)
            changes = [v for v in by.values() if v["adjustment"]]
            return dict(
                records=list(by.values()),
                n=len(by),
                rate=div(len(changes), len(by)),
                up=sum(x["adjustment"] > 0 for x in changes),
                down=sum(x["adjustment"] < 0 for x in changes),
                reasons=Counter(x["reason"] for x in changes),
            )


if __name__ == "__main__":
    jobs = Jobs(Forecasts())
    for override in [
        dict(),
        dict(mode="sweep"),
        dict(mode="mc", runs=100),
        dict(sku=""),
        dict(sku="", start=33, model="WMA4"),
    ]:
        res = jobs.submit(override, True)
        print(res, flush=True)
        if res["state"] == "done":
            z = read(jobs.folder(res["id"]) / "result.json")
            print(
                z["scope"],
                z["seconds"],
                z["bridge"],
                z["pareto"],
                z["gate"],
                flush=True,
            )
