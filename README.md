# auto-pcb-skill

回路の記述から製造業者への発注ファイルまでを、コーディングエージェント
(Claude Code または Codex) に通しで作らせるためのスキル `pcb-pipeline` です。

- 回路と部品選定: [atopile](https://atopile.io) 0.15.8
- 配置・DRC・ガーバー: [KiCad](https://www.kicad.org) 10
- 自動配線: [Freerouting](https://github.com/freerouting/freerouting) 2.6 の CLI。残った接続はスキルの格子ルータが引く
- 発注ファイル: ガーバー zip、BOM、実装座標 (JLCPCB の書式。ほかの業者は書式を足す)

2 層・4 層など層数を問いません。電源、アナログ、マイコン周り、センサ向けです。
差動ペア、BGA、高電圧、RF 整合のように形そのものが回路になる部分は、その部分だけ
手で決めて固定し、残りを自動にします。

*English: a Claude Code / Codex skill that takes a board from an atopile circuit through KiCad
placement, Freerouting autorouting and DRC to gerbers, BOM and pick-and-place files.
The skill text is in Japanese.*

## インストール

### Claude Code

Claude Code のセッションで:

```
/plugin marketplace add nobkat/auto-pcb-skill
/plugin install pcb-pipeline@auto-pcb-skill
```

### Codex

ターミナルでマーケットプレイスを追加し、Codex の `/plugins` から
`pcb-pipeline` を入れます。

```sh
codex plugin marketplace add nobkat/auto-pcb-skill
codex plugin add pcb-pipeline@auto-pcb-skill   # /plugins の代わりにこれでもよい
```

Codex デスクトップ (ChatGPT アプリの Codex) は CLI と設定 (`~/.codex/config.toml`) を
共有するので、上と同じくマーケットプレイスを追加します。`codex` が PATH に無ければ
アプリ同梱の CLI を使います。

```sh
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex plugin marketplace add nobkat/auto-pcb-skill
```

そのあとアプリのサイドバーの Plugins を開き、マーケットプレイス `auto-pcb-skill` を選んで
`pcb-pipeline` を入れます。

### プラグインを使わずに入れる

`skills/pcb-pipeline` を、使うエージェントのスキルの置き場所に置きます。

| | 自分の全プロジェクト | そのプロジェクトだけ (コミットすればチームで共有できる) |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex | `~/.agents/skills/` | `.agents/skills/` |

```sh
git clone https://github.com/nobkat/auto-pcb-skill
ln -s "$PWD/auto-pcb-skill/skills/pcb-pipeline" ~/.claude/skills/pcb-pipeline   # Claude Code
ln -s "$PWD/auto-pcb-skill/skills/pcb-pipeline" ~/.agents/skills/pcb-pipeline   # Codex
```

## 更新

今の版は [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json) の `version` です。

### Claude Code

このマーケットプレイスは、既定では自動で更新されません。ターミナルで:

```sh
claude plugin marketplace update auto-pcb-skill   # 一覧を取り直す (これだけでは入っている版は変わらない)
claude plugin update pcb-pipeline@auto-pcb-skill  # 入っている版を新しくする
claude plugin list                                # pcb-pipeline の Version を見る
```

開いているセッションには、`/reload-plugins` か Claude Code の再起動で反映されます。
セッションの中では `/plugin` の Marketplaces タブから同じ更新ができ、そこで
`auto-pcb-skill` の自動更新をオンにすると、以後はセッション中に自動で更新されます。

### Codex

自動で更新されるとは、公式の説明に書かれていません。手で取り直します。

```sh
codex plugin marketplace upgrade auto-pcb-skill   # 入れたプラグインも新しい版になる
codex plugin list                                 # pcb-pipeline の VERSION を見る
```

新しいセッションから使われます。Codex デスクトップでは、`codex` の代わりにアプリ同梱の
CLI (`/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex`) で同じコマンドを打ち、
アプリを再起動します。

### プラグインを使わずに入れた場合

```sh
git -C auto-pcb-skill pull
grep '"version"' auto-pcb-skill/.claude-plugin/plugin.json
```

シンボリックリンクなので、置き直しは要りません。Claude Code は開いているセッションでも変更を
読み直します (出てこなければ `/reload-skills`)。Codex は出てこなければ再起動します。

## 道具の準備

macOS と Linux で動きます。

```sh
uv tool install "atopile==0.15.8"
ato auth login   # ブラウザが開く。部品選定に必要

# Freerouting の CLI (Java は要らない)。A は linux-x64, linux-arm64, macos-x64 なども
V=2.6.0; A=macos-arm64
mkdir -p ~/tools && cd ~/tools
gh release download v$V -R freerouting/freerouting \
  -p "freerouting-cli-$V-$A.tar.gz" -p "freerouting-cli-$V-checksums.txt"
grep "freerouting-cli-$V-$A.tar.gz" freerouting-cli-$V-checksums.txt | shasum -a 256 -c
tar -xzf freerouting-cli-$V-$A.tar.gz
```

ほかに KiCad 10 と [uv](https://docs.astral.sh/uv/) (格子ルータが numpy を使う) が要ります。
既定と違う場所にあるときは環境変数 `KICAD_APP`, `KICAD_PYTHON`, `KICAD_FOOTPRINT_DIR`,
`FREEROUTING` で指定します。

## 使い方

基板のプロジェクト用に空のフォルダを作り、そこで Claude Code か Codex を開いて頼みます。

```
/pcb-pipeline USB-C 入力で 3.3V を作る 2 層基板。50 x 30 mm、JLCPCB で実装まで
```

Codex では `$pcb-pipeline` で呼びます。スキル名を付けずに「この回路で基板を作って」と頼んでも読み込まれます。
伝えるとよいのは、回路の中身 (使う IC、入出力、電流)、大きさと層数、発注先、
実装まで頼むかどうかです。

エージェントはプロジェクトに次のものを作り、`make` で工程を回します。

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
  SKILL.md        手順と落とし穴 (エージェントが読む)
  references/     道具ごとの癖、多層基板、回路の種類ごとの知見、製造業者ごとの知見
  scripts/        基板に依存しない処理 (配置、DSN/SES、配線、仕上げ、検査、発注ファイル)
  tests/          配線まわりの判定のテスト (KiCad を使う 1 つを除き pcbnew なしで動く)
  examples/       Makefile のひな形と、4 層 DC-DC・2 層電極基板の設定の見本
.claude-plugin/   Claude Code のプラグイン定義とマーケットプレイス
.codex-plugin/    Codex のプラグイン定義
.agents/plugins/  Codex のマーケットプレイス
```

## テスト

```sh
cd skills/pcb-pipeline
uv run --with numpy python3 -m unittest discover -s tests
```

`tests/test_stitch_kicad.py` は KiCad で小さな基板を作って DRC まで流す。`KICAD_PYTHON`
(pcbnew を読める python) と `KICAD_CLI` を指定したときだけ動き、無ければ飛ばす。

## 公開するとき

Claude Code は `version` が変わらないと更新を届けないので、main に入れるたびに
`.claude-plugin/plugin.json` と `.codex-plugin/plugin.json` の `version` を同じ番号に上げる。

## ライセンス

[MIT](LICENSE)
