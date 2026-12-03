"""检测《绝区零》丽都城募「城募赠礼」页签上的红色可领取标记。

用法：
    python city_gift_check.py <截图目录> --json <结果.json>

判定：只分析识别为「丽都城募」界面的截图（左侧绿色 N.E.C.F. 横幅）。
在右上角城募赠礼页签附近查找红色小标记；红色像素达到阈值即认为可领取。
依赖 OneDragon 的 .venv（Pillow / numpy）。
"""
import argparse
import json
import os
import re
from pathlib import Path

import numpy as np
from PIL import Image

NAME_RE = re.compile(r"^\[(\d+)\]_(?:([A-Za-z0-9]+)_)?(\d{8})_(\d{4})$")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
RED_MIN = 20          # 红色像素数量阈值（实测有标记为 300 左右，无标记为 0）
GREEN_MIN = 0.25      # 左侧绿色横幅占比，用于确认是城募界面


def parse_name(stem):
    m = NAME_RE.match(stem)
    if not m:
        return "", "", ""
    acct, screen, day, hhmm = m.groups()
    return acct, f"{day[:4]}-{day[4:6]}-{day[6:]} {hhmm[:2]}:{hhmm[2:]}", screen or ""


def analyze(path, folder):
    arr = np.asarray(Image.open(path).convert("RGB")).astype(int)
    h, w, _ = arr.shape
    if h < 200 or w < 400:
        return None

    # 左侧绿色 N.E.C.F. 横幅：确认这是丽都城募界面
    left = arr[int(h * 0.12):int(h * 0.62), :int(w * 0.18)]
    lr, lg, lb = left[:, :, 0], left[:, :, 1], left[:, :, 2]
    green_ratio = float(((lg > 90) & (lg > lr + 25) & (lg > lb + 10)).mean())
    if green_ratio < GREEN_MIN:
        return None

    # 右上角「城募赠礼」页签附近（最右侧页签上方）
    sub = arr[:int(h * 0.07), int(w * 0.80):int(w * 0.97)]
    r, g, b = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    red = int(((r > 140) & (g < 90) & (b < 90) &
               (r - g > 80) & (r - b > 80)).sum())

    stem = path.stem
    acct, when, screen = parse_name(stem)
    return {
        "account": acct,
        "time": when,
        "screen": screen,
        "claimable": red >= RED_MIN,
        "red": red,
        "file": os.path.relpath(path, folder),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="截图目录")
    ap.add_argument("--json", required=True, help="结果 JSON 路径")
    args = ap.parse_args()

    folder = Path(args.folder)
    if not folder.is_dir():
        raise SystemExit(f"截图目录不存在：{folder}")

    records = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXT:
            continue
        if "report" in [p.lower() for p in path.relative_to(folder).parts[:-1]]:
            continue
        try:
            rec = analyze(path, folder)
        except Exception:
            rec = None
        if rec:
            records.append(rec)

    by_account = {}
    for rec in records:
        by_account.setdefault(rec["account"] or "--", []).append(rec)

    accounts = []
    for acct, shots in sorted(by_account.items(), key=lambda kv: kv[0].zfill(4)):
        shots.sort(key=lambda x: x["time"])
        final = dict(shots[-1])
        final["shots"] = shots
        accounts.append(final)

    claimable = [a for a in accounts if a["claimable"]]
    result = {
        "folder": str(folder),
        "total_images": len(records),
        "total_accounts": len(accounts),
        "claimable_count": len(claimable),
        "claimable": claimable,
        "accounts": accounts,
    }
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print(f"城募截图 {len(records)} 张，账号 {len(accounts)} 个，可领取 {len(claimable)} 个")


if __name__ == "__main__":
    main()
