"""假的「補角度」工具：不管給什麼照片，都交出一顆猴子頭繞兩圈的畫面。只拿來試流程接不接得起來，不含任何真人資料。

真的生成工具也要照這份合約（run.py 就是這樣叫的）：
    <工具> --photos <照片資料夾> --out <輸出資料夾> --views <張數> --body <全身|半身>
    照片資料夾裡是 p00.png、p01.png …（已經轉正、不帶拍攝資訊）。要寫出：
        <輸出資料夾>/images/*.png      補出來的環繞畫面。可以有好幾種大小（整個人一圈、近照幾圈）。自己帶透明度的（RGBA）就照它的輪廓用，不帶的由流程去背
        <輸出資料夾>/sparse/0/         每張畫面的相機（COLMAP 格式、PINHOLE、沒有鏡頭變形），最好附起始點 points3D
        <輸出資料夾>/anchors.json      [{"photo": "p00.png", "frame": "跟這張照片同一個取景的那一格"}]。只拿來當參考的照片寫 "frame": null，沒寫的 run.py 會自己找最像的那一格
    也可以多給這兩個，流程會放到網頁上給人看，沒有就算了：
        <輸出資料夾>/sheet.jpg         左起：照片、去背以後剩下的、模型照著畫的正面、左側、背面、右側。哪裡不一樣，就是在那一步被改掉的
        <輸出資料夾>/missed.json       [{"where": "左後方 135 度", "why": "為什麼沒畫成"}]。沒畫成的角度
    做完回 0；做不出來回非 0，原因印出來（會進 gen.log）。環境變數 OMNIS_M3D_HOME 是工具資料夾，模型放在那裡。

顯卡一次最多借一小時，要更久的工具可以分好幾次做：
    環境變數 OMNIS_M3D_MINUTES 是這一次有幾分鐘可以用（沒有就是不限）。時間快到了就把做好的存進 <輸出資料夾>/kept/，回 75
    run.py 會還掉顯卡、重新排隊，再用同樣的參數叫一次；工具自己從 kept/ 接著做。整個做完 kept/ 會被清掉
    回 75 卻沒有多存任何東西，run.py 就當作失敗，不會一直借下去
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import locate  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="假的補角度工具（猴子頭）")
    ap.add_argument("--photos", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--views", type=int, default=28)
    ap.add_argument("--body", default="半身")
    ap.add_argument("--size", type=int, default=256)
    a = ap.parse_args(argv)
    photos = sorted(Path(a.photos).glob("*.png"))
    if not photos:
        print("照片資料夾裡沒有照片")
        return 1
    blender = locate.tool("blender")
    if not blender:
        print("找不到 Blender：先跑 python host/install.py fetch")
        return 1
    out = Path(a.out)
    p = subprocess.run([blender, "-b", "--factory-startup", "-P", str(HERE / "toy_scene.py"), "--", str(out), "--views", str(max(2, a.views // 2 * 2)), "--size", str(a.size)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    print((p.stdout + p.stderr)[-1500:])
    if p.returncode or not (out / "images" / "f000.png").is_file():
        return 1
    (out / "anchors.json").write_text(json.dumps([{"photo": photos[0].name, "frame": "f000.png"}], ensure_ascii=False), encoding="utf-8")   # 第一張照片對正面那一格
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
