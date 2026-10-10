"""Turn the build output into the three files JLCPCB's PCBA order form wants.

  gerber zip   already produced by `make gerber`
  bom.csv      Comment / Designator / Footprint / LCSC Part #
  cpl.csv      Designator / Mid X / Mid Y / Layer / Rotation

The placement file comes from kicad-cli, so it shares the gerbers' coordinate
frame; this only renames the columns. Footprints that are excluded from the
position files, such as a bare-copper feature that is not a part, never appear
in either file.

Parts to be hand-soldered (through-hole connectors: an extended-part fee plus a
hand-soldering fee each) are named by their atopile instance name, since
designators are renumbered whenever the layout is rebuilt. They are looked up
in the board file and left out of both files.

  python3 scripts/jlcpcb_files.py out/default.pos.csv board/build/builds/default/default.bom.csv out/jlcpcb \
      [board.kicad_pcb j_in,j_out,...]
"""

import csv
import os
import re
import sys

def designators_of(pcb_path: str, addresses: list) -> dict:
    """atopile のインスタンス名 -> 部品番号。基板ファイルのフットプリントの属性から引く。"""
    found = {}
    for block in open(pcb_path).read().split("\n\t(footprint ")[1:]:
        ref = re.search(r'\(property "Reference" "([^"]+)"', block)
        addr = re.search(r'\(property "atopile_address" "([^"]+)"', block)
        if ref and addr and addr.group(1) in addresses:
            found[addr.group(1)] = ref.group(1)
    missing = [a for a in addresses if a not in found]
    if missing:
        raise SystemExit(f"not on the board: {', '.join(missing)}")
    return found


def write_bom(bom_path: str, out_dir: str, skip: set) -> list:
    rows = []
    for row in csv.DictReader(open(bom_path)):
        lcsc = (row.get("LCSC Part #") or "").strip()
        if not lcsc:
            continue
        designators = [d.strip() for d in row["Designator"].split(",") if d.strip() and d.strip() not in skip]
        if not designators:
            continue
        value = (row.get("Value") or "").strip() or (row.get("Partnumber") or "").strip()
        # atopile writes solver artefacts such as "ℝ+V" into the value column
        value = re.sub(r"\s*ℝ\+[A-Z]", "", value).strip()
        # JLCPCB の BOM 画面は UTF-8 の Ω, ±, µ を化けさせる。ASCII に直す
        for a, b in (("Ω", "R"), ("±", "+/-"), ("µ", "u"), ("μ", "u")):
            value = value.replace(a, b)
        rows.append(
            {
                "Comment": value,
                "Designator": ",".join(designators),
                "Footprint": (row.get("Footprint") or "").split(":")[-1],
                "LCSC Part #": lcsc,
            }
        )
    path = os.path.join(out_dir, "bom.csv")
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writeheader()
        w.writerows(rows)
    return rows


def write_cpl(pos_path: str, out_dir: str, skip: set) -> list:
    rows = []
    for row in csv.DictReader(open(pos_path)):
        if row["Ref"] in skip:
            continue
        rows.append(
            {
                "Designator": row["Ref"],
                "Mid X": row["PosX"],
                "Mid Y": row["PosY"],
                "Layer": "top" if row["Side"].lower() in ("top", "front") else "bottom",
                "Rotation": row["Rot"],
            }
        )
    path = os.path.join(out_dir, "cpl.csv")
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        w.writeheader()
        w.writerows(rows)
    return rows


def main(pos_path: str, bom_path: str, out_dir: str, pcb_path: str = "", hand: str = "") -> int:
    os.makedirs(out_dir, exist_ok=True)
    skip = {}
    if hand:
        skip = designators_of(pcb_path, [a for a in hand.split(",") if a])
    bom = write_bom(bom_path, out_dir, set(skip.values()))
    cpl = write_cpl(pos_path, out_dir, set(skip.values()))

    in_bom = {d for r in bom for d in r["Designator"].split(",")}
    placed = {r["Designator"] for r in cpl}
    print(f"{out_dir}/bom.csv: {len(bom)} line(s), {len(in_bom)} part(s)")
    print(f"{out_dir}/cpl.csv: {len(cpl)} placement(s)")
    if skip:
        print("  hand-soldered, left out: " + ", ".join(f"{r} ({a})" for a, r in sorted(skip.items())))
    missing = sorted(in_bom - placed)
    extra = sorted(placed - in_bom)
    if missing:
        print(f"  in the BOM but not placed: {', '.join(missing)}")
    if extra:
        print(f"  placed but not in the BOM: {', '.join(extra)}")
    return 1 if (missing or extra) else 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 6):
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(main(*sys.argv[1:]))
