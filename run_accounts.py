"""指定账号运行：复刻「空洞运行指定账号.bat / run_accounts.ps1」的逻辑。

用户在网页输入账号名（空格/逗号分隔），本模块：
  1. 读对应 app 的 one_dragon.yml，建立 name -> idx 映射
  2. 名称归一化（纯数字按数值比，1 等价于 01）并重名校验
  3. 从 app 的 config 目录推导 OneDragon-Launcher.exe
  4. 启动 OneDragon-Launcher.exe --onedragon -i <idx 列表>

启动器路径推导：app.root 形如 ...\\ZZZ-OD-kongdong\\config，
其上一级就是安装目录，里面有 OneDragon-Launcher.exe。
"""
import subprocess
from pathlib import Path

from core import app_context, parse_instance_registry, registry_path

LAUNCHER_NAME = "OneDragon-Launcher.exe"


def norm_key(text):
    """名称归一化：纯数字按数值比（1 等价于 01），其它按小写字符串比。"""
    value = str(text).strip()
    if value.isdigit():
        return "N" + str(int(value))
    return "S" + value.lower()


def parse_account_input(raw):
    """解析用户输入的账号名，支持空格/逗号/顿号/分号分隔。"""
    if raw is None:
        return []
    normalized = str(raw)
    for ch in ",，、;；":
        normalized = normalized.replace(ch, " ")
    return [part for part in normalized.split() if part]


def build_name_index(cfg, app_id):
    """读 one_dragon.yml，返回 (name->idx列表, 可用名称列表, 注册表路径)。"""
    app = app_context(cfg, app_id)
    path = registry_path(app)
    instances, _, _ = parse_instance_registry(path)
    mapping = {}
    names = []
    for item in instances:
        name = str(item.get("name", "") or "").strip()
        idx = item.get("idx", None)
        if not name or idx is None:
            continue
        names.append(name)
        key = norm_key(name)
        mapping.setdefault(key, []).append(int(idx))
    return mapping, names, path


def resolve_launcher(cfg, app_id):
    """从 app 的 config 目录推导启动器路径，返回 Path 或 None。"""
    app = app_context(cfg, app_id)
    config_root = Path(app.get("root", ""))
    candidates = [config_root.parent / LAUNCHER_NAME, config_root / LAUNCHER_NAME]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def build_run_plan(cfg, app_id, raw):
    """构建运行计划（纯计算，不启动进程）。返回可直接展示的字典。

    结构：{"ok", "app", "appName", "names", "ids", "launcher", "error"}
    error 非空表示输入有误，前端应展示错误而不是运行。
    """
    app = app_context(cfg, app_id)
    mapping, available, _ = build_name_index(cfg, app_id)
    inputs = parse_account_input(raw)
    if not inputs:
        return {"ok": False, "app": app_id, "appName": app.get("name", app_id),
                "names": [], "ids": [], "launcher": "",
                "error": "请输入账号名，多个用空格隔开（例如：01 02）"}

    if not mapping:
        return {"ok": False, "app": app_id, "appName": app.get("name", app_id),
                "names": [], "ids": [], "launcher": "",
                "error": "读取账号列表失败：one_dragon.yml 没有实例配置"}

    ids = []
    names = []
    for token in inputs:
        key = norm_key(token)
        hit = mapping.get(key, [])
        if not hit:
            return {"ok": False, "app": app_id, "appName": app.get("name", app_id),
                    "names": names, "ids": ids, "launcher": "",
                    "error": f"找不到账号：[{token}]。可用名称：{' '.join(available)}"}
        if len(hit) > 1:
            return {"ok": False, "app": app_id, "appName": app.get("name", app_id),
                    "names": names, "ids": ids, "launcher": "",
                    "error": f"账号名 [{token}] 对应多个实例（idx: {hit}），请在账户设置里改成不重名"}
        ids.append(hit[0])
        names.append(token)

    launcher = resolve_launcher(cfg, app_id)
    if not launcher:
        return {"ok": False, "app": app_id, "appName": app.get("name", app_id),
                "names": names, "ids": ids, "launcher": "",
                "error": f"找不到启动器 {LAUNCHER_NAME}，请检查 {app.get('root', '')} 的上一级目录"}
    return {"ok": True, "app": app_id, "appName": app.get("name", app_id),
            "names": names, "ids": ids,
            "launcher": str(launcher), "error": ""}


def run_accounts(cfg, app_id, raw):
    """真正启动账号运行。返回运行计划 + 启动结果。"""
    plan = build_run_plan(cfg, app_id, raw)
    if not plan.get("ok") or not plan.get("launcher"):
        return plan

    ids = ",".join(str(i) for i in plan["ids"])
    cmd = [plan["launcher"], "--onedragon", "-i", ids]
    try:
        subprocess.Popen(cmd, cwd=str(Path(plan["launcher"]).parent))
    except Exception as exc:
        plan["ok"] = False
        plan["error"] = f"启动失败：{exc}"
        return plan
    plan["command"] = " ".join(cmd)
    plan["started"] = True
    return plan
