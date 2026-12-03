# -*- coding: utf-8 -*-
"""截取绝区零窗口并识别小月卡「剩余领取 N 天」，计算到期日期。

输出 JSON（写到 --json 指定文件，或打印到 stdout）：
{
  "ok": true, "days": 12, "expire_date": "2026-12-10",
  "text": "剩余领取12天", "image": "截图路径", "window": "绝区零"
}
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

# numpy / PIL 延迟到函数内导入，测试环境无需这些依赖即可导入本模块。

# 截屏统一走共用模块：只截游戏窗口客户区，不截全屏（窗口模式下 ROI 才不会错位）。
try:
    from window_capture import find_game_window, capture_game_window
except ImportError:  # 作为 tools.card_expire_check 模块导入时
    from tools.window_capture import find_game_window, capture_game_window


def resolve_onedragon(explicit=""):
    """定位 OneDragon 安装目录：显式参数 > 环境变量 > 自动探测。

    绝不硬编码某一台机器的路径——换电脑后只要 OneDragon 装在本地、
    或启动时传入 --onedragon / 设置 ONE_DRAGON_ROOT，就能找到。
    """
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("ONE_DRAGON_ROOT", "")
    if env:
        candidates.append(Path(env))
    # 脚本位于 <account-manager>/tools/，向上找可能的 OneDragon 安装
    base = Path(__file__).resolve().parent.parent
    for p in (base.parent, base, base / "OneDragon"):
        candidates.append(p)
    # 常见安装位置：C:\hero\OneDragon\ZZZ-OD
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
        try:
            root = c.resolve()
        except Exception:
            root = c
        if (root / "src" / "one_dragon").is_dir():
            return root
    return None


ONEDRAGON = resolve_onedragon()
if ONEDRAGON is None:
    # 仍尝试常规导入；若失败，OCR 阶段会给出清晰提示
    ONEDRAGON = Path("")
else:
    sys.path.insert(0, str(ONEDRAGON / "src"))



def ocr_days(img):
    """对截图底部区域做 OCR，返回 (天数, 识别文本)。"""
    import numpy as np

    try:
        from one_dragon.base.matcher.ocr.onnx_ocr_matcher import OnnxOcrMatcher, OnnxOcrParam
    except ImportError as exc:
        raise RuntimeError(
            f"无法加载 OneDragon OCR 模块（{exc}）。请确认 OneDragon 已安装，"
            f"并通过 --onedragon 或环境变量 ONE_DRAGON_ROOT 指定其目录。"
        )

    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    # 底部红框区域：大致 y 87%~100%，x 54%~92%
    roi = arr[int(h * 0.87):h, int(w * 0.54):int(w * 0.92)]

    matcher = OnnxOcrMatcher(OnnxOcrParam(use_gpu=False))
    # 不强制下载源：模型已存在时直接用本地文件；缺失时走 OneDragon 默认源顺序
    if not matcher.init_model():
        raise RuntimeError(
            "OCR 模型加载失败。请先在 OneDragon 里任意使用一次 OCR 功能以完成模型下载，"
            "或检查网络后重试。"
        )
    result = matcher.run_ocr(roi)
    texts = list(result.keys())
    joined = "".join(texts).replace(" ", "")
    m = re.search(r"剩余领取\s*(\d+)\s*天", joined)
    if not m:
        m = re.search(r"(\d+)\s*天", joined)
    days = int(m.group(1)) if m else None
    return days, " | ".join(texts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="", help="结果 JSON 输出文件")
    ap.add_argument("--image", default="", help="截图保存路径")
    ap.add_argument("--days", type=int, default=0, help="手动覆盖天数（调试用）")
    ap.add_argument("--onedragon", default="", help="OneDragon 安装目录（可选，自动探测）")
    args = ap.parse_args()

    # 若调用方显式传入 OneDragon 目录，重建模块搜索路径
    global ONEDRAGON
    if args.onedragon:
        explicit_root = Path(args.onedragon).resolve()
        if (explicit_root / "src" / "one_dragon").is_dir():
            ONEDRAGON = explicit_root
            p = str(ONEDRAGON / "src")
            if p in sys.path:
                sys.path.remove(p)
            sys.path.insert(0, p)

    result = {"ok": False, "onedragon": str(ONEDRAGON) if ONEDRAGON else ""}
    try:
        hwnd, title = find_game_window()
        if hwnd is None:
            raise RuntimeError("未找到绝区零游戏窗口，请先启动游戏")

        image_path = Path(args.image) if args.image else (
            Path(__file__).resolve().parent.parent / "data" / "card_shots" /
            f"card_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        )
        img = capture_game_window(hwnd, image_path)

        if args.days:
            days, text = args.days, f"手动指定 {args.days} 天"
        else:
            days, text = ocr_days(img)
        if days is None:
            raise RuntimeError(
                "未识别到「剩余领取 N 天」。请先把绝区零窗口切到前台、"
                "打开丽都城募的月卡界面（能看到底部剩余领取天数），再点识别。"
                f"（OCR 文本：{text or '空'}）"
            )

        expire = datetime.now() + timedelta(days=days)
        result = {
            "ok": True,
            "days": days,
            "expire_date": expire.strftime("%Y-%m-%d"),
            "expire_at": expire.strftime("%Y-%m-%d %H:%M"),
            "text": text,
            "image": str(image_path),
            "window": title,
        }
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}

    payload = json.dumps(result, ensure_ascii=False)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
