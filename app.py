"""本地账号管理系统 · 入口。

实现已按功能拆分到以下模块，本文件仅做统一导出以保持兼容性：
  core.py      常量、配置、YAML 读写、注册表、实例路径
  accounts.py  账号实例、小月卡到期、账号同步
  features.py  功能配置（一条龙 / 体力计划 / 恶名 / 防卫战上阵 / 预备编队）
  checks.py    体力/悬赏检查、城募赠礼、compendium 选项
  folders.py   文件夹选择（原生对话框 / 网页浏览）
  templates.py 配置模板
  server.py    HTTP 路由与启动入口

对外的 `import app` 与 `python app.py` 用法保持不变。
"""

import json as _json
import secrets as _secrets
from pathlib import Path

import core as _core

# 核心工具
from core import (
    BASE_DIR, CONFIG_FILE, STATIC_DIR, DEFAULT_ROOT, INSTANCE_RE,
    FIELD_DEFS, FIELD_KEYS, SECRET_KEYS, BOOL_KEYS, REGION_LABELS, LANG_LABELS,
    load_config, app_context, set_app_root,
    _strip_inline_comment, _parse_scalar, read_flat_yaml, _format_scalar,
    backup_file, FORCE_STRING_KEYS, normalize_game_path, normalize_account_values,
    _format_field,
    write_flat_yaml, read_top_int_list, write_top_int_list, write_top_bools,
    registry_path, parse_instance_registry, append_instance_registry,
    instance_path, mask, registry_active_map, registry_active_in_od_map,
    set_instance_active, set_instance_active_in_od,
    find_onedragon_roots, resolve_check_python,
)


def load_config():
    """兼容旧用法：测试会替换 app.CONFIG_FILE，这里以本模块的 CONFIG_FILE 为准。"""
    if not CONFIG_FILE.exists():
        cfg = {
            "port": 8777,
            "token": _secrets.token_hex(12),
            "apps": [{"id": "daily", "name": "日常账号", "desc": "ZZZ-OD", "root": DEFAULT_ROOT}],
        }
        CONFIG_FILE.write_text(_json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    cfg = _json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    if "apps" not in cfg and "config_root" in cfg:
        cfg["apps"] = [{"id": "daily", "name": "日常账号", "desc": "ZZZ-OD",
                        "root": cfg["config_root"]}]
    for app in cfg["apps"]:
        app["root_path"] = Path(app["root"])
    return cfg


# 账号 / 小月卡 / 同步
from accounts import (
    CARD_EXPIRE_FILE, load_card_expire, save_card_expire, card_expire_info,
    scan_card_expire, clear_card_expire, scan_uid, clear_uid_record,
    load_uid_records, save_uid_record, uid_info,
    collect_instance, list_instances, create_instance,
    SYNC_FIELDS, SYNC_LABELS, build_sync_plan, execute_sync,
    apply_sync_app_list, resolve_sync_template,
)
# 功能配置
from features import (
    parse_yaml_list, write_yaml_list, APP_NAMES, APP_ORDER, feature_config,
)
# 检查工具 / 城募
from checks import (
    _tool_context, _check_summary, _read_csv_rows, build_check_result,
    DEFAULT_STAMINA_THRESHOLD, normalize_threshold,
    read_check_report, run_check_tool, check_image,
    load_compendium_options, city_gift_context, run_city_gift_check,
)
# 文件夹选择
from folders import PICK_FOLDER_CODE, find_tk_python, pick_folder, browse_folders
# 指定账号运行
from run_accounts import (norm_key, parse_account_input, build_name_index,
                          resolve_launcher, build_run_plan, run_accounts)
# 配置模板
from templates import TEMPLATE_DIR, list_templates, save_template, apply_template
# HTTP
from server import Handler, main


if __name__ == "__main__":
    main()
