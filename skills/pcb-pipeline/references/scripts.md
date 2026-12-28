# スクリプトの一覧: 何を読み、何を書くか

`scripts/` の中身を読まずに済ませるための表。基板ごとに書くのは配置表と `board/finish.py`
だけで、スクリプトは基板に依存しない。困ったときだけ、その行のスクリプトの先頭の説明を読む。

`KP` は KiCad 同梱の Python (`scripts/kicad_python.sh` が出す)。`PCB` は
`board/layouts/default/default.kicad_pcb`、`out/` は Makefile の `OUT`。

## make の段ごと

| make | 動くスクリプト | 読む | 書く (その場で書きかえるものは「上書き」) |
| --- | --- | --- | --- |
| `build` | `ato build`、`sanitize_pcb.py`、`prune_fp_lib_table.py`、`dedupe_uuids.py` | `board/*.ato`、前の PCB | PCB (上書き)、BOM `board/build/builds/default/default.bom.csv` |
| `place` | KP `place.py` | 配置表 `board/placement_default.txt` | PCB (上書き: 部品の位置と向きだけ) |
| `pre` | KP `finish_board.py PCB pre board/finish.py` | `board/finish.py` | PCB (上書き: 層、面、取付穴、ZONES、固定配線、ファンアウト、配線中の禁止領域) |
| `unroute` | KP `unroute.py` | PCB | PCB (上書き: ロックしていない線とビア、`auto-pcb-post-*` のベタを消す) |
| `dsn` | KP `export_dsn.py` | PCB | `out/default.dsn` |
| `route` | `route.py` (Freerouting を 1 回) | `out/default.dsn`、`.kicad_pro` | `out/default.ses`、`out/router.log`、`out/route.json` |
| `ses` | KP `import_ses.py` | `out/default.ses` | PCB (上書き) |
| `post` | KP `finish_board.py PCB post board/finish.py` | `board/finish.py` | PCB (上書き: 配線中の禁止領域を外す、ルータ出力の掃除、POURS、STITCH) |
| `routed` | `route_board.py` (下の表) | PCB、`board/finish.py` | PCB (上書き)、`out/route_board.json`、`out/drc*.json`、`out/freerouting_<n>.kicad_pcb`、残れば `out/unrouted.json` |
| `unrouted` | `board_dump.py`、`unrouted_report.py` | PCB、`out/drc.json` | `out/board.json`、`out/unrouted.json` |
| `labels` | KP `place_labels.py` | PCB | PCB (上書き: シルクと Fab の部品番号だけ) |
| `drc` | `kicad-cli pcb drc` | PCB、`.kicad_pro` | `out/default-drc.json` |
| `check` | KP `check_overlap.py`、`check_models.py` | PCB | 画面に一覧 |
| `gerber` | `gerber_layers.py`、`kicad-cli` | PCB | `out/gerber/`、`out/default-gerber.zip` |
| `fab` | `kicad-cli pcb export pos`、`fab_files.py` | PCB、BOM | `out/<FAB>/gerber.zip`、`bom.csv`、`cpl.csv` |
| `docs` | KP `netlist_diagram.py` (と回路図スクリプト) | PCB、BOM | `docs/netlist.md` (`docs/schematic.svg`) |

## `make routed` (`route_board.py`) の中

| 順 | すること | スクリプト | 書く |
| --- | --- | --- | --- |
| 1 | pre、unroute、配線前の DRC。固定物どうしの違反があれば止まる | `finish_board.py pre`、`unroute.py`、`drc_gate.py` | `out/drc_pre.json` |
| 2 | (2 回目からは pre を流し直してから) unroute、DSN、Freerouting、SES、post、DRC | `export_dsn.py`、`route.py`、`import_ses.py`、`finish_board.py post` | `out/board.dsn`、`out/board.ses`、`out/freerouting_<n>.*` |
| 3 | 残りを格子ルータで。ルータの線が絡む違反はそのネットを剥がす | `board_dump.py`、`grid_route.py`、`apply_routes.py` | `out/board.json`、`out/routes.json`、`out/grid_state.json` |
| 4 | post をもう一度、最後の DRC | `finish_board.py post` | `out/drc.json` |

止まり方 (終了コード): 0 で DRC が通った。3 は未接続が残った (`out/unrouted.json` に場所と
塞いでいるもの)。5 は配線をやり直しても直らない違反 (種類とネットを出す。ゾーンのネット
どうしの違反もここ)。環境変数は `ROUTE_TRIES` (既定 2)、`ROUTE_RETRY_ABOVE` (既定 20)、
`GRID_ROUNDS` (既定 8)、`ROUTE_TIMEOUT` など (`route.py` の先頭)。

## make を通さない部品

| スクリプト | 役割 |
| --- | --- |
| `pcbkit.py` | `finish.py` のフックが使う部品 (`Ctx`、ゾーン、固定配線、ファンアウト、ステッチング)。KP で動く |
| `clearance.py` | 貫通ビアの置き場所を、他ネットの線・ビア・パッドからの距離で判定する。pcbnew なし |
| `drc_gate.py` | DRC の JSON を「完了 / 未接続 / ルータの違反 / 直らない違反」に分ける |
| `routelog.py` | Freerouting のログからパスごとの未配線数を読む |
| `schematic.py` | 回路図を描き、ネット表と 1 ピンずつ突き合わせる |
| `route.sh` | 古い Makefile 向けの入口。中身は `route.py` |
| `preview_svg.sh` | SVG を PNG にして目で見る |

## 基板ごとに書くもの

| ファイル | 見本 |
| --- | --- |
| `board/placement_default.txt` | `references/finish-config.md` |
| `board/finish.py` | 4 層・内層 2 枚とも GND: `examples/dcdc-4layer/finish.py`。4 層・内層を半分ずつ使う: `examples/split-inner-4layer/finish.py`。2 層・特殊な銅: `examples/electrode-2layer/finish.py` |
| `Makefile` | `examples/Makefile` を写して `SKILL` と `FAB` を書く |
