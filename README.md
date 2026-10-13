# auto-pcb-skill

回路の記述から製造業者への発注ファイルまでを、Claude Code に通しで作らせるための
スキル `pcb-pipeline` です。

- 回路と部品選定: [atopile](https://atopile.io) 0.15.8
- 配置・DRC・ガーバー: [KiCad](https://www.kicad.org) 10
- 自動配線: [Freerouting](https://github.com/freerouting/freerouting) 2.1.0
- 発注ファイル: ガーバー zip、BOM、実装座標 (JLCPCB の書式。ほかの業者は書式を足す)

2 層・4 層など層数を問いません。電源、アナログ、マイコン周り、センサ向けです。
差動ペア、BGA、高電圧、RF 整合のように形そのものが回路になる部分は、その部分だけ
手で決めて固定し、残りを自動にします。

*English: a Claude Code skill that takes a board from an atopile circuit through KiCad
placement, Freerouting autorouting and DRC to gerbers, BOM and pick-and-place files.
The skill text is in Japanese.*

## インストール

Claude Code のセッションで:

```
/plugin marketplace add nobkat/auto-pcb-skill
/plugin install pcb-pipeline@auto-pcb-skill
```

プラグインを使わずに入れる場合は、`skills/pcb-pipeline` を `~/.claude/skills/`
(自分の全プロジェクト) か、プロジェクトの `.claude/skills/` (そのプロジェクトだけ。
コミットすればチームで共有できる) に置きます。

```sh
git clone https://github.com/nobkat/auto-pcb-skill
ln -s "$PWD/auto-pcb-skill/skills/pcb-pipeline" ~/.claude/skills/pcb-pipeline
```

## 道具の準備

macOS と Linux で動きます。

```sh
uv tool install "atopile==0.15.8"
mkdir -p ~/tools
curl -sL -o ~/tools/freerouting-2.1.0.jar \
  https://github.com/freerouting/freerouting/releases/download/v2.1.0/freerouting-2.1.0.jar
ato auth login   # ブラウザが開く。部品選定に必要
```

ほかに KiCad 10 と Java 21 以上が要ります。既定と違う場所にあるときは環境変数
`KICAD_APP`, `KICAD_PYTHON`, `KICAD_FOOTPRINT_DIR`, `FREEROUTING_JAR` で指定します。

## 使い方

基板のプロジェクト用に空のフォルダを作り、そこで Claude Code を開いて頼みます。

```
/pcb-pipeline USB-C 入力で 3.3V を作る 2 層基板。50 x 30 mm、JLCPCB で実装まで
```

スキル名を付けずに「この回路で基板を作って」と頼んでも読み込まれます。
伝えるとよいのは、回路の中身 (使う IC、入出力、電流)、大きさと層数、発注先、
実装まで頼むかどうかです。

Claude はプロジェクトに次のものを作り、`make` で工程を回します。

```
Makefile                      examples/Makefile を写したもの
board/main.ato                回路
board/placement_default.txt   部品の座標
board/finish.py               層、固定配線、ベタ、禁止領域
out/                          ガーバー、BOM、実装座標
```

| コマンド | すること |
| --- | --- |
| `make build` | 部品選定と ERC |
| `make all` | 配置 → 配線 → DRC → ガーバー |
| `make check` | 部品の重なりと 3D モデルの検査 |
| `make fab` | 発注用の BOM・実装座標・ガーバー zip |
| `make fresh` | 部品構成を変えたときにレイアウトを作り直す |

配置と 3D レンダの最終確認、発注は人が行ってください。DRC が通っても、
コネクタの向きや筐体との干渉は分かりません。

## 中身

```
skills/pcb-pipeline/
  SKILL.md        手順と落とし穴 (Claude が読む)
  references/     道具ごとの癖、多層基板、回路の種類ごとの知見、製造業者ごとの知見
  scripts/        基板に依存しない処理 (配置、DSN/SES、仕上げ、検査、発注ファイル)
  examples/       Makefile のひな形と、4 層 DC-DC・2 層電極基板の設定の見本
```

## ライセンス

[MIT](LICENSE)
