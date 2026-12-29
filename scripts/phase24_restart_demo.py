"""Phase 24 PR 1 (directive §3.2-8) — the restart demo: experiments through the
HTTP API of REAL server processes, one of them killed in the middle of a run.

    python scripts/phase24_restart_demo.py --store "$STORE" [--row L] [--log demo.log]

``$STORE`` holds the reference mines of ``scripts/e2_compare_capacity.py``.
One of them is COPIED (every size, byte and modification time kept) into a
temporary data directory; the store itself is never written. The servers are
the product as it is started (``uvicorn minegen.main:app``) with
``MINEGEN_DATA_DIR`` on that directory — no test hook, no injected service.

What it shows, step by step (each step prints the request and what came back):

 1. BASE and D120 are defined (ONE capture) and run;
 2. a 5 × 5 grid is started and CANCELLED after three results: three are
    kept, the rest are not run; the same grid is run again in full (a retry);
 3. another run is started and the server process is KILLED (``SIGKILL``)
    after three results;
 4. a NEW process on the same directory: the killed run is FAILED /
    PROCESS_INTERRUPTED with its published results, nothing runs by itself,
    every earlier result is byte for byte what it was, and an explicit retry
    completes;
 5. the mine's assumptions are changed: the experiment says CHANGED, the
    stored results stay, and a retry still gives the numbers of step 1;
 6. the mine is deleted: DELETED — the results open and the retry still works.

Exit 0 when every check holds, 1 otherwise. This script reads the
application over HTTP; it is not imported by it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROWS: dict[str, str] = {
    "L": "e1-l-longhole",
    "C1": "e1-c1-cut-fill",
    "C2": "e1-c2-cut-fill-panel-lift",
    "R": "e2-r-room-pillar",
}
BACKEND = Path(__file__).resolve().parents[1] / "backend"
PAIR = [
    {"label": "BASE", "factors": {}},
    {"label": "D120", "factors": {"developmentRate": 1.2}},
]
WIDE = [
    {"key": "developmentRate", "values": [0.6, 0.8, 1.0, 1.2, 1.4]},
    {"key": "miningRate", "values": [0.6, 0.8, 1.0, 1.2, 1.4]},
]


class Log:
    def __init__(self, path: Path | None) -> None:
        self.lines: list[str] = []
        self.path = path
        self.failed: list[str] = []

    def say(self, text: str = "") -> None:
        print(text, flush=True)
        self.lines.append(text)

    def check(self, what: str, holds: bool) -> None:
        self.say(f"    [{'ok' if holds else 'FAILED'}] {what}")
        if not holds:
            self.failed.append(what)

    def close(self) -> None:
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def tree_state(root: Path) -> dict[str, tuple[int, int, str]]:
    return {
        str(p.relative_to(root)): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".owner.lock"
    }


class Server:
    """The product, as it is started: ``uvicorn minegen.main:app``."""

    def __init__(self, data: Path, log: Log) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = int(probe.getsockname()[1])
        self.log = log
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "minegen.main:app",
                "--app-dir",
                "src",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--log-level",
                "warning",
            ],
            cwd=BACKEND,
            env={**os.environ, "MINEGEN_DATA_DIR": str(data), "MINEGEN_DEMOS_AUTOBAKE": "0"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.base = f"http://127.0.0.1:{self.port}/api/v1"
        deadline = time.monotonic() + 90.0
        while True:
            if self.process.poll() is not None:
                raise SystemExit("the server did not start")
            try:
                if self.request("GET", "/health", quiet=True)[0] == 200:
                    break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise SystemExit("the server did not answer in 90 s")
            time.sleep(0.05)
        log.say(f"  server process {self.process.pid} is up")

    def request(
        self, method: str, path: str, body: Any = None, *, quiet: bool = False, key: str = ""
    ) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if key:
            headers["Idempotency-Key"] = key
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                status, text = response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            status, text = err.code, err.read().decode("utf-8")
        answer = json.loads(text) if text else None
        if not quiet:
            sent = "" if body is None else " " + json.dumps(body)
            self.log.say(f"  {method} {path}{sent[:160]}  ->  {status}")
        return status, answer

    def wait(self, eid: str, rid: str, *, results: int | None = None) -> Any:
        """Until the run has ended — or, with ``results``, until that many
        results are published."""
        deadline = time.monotonic() + 600.0
        while True:
            view = self.request("GET", f"/experiments/{eid}/runs/{rid}", quiet=True)[1]
            done = view["counts"]["total"] - view["counts"]["notRun"]
            if view["status"] not in ("QUEUED", "RUNNING"):
                return view
            if results is not None and done >= results:
                return view
            if time.monotonic() > deadline:
                raise SystemExit("the run did not end in 600 s")
            time.sleep(0.005)

    def stop(self) -> None:
        self.process.send_signal(signal.SIGTERM)
        self.process.wait(60)
        self.log.say(f"  server process {self.process.pid} stopped (SIGTERM)")

    def kill(self) -> None:
        self.process.kill()
        self.process.wait(60)
        self.log.say(f"  server process {self.process.pid} KILLED (SIGKILL)")


def line(view: Any) -> str:
    c = view["counts"]
    return (
        f"run {view['runId']}: {view['status']}"
        + (f" / {view['reasonCode']}" if view["reasonCode"] else "")
        + f" — available {c['available']}, not run {c['notRun']}, of {c['total']}"
    )


def outcomes(view: Any) -> list[Any]:
    return [case["outcome"] for case in view["cases"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--row", default="L", choices=sorted(ROWS))
    parser.add_argument("--log", type=Path, default=None)
    args = parser.parse_args(argv)
    sid = ROWS[args.row]
    source = args.store / sid
    if not (source / "scenario.json").is_file():
        print(f"--store {args.store} holds no {sid}", file=sys.stderr)
        return 2
    log = Log(args.log)
    store_before = tree_state(source)
    with tempfile.TemporaryDirectory(prefix="phase24-demo-") as tmp:
        data = Path(tmp) / "data"
        mine = data / "scenarios" / sid
        shutil.copytree(source, mine, copy_function=shutil.copy2)
        log.say(f"mine {sid}: {len(tree_state(mine))} files copied to a temporary data directory")

        log.say("\n== 1. one capture, two cases")
        first = Server(data, log)
        revision = first.request("GET", f"/scenarios/{sid}/analysis", quiet=True)[1]["sources"][
            "scenarioRevision"
        ]
        head = {"kind": "WHAT_IF", "expectedScenarioRevision": revision}
        status, pair = first.request(
            "POST", f"/scenarios/{sid}/experiments", {**head, "cases": PAIR}, key="demo-pair"
        )
        log.check("the experiment is created (201)", status == 201)
        eid = pair["experimentId"]
        log.say(
            f"    experiment {eid}: snapshot {pair['snapshot']['snapshotId']}, "
            f"{len(pair['snapshot']['files'])} observed files, "
            f"{pair['limits']['inputBytes']} bytes kept, "
            f"contentId {pair['snapshot']['contentId'][:16]}…"
        )
        status, again = first.request(
            "POST", f"/scenarios/{sid}/experiments", {**head, "cases": PAIR}, key="demo-pair"
        )
        log.check(
            "the same request key and content answers the SAME experiment (200), no second capture",
            status == 200 and again["experimentId"] == eid,
        )
        status, started = first.request("POST", f"/experiments/{eid}/runs")
        log.check("the run is registered (202)", status == 202)
        base_run = first.wait(eid, started["runId"])
        log.say("    " + line(base_run))
        for case in base_run["cases"]:
            o = case["outcome"]
            log.say(
                f"      {case['ordinal']} {case['label']:<5} endDay {o['endDay']:.6f}  "
                f"planningNpv {o['planningNpv']:.2f}  IRR {o['planningIrr']['status']}"
            )
        live = [
            first.request("POST", f"/scenarios/{sid}/analysis/what-if", c["factors"], quiet=True)[1]
            for c in PAIR
        ]
        log.check(
            "both outcomes equal the existing single what-if route of the same process",
            outcomes(base_run) == live,
        )

        log.say("\n== 2. a 5 x 5 grid: cancelled after three results, then run in full")
        status, grid = first.request(
            "POST", f"/scenarios/{sid}/experiments", {**head, "axes": WIDE}
        )
        gid = grid["experimentId"]
        log.check(
            "the second experiment shares the kept input bytes (same contentId, another snapshot)",
            grid["snapshot"]["contentId"] == pair["snapshot"]["contentId"]
            and grid["snapshot"]["snapshotId"] != pair["snapshot"]["snapshotId"],
        )
        status, started = first.request("POST", f"/experiments/{gid}/runs")
        first.wait(gid, started["runId"], results=3)
        t0 = time.perf_counter()
        first.request("POST", f"/experiments/{gid}/runs/{started['runId']}/cancel")
        cancelled = first.wait(gid, started["runId"])
        log.say(f"    {line(cancelled)}  ({time.perf_counter() - t0:.3f} s after the request)")
        kept = cancelled["counts"]["total"] - cancelled["counts"]["notRun"]
        log.check(
            "CANCELLED: at least three results kept, the rest not run, none lost",
            cancelled["status"] == "CANCELLED"
            and kept >= 3
            and cancelled["counts"]["notRun"] == 25 - kept,
        )
        status, twice = first.request("POST", f"/experiments/{gid}/runs/{started['runId']}/cancel")
        log.check("cancelling again changes nothing", twice == cancelled)
        status, retry = first.request(
            "POST", f"/experiments/{gid}/runs", {"retryOf": started["runId"]}
        )
        full = first.wait(gid, retry["runId"])
        log.say("    " + line(full))
        log.check(
            "the retry is a NEW run of all 25 cases; the cancelled run is as it was",
            full["status"] == "SUCCEEDED"
            and full["parentRunId"] == started["runId"]
            and first.request("GET", f"/experiments/{gid}/runs/{started['runId']}", quiet=True)[1]
            == cancelled,
        )
        log.check(
            "the cases the cancelled run did publish are the same cases with the same outcomes",
            [c["outcome"] for c in cancelled["cases"] if c["outcome"] is not None]
            == [
                f["outcome"]
                for f, c in zip(full["cases"], cancelled["cases"], strict=True)
                if c["outcome"] is not None
            ],
        )

        log.say("\n== 3. the server is killed in the middle of a run")
        status, started = first.request("POST", f"/experiments/{gid}/runs")
        killed_id = started["runId"]
        seen = first.wait(gid, killed_id, results=3)
        log.say("    " + line(seen))
        first.kill()
        before_restart = tree_state(data / "experiments")
        log.say(f"    {len(before_restart)} files in the experiment store when the process died")
        has_final = f"experiments/{gid}/runs/{killed_id}/final.json" in before_restart
        log.check("the killed run has NO final record on disk", not has_final)

        log.say("\n== 4. a new process on the same directory")
        second = Server(data, log)
        recovered = second.request("GET", f"/experiments/{gid}/runs/{killed_id}")[1]
        log.say("    " + line(recovered))
        published = recovered["counts"]["total"] - recovered["counts"]["notRun"]
        log.check(
            "the killed run is FAILED / PROCESS_INTERRUPTED — not a success, not running",
            recovered["status"] == "FAILED" and recovered["reasonCode"] == "PROCESS_INTERRUPTED",
        )
        log.check(
            "its published results are kept and are the results of the complete run",
            published >= 3
            and [c["outcome"] for c in recovered["cases"][:published]]
            == [c["outcome"] for c in full["cases"][:published]],
        )
        time.sleep(1.0)
        log.check(
            "nothing runs by itself after the restart",
            second.request("GET", f"/experiments/{gid}/runs/{killed_id}", quiet=True)[1]
            == recovered,
        )
        after_restart = tree_state(data / "experiments")
        new_files = sorted(set(after_restart) - set(before_restart))
        log.check(
            "the restart wrote ONE file (the final record of the killed run) and changed no other",
            new_files == [f"experiments/{gid}/runs/{killed_id}/final.json"]
            and all(after_restart[k] == v for k, v in before_restart.items()),
        )
        log.check(
            "every earlier run is served exactly as the first process served it",
            second.request("GET", f"/experiments/{eid}/runs/{base_run['runId']}", quiet=True)[1]
            == base_run
            and second.request("GET", f"/experiments/{gid}/runs/{full['runId']}", quiet=True)[1]
            == full,
        )
        status, retry = second.request("POST", f"/experiments/{gid}/runs", {"retryOf": killed_id})
        completed = second.wait(gid, retry["runId"])
        log.say("    " + line(completed))
        log.check(
            "an explicit retry completes with the outcomes of the complete run",
            completed["status"] == "SUCCEEDED" and outcomes(completed) == outcomes(full),
        )

        log.say("\n== 5. the mine's assumptions are changed")
        status, config = second.request(
            "GET", f"/scenarios/{sid}/analysis/economics-config", quiet=True
        )
        changed = json.loads(json.dumps(config["config"]))
        changed["annualDiscountRate"] = round(changed["annualDiscountRate"] + 0.02, 6)
        status, _ = second.request("PUT", f"/scenarios/{sid}/analysis/economics-config", changed)
        log.check("the assumptions of the ORIGINAL mine are replaced (200)", status == 200)
        opened = second.request("GET", f"/experiments/{eid}")[1]
        log.say(
            f"    source.relation {opened['source']['relation']}: "
            + ", ".join(d["file"] for d in opened["source"]["differences"])
        )
        log.check(
            "the experiment reports CHANGED and names the file",
            opened["source"]["relation"] == "CHANGED"
            and [d["file"] for d in opened["source"]["differences"]] == ["economics.json"],
        )
        now_live = second.request("POST", f"/scenarios/{sid}/analysis/what-if", {}, quiet=True)[1]
        log.check(
            "the mine itself now answers another NPV",
            now_live["planningNpv"] != base_run["cases"][0]["outcome"]["planningNpv"],
        )
        log.check(
            "the stored run is what it was",
            second.request("GET", f"/experiments/{eid}/runs/{base_run['runId']}", quiet=True)[1]
            == base_run,
        )
        status, retry = second.request(
            "POST", f"/experiments/{eid}/runs", {"retryOf": base_run["runId"]}
        )
        rerun = second.wait(eid, retry["runId"])
        log.say("    " + line(rerun))
        log.check(
            "a retry computes on the KEPT inputs: the numbers of step 1, not today's mine",
            outcomes(rerun) == outcomes(base_run),
        )

        log.say("\n== 6. the mine is deleted")
        shutil.rmtree(mine)
        opened = second.request("GET", f"/experiments/{eid}")[1]
        log.say(
            f"    source.relation {opened['source']['relation']}; "
            f"inputs {opened['inputs']['state']}"
        )
        log.check(
            "DELETED, the kept inputs OK, the run history readable",
            opened["source"]["relation"] == "DELETED"
            and opened["inputs"]["state"] == "OK"
            and len(opened["runs"]) == 2,
        )
        status, retry = second.request(
            "POST", f"/experiments/{eid}/runs", {"retryOf": base_run["runId"]}
        )
        rerun = second.wait(eid, retry["runId"])
        log.say("    " + line(rerun))
        log.check(
            "a retry without the mine gives the numbers of step 1",
            rerun["status"] == "SUCCEEDED" and outcomes(rerun) == outcomes(base_run),
        )
        status, listed = second.request("GET", "/experiments?limit=1")
        log.check(
            "the list is paged (one item, a cursor to the next)",
            len(listed["items"]) == 1 and listed["nextCursor"] is not None,
        )
        second.stop()

    log.check("the reference store itself was never written", tree_state(source) == store_before)
    log.say(f"\nverdict {'PASS' if not log.failed else 'FAIL'} ({len(log.failed)} failed)")
    log.close()
    return 0 if not log.failed else 1


if __name__ == "__main__":
    sys.exit(main())
