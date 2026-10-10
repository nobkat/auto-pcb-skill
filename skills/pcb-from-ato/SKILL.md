---
name: pcb-from-ato
description: Build a PCB from an atopile .ato description through KiCad and Freerouting to manufacturing files. Use when asked to design, route, check or order a circuit board, when working with .ato / .kicad_pcb files, when running ato build / freerouting / kicad-cli, or when preparing gerbers, BOM and pick-and-place for JLCPCB.
metadata:
  version: "1.0.0"
---

# .ato から基板を作る

回路を `.ato` に書き、部品選定と ERC を atopile に、配線を Freerouting に、
DRC と出力を KiCad に任せて、発注ファイルまで持っていくための手順書。

このパイプラインは道具どうしの相性が悪い箇所が多い。**知らずに踏むと必ず時間を
失う落とし穴**を先に読むこと。

## 工程

```
ato build → 配置 → 規則と手配線 → 配線禁止領域 → 剥がす → DSN → Freerouting
          → SES → ベタ・特殊銅 → 部品番号 → DRC → ガーバー
```

順番には理由がある。

- **設計規則は配線の前**。既定のままだと電源も信号も 0.2mm で引かれる。
  ネットクラスを設定してから DSN を出す。→ `references/design-rules.md`
- **大事な線は先に手で引いてロックする**。ロックしない既存配線はルータが
  引き直す。→ `references/routing.md`
- **配線禁止領域は配線の前**。無線モジュールのアンテナ下に銅を置かせないため。
  DSN にキープアウトとして載る。
- **引き直す前に剥がす**。前回の配線とベタが残っていると、ルータはそれを
  既存配線と面として受け取り、接続を諦める。
- **ベタは配線の後、両面に**。2 層で先に埋めると信号の通り道が無くなる。
  片面だけだと反対の層の切れ端が届かず DRC が未接続にする。
- **部品番号はベタの後**。配線とベタには触らず、シルクだけを動かす。
  → `scripts/place_labels.py`
- **DRC は必ず最後**。`--exit-code-violations` を付けて、違反で止まるようにする。
  ルータのクリアランス違反 0 は配線完了を意味しない。未接続 0 で初めて完了。

`scripts/` の各スクリプトがそれぞれの工程に対応する。`examples/Makefile` が
全体を繋いだ形。

## 道具と版

| 役割 | 実体 | 注意 |
| --- | --- | --- |
| 回路記述・部品選定 | atopile 0.15.8 | CLI 最終版。0.16 以降はウェブアプリ |
| 基板・DRC・ガーバー | KiCad 10 | `kicad-cli` に DSN 書き出しは無い |
| DSN / SES | KiCad 同梱 Python の `pcbnew` | Python 3.9。新しい構文は使えない |
| 自動配線 | Freerouting 2.1.0 | 2.4 は Java 25 必須 |

導入は以下。macOS 前提で、パスは `scripts/kicad_python.sh` と
`scripts/route.sh` が持っている。別の場所なら `KICAD_APP` と
`FREEROUTING_JAR` で差し替える。

```sh
uv tool install "atopile==0.15.8"
curl -sL -o ~/tools/freerouting-2.1.0.jar \
  https://github.com/freerouting/freerouting/releases/download/v2.1.0/freerouting-2.1.0.jar
ato auth login
```

`ato auth login` はブラウザが開く対話式で自動化できない。人に頼む。
これを済ませるまで部品選定は `Sign-in required` で止まる。

## 先に知るべき落とし穴

**KiCad 10 が書いた基板を atopile は読めない**。ネット番号が廃止されて参照が
`(net "名前")` だけになり、ビア保護設定の書式も変わった。`ato build` の前に
毎回 `scripts/sanitize_pcb.py` を通す。文脈ごとに綴りが違うので正規表現では直せない。
S 式を解析して、パッドは `(net N "名前")`、ゾーンは `(net N)` と `(net_name "名前")`、
配線は `(net N)`、ルールエリアは `(net 0)` に書き分ける。

**atopile はフットプリントを書き直す**。カスタムパッドのプリミティブは消える。
円環電極のような特殊な銅はフットプリントに置けない。配線後にゾーンとして
基板に足す。→ `examples/finish_board.py`

**部品構成を変えたらレイアウトを作り直す**。atopile が部品を差し替えると、
差し替わった部品のネットが基板に載らないことがある。黙って未接続になるので
気づきにくい。部品を変えたらレイアウトを捨てて再生成し、配置し直す。
作り直すと部品番号が振り直されるので、**配置表は部品番号ではなく atopile の
インスタンス名で書く**。番号で書くと別の部品が置かれ、DRC は通ってしまう。

**`.package` は効かない**。受動部品のサイズ指定は選定側が無視する。0402 と
書いて 1206 が来る。値だけ書くと 2W のリード抵抗まで来る。受動部品もすべて
`lcsc_id` で型番を指定し、ビルド後に BOM のフットプリント列を見る。

**atopile は同じ部品のパッドに同じ uuid を付ける**。KiCad の DRC が違反の相手を
別の部品として報告する。DRC の前に `scripts/dedupe_uuids.py` を通す。

**EasyEDA のフットプリントは 3D モデルと実装属性が壊れていることがある**。
モデルのオフセットが数 mm ずれて部品が隣の部品の下に潜って見える、SMD なのに
属性が through_hole、など。DRC は通る。`scripts/check_models.py` で出し、
フットプリントを直すのではなく別の LCSC 番号の部品に替える (取り込み直すと戻る)。

**LED とダイオードは型から選定できない**。`is_pickable` トレイトを持っていない。
部品なしで黙ってビルドが通る。`ato create part -s <LCSC番号>` で実体部品を作る。

**pcbnew を編集した後の参照は死ぬ**。ゾーンを 1 つ消しただけで、その後の
`GetDrawings()` が例外になり、進めるとセグメンテーション違反で落ちる。
必要な座標は編集前に全部読み、削除対象も先に集めてからまとめて消す。
保存し直した基板を同じプロセスで読み直しても死んだまま返る。消す段は別プロセスで。

**Freerouting のパス上限は効かず、SES は完走したときしか出ない**。未配線が一定数で
止まったら構造的に引けない所がある。配線前に DRC を回して潰す。ほかにも、
信号層のベタを障害物にしない、F.Cu の禁止領域の下の B.Cu 配線を SES から落とす、
重複片や行き止まりを残す、などの癖がある。→ `references/routing.md`

**ネットクラスのクリアランスを部品のピン間隔より大きくしない**。0.5mm ピッチの
IC ならパッド間は 0.22mm。これを超えるとそのピンから線が出せず、ルータは黙って諦める。

**内層を GND 面にする 4 層では、GND パッドをルータに任せない**。パッドごとに
ビアを打つファンアウトを配線前に済ませる。→ `references/four-layer.md`

詳細と他の落とし穴は `references/` に分けてある。

- `references/design-rules.md` — ネットクラス、線幅、Freerouting への伝わり方
- `references/atopile.md` — 構文、トレイト、部品選定、再生成の規則
- `references/pcbnew.md` — SWIG の罠、API の癖、使える断片
- `references/routing.md` — Freerouting のヘッドレス実行、配線前後の順序、2.1.0 の癖と掃除
- `references/four-layer.md` — 内層 GND 面の 4 層を完走させる手順 (ファンアウト、固定配線、禁止領域)
- `references/jlcpcb.md` — 製造能力の下限と確かめ方、発注ファイル、設定で間違えやすい箇所
- `references/jlcpcb-4layer.kicad_dru` — JLCPCB 4 層の下限を書いた DRC 規則 (基板のコピーに当てる)

## 検証

**目で見ないと分からない失敗が多い**。各段階で確認する。

```sh
kicad-cli pcb render --side top -o out/top.png board.kicad_pcb   # 実際に画像を見る
kicad-cli pcb drc --severity-error --exit-code-violations board.kicad_pcb
```

`scripts/netlist_diagram.py` がネットと接続先の表を出す。部品が黙って未接続に
なっていないか、ここで見る。全パッドがどこかのネットに乗っているかを毎回確認する。
1 ピンだけのネットは最後に列挙されるので、意図した開放かを 1 本ずつ確かめる。

**配線の前にも DRC を回す**。部品の重なりや固定配線の位置ずれはここで出る。
配線は 1 回数分かかり、ルータはこれらを黙って「引けない」にする。

**部品どうしの干渉は DRC では見つからない**。EasyEDA 由来のフットプリントには
コートヤードが無い。`scripts/check_overlap.py` で外形の重なりを出し、3D レンダで
端子台や電解コンデンサの下に部品が潜っていないかを見る。

`scripts/check_models.py` で 3D モデルのずれと実装属性の誤りを出す。3D レンダで
部品が不自然な位置に見えたら、配置を疑う前にこれを見る。

**部品番号が部品に隠れていても DRC は黙っている**。3D レンダで全部読めるかを見る。

回路図は atopile が出さない。必要なら描いて、描いた接続をネット表と 1 ピンずつ
突き合わせて、食い違ったら描画を失敗させる。→ `examples/draw_schematic.py`

## 発注

**JLCPCB の製造能力に収まっているかは別に確かめる**。プロジェクトの DRC が通っても、
シルク文字の高さ (下限 1.0mm) などは見ていない。`references/jlcpcb-4layer.kicad_dru` を
基板のコピーに当てて DRC する。→ `references/jlcpcb.md`

`scripts/jlcpcb_files.py` が BOM と実装座標を JLCPCB の列名で書く。
**`make all` はこれを含まない**。部品を変えたら `make jlcpcb` を流し直し、BOM の
LCSC 番号が `lcsc_id` と一致するかを見る。流し忘れると旧型番の BOM が残る。
ガーバーは製造レイヤだけに絞る。Fab や Courtyard が混ざると基板外形と
誤認されることがある。4 層なら `In1.Cu,In2.Cu` を足すのを忘れない。

部品の LCSC 番号は jlcsearch の API で引ける。→ `references/atopile.md`

極性のある部品で、フットプリントにもデータシートにも極性の記載が無いものは
実装対象から外し、手で付ける。実装後に気づいても直せない。
