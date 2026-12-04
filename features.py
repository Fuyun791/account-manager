"""功能配置：一条龙开关、体力/恶名计划、防卫战上阵、预备编队。"""
import re

from core import (BASE_DIR, load_config, read_flat_yaml, read_top_int_list,
                  write_top_int_list, write_top_bools, instance_path, backup_file,
                  _parse_scalar, _format_scalar)

# ---------------------------------------------------------------- 功能配置（列表型 YAML）

def parse_yaml_list(path, root_key):
    """解析形如 key: \\n- a: 1\\n  b: 2 的列表型 YAML，返回 (列表, 原始行)。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    items, current, start = [], None, None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(root_key)}\s*:", line):
            start = i
            break
    if start is None:
        return [], lines
    for line in lines[start + 1:]:
        if not line.strip():
            continue
        item = re.match(r"^-\s*(\w+)\s*:\s*(.*)$", line)
        field = re.match(r"^\s+(\w+)\s*:\s*(.*)$", line)
        nested = re.match(r"^\s+-\s*(.*)$", line)
        if item:
            if current:
                items.append(current)
            current = {item.group(1): _parse_scalar(item.group(2))}
        elif nested and current is not None:
            key = next((k for k in current if isinstance(current[k], list)), None)
            if key:
                current[key].append(_parse_scalar(nested.group(1)))
        elif field and current is not None:
            k, v = field.group(1), field.group(2).strip()
            if v == "" or v == "[]":
                current[k] = []  # 空列表或后续嵌套列表项
            else:
                current[k] = _parse_scalar(v)
        else:
            break
    if current:
        items.append(current)
    return items, lines


def write_yaml_list(path, root_key, items, field_order=None, nested_keys=()):
    """将列表整体写回 key: 块（保留块外内容），写前备份。"""
    _, lines = parse_yaml_list(path, root_key)
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(root_key)}\s*:", line):
            start = i
            break
    end = len(lines)
    if start is not None:
        for i in range(start + 1, len(lines)):
            if lines[i].strip() and not lines[i][0].isspace() and not lines[i].lstrip().startswith("-"):
                end = i
                break
    body = [f"{root_key}:"]
    for item in items:
        keys = field_order or list(item.keys())
        first = True
        for k in keys:
            if k not in item:
                continue
            v = item[k]
            if isinstance(v, list):
                body.append(f"- {k}:" if first else f"  {k}:")
                first = False
                for sub in v:
                    body.append(f"  - {_format_scalar(sub)}")
            else:
                prefix = "- " if first else "  "
                # 布尔值写成 OneDragon 习惯的 true/false，而不是 Python 的 True/False
                value = _format_scalar(v, raw=True) if isinstance(v, bool) else _format_scalar(v)
                body.append(f"{prefix}{k}: {value}")
                first = False
    backup_file(path)
    new_lines = (lines[:start] if start is not None else []) + body + (lines[end:] if start is not None else [])
    path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


# 应用 ID -> 中文名（用于一条龙运行列表展示）
APP_NAMES = {
    "daily_signin": "每日签到", "redemption_code": "兑换码", "email": "邮件",
    "random_play": "录像店营业", "coffee": "咖啡店", "notorious_hunt": "恶名狩猎",
    "charge_plan": "体力刷本", "city_fund": "丽都城募", "engagement_reward": "活跃度奖励",
    "ridu_weekly": "丽都周纪 (领奖励)", "four_shiyu_defense": "四属式舆防卫战",
    "shiyu_defense": "式舆防卫战", "drive_disc_dismantle": "驱动盘拆解",
    "lost_void": "迷失之地", "withered_domain": "枯萎之都", "intel_board": "情报板",
    "notify": "通知", "life_on_line": "真·拿命验收", "suibian_temple": "随便观",
    "world_patrol": "锄大地", "event": "活动",
}

APP_ORDER = ["daily_signin", "redemption_code", "email", "random_play", "coffee",
             "notorious_hunt", "charge_plan", "city_fund", "engagement_reward",
             "ridu_weekly", "four_shiyu_defense", "shiyu_defense", "drive_disc_dismantle",
             "lost_void", "withered_domain", "intel_board", "life_on_line",
             "suibian_temple", "world_patrol", "event", "notify"]


def feature_config(app_ctx, instance_id):
    """读取某实例的功能配置：应用开关 / 体力计划 / 预备编队。"""
    folder = instance_path(app_ctx, instance_id)
    group_items, _ = parse_yaml_list(folder / "one_dragon" / "_group.yml", "app_list")
    group_map = {str(i.get("app_id", "")): str(i.get("enabled", "false")).lower() == "true"
                 for i in group_items}
    apps = []
    for aid in APP_ORDER:
        if aid in group_map:
            apps.append({"id": aid, "name": APP_NAMES.get(aid, aid), "enabled": group_map[aid]})
    known = {a["id"] for a in apps}
    for aid, enabled in group_map.items():
        if aid not in known:
            apps.append({"id": aid, "name": APP_NAMES.get(aid, aid), "enabled": enabled})

    charge_path = folder / "one_dragon" / "charge_plan.yml"
    plans, _ = parse_yaml_list(charge_path, "plan_list")
    charge_top = read_flat_yaml(charge_path)
    notorious, _ = parse_yaml_list(folder / "one_dragon" / "notorious_hunt.yml", "plan_list")
    shiyu_path = folder / "one_dragon" / "shiyu_defense.yml"
    room_teams = read_top_int_list(shiyu_path, "room_team_idx_list", [-1, -1, -1])
    while len(room_teams) < 3:
        room_teams.append(-1)
    teams, _ = parse_yaml_list(folder / "team.yml", "team_list")
    plan_fields = ["tab_name", "category_name", "mission_type_name", "mission_name",
                   "level", "auto_battle_config", "run_times", "plan_times",
                   "card_num", "predefined_team_idx", "notorious_hunt_buff_num"]
    return {
        "id": instance_id, "apps": apps,
        "plans": plans, "planFields": plan_fields,
        "planOptions": {
            "loop": str(charge_top.get("loop", "true")).strip().lower() != "false",
            "skipPlan": str(charge_top.get("skip_plan", "false")).strip().lower() == "true",
        },
        "notorious": notorious,
        "notoriousFields": ["tab_name", "category_name", "mission_type_name", "mission_name",
                            "level", "auto_battle_config", "run_times", "plan_times",
                            "predefined_team_idx", "notorious_hunt_buff_num"],
        "roomTeams": room_teams[:3],
        "teams": teams,
    }


