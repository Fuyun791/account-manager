"""核心工具：常量、配置、YAML 读写、注册表与实例路径。

所有业务模块都从本模块导入共享工具，避免循环依赖。
"""
import json
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"
STATIC_DIR = BASE_DIR / "static"

DEFAULT_ROOT = r"C:\hero\OneDragon\ZZZ-OD\config"
INSTANCE_RE = re.compile(r"^\d{1,4}$")

# 字段定义：key 与 OneDragon 源码 game_account_config.py 保持一致
FIELD_DEFS = [
    {"key": "account", "label": "账号", "type": "text", "placeholder": "米哈游账号 / 邮箱"},
    {"key": "password", "label": "密码", "type": "secret", "placeholder": "留空表示不修改"},
    {"key": "bilibili_account_name", "label": "B站账号名", "type": "text", "placeholder": "仅 B 服需要（对应 bilibili_account_name，非游戏 UID）"},
    {"key": "game_region", "label": "区服", "type": "select", "options": [
        {"value": "cn", "label": "国服"}, {"value": "cnb", "label": "B服"},
        {"value": "us", "label": "美服"}, {"value": "eu", "label": "欧服"},
        {"value": "asia", "label": "亚服"}, {"value": "twhkmo", "label": "港澳台服"},
    ]},
    {"key": "game_language", "label": "语言", "type": "select", "options": [
        {"value": "cn", "label": "简体中文"}, {"value": "en", "label": "English"},
    ]},
    {"key": "platform", "label": "平台", "type": "select", "options": [
        {"value": "PC", "label": "PC"},
    ]},
    {"key": "game_path", "label": "游戏路径", "type": "text", "placeholder": "ZenlessZoneZero.exe 完整路径"},
    {"key": "use_custom_win_title", "label": "自定义窗口标题", "type": "bool"},
    {"key": "custom_win_title", "label": "窗口标题", "type": "text", "placeholder": "自定义标题内容"},
]
FIELD_KEYS = {f["key"] for f in FIELD_DEFS}
SECRET_KEYS = {"password"}
BOOL_KEYS = {"use_custom_win_title"}

# OneDragon 的 config.get(key, default) 只在 key 不存在时才用默认值。
# 显式写入 '' 会覆盖默认值：game_region='' 会让窗口标题变成 ZenlessZoneZero，
# 而国服窗口实际是「绝区零」，导致「等待游戏打开」一直重试。
ACCOUNT_DEFAULTS = {
    "game_region": "cn",
    "game_language": "cn",
    "platform": "PC",
}


def normalize_account_values(values):
    """把账号字段中的空值替换为 OneDragon 默认值，返回新 dict。"""
    out = {}
    for key, value in values.items():
        if key in ACCOUNT_DEFAULTS and (value is None or str(value).strip() == ""):
            out[key] = ACCOUNT_DEFAULTS[key]
        else:
            out[key] = value
    return out

REGION_LABELS = {
    "cn": "国服", "cnb": "B服", "us": "美服", "eu": "欧服",
    "asia": "亚服", "twhkmo": "港澳台服",
}
LANG_LABELS = {"cn": "简体中文", "en": "English"}

# ---------------------------------------------------------------- 配置

def load_config():
    if not CONFIG_FILE.exists():
        cfg = {
            "port": 8777,
            "token": secrets.token_hex(12),
            "apps": [{"id": "daily", "name": "日常账号", "desc": "ZZZ-OD", "root": DEFAULT_ROOT}],
        }
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[init] 已生成配置文件: {CONFIG_FILE}")
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    # 兼容旧版单应用配置
    if "apps" not in cfg and "config_root" in cfg:
        cfg["apps"] = [{"id": "daily", "name": "日常账号", "desc": "ZZZ-OD",
                        "root": cfg["config_root"]}]
    for app in cfg["apps"]:
        app["root_path"] = Path(app["root"])
    return cfg


def app_context(cfg, app_id):
    """按 app_id 返回该应用的数据上下文；未找到时回退到第一个应用。"""
    for app in cfg["apps"]:
        if app["id"] == app_id:
            return app
    return cfg["apps"][0]


def find_onedragon_roots(cfg=None):
    """从各 app 的配置目录推导可能的 OneDragon 安装根目录。

    app.root 形如 ``...\\ZZZ-OD\\config``，其父目录就是软件安装目录。
    返回的目录都实际存在，按日常/空洞/防卫战顺序去重。
    """
    roots = []
    apps = (cfg or {}).get("apps", [])
    for app in apps:
        root = Path(app.get("root", ""))
        # root 本身是 config；向上一级即安装目录
        for candidate in (root.parent, root):
            if candidate.is_dir() and (candidate / "src").is_dir():
                if candidate not in roots:
                    roots.append(candidate)
                break
    return roots


def resolve_check_python(cfg, required_modules=()):
    """解析检查工具应使用的 Python 解释器（跨机器自动发现）。

    查找顺序：
      1. config.json 里 check_tools.python（若存在）
      2. 从各 app 配置目录推导出的 OneDragon 安装目录下的
         .venv/Scripts/python.exe
      3. 当前进程自己的解释器 sys.executable

    required_modules 用于验证解释器确实装了所需依赖（如 PIL、pyautogui）。
    返回 (python_exe: Path, onedragon_root: Path | None)。
    """
    import subprocess
    import sys

    candidates = []
    configured = (cfg.get("check_tools", {}) or {}).get("python", "")
    if configured:
        candidates.append(Path(configured))
        if configured.lower().endswith("pythonw.exe"):
            candidates.append(Path(configured[:-4] + "python.exe"))

    od_roots = find_onedragon_roots(cfg)
    for od in od_roots:
        candidates.append(od / ".venv" / "Scripts" / "python.exe")
        candidates.append(od / ".venv" / "Scripts" / "pythonw.exe")
    candidates.append(Path(sys.executable))

    seen = set()
    for exe in candidates:
        key = str(exe).lower()
        if key in seen or not exe.is_file():
            continue
        seen.add(key)
        if required_modules:
            names = ",".join(required_modules)
            try:
                probe = subprocess.run(
                    [str(exe), "-c", f"import {names}"],
                    capture_output=True, timeout=15,
                )
                if probe.returncode != 0:
                    continue
            except Exception:
                continue
        # 推断该解释器属于哪个 OneDragon 目录
        od_root = None
        for od in od_roots:
            try:
                if exe.resolve().is_relative_to(od.resolve()):
                    od_root = od
                    break
            except AttributeError:  # Python < 3.9 无 is_relative_to
                if str(exe.resolve()).lower().startswith(str(od.resolve()).lower()):
                    od_root = od
                    break
        if od_root is None and od_roots:
            od_root = od_roots[0]
        return exe, od_root
    return None, (od_roots[0] if od_roots else None)


def set_app_root(cfg, app_id, root):
    """修改某个软件的配置目录，持久化到 config.json 并更新内存配置。"""
    target = Path(root or "")
    if not target.is_dir():
        raise ValueError(f"配置目录不存在：{target}")
    target = target.resolve()
    data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    apps = data.get("apps", [])
    if not any(a.get("id") == app_id for a in apps):
        raise ValueError("未知应用")
    for a in apps:
        if a.get("id") == app_id:
            a["root"] = str(target)
    backup_file(CONFIG_FILE)
    CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    for a in cfg["apps"]:
        if a["id"] == app_id:
            a["root"] = str(target)
            a["root_path"] = target
            break
    return {"ok": True, "app": app_id, "root": str(target)}

# ---------------------------------------------------------------- 轻量 YAML 读写

def _strip_inline_comment(text):
    quote = None
    for i, ch in enumerate(text):
        if ch in "'\"" and (quote is None or quote == ch):
            quote = None if quote else ch
        elif ch == "#" and quote is None and (i == 0 or text[i - 1].isspace()):
            return text[:i].rstrip()
    return text.rstrip()


def _parse_scalar(raw):
    raw = _strip_inline_comment(raw).strip()
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        try:
            return json.loads(raw)
        except Exception:
            return raw[1:-1]
    return raw


def read_flat_yaml(path):
    """读取顶层 key: value 形式的 YAML；只处理顶层，忽略注释与嵌套块。"""
    data = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line or line[0].isspace():
            continue
        s = line.strip()
        if not s or s.startswith("#") or ":" not in s:
            continue
        key, value = s.split(":", 1)
        key = key.strip()
        if re.fullmatch(r"[A-Za-z0-9_]+", key):
            data[key] = _parse_scalar(value)
    return data


def _format_scalar(value, raw=False):
    if raw:
        return "true" if value is True else "false" if value is False else str(value)
    text = "" if value is None else str(value)
    if text == "" or re.search(r":\s|\s#|^[\-?:,\[\]{}#&*!|>'\"%@`]|\s$|[\"'\n\r]", text):
        return "'" + text.replace("'", "''") + "'"
    return text


def backup_file(path):
    """写前生成时间戳备份，最多保留 5 份。"""
    if not path.exists():
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + f".{stamp}.bak")
    shutil.copy2(path, backup)
    for old in sorted(path.parent.glob(path.name + ".*.bak"))[:-5]:
        old.unlink()


# 账号身份字段必须是字符串：纯数字会被 YAML 解析成 int，OneDragon 的 .strip() 会崩溃
FORCE_STRING_KEYS = {"account", "password", "bilibili_account_name"}


def normalize_game_path(value):
    """Windows 路径统一为正统反斜杠写法；不改动盘符以外的语义。"""
    text = "" if value is None else str(value).strip()
    return text.replace("/", "\\") if text else ""


def _format_field(key, value):
    if key == "game_path":
        # 路径用单引号包裹，避免反斜杠被 YAML 当作转义；统一反斜杠写法
        text = normalize_game_path(value)
        return "'" + text.replace("'", "''") + "'"
    if key in FORCE_STRING_KEYS:
        text = "" if value is None else str(value)
        return "'" + text.replace("'", "''") + "'"
    return _format_scalar(value, raw=key in BOOL_KEYS)


def write_flat_yaml(path, updates):
    """原位更新顶层字段，保留其余行与注释；写入前生成时间戳备份。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    out, seen = [], set()
    for line in lines:
        match = re.match(r"^([A-Za-z0-9_]+)\s*:(.*)$", line)
        if match and match.group(1) in updates and match.group(1) not in seen:
            key = match.group(1)
            out.append(f"{key}: {_format_field(key, updates[key])}")
            seen.add(key)
        else:
            out.append(line)
    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}: {_format_field(key, value)}")

    backup_file(path)
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def read_top_int_list(path, key, default=None):
    """读取顶层整数列表字段，兼容 flow `[0, -1, 2]` 与 block `- 0` 两种写法。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    for i, line in enumerate(lines):
        m = re.match(rf"^{re.escape(key)}\s*:\s*(.*)$", line)
        if not m:
            continue
        raw = m.group(1).strip()
        result = []
        if raw.startswith("[") and raw.endswith("]"):
            for part in raw[1:-1].split(","):
                part = part.strip()
                if re.fullmatch(r"-?\d+", part):
                    result.append(int(part))
            return result
        for follow in lines[i + 1:]:
            item = re.match(r"^\s*-\s*(-?\d+)\s*$", follow)
            if item:
                result.append(int(item.group(1)))
            elif follow.strip() and not follow[0].isspace():
                break
            elif follow.strip():
                break
        return result
    return list(default or [])


def write_top_int_list(path, key, values):
    """原位更新顶层整数列表字段（flow 写法），保留其余行与注释，写前备份。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    new_line = f"{key}: [{', '.join(str(int(v)) for v in values)}]"
    out, placed, skipping = [], False, False
    for line in lines:
        m = re.match(rf"^{re.escape(key)}\s*:\s*(.*)$", line)
        if m and not placed:
            out.append(new_line)
            placed = True
            skipping = not (m.group(1).strip().startswith("["))
            continue
        if skipping:
            if re.match(r"^\s+-\s*-?\d+\s*$", line):
                continue
            skipping = False
        out.append(line)
    if not placed:
        out.append(new_line)
    backup_file(path)
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def write_top_bools(path, updates):
    """原位更新顶层布尔字段（true/false 无引号），保留其余行与注释，写前备份。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    out, seen = [], set()
    for line in lines:
        m = re.match(r"^([A-Za-z0-9_]+)\s*:(.*)$", line)
        if m and m.group(1) in updates and m.group(1) not in seen:
            key = m.group(1)
            out.append(f"{key}: {'true' if updates[key] else 'false'}")
            seen.add(key)
        else:
            out.append(line)
    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}: {'true' if value else 'false'}")
    backup_file(path)
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")



# ---------------------------------------------------------------- 账号注册表 one_dragon.yml

def registry_path(cfg):
    """兼容 one_dragon.yml / one_dragon.yaml 两种命名。"""
    yml = cfg["root_path"] / "one_dragon.yml"
    if yml.exists():
        return yml
    alt = cfg["root_path"] / "one_dragon.yaml"
    return alt if alt.exists() else yml


def parse_instance_registry(path):
    """解析 instance_list 块，返回 (实例字典列表, 文件行列表, 插入位置)。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    start = None
    for i, line in enumerate(lines):
        if re.match(r"^instance_list\s*:", line):
            start = i
            break
    if start is None:
        return [], lines, len(lines)

    instances, current, insert_at = [], None, start + 1
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            continue
        item = re.match(r"^-\s*(\w+)\s*:\s*(.*)$", line)
        field = re.match(r"^\s+(\w+)\s*:\s*(.*)$", line)
        if item:
            if current:
                instances.append(current)
            current = {item.group(1): _parse_scalar(item.group(2))}
        elif field and current is not None:
            current[field.group(1)] = _parse_scalar(field.group(2))
        else:
            break
        insert_at = i + 1
    if current:
        instances.append(current)
    return instances, lines, insert_at


def append_instance_registry(path, idx, name, active):
    """向 instance_list 末尾追加一个账号条目，格式与 OneDragon 源码一致。"""
    _, lines, insert_at = parse_instance_registry(path)
    entry = [
        f"- idx: {idx}",
        f"  name: '{name}'",
        f"  active: {'true' if active else 'false'}",
        "  active_in_od: true",
        "  force_login_before_run: false",
    ]
    if not any(re.match(r"^instance_list\s*:", x) for x in lines):
        lines = lines + ["instance_list:"] + entry
    else:
        lines[insert_at:insert_at] = entry
    backup_file(path)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")



# ---------------------------------------------------------------- 实例操作

def instance_path(cfg, instance_id):
    if not INSTANCE_RE.fullmatch(str(instance_id)):
        raise ValueError("实例编号不合法")
    path = (cfg["root_path"] / str(instance_id)).resolve()
    if path.parent != cfg["root_path"].resolve() or not path.is_dir():
        raise ValueError("实例不存在")
    return path


def mask(value):
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * min(len(value) - 4, 8) + value[-2:]


def registry_active_map(cfg):
    """从 one_dragon.yml 读取每个实例的 active 状态（当前激活账号）。"""
    entries, _, _ = parse_instance_registry(registry_path(cfg))
    result = {}
    for entry in entries:
        idx = str(entry.get("idx", ""))
        result[idx] = str(entry.get("active", "false")).lower() == "true"
    return result


def registry_active_in_od_map(cfg):
    """从 one_dragon.yml 读取 active_in_od（是否参与一条龙运行的启用账号）。"""
    entries, _, _ = parse_instance_registry(registry_path(cfg))
    result = {}
    for entry in entries:
        idx = str(entry.get("idx", ""))
        result[idx] = str(entry.get("active_in_od", "true")).lower() == "true"
    return result


def registry_name_map(cfg):
    """从 one_dragon.yml 读取 idx -> name 映射。

    idx 是实例文件夹编号（账号顺序），name 是真正的账号标识（检查报告 CSV 的账号列口径）。
    两者在部分历史实例上不一致（如 idx=114 / name=117）。未配置 name 时回退为 idx。
    """
    entries, _, _ = parse_instance_registry(registry_path(cfg))
    result = {}
    for entry in entries:
        idx = str(entry.get("idx", "")).strip()
        if not idx:
            continue
        raw = str(entry.get("name", "") or "").strip()
        result[idx] = raw or idx
    return result


def set_instance_active(cfg, instance_id, active):
    """切换当前启用账号。OneDragon 的 active 是单选：启用一个会自动关闭其他账号。"""
    instance_path(cfg, instance_id)  # 校验实例存在
    registry = registry_path(cfg)
    lines = registry.read_text(encoding="utf-8-sig").splitlines() if registry.exists() else []

    entries = []
    for i, line in enumerate(lines):
        m = re.match(r"^-\s*idx\s*:\s*(\d+)\s*$", line)
        if not m:
            continue
        end = i + 1
        while end < len(lines) and not re.match(r"^-\s*\w+\s*:", lines[end]):
            end += 1
        entries.append((i, end, m.group(1)))

    wanted = str(int(instance_id))
    if not any(str(int(idx)) == wanted for _, _, idx in entries):
        raise ValueError("该实例未注册到 one_dragon.yml")

    inserts = []
    for start, end, idx in entries:
        # 启用某个账号时取消其他账号的 active；停用时只改目标账号
        if not active and str(int(idx)) != wanted:
            continue
        should_active = bool(active) and str(int(idx)) == wanted
        value = f"  active: {'true' if should_active else 'false'}"
        found = None
        for i in range(start + 1, end):
            if re.match(r"^\s+active\s*:", lines[i]):
                found = i
                break
        if found is None:
            inserts.append((start + 1, value))
        else:
            lines[found] = value
    # 倒序插入，避免前面的插入影响后面的行号
    for pos, value in reversed(inserts):
        lines.insert(pos, value)

    backup_file(registry)
    registry.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def set_instance_active_in_od(cfg, instance_id, enabled):
    """切换实例的 active_in_od（是否参与一条龙运行 / 启用状态）。"""
    instance_path(cfg, instance_id)  # 校验实例存在
    registry = registry_path(cfg)
    lines = registry.read_text(encoding="utf-8-sig").splitlines() if registry.exists() else []
    target = None
    for i, line in enumerate(lines):
        m = re.match(r"^-\s*idx\s*:\s*(\d+)\s*$", line)
        if m and m.group(1) == str(int(instance_id)):
            target = i
            break
    if target is None:
        raise ValueError("该实例未注册到 one_dragon.yml")

    value = f"  active_in_od: {'true' if enabled else 'false'}"
    for i in range(target + 1, len(lines)):
        if re.match(r"^-\s*\w+\s*:", lines[i]):
            break
        if re.match(r"^\s+active_in_od\s*:", lines[i]):
            lines[i] = value
            break
    else:
        lines.insert(target + 1, value)
    backup_file(registry)
    registry.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


