"""Stitching on a made-up 4-layer board, checked by KiCad's own DRC.

Needs KiCad: set KICAD_PYTHON (the python that can import pcbnew) and KICAD_CLI. Skipped otherwise.

The board is 20 x 20 mm. GND is poured on F.Cu and B.Cu and stitched on a 2 mm grid. Net SIG is
two router-style tracks (SIG1, SIG2) on In2.Cu, each between two pads with vias: one track runs right on a grid row, another
runs 0.33 mm off one. A stitching via on either would short GND to SIG.
"""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FINISH = os.path.join(HERE, "..", "scripts", "finish_board.py")
KP, CLI = os.environ.get("KICAD_PYTHON", ""), os.environ.get("KICAD_CLI", "")

BUILD = textwrap.dedent("""
    import sys
    import pcbnew
    mm = pcbnew.FromMM
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    nets = {}
    def net(n):
        if n not in nets:
            nets[n] = pcbnew.NETINFO_ITEM(b, n)
            b.Add(nets[n])
        return nets[n]
    def p(x, y):
        return pcbnew.VECTOR2I(mm(x), mm(y))
    for (x1, y1, x2, y2) in ((0, 0, 20, 0), (20, 0, 20, 20), (20, 20, 0, 20), (0, 20, 0, 0)):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(p(x1, y1))
        s.SetEnd(p(x2, y2))
        b.Add(s)
    g = pcbnew.PCB_VIA(b)   # a fixed GND via, so the net is on the board
    g.SetViaType(pcbnew.VIATYPE_THROUGH)
    g.SetPosition(p(19.0, 19.0))
    g.SetDrill(mm(0.3))
    g.SetWidth(mm(0.6))
    g.SetNet(net("GND"))
    g.SetLocked(True)
    b.Add(g)
    # Without pads, KiCad would hand the signal copper over to GND when a via lands on it,
    # and the short would vanish from the DRC. Each end gets an SMD pad over its via.
    for i, (name, y) in enumerate((("SIG1", 10.0), ("SIG2", 14.33))):
        for j, x in enumerate((3.0, 17.0)):
            fp = pcbnew.FOOTPRINT(b)
            fp.SetReference("TP%d" % (2 * i + j + 1))
            fp.SetPosition(p(x, y))
            b.Add(fp)
            pad = pcbnew.PAD(fp)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            pad.SetShape(pcbnew.PAD_SHAPE_RECT)
            pad.SetSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
            ls = pcbnew.LSET()
            for lid in (pcbnew.F_Cu, pcbnew.F_Mask):
                ls.AddLayer(lid)
            pad.SetLayerSet(ls)
            pad.SetNumber("1")
            pad.SetPosition(p(x, y))
            pad.SetNet(net(name))
            fp.Add(pad)
            v = pcbnew.PCB_VIA(b)
            v.SetViaType(pcbnew.VIATYPE_THROUGH)
            v.SetPosition(p(x, y))
            v.SetDrill(mm(0.3))
            v.SetWidth(mm(0.6))
            v.SetNet(net(name))
            b.Add(v)
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(p(3.0, y))
        t.SetEnd(p(17.0, y))
        t.SetWidth(mm(0.2))
        t.SetLayer(pcbnew.In2_Cu)
        t.SetNet(net(name))
        b.Add(t)
    b.Save(sys.argv[1])
""")

CONFIG = textwrap.dedent("""
    POURS = [{"net": "GND", "layers": ["F.Cu", "B.Cu"]}]
    STITCH = {"net": "GND", "pitch": 2.0}
""")


@unittest.skipUnless(KP and CLI and os.path.exists(KP) and os.path.exists(CLI),
                     "set KICAD_PYTHON and KICAD_CLI to run the KiCad tests")
class StitchAvoidsInnerTracks(unittest.TestCase):
    def test_no_short_with_inner_signal_tracks(self):
        d = tempfile.mkdtemp()
        pcb, build, conf = (os.path.join(d, n) for n in ("t.kicad_pcb", "build.py", "finish.py"))
        with open(build, "w") as f:
            f.write(BUILD)
        with open(conf, "w") as f:
            f.write(CONFIG)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        subprocess.run([KP, build, pcb], check=True, capture_output=True, env=env)
        r = subprocess.run([KP, FINISH, pcb, "post", conf], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"[1-9]\d* GND stitching via")   # it still stitches the rest
        drc = os.path.join(d, "drc.json")
        subprocess.run([CLI, "pcb", "drc", "--severity-error", "--format", "json", "-o", drc, pcb],
                       check=True, capture_output=True, env=env)
        with open(drc) as f:
            bad = [v["type"] for v in json.load(f)["violations"]]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
