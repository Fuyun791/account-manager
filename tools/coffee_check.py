# -*- coding: utf-8 -*-
"""检测《绝区零》日常面板(dality)的两项日常状态，用于体力检查。

两项判断（都基于 dality 截图，与体力数值无关）：
  1. 咖啡：四个日常任务卡片区出现「品尝1次咖啡」提示 → 没喝咖啡。
     提示所在格子不固定（第 2/3/4 格都可能），故 OCR 整片卡片区。
  2. 日常领取：活跃度进度条节点上方出现红色感叹号(!) → 日常奖励没领取。
     这Independent于体力——即使体力打完(数值正常)，只要没领日常也要检出。

用法：
    python coffee_check.py <截图目录> --json <结果.json> [--onedragon <安装目录>]

输出 JSON：
{
  "ok": true,
  "accounts": {
    "86": {"drank": false, "hit": true, "text": "品尝1次咖啡",
           "claim_ok": true, "red": 0,
           "file": "...", "time": "...", "shots": [...]},
    "70": {"drank": true, "hit": false, "text": "",
           "claim_ok": false, "red": 421, ...},
    ...
  },
  "no_coffee_accounts": ["86", ...],
  "unclaimed_accounts": ["70", ...],
  "scanned": 49
}
依赖 OneDragon 的 ONNX OCR（与体力检查同一套 .venv）。
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"^\[(\d+)\]_(?:([A-Za-z0-9]+)_)?(\d{8})_(\d{4})$")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

# 只分析 dality（日常面板）截图：咖啡提示出现在这一界面
TARGET_SCREEN = "dality"
# 任务卡片区在 1920x1080 上的相对位置（x 380~1680, y 440~610）。
# 用相对比例以适配不同分辨率；OCR 整片区域，提示在第几格都能命中。
ROI = (0.198, 0.407, 0.875, 0.565)
# 活跃度进度条节点行：1920x1080 上 x 600~1650, y 220~280（排除右侧红色 X 按钮 x>1680）
# 节点上方的红色感叹号(!)表示日常奖励未领取。用相对比例适配分辨率。
CLAIM_ROI = (600 / 1920, 220 / 1080, 1650 / 1920, 280 / 1080)
# 红色像素阈值：实测未领取=421（整数），已领取=0，无中间值
CLAIM_RED_MIN = 30
# 命中关键词：出现任意一个即判定「没喝咖啡」
COFFEE_KEYS = ("咖啡",)


def claim_red_count(arr, np):
    """统计活跃度节点行的红色像素数（感叹号标记）。"""
    h, w = arr.shape[:2]
    x1, y1, x2, y2 = CLAIM_ROI
    sub = arr[int(h * y1):int(h * y2), int(w * x1):int(w * x2)]
    r, g, b = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    mask = ((r > 150) & (g < 90) & (b < 90) & (r - g > 70) & (r - b > 70))
    return int(mask.sum())


def resolve_onedragon(explicit=""):
    """定位 OneDragon 安装目录：显式参数 > 环境变量 > 自动探测。不硬编码机器路径。"""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("ONE_DRAGON_ROOT", "")
    if env:
        candidates.append(Path(env))
    base = Path(__file__).resolve().parent.parent
    for p in (base.parent, base, base / "OneDragon"):
        candidates.append(p)
    for drive in ("C", "D", "E"):
        candidates.append(Path(f"{drive}:\\hero\\OneDragon\\ZZZ-OD"))
    seen = set()
    for c in candidates:
        try:
            key = str(c.resolve()).lower()
        except Exception:
            key = str(c).lower()
        if key in seen:
            continue
        seen.add(key)
        root = c.resolve() if c.exists() else c
        if (root / "src" / "one_dragon").is_dir():
            return root
    return None


def parse_name(stem):
    m = NAME_RE.match(stem)
    if not m:
        return "", "", ""
    acct, screen, day, hhmm = m.groups()
    return acct, f"{day[:4]}-{day[4:6]}-{day[6:8]} {hhmm[:2]}:{hhmm[2:]}", screen or ""


def ocr_coffee(texts):
    """从 OCR 文本列表判断是否命中咖啡提示，返回 (是否命中, 命中文本)。"""
    for t in texts or []:
        if any(k in t for k in COFFEE_KEYS):
            return True, t
    return False, ""


def create_matcher(onedragon_root):
    """初始化 OneDragon ONNX OCR，返回 matcher。"""
    if onedragon_root and Path(onedragon_root).is_dir():
        sys.path.insert(0, str(Path(onedragon_root) / "src"))
    try:
        from one_dragon.base.matcher.ocr.onnx_ocr_matcher import OnnxOcrMatcher, OnnxOcrParam
    except ImportError as exc:
        raise RuntimeError(f"无法加载 OneDragon OCR 模块：{exc}")
    matcher = OnnxOcrMatcher(OnnxOcrParam(use_gpu=False))
    if not matcher.init_model():
        raise RuntimeError("OCR 模型加载失败，请先在 OneDragon 里使用一次 OCR 功能以下载模型")
    return matcher


def scan(folder, matcher):
    """扫描目录下所有 dality 截图，按账号聚合咖啡状态。"""
    import numpy as np
    from PIL import Image

    folder = Path(folder)
    per_account = {}
    scanned = 0
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in IMAGE_EXT:
            continue
        acct, when, screen = parse_name(p.stem)
        if not acct or screen != TARGET_SCREEN:
            continue
        scanned += 1
        try:
            arr = np.asarray(Image.open(p).convert("RGB"))
            h, w = arr.shape[:2]
            x1, y1, x2, y2 = ROI
            roi = arr[int(h * y1):int(h * y2), int(w * x1):int(w * x2)]
            texts = list(matcher.run_ocr(roi).keys())
            red = claim_red_count(arr, np)
        except Exception as exc:
            texts = []
            red = 0
            err = str(exc)
        else:
            err = ""
        hit, hit_text = ocr_coffee(texts)
        claimed_ok = red < CLAIM_RED_MIN   # 无红色感叹号 = 已领取
        shot = {
            "file": os.path.relpath(p, folder),
            "time": when, "hit": hit, "text": hit_text,
            "red": red, "claim_ok": claimed_ok,
            "error": err,
        }
        acc = per_account.setdefault(acct, {"account": acct, "shots": []})
        acc["shots"].append(shot)

    # 每个账号取最后一次 dality 截图判定（与体力检查口径一致）
    accounts = {}
    no_coffee = []
    unclaimed = []
    for acct, acc in per_account.items():
        shots = sorted(acc["shots"], key=lambda s: s["time"])
        last = shots[-1]
        hit_any = any(s["hit"] for s in shots)          # 任一截图没喝咖啡即算没喝
        claim_ok = all(s["claim_ok"] for s in shots)    # 任一截图有红色感叹号即算没领
        accounts[acct] = {
            "account": acct,
            "drank": not hit_any,
            "hit": hit_any,
            "text": last["text"],
            "claim_ok": claim_ok,
            "red": max(s["red"] for s in shots),
            "file": last["file"],
            "time": last["time"],
            "shots": shots,
        }
        if hit_any:
            no_coffee.append(acct)
        if not claim_ok:
            unclaimed.append(acct)
    key = lambda a: int(a) if a.isdigit() else a
    return {
        "ok": True,
        "accounts": accounts,
        "no_coffee_accounts": sorted(no_coffee, key=key),
        "unclaimed_accounts": sorted(unclaimed, key=key),
        "scanned": scanned,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="截图目录")
    ap.add_argument("--json", required=True, help="结果 JSON 路径")
    ap.add_argument("--onedragon", default="", help="OneDragon 安装目录（可选，自动探测）")
    args = ap.parse_args()

    result = {"ok": False}
    try:
        folder = Path(args.folder)
        if not folder.is_dir():
            raise ValueError(f"截图目录不存在：{folder}")
        root = resolve_onedragon(args.onedragon)
        matcher = create_matcher(root)
        result = scan(folder, matcher)
        result["onedragon"] = str(root) if root else ""
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}

    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
