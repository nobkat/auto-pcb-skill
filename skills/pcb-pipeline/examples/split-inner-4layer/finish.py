"""4 層で、内層 2 を半分ずつ使う基板の仕上げ設定 (見本)。

想定する基板 (100 x 80 mm、原点は基板中心、y は下向きが正):
  上半分  大きな電流を食う部品の並び (LED の配列、モータ駆動の出力段、ヒータなど) と、
          その電源 VLOAD。部品の位置はコネクタや筐体で決まっている
  下半分  マイコン、センサ、ドライバなど、ピンの多い部品が密に集まる

層の使い方:
  F.Cu    部品と信号
  In1.Cu  GND の面 (全面)
  In2.Cu  上半分は VLOAD の面。下半分は信号層 (外層 2 枚では引ききれない所の逃げ道)
  B.Cu    信号

In2 を PLANES (電源層) にすると、ルータは In2 のどこにも信号を引かない。そこで In2 は
信号層のまま、上半分に VLOAD のゾーンを置き、配線の間だけ同じ場所に線の禁止領域を重ねる。

  $(scripts/kicad_python.sh) scripts/finish_board.py board.kicad_pcb pre|post board/finish.py

座標は数か所の定数から作る。基板の大きさや境目を変えたら定数だけを直す。
"""

import pcbkit
from pcbkit import ROUTE

LAYERS = 4
PLANES = {"In1.Cu": "GND"}        # In2 は面にしない (下半分に信号を通すため)

W, H = 100.0, 80.0                # 基板の外形
L, T, R, B = -W / 2, -H / 2, W / 2, H / 2
SPLIT_Y = -2.0                    # In2 の VLOAD の面と信号の境目
GAP = 0.8                         # 境目で面と信号の間に空ける幅
EDGE = 0.5                        # 面とベタを外形から引っ込める幅

MOUNTING_HOLES = [(L + 4, T + 4), (R - 4, T + 4), (L + 4, B - 4), (R - 4, B - 4)]

# ---- In2 の上半分: VLOAD の面 (配線の前に置き、配線の後も残す)
VLOAD_AREA = pcbkit.rect(L + EDGE, T + EDGE, R - EDGE, SPLIT_Y - GAP / 2)
ZONES = [
    # block_routing=False: 既定の禁止領域は線もビアも禁じるので、面へ落とすビアまで
    # 打てなくなる。線だけを禁じる禁止領域を pre_hook で置く
    dict(net="VLOAD", layer="In2.Cu", points=VLOAD_AREA, priority=5, thermal=True,
         block_routing=False),
]


def pre_hook(ctx):
    # 配線の間だけ、In2 の VLOAD の面の上に線を引かせない。ビアは通す (面へ落とすビアと、
    # 上半分を縦に抜ける信号のビアが要る)。名前が auto-pcb-route- なので post で外れる
    ctx.keepout(["In2.Cu"], VLOAD_AREA, f"{ROUTE}vload-in2", tracks=True, vias=False)
    return "In2 VLOAD area: tracks kept out while routing"


# 表面実装の GND パッドを直近のビアで In1 の面に落とす。ルータに任せると打ちきれない
FANOUT = dict(net="GND", layers=["F.Cu"])

EDGE_KEEPOUT = 0.6

# 同じ形が並ぶ固定配線 (配列の電源線など) は、表に書き並べずにループで作る。
# 例: 8 個並んだ部品の VLOAD パッドから真下へ 1mm 引いてビアで In2 の面に落とす
#   PITCH, X0, Y0 = 10.0, -35.0, -25.0
#   TRACKS = [("VLOAD", 0.5, [(X0 + i * PITCH, Y0), (X0 + i * PITCH, Y0 + 1.0)], "F.Cu") for i in range(8)]
#   VIAS = [("VLOAD", X0 + i * PITCH, Y0 + 1.0) for i in range(8)]
# パッドの位置は配置表から計算せず、配置を決めたあとに KiCad で 1 個確かめてから書く

# ---- 配線の後
POURS = [
    dict(net="GND", layers=["F.Cu", "B.Cu"]),
    # In2 の下半分の空きも GND で埋める。信号の帰路が近くなり、島はビアが無ければ捨てられる
    dict(net="GND", layers=["In2.Cu"], name="gnd-in2-lower",
         points=pcbkit.rect(L + EDGE, SPLIT_Y + GAP / 2, R - EDGE, B - EDGE)),
]
# ステッチングはすべての銅層の他ネットの線を避ける。In2 の下半分の信号線の上には打たない。
# 上半分では VLOAD の面を貫くが、面はビアの周りを空けて塗り直される
STITCH = dict(net="GND", pitch=3.0)
