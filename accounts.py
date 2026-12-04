"""账号实例：收集、创建、启用状态、小月卡到期、账号同步。"""
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime

from pathlib import Path

from core import (BASE_DIR, INSTANCE_RE, FIELD_DEFS, FIELD_KEYS, SECRET_KEYS, BOOL_KEYS,
                  REGION_LABELS, LANG_LABELS,
                  load_config, app_context, read_flat_yaml, write_flat_yaml, backup_file,
                  registry_path, parse_instance_registry, append_instance_registry,
                  instance_path, mask, registry_active_map, registry_active_in_od_map,
                  set_instance_active, set_instance_active_in_od, _format_field,
                  normalize_game_path, normalize_account_values, resolve_check_python,
                  registry_name_map)
from features import parse_yaml_list, write_yaml_list

def collect_instance(cfg, folder, detail=False, active_map=None, active_in_od_map=None,
                     name_map=None):
    instance_id = folder.name
    if active_map is None:
        active_map = registry_active_map(cfg)
    if active_in_od_map is None:
        active_in_od_map = registry_active_in_od_map(cfg)
    if name_map is None:
        name_map = registry_name_map(cfg)
    acc = normalize_account_values(read_flat_yaml(folder / "game_account.yml"))
    notify = read_flat_yaml(folder / "notify.yml")
    record_dir = folder / "app_run_record"
    records = sorted(record_dir.glob("*.yml")) if record_dir.is_dir() else []
    # 最近运行以 notify.yml 为准（一条龙整体运行时间）
    notify_record = read_flat_yaml(record_dir / "notify.yml")
    last_run = notify_record.get("run_time", "")
    notify_date = str(notify_record.get("dt", "")).strip()
    notify_today = notify_date == datetime.now().strftime("%Y%m%d")

    item = {
        "id": instance_id,
        # name 是真正的账号标识（报告 CSV 口径）；idx/id 只是实例顺序（文件夹编号）。
        "name": name_map.get(str(int(instance_id)), instance_id),
        "active": active_map.get(str(int(instance_id)), False),
        "activeInOd": active_in_od_map.get(str(int(instance_id)), True),
        "account": acc.get("account", ""),
        "accountMasked": mask(acc.get("account", "")),
        "hasPassword": bool(acc.get("password", "")),
        "passwordMasked": mask(acc.get("password", "")),
        "region": acc.get("game_region", "cn"),
        "regionLabel": REGION_LABELS.get(acc.get("game_region", "cn"), acc.get("game_region", "cn")),
        "language": acc.get("game_language", "cn"),
        "languageLabel": LANG_LABELS.get(acc.get("game_language", "cn"), acc.get("game_language", "cn")),
        "bilibiliName": acc.get("bilibili_account_name", ""),
        "gamePath": acc.get("game_path", ""),
        "notifyEnabled": str(notify.get("enable_notify", "false")).lower() == "true",
        "recordCount": len(records),
        "lastRun": last_run,
        "notifyToday": notify_today,
        "loginReady": bool(acc.get("account", "") and acc.get("password", ""))
        if acc.get("game_region", "cn") != "cnb"
        else bool(acc.get("bilibili_account_name", "")),
    }
    if detail:
        defaults = {"game_region": "cn", "game_language": "cn", "platform": "PC"}
        fields = {}
        for f in FIELD_DEFS:
            key = f["key"]
            value = acc.get(key, defaults.get(key, ""))
            if key in SECRET_KEYS:
                value = mask(value)
            elif key in BOOL_KEYS:
                value = str(value).lower() == "true"
            fields[key] = value
        item["fields"] = fields
        item["files"] = [str(p.relative_to(folder)).replace("\\", "/")
                         for p in sorted(folder.rglob("*.yml"))]
    return item


# ---------------------------------------------------------------- 小月卡到期时间

CARD_EXPIRE_FILE = BASE_DIR / "data" / "card_expire.json"


def load_card_expire():
    """读取所有实例的小月卡记录：{"app/id": {"expire_date": ..., "days": ..., ...}}。"""
    if not CARD_EXPIRE_FILE.is_file():
        return {}
    try:
        data = json.loads(CARD_EXPIRE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_card_expire(app_id, instance_id, record):
    """保存某实例的小月卡记录，写前备份。"""
    data = load_card_expire()
    data[f"{app_id}/{instance_id}"] = record
    CARD_EXPIRE_FILE.parent.mkdir(parents=True, exist_ok=True)
    backup_file(CARD_EXPIRE_FILE)
    CARD_EXPIRE_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def clear_card_expire(app_id, instance_id):
    """清空某实例的小月卡记录，写前备份。返回是否确实删除了记录。"""
    data = load_card_expire()
    key = f"{app_id}/{instance_id}"
    if key not in data:
        return False
    del data[key]
    CARD_EXPIRE_FILE.parent.mkdir(parents=True, exist_ok=True)
    backup_file(CARD_EXPIRE_FILE)
    CARD_EXPIRE_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


def card_expire_info(app_id, instance_id):
    """返回给卡片展示的到期信息：日期 / 剩余天数 / 是否 3 天内。"""
    record = load_card_expire().get(f"{app_id}/{instance_id}")
    if not record or not record.get("expire_date"):
        return {"expireDate": "", "daysLeft": None, "soon": False, "updated": ""}
    try:
        expire = datetime.strptime(record["expire_date"], "%Y-%m-%d").date()
        days_left = (expire - datetime.now().date()).days
    except Exception:
        return {"expireDate": "", "daysLeft": None, "soon": False, "updated": ""}
    return {
        "expireDate": record["expire_date"],
        "daysLeft": days_left,
        "soon": days_left <= 3,
        "updated": record.get("updated", ""),
        "image": record.get("image", ""),
    }


# UID 记录：存在网站项目自己的 data/uid_records.json，绝不写回游戏配置。
# bilibili_account_name 是 OneDragon 的 B 站账号字段，另有用途，不能被 UID 占用。
UID_RECORDS_FILE = BASE_DIR / "data" / "uid_records.json"


def load_uid_records():
    """读取所有实例的 UID 记录：{"app/id": {"uid": ..., "image": ..., ...}}。"""
    if not UID_RECORDS_FILE.is_file():
        return {}
    try:
        data = json.loads(UID_RECORDS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_uid_record(app_id, instance_id, record):
    """保存某实例的 UID 记录，写前备份。返回该记录的 uid_info。"""
    data = load_uid_records()
    data[f"{app_id}/{instance_id}"] = record
    UID_RECORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    backup_file(UID_RECORDS_FILE)
    UID_RECORDS_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return uid_info(app_id, instance_id)


def clear_uid_record(app_id, instance_id):
    """清空某实例的 UID 记录，写前备份。返回是否确实删除了记录。"""
    data = load_uid_records()
    key = f"{app_id}/{instance_id}"
    if key not in data:
        return False
    del data[key]
    UID_RECORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    backup_file(UID_RECORDS_FILE)
    UID_RECORDS_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


def uid_info(app_id, instance_id):
    """返回给卡片展示的 UID 信息。"""
    record = load_uid_records().get(f"{app_id}/{instance_id}")
    if not record or not record.get("uid"):
        return {"uid": "", "image": "", "text": "", "updated": ""}
    return {
        "uid": str(record["uid"]),
        "image": record.get("image", ""),
        "text": record.get("text", ""),
        "updated": record.get("updated", ""),
    }


def scan_card_expire(cfg, app_id, instance_id):
    """调用截图 OCR 脚本识别剩余天数并保存，返回卡片展示信息。"""
    script = BASE_DIR / "tools" / "card_expire_check.py"
    if not script.is_file():
        raise ValueError(f"识别脚本不存在: {script}")

    # 自动发现带依赖的 Python 与 OneDragon 目录（跨机器）
    python_exe, od_root = resolve_check_python(
        cfg, required_modules=("PIL", "numpy", "pyautogui", "win32gui")
    )
    if python_exe is None:
        raise ValueError(
            "找不到可用的截图识别 Python。请在网页的「配置目录」里指向本机 OneDragon 的 "
            "config 目录，或在 config.json 的 check_tools.python 里配置解释器路径。"
        )

    with tempfile.TemporaryDirectory(prefix="am_card_") as tmp:
        out = Path(tmp) / "result.json"
        cmd = [str(python_exe), str(script), "--json", str(out)]
        if od_root:
            cmd += ["--onedragon", str(od_root)]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=180, cwd=str(BASE_DIR),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("截图识别超时（超过 3 分钟）")
        except Exception as exc:
            raise ValueError(f"截图识别启动失败: {exc}")
        result = {}
        if out.is_file():
            try:
                result = json.loads(out.read_text(encoding="utf-8"))
            except Exception:
                pass
        if not result:
            msg = (proc.stdout or "") + (proc.stderr or "")
            raise ValueError(f"识别脚本未返回结果: {msg[-300:]}")

    if not result.get("ok"):
        raise ValueError(result.get("error", "识别失败"))

    # 截图从临时目录移到持久目录
    image = result.get("image", "")
    if image and Path(image).is_file():
        shots = BASE_DIR / "data" / "card_shots"
        shots.mkdir(parents=True, exist_ok=True)
        target = shots / Path(image).name
        shutil.move(image, str(target))
        image = str(target)

    save_card_expire(app_id, instance_id, {
        "expire_date": result["expire_date"],
        "days": result["days"],
        "text": result.get("text", ""),
        "image": image,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    return card_expire_info(app_id, instance_id), result


def scan_uid(cfg, app_id, instance_id):
    """截屏识别游戏右下角 UID，存到网站项目的 UID 记录（不动游戏配置）。

    返回 {"uid": 新UID, "previous": 旧值, "uidInfo": 卡片展示信息,
          "image": 截图路径, "text": OCR文本}。
    绝不写回 game_account.yml——bilibili_account_name 是 B 站账号字段，另有用途。
    """
    script = BASE_DIR / "tools" / "uid_check.py"
    if not script.is_file():
        raise ValueError(f"识别脚本不存在: {script}")

    python_exe, od_root = resolve_check_python(
        cfg, required_modules=("PIL", "numpy", "pyautogui", "win32gui")
    )
    if python_exe is None:
        raise ValueError(
            "找不到可用的截图识别 Python。请在网页的「配置目录」里指向本机 OneDragon 的 "
            "config 目录，或在 config.json 的 check_tools.python 里配置解释器路径。"
        )

    with tempfile.TemporaryDirectory(prefix="am_uid_") as tmp:
        out = Path(tmp) / "result.json"
        cmd = [str(python_exe), str(script), "--json", str(out)]
        if od_root:
            cmd += ["--onedragon", str(od_root)]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=180, cwd=str(BASE_DIR),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("UID 识别超时（超过 3 分钟）")
        except Exception as exc:
            raise ValueError(f"UID 识别启动失败: {exc}")
        result = {}
        if out.is_file():
            try:
                result = json.loads(out.read_text(encoding="utf-8"))
            except Exception:
                pass
        if not result:
            msg = (proc.stdout or "") + (proc.stderr or "")
            raise ValueError(f"识别脚本未返回结果: {msg[-300:]}")

    if not result.get("ok"):
        raise ValueError(result.get("error", "识别失败"))

    uid = str(result.get("uid", "")).strip()
    if not uid:
        raise ValueError("未识别到有效的 UID")

    # 校验实例存在（仅用于合法性检查，不改动该实例的任何配置）
    app = app_context(cfg, app_id)
    instance_path(app, instance_id)

    previous = uid_info(app_id, instance_id).get("uid", "")
    image = result.get("image", "")
    # 截图从可能的临时目录移到持久目录 data/uid_shots
    if image and Path(image).is_file() and "uid_shots" not in str(image):
        shots = BASE_DIR / "data" / "uid_shots"
        shots.mkdir(parents=True, exist_ok=True)
        target = shots / Path(image).name
        shutil.move(image, str(target))
        image = str(target)

    uid_info_data = save_uid_record(app_id, instance_id, {
        "uid": uid,
        "image": image,
        "text": result.get("text", ""),
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    return {
        "uid": uid,
        "previous": previous,
        "uidInfo": uid_info_data,
        "image": image,
        "text": result.get("text", ""),
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def list_instances(cfg):
    root = cfg["root_path"]
    if not root.is_dir():
        return []
    folders = [p for p in root.iterdir() if p.is_dir() and INSTANCE_RE.fullmatch(p.name)]
    folders.sort(key=lambda p: int(p.name))
    active_map = registry_active_map(cfg)
    active_in_od_map = registry_active_in_od_map(cfg)
    name_map = registry_name_map(cfg)
    # 注册表是 OneDragon 的权威实例清单：过滤掉「文件夹存在但未在注册表登记」的孤儿实例，
    # 例如误点「新建实例」留下的空壳文件夹（账密全空、不参与运行）。
    # 向后兼容：注册表为空（解析失败/老配置）时不过滤，避免误伤真实账号。
    registered_ids = {str(int(k)).zfill(2) for k in name_map if str(k).isdigit()}
    if registered_ids:
        folders = [p for p in folders if p.name in registered_ids]
    result = []
    for p in folders:
        item = collect_instance(cfg, p, active_map=active_map,
                                active_in_od_map=active_in_od_map, name_map=name_map)
        item["cardExpire"] = card_expire_info(cfg["id"], p.name)
        item["uidInfo"] = uid_info(cfg["id"], p.name)
        result.append(item)
    return result



def create_instance(cfg):
    """新建账号：创建实例文件夹 + 写默认账号配置 + 注册到 one_dragon.yml。"""
    root = cfg["root_path"]
    registry = registry_path(cfg)
    registered, _, _ = parse_instance_registry(registry)
    existing = [int(p.name) for p in root.iterdir()
                if p.is_dir() and INSTANCE_RE.fullmatch(p.name)]
    registered_ids = {int(i["idx"]) for i in registered if str(i.get("idx", "")).isdigit()}

    # 以注册表与文件夹的并集找下一个空闲编号，避免与 OneDragon 内部编号冲突
    taken = set(existing) | registered_ids
    next_id = 1
    while next_id in taken:
        next_id += 1

    folder = root / f"{next_id:02d}"
    folder.mkdir(parents=True, exist_ok=False)
    seed = {}
    if existing:
        first = root / f"{min(existing):02d}" / "game_account.yml"
        if first.exists():
            seed = {k: v for k, v in read_flat_yaml(first).items() if k == "game_path"}
    defaults = {
        "platform": "PC", "game_region": "cn", "game_language": "cn",
        "game_path": seed.get("game_path", ""), "account": "", "password": "",
        "bilibili_account_name": "", "use_custom_win_title": False, "custom_win_title": "",
    }
    write_flat_yaml(folder / "game_account.yml", defaults)

    # 第一个账号默认激活；后续账号不抢占当前激活实例
    append_instance_registry(registry, next_id, f"{next_id:02d}", active=not registered)
    return folder.name



# ---------------------------------------------------------------- 账号同步

# 同步字段：账号身份 + 游戏路径（游戏路径同步时统一为反斜杠格式）
SYNC_FIELDS = ["account", "password", "bilibili_account_name", "game_region", "game_language", "game_path"]
SYNC_LABELS = {
    "account": "账号", "password": "密码", "bilibili_account_name": "B站账号名",
    "game_region": "区服", "game_language": "语言", "game_path": "游戏路径",
}

# 功能配置同步：除「启动的功能」外，功能配置文件整体复制（与 OneDragon 软件一致）。
# 启动的功能在 one_dragon/_group.yml 的 app_list 中，各软件由模板定义、互不相同，故明确排除。
SYNC_CONFIG_SKIP = {
    "game_account.yml",                  # 身份字段已单独同步
    "one_dragon/_group.yml",             # 启动的功能：同步后按目标软件模板设置，不复制源文件
    "one_dragon/charge_plan.yml",        # 体力计划属于日常软件，不同软件不共用，不随同步复制
}
# 运行记录（最近运行时间/通知状态等）不是配置，不复制，避免污染目标账号的运行状态
SYNC_CONFIG_SKIP_DIRS = {"app_run_record"}
SYNC_CONFIG_LABELS = {
    "one_dragon/charge_plan.yml": "体力计划",
    "one_dragon/notorious_hunt.yml": "恶名狩猎",
    "one_dragon/lost_void.yml": "迷失之地",
    "one_dragon/shiyu_defense.yml": "防卫战上阵",
    "one_dragon/coffee.yml": "咖啡",
    "one_dragon/random_play.yml": "随机游玩",
    "one_dragon/operation_debug.yml": "运行调试",
    "team.yml": "预备编队",
    "notify.yml": "通知设置",
    "game.yml": "游戏设置",
    "battle_assistant.yml": "战斗助手",
    "standalone_app.yml": "独立程序",
}


def collect_sync_configs(folder):
    """收集实例目录下需要同步的功能配置文件，返回 {相对路径: 绝对路径}。

    排除启动功能(_group.yml)、身份(game_account.yml)和运行记录(app_run_record/)。
    """
    result = {}
    if not folder.is_dir():
        return result
    for path in sorted(folder.rglob("*.yml")):
        rel = path.relative_to(folder).as_posix()
        if rel in SYNC_CONFIG_SKIP or ".bak" in path.name:
            continue
        if SYNC_CONFIG_SKIP_DIRS.intersection(Path(rel).parts[:-1]):
            continue
        if path.is_file():
            result[rel] = path
    return result


def config_label(rel):
    """功能配置的可读名称：优先用映射，否则显示相对路径。"""
    return SYNC_CONFIG_LABELS.get(rel, rel)


def build_sync_plan(src, dst, cfg=None):
    """按实例编号配对，生成从 src 同步到 dst 的计划（不写盘）。

    除身份/功能配置差异外，还会检查目标「启动的功能」是否符合目标软件模板；
    不符合时即使其它项都一致也标记为 changed，避免这类账号在同步列表里消失。
    """
    src_items = list_instances(src)
    dst_active = registry_active_map(dst)
    plan = []
    for item in src_items:
        if not item["account"] and not item["bilibiliName"]:
            continue  # 源账号为空，跳过
        idx = int(item["id"])
        target_folder = dst["root_path"] / f"{idx:02d}"
        src_file = src["root_path"] / item["id"] / "game_account.yml"
        src_acc = read_flat_yaml(src_file)
        values = normalize_account_values({k: str(src_acc.get(k, "")) for k in SYNC_FIELDS})

        # 功能配置差异（整体文件比较，只标记新增/不同，不展示内容）
        src_configs = collect_sync_configs(src["root_path"] / item["id"])
        config_diffs = []
        for rel, src_path in src_configs.items():
            dst_path = target_folder / rel
            if not dst_path.is_file():
                config_diffs.append({"path": rel, "label": config_label(rel), "change": "新增"})
            elif src_path.read_bytes() != dst_path.read_bytes():
                config_diffs.append({"path": rel, "label": config_label(rel), "change": "更新"})

        # 启动的功能：不复制来源，但要检查是否符合目标软件模板（缺失也算不符合）
        want_apps = template_enabled_apps(cfg, dst["id"])
        have_apps = set()
        group_path = target_folder / "one_dragon" / "_group.yml"
        if group_path.is_file():
            for app_item in parse_yaml_list(group_path, "app_list")[0]:
                if str(app_item.get("enabled", "")).strip().lower() in ("true", "1"):
                    have_apps.add(str(app_item.get("app_id", "")))
        template_diff = bool(want_apps) and want_apps != have_apps
        if template_diff:
            config_diffs.append({"path": "one_dragon/_group.yml", "label": "启动功能",
                                 "change": "按模板设置"})

        if target_folder.is_dir():
            dst_acc = read_flat_yaml(target_folder / "game_account.yml")
            diffs = []
            for k in SYNC_FIELDS:
                old, new = str(dst_acc.get(k, "")), values[k]
                # 路径在写入端会统一成反斜杠；比较前同样归一化，避免斜杠差异被误判为变更
                if k == "game_path":
                    old, new = normalize_game_path(old), normalize_game_path(new)
                if k in ("password", "account"):
                    old, new = mask(old), mask(new)
                if old != new:
                    diffs.append({"key": k, "label": SYNC_LABELS[k], "old": old, "new": new})
            status = "changed" if (diffs or config_diffs or template_diff) else "same"
        else:
            diffs = [{"key": k, "label": SYNC_LABELS[k], "old": "",
                      "new": mask(values[k]) if k in ("password", "account") else values[k]}
                     for k in SYNC_FIELDS if values[k]]
            status = "new"

        plan.append({
            "id": item["id"], "idx": idx, "name": item.get("name", item["id"]),
            "status": status, "diffs": diffs, "configDiffs": config_diffs,
            "templateDiff": template_diff,
            "account": item["accountMasked"], "region": item["regionLabel"],
            "dstActive": dst_active.get(str(idx), False),
        })
    return plan


def execute_sync(src, dst, plan, ids=None):
    """执行同步计划：仅同步 ids 指定的实例。

    写 game_account.yml + 复制功能配置（排除启动功能与运行记录）；必要时注册新实例。
    目标已有配置文件时写前备份（最多保留 5 份）。
    """
    applied = []
    for entry in plan:
        if ids is not None and entry["id"] not in ids:
            continue
        if entry["status"] == "same":
            continue
        idx = entry["idx"]
        folder = dst["root_path"] / f"{idx:02d}"
        src_folder = src["root_path"] / entry["id"]
        src_file = src_folder / "game_account.yml"
        src_acc = read_flat_yaml(src_file)
        values = normalize_account_values({k: src_acc.get(k, "") for k in SYNC_FIELDS})

        if not folder.is_dir():
            folder.mkdir(parents=True, exist_ok=True)
            registry = registry_path(dst)
            registered, _, _ = parse_instance_registry(registry)
            append_instance_registry(registry, idx, f"{idx:02d}", active=not registered)
        write_flat_yaml(folder / "game_account.yml", values)

        # 功能配置：整体复制，目标已有则写前备份。启动功能(_group.yml)不在清单内，不会被覆盖。
        for rel, src_path in collect_sync_configs(src_folder).items():
            dst_path = folder / rel
            backup_file(dst_path)
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
        applied.append(entry["id"])
    return applied


TEMPLATE_DIR = BASE_DIR / "templates"


def resolve_sync_template(cfg, app_id):
    """目标软件对应的配置模板 ID：优先 cfg.sync_templates，否则按 ID 前缀匹配。

    例如 daily→daily_tuoguan、kongdong→kongdong_full、fangwei→fangwei。
    kongdong_full / kongdong_only_notorious 的 app_list 相同，取排序靠前者即可。
    """
    configured = (cfg or {}).get("sync_templates", {}).get(app_id, "")
    if configured:
        return str(configured)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(app_id or "")):
        return ""
    candidates = sorted(p.stem for p in TEMPLATE_DIR.glob("*.json"))
    for tid in candidates:
        if tid == app_id or tid.startswith(f"{app_id}_"):
            return tid
    return ""


def template_enabled_apps(cfg, app_id):
    """目标软件模板里启用的 app_id 集合；没有可用模板时返回空集合。"""
    template_id = resolve_sync_template(cfg, app_id)
    if not template_id or not re.fullmatch(r"[A-Za-z0-9_-]+", template_id):
        return set()
    path = TEMPLATE_DIR / f"{template_id}.json"
    if not path.is_file():
        return set()
    try:
        content = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return set()
    return {str(x.get("app_id")) for x in (content.get("app_list") or [])
            if isinstance(x, dict) and x.get("app_id") and x.get("enabled")}


def apply_sync_app_list(dst, plan, ids, cfg):
    """同步后按目标软件模板设置「启动的功能」app_list，只改这一项，不覆盖其它配置。

    返回 {"template": 模板ID, "applied": [实例ID...]}；没有可用模板时 template 为空。
    """
    template_id = resolve_sync_template(cfg, dst["id"])
    result = {"template": template_id, "applied": []}
    if not template_id or not re.fullmatch(r"[A-Za-z0-9_-]+", template_id):
        return result
    template_file = TEMPLATE_DIR / f"{template_id}.json"
    if not template_file.is_file():
        return result
    try:
        content = json.loads(template_file.read_text(encoding="utf-8-sig"))
    except Exception:
        return result
    app_list = content.get("app_list")
    if not isinstance(app_list, list):
        return result
    items = [{"app_id": x.get("app_id", ""), "enabled": bool(x.get("enabled", False))}
             for x in app_list if isinstance(x, dict) and x.get("app_id")]
    for entry in plan:
        if ids is not None and entry["id"] not in ids:
            continue
        group = dst["root_path"] / f"{entry['idx']:02d}" / "one_dragon" / "_group.yml"
        group.parent.mkdir(parents=True, exist_ok=True)
        write_yaml_list(group, "app_list", items, field_order=["app_id", "enabled"])
        result["applied"].append(entry["id"])
    return result


