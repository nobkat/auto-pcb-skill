import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

import helpers  # noqa: F401
from route import command, is_legacy

ROUTE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "route.py")


class Version(unittest.TestCase):
    def test_legacy_jar(self):
        self.assertTrue(is_legacy("/x/freerouting-2.1.0.jar"))
        self.assertFalse(is_legacy("/x/freerouting-2.6.0.jar"))
        self.assertFalse(is_legacy("/x/freerouting-cli"))

    def test_cli_arguments(self):
        cmd = command("/x/freerouting-cli", "in.dsn", "out.ses", "/w", 50, 10, "00:05:00", False, "b.kicad_pro")
        self.assertIn("in.dsn+b.kicad_pro", cmd)
        for want in ("--usage_and_diagnostic_data.disable_analytics=true", "--user_data_path=/w",
                     "--router.job_timeout=00:05:00", "--router.autorouter.stagnation_pass_limit=10",
                     "--router.autorouter.max_passes=50", "--router.optimizer.enabled=false"):
            self.assertIn(want, cmd)


def fake(body):
    """A stand-in for freerouting-cli: a script that gets the same arguments."""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "freerouting-cli")
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + textwrap.dedent(body))
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    return p


class Run(unittest.TestCase):
    def go(self, router, timeout="00:00:30"):
        d = tempfile.mkdtemp()
        dsn, ses = os.path.join(d, "in.dsn"), os.path.join(d, "out.ses")
        open(dsn, "w").close()
        with open(ses, "w") as f:
            f.write("stale session from an earlier run")
        env = dict(os.environ, FREEROUTING=router, ROUTE_TIMEOUT=timeout, ROUTE_GRACE="1")
        t = time.time()
        r = subprocess.run([sys.executable, ROUTE, dsn, ses], env=env, capture_output=True, text=True)
        return r, ses, time.time() - t

    def test_writes_session(self):
        r, ses, _ = self.go(fake("""
            while [ "$1" != "-do" ]; do shift; done
            echo "Auto-routing pass #1 on board 'x' was completed in 1 seconds with score 1 (0 unrouted and 0 violations)."
            echo "(session)" > "$2"
        """))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(ses) as f:
            self.assertEqual(f.read().strip(), "(session)")
        self.assertIn("unrouted 0", r.stdout)

    def test_no_session_means_no_stale_one_either(self):
        r, ses, _ = self.go(fake("exit 1\n"))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(ses))

    def test_hung_router_and_its_children_are_killed(self):
        marker = "route-test-%d" % os.getpid()
        r, ses, took = self.go(fake(f"sleep 300 & # {marker}\nsleep 300\n"), timeout="00:00:01")
        self.assertEqual(r.returncode, 1)
        self.assertLess(took, 30)
        time.sleep(0.5)
        left = subprocess.run(["pgrep", "-f", "sleep 300"], capture_output=True, text=True).stdout.split()
        mine = [p for p in left if marker in subprocess.run(["ps", "-o", "command=", "-p", p],
                                                            capture_output=True, text=True).stdout]
        self.assertEqual(mine, [])
        self.assertIn("timeout", r.stdout)


if __name__ == "__main__":
    unittest.main()
