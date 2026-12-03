# -*- coding: utf-8 -*-
"""截取绝区零窗口并识别右下角的账号 UID（红色小标签「UID: 13890621」）。

识别到的 UID 由 accounts.scan_uid 存进网站项目的 data/uid_records.json，
不写回游戏配置（game_account.yml 的 bilibili_account_name 是 B站账号名，另有用途）。

截屏只取游戏窗口客户区，不截全屏——游戏非全屏时 ROI 才不会错位。

输出 JSON（写到 --json 指定文件，或打印到 stdout）：
{
  "ok": true, "uid": "13890621", "text": "UID: 13890621",
  "image": "截图路径", "window": "绝区零"
}

离线调试（不截屏，直接识别已有图片）：
    python uid_check.py --image <图片路径> --json <结果.json> [--onedragon <目录>]
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

# numpy / PIL 延迟到实际识别函数内部导入：测试环境无需这些依赖即可导入本模块做纯逻辑测试。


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


# 截屏统一走共用模块：只截游戏窗口客户区，不截全屏（窗口模式下 ROI 才不会错位）。
try:
    from window_capture import find_game_window, capture_game_window
except ImportError:  # 作为 tools.uid_check 模块导入时
    from tools.window_capture import find_game_window, capture_game_window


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


# 右下角 UID 红色标签的 ROI（相对比例）。实测标签约在 x 92%~100%、y 96%~100%。
# 这里放宽到 x 80%~100%、y 90%~100%，覆盖不同分辨率 / 窗口位置带来的偏移。
UID_ROI = (0.80, 0.90, 1.0, 1.0)


def extract_uid(texts):
    """从 OCR 文本列表里提取 UID 数字，返回 (uid, 说明文本)。

    OCR 对「UID:」的识别可能带全角冒号、空格、漏冒号甚至误读字母，
    因此先找形如 UID...数字 的片段，再退化为取文本里最长的连续数字串。
    """
    joined = " ".join(texts or []).replace("　", " ")
    compact = re.sub(r"\s+", "", joined)
    # 1) UID[:：]? 后面紧跟的数字
    m = re.search(r"UID[:：]?(\d{4,12})", compact, re.IGNORECASE)
    if m:
        return m.group(1), joined
    # 2) 任意 4~12 位数字串（UID 通常为 8~10 位），取最长的一段
    nums = re.findall(r"\d{4,12}", compact)
    if nums:
        return max(nums, key=len), joined
    return "", joined


def ocr_uid(img, matcher):
    """对截图右下角做 OCR，返回 (uid, 识别文本)。"""
    import numpy as np
    from PIL import Image

    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    x1, y1, x2, y2 = UID_ROI
    roi = arr[int(h * y1):int(h * y2), int(w * x1):int(w * x2)]
    if roi.size == 0:
        return "", ""
    # 标签字很小，放大 3 倍提升识别率
    roi_img = Image.fromarray(roi)
    roi_big = np.asarray(roi_img.resize((roi_img.width * 3, roi_img.height * 3), Image.LANCZOS))
    texts = list(matcher.run_ocr(roi_big).keys())
    return extract_uid(texts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="", help="结果 JSON 输出文件")
    ap.add_argument("--image", default="", help="已有截图路径（离线调试，不截屏）")
    ap.add_argument("--uid", default="", help="手动覆盖 UID（调试用）")
    ap.add_argument("--onedragon", default="", help="OneDragon 安装目录（可选，自动探测）")
    args = ap.parse_args()

    result = {"ok": False, "onedragon": str(args.onedragon or "")}
    try:
        od_root = resolve_onedragon(args.onedragon)
        if od_root is None:
            raise RuntimeError("未找到 OneDragon 安装目录，请用 --onedragon 指定")
        matcher = create_matcher(od_root)

        title = ""
        if args.image:
            from PIL import Image
            image_path = Path(args.image)
            if not image_path.is_file():
                raise RuntimeError(f"图片不存在：{image_path}")
            img = Image.open(image_path)
        else:
            hwnd, title = find_game_window()
            if hwnd is None:
                raise RuntimeError("未找到绝区零游戏窗口，请先启动游戏")
            image_path = Path(__file__).resolve().parent.parent / "data" / "uid_shots" / (
                f"uid_{time.strftime('%Y%m%d_%H%M%S')}.png"
            )
            img = capture_game_window(hwnd, image_path)

        if args.uid:
            uid, text = args.uid, f"手动指定 {args.uid}"
        else:
            uid, text = ocr_uid(img, matcher)
        if not uid:
            raise RuntimeError(
                "未识别到右下角 UID。请把绝区零切到前台、停留在能看到右下角红色 UID 标签的界面再试。"
                f"（OCR 文本：{text or '空'}）"
            )

        result = {
            "ok": True,
            "uid": uid,
            "text": text,
            "image": str(image_path),
            "window": title,
            "onedragon": str(od_root),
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
