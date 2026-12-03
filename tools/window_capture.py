# -*- coding: utf-8 -*-
"""共用：定位绝区零游戏窗口，并只截取「游戏画面客户区」。

为什么不能截全屏：
    UID / 小月卡的 OCR 区域都是按「游戏画面」的相对比例算的。
    游戏不是全屏时，全屏截图的右下角是桌面或其他窗口，ROI 会完全错位。

实现与 OneDragon 自身一致（pc_game_window.py + pil_screencapper.py）：
    GetClientRect 拿客户区尺寸 -> ClientToScreen 换成屏幕坐标
    -> pyautogui.screenshot(region=...) 只截这块区域。
"""
import ctypes
from ctypes import wintypes
import time
from pathlib import Path

# 游戏窗口标题候选（按优先级）
TITLE_KEYS = ("绝区零", "ZenlessZoneZero", "Zenless Zone Zero")


class WindowNotReadyError(RuntimeError):
    """游戏窗口最小化/尺寸异常，无法按窗口区域截屏。"""
    pass


def find_game_window():
    """返回 (hwnd, title)；找不到返回 (None, None)。"""
    try:
        import win32gui
    except ImportError:
        return None, None
    found = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return
        for key in TITLE_KEYS:
            if key.lower() in title.lower():
                found.append((hwnd, title))
                break

    win32gui.EnumWindows(cb, None)
    if not found:
        return None, None
    for hwnd, title in found:
        if title in TITLE_KEYS:
            return hwnd, title
    return found[0]


def restore_window(hwnd):
    """还原最小化窗口。最小化时 GetClientRect 会得到 0x0，必须先还原。"""
    u = ctypes.windll.user32
    if not u.IsIconic(hwnd):
        return
    u.ShowWindow(hwnd, 9)  # SW_RESTORE（同步，优先）
    time.sleep(0.8)
    for _ in range(4):
        if not u.IsIconic(hwnd):
            break
        u.PostMessageW(hwnd, 0x112, 0x1209, 0)  # WM_SYSCOMMAND / SC_RESTORE 兜底
        time.sleep(0.4)


def bring_to_front(hwnd):
    """还原最小化窗口并置前。用 PostMessage 绕过跨权限进程的限制。"""
    u = ctypes.windll.user32
    restore_window(hwnd)
    u.keybd_event(0x12, 0, 0, 0)   # Alt down，解锁前台锁定
    u.keybd_event(0x12, 0, 2, 0)   # Alt up
    try:
        u.AllowSetForegroundWindow(-1)
        u.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.8)


def get_client_rect(hwnd, retries=4):
    """返回游戏窗口客户区在屏幕上的 (left, top, width, height)。

    客户区不含标题栏和边框，正好对应游戏画面。窗口刚还原时尺寸可能还没刷新，
    所以重试几次。取不到时返回 None。
    """
    u = ctypes.windll.user32
    for _ in range(retries):
        client_rect = wintypes.RECT()
        got = u.GetClientRect(hwnd, ctypes.byref(client_rect)) != 0
        if got and client_rect.right > 0 and client_rect.bottom > 0:
            left_top = wintypes.POINT(0, 0)
            if u.ClientToScreen(hwnd, ctypes.byref(left_top)) != 0:
                return (left_top.x, left_top.y, client_rect.right, client_rect.bottom)
        time.sleep(0.25)
    return None


def get_window_rect(hwnd):
    """客户区拿不到时的兜底：整个窗口（含标题栏），至少仍只截游戏窗口而非全屏。"""
    rect = wintypes.RECT()
    if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)) == 0:
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    return (rect.left, rect.top, width, height)


def capture_game_window(hwnd, out_path):
    """截取游戏窗口客户区（不是全屏），保存到 out_path，返回 PIL Image。

    拿不到有效窗口区域时抛 WindowNotReadyError，而不是退化成全屏截图——
    否则窗口模式下 ROI 会错位，用户还会以为是识别失败。
    """
    import pyautogui

    region = None
    if hwnd is not None:
        try:
            bring_to_front(hwnd)  # 尽力置前；权限不足时忽略，不影响按区域截屏
        except Exception:
            pass
        try:
            region = get_client_rect(hwnd) or get_window_rect(hwnd)
        except Exception:
            region = None
        # 最小化窗口的 GetWindowRect 是 (-32000,-32000,160,28)，必须挡掉
        if not region or region[2] < 200 or region[3] < 200:
            raise WindowNotReadyError(
                "游戏窗口当前最小化或尺寸异常，无法按窗口截屏。"
                "请手动把绝区零窗口打开（窗口模式即可，不必全屏）、"
                "停在能看到目标界面的位置，再点识别。"
            )

    if region:
        img = pyautogui.screenshot(region=region)
    else:
        img = pyautogui.screenshot()

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path))
    return img
