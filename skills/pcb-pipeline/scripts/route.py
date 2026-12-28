"""Autoroute a Specctra DSN with Freerouting, headless, and write a SES session file.

  python3 scripts/route.py in.dsn out.ses [--board board.kicad_pro] [--passes N]

Which Freerouting runs (FREEROUTING, else the first that exists):
  ~/tools/freerouting-cli            2.6 and later, native CLI (no Java needed). Default
  ~/tools/freerouting-2.1.0.jar      2.1.0 on Java 21. FREEROUTING_JAR also names one

What it guarantees, whichever version runs:
  * the old session file is deleted first, so a failed run never leaves a stale SES behind
  * every process it starts is in its own process group and is killed when the run ends,
    times out, stalls or is interrupted. Nothing else is touched
  * Freerouting keeps its settings, logs and analytics state in a scratch directory, not
    in the home directory, and analytics are off
  * a summary goes to <ses dir>/route.json and the router log to <ses dir>/router.log

Stopping:
  ROUTE_TIMEOUT        wall clock for the whole job, HH:MM:SS (default 00:05:00).
                       2.6 stops itself and still writes the session; 2.1.0 is killed and
                       writes nothing
  ROUTE_STALL_PASSES   stop when the unrouted count has not improved for this many passes
                       (default 10). 2.6 does it itself (stagnation_pass_limit); for 2.1.0
                       this script watches the log and kills it
  ROUTE_FALLBACK       2.6 only. After the passes stagnate with connections left, 2.6 tries
                       other strategies until the timeout. "none" (default) skips them and
                       leaves the rest to grid_route.py; "default" keeps Freerouting's list;
                       anything else is passed as router.autorouter.fallback_strategies
  ROUTE_OPTIMIZE       true to run the optimizer after routing (default false)
  ROUTE_EXTRA          extra arguments for Freerouting, split on spaces
  ROUTE_GRACE          seconds 2.6 may run past ROUTE_TIMEOUT to write its session (120)

Exit status: 0 when a session file was written (even with connections left: the DRC
decides), 1 when there is none.
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from routelog import best_unrouted, parse_passes, stalled  # noqa: E402

CANDIDATES = ["~/tools/freerouting-cli", "~/tools/freerouting-2.1.0.jar"]


def find_router() -> str:
    for env in ("FREEROUTING", "FREEROUTING_JAR"):
        if os.environ.get(env):
            return os.path.expanduser(os.environ[env])
    for c in CANDIDATES:
        p = os.path.expanduser(c)
        if os.path.exists(p):
            return p
    raise SystemExit("Freerouting not found. Put freerouting-cli in ~/tools or set FREEROUTING "
                     "(see references/routing.md)")


def is_legacy(router: str) -> bool:
    """2.1.0 ignores pass limits and timeouts and only writes a session when it finishes."""
    return router.endswith(".jar") and re.search(r"2\.[0-3]\.", os.path.basename(router)) is not None


def seconds(hms: str) -> int:
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def fallback_args() -> list:
    v = os.environ.get("ROUTE_FALLBACK", "none")
    if v == "default":
        return []
    args = [f"--router.autorouter.fallback_strategies={v}"]
    if v == "none":
        args.append("--router.autorouter.residual_repair_max_open=0")
    return args


def command(router, dsn, ses, work, passes, stall, timeout, optimize, board):
    inputs = dsn + (f"+{board}" if board else "")
    if router.endswith(".jar"):
        base = ["java", "-Djava.awt.headless=true", f"-Djava.io.tmpdir={work}", "-jar", router]
    else:
        base = [router]
    common = ["--gui.enabled=false", "--usage_and_diagnostic_data.disable_analytics=true",
              f"--user_data_path={work}"]
    if is_legacy(router):
        # 2.1.0 は作業ディレクトリの freerouting.json も読む。-mp も job_timeout も効かないが書いておく
        with open(os.path.join(work, "freerouting.json"), "w") as f:
            json.dump({"gui": {"enabled": False}, "profile": {"email": "", "id": ""},
                       "usage_and_diagnostic_data": {"disable_analytics": True},
                       "router": {"max_passes": passes, "job_timeout": timeout,
                                  "optimizer": {"enabled": optimize}}}, f)
        return base + ["-de", dsn, "-do", ses, "-mp", str(passes), "-da"] + common
    return base + ["-de", inputs, "-do", ses] + common + [
        "--profile.allow_telemetry=false",
        f"--logging.file.location={work}",
        f"--router.autorouter.max_passes={passes}",
        f"--router.autorouter.stagnation_pass_limit={stall}",
        f"--router.job_timeout={timeout}",
        f"--router.optimizer.enabled={'true' if optimize else 'false'}",
        f"--router.result_json={os.path.join(work, 'result.json')}",
    ] + fallback_args() + os.environ.get("ROUTE_EXTRA", "").split()


def kill_group(proc) -> None:
    if proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


def run(args) -> dict:
    router = find_router()
    dsn = os.path.abspath(args.dsn)
    ses = os.path.abspath(args.ses)
    out_dir = os.path.dirname(ses)
    os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(ses):
        os.remove(ses)   # 前の回の SES を取り込まないように
    log_path = os.path.join(out_dir, "router.log")
    timeout = os.environ.get("ROUTE_TIMEOUT", "00:05:00")
    stall = int(os.environ.get("ROUTE_STALL_PASSES", "10"))
    optimize = os.environ.get("ROUTE_OPTIMIZE", "false").lower() == "true"
    legacy = is_legacy(router)
    work = tempfile.mkdtemp(prefix="freerouting-")
    cmd = command(router, dsn, ses, work, args.passes, stall, timeout,
                  optimize, None if legacy else args.board)
    # 2.6 は job_timeout で自分から止まって SES を書く。外の時計はその後の余裕を見る
    limit = seconds(timeout) + (0 if legacy else int(os.environ.get("ROUTE_GRACE", "120")))
    end = "normal"
    t0 = time.time()
    with open(log_path, "w") as log:
        proc = subprocess.Popen(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)

        def stop(signum, _frame):
            kill_group(proc)
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        try:
            while proc.poll() is None:
                time.sleep(2)
                if time.time() - t0 > limit:
                    end = "timeout"
                    break
                if legacy and stall > 0:
                    with open(log_path, errors="replace") as f:
                        if stalled(parse_passes(f.read()), stall):
                            end = "stalled"
                            break
        finally:
            kill_group(proc)
    secs = round(time.time() - t0, 1)
    text = open(log_path, errors="replace").read()
    result = {}
    rpath = os.path.join(work, "result.json")
    if os.path.exists(rpath):
        with open(rpath) as f:
            result = json.load(f)
    stats = result.get("board_statistics", {})
    unrouted = stats.get("connections", {}).get("incomplete_count")
    if unrouted is None:
        unrouted = best_unrouted(text, last=True)
    if result.get("final_state") == "TIMED_OUT":
        end = "timeout"
    summary = {
        "router": os.path.basename(router),
        "seconds": secs,
        "end": end if proc.returncode in (0, None) or end != "normal" else f"exit {proc.returncode}",
        "session": os.path.exists(ses) and os.path.getsize(ses) > 0,
        "passes": len(parse_passes(text)),
        "unrouted": unrouted,
        "router_violations": stats.get("clearance_violations", {}).get("router_introduced_count"),
    }
    shutil.rmtree(work, ignore_errors=True)
    with open(os.path.join(out_dir, "route.json"), "w") as f:
        json.dump(summary, f, indent=1)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dsn")
    ap.add_argument("ses")
    ap.add_argument("--passes", type=int, default=int(os.environ.get("ROUTE_PASSES", "100")))
    ap.add_argument("--board", help="the .kicad_pro: minimum track width, edge and hole clearance "
                    "(2.6 and later)")
    args = ap.parse_args()
    s = run(args)
    print("route: " + ", ".join(f"{k} {v}" for k, v in s.items()))
    if not s["session"]:
        print("Freerouting wrote no session file; see router.log", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
