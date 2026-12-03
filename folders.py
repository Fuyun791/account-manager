"""文件夹选择：原生对话框与网页目录浏览。"""
import json
import os
import string
import subprocess
import sys
import tempfile
from pathlib import Path

from core import BASE_DIR, load_config

# ---------------------------------------------------------------- 文件夹选择

# 用独立 Python 进程打开系统原生「浏览文件夹」窗口。
# 结果写入临时文件而不是 stdout，这样 pythonw.exe 也能正常工作。
PICK_FOLDER_CODE = r'''
import sys
import tkinter
from tkinter import filedialog
initial = sys.argv[1]
out_file = sys.argv[2]
root = tkinter.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
    root.update()
except Exception:
    pass
kwargs = {"title": "\u9009\u62e9\u6587\u4ef6\u5939"}
if initial:
    kwargs["initialdir"] = initial
try:
    path = filedialog.askdirectory(**kwargs) or ""
except Exception as exc:
    path = ""
    sys.stderr.write(str(exc))
finally:
    root.destroy()
with open(out_file, "w", encoding="utf-8") as fh:
    fh.write(path)
'''


def find_tk_python(cfg):
    """找一个带 tkinter 的 Python；优先用检查工具配置的那个解释器。"""
    candidates = []
    configured = cfg.get("check_tools", {}).get("python", "")
    if configured:
        candidates.append(Path(configured))
        # pythonw 没有 stdout/stderr，弹窗时换成同目录的 python.exe
        if configured.lower().endswith("pythonw.exe"):
            candidates.append(Path(configured[:-4] + "python.exe"))
    candidates.append(Path(sys.executable))
    seen = set()
    for exe in candidates:
        key = str(exe).lower()
        if key in seen or not exe.is_file():
            continue
        seen.add(key)
        try:
            probe = subprocess.run([str(exe), "-c", "import tkinter"],
                                   capture_output=True, timeout=8)
            if probe.returncode == 0:
                return exe
        except Exception:
            pass
    return None


def pick_folder(cfg, initial=""):
    """调用系统原生文件夹选择窗口；返回 (是否可用, 选中的路径, 错误信息)。"""
    exe = find_tk_python(cfg)
    if not exe:
        return False, "", "当前环境没有带 tkinter 的 Python，请使用网页目录浏览"
    initial = str(initial or "").strip()
    if initial and not Path(initial).is_dir():
        initial = ""
    with tempfile.TemporaryDirectory(prefix="am_pick_") as tmp:
        out = Path(tmp) / "folder.txt"
        try:
            proc = subprocess.run([str(exe), "-c", PICK_FOLDER_CODE, initial, str(out)],
                                  capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return True, "", "选择窗口超时，请重试"
        except Exception as exc:
            return True, "", f"选择窗口启动失败：{exc}"
        if not out.is_file():
            return True, "", f"选择窗口未返回结果：{(proc.stderr or '')[-200:]}"
        try:
            path = out.read_text(encoding="utf-8-sig").strip()
        except Exception as exc:
            return True, "", f"读取选择结果失败：{exc}"
    return True, path, ""


def browse_folders(path=""):
    """网页版目录浏览：无原生弹窗时作为降级方案，只列出文件夹。"""
    path = str(path or "").strip()
    if not path:
        if os.name == "nt":
            dirs = [{"name": d, "path": d} for d in
                    (f"{c}:\\" for c in string.ascii_uppercase) if Path(d).is_dir()]
        else:
            dirs = [{"name": "/", "path": "/"}]
        return {"path": "", "parent": None, "dirs": dirs, "current": "此电脑"}
    current = Path(path)
    if not current.is_dir():
        raise ValueError(f"目录不存在：{path}")
    dirs = []
    for child in current.iterdir():
        try:
            if child.is_dir():
                dirs.append({"name": child.name, "path": str(child)})
        except OSError:
            pass
    dirs.sort(key=lambda d: d["name"].lower())
    parent = str(current.parent) if current.parent != current else ""
    return {"path": str(current), "parent": parent, "dirs": dirs, "current": str(current)}


