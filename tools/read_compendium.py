"""把 OneDragon 的 compendium_data.yml 转成网页下拉框需要的级联选项。"""
import argparse
import json
from pathlib import Path

import yaml


def label(item, key):
    return item.get(key + "_display") or item.get(key) or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", required=True)
    ap.add_argument("--json", required=True)
    args = ap.parse_args()

    data = yaml.safe_load(Path(args.yaml).read_text(encoding="utf-8-sig")) or []
    tabs, categories, mission_types, missions = [], {}, {}, {}
    for tab in data:
        tab_name = tab.get("tab_name", "")
        if not tab_name:
            continue
        tabs.append(tab_name)
        categories[tab_name] = []
        for cat in tab.get("category_list", []) or []:
            cat_name = cat.get("category_name", "")
            if not cat_name:
                continue
            categories[tab_name].append(cat_name)
            type_key = f"{tab_name}|{cat_name}"
            mission_types[type_key] = []
            for mt in cat.get("mission_type_list", []) or []:
                mt_name = mt.get("mission_type_name", "")
                if not mt_name:
                    continue
                mission_types[type_key].append({
                    "value": mt_name,
                    "label": label(mt, "mission_type_name"),
                })
                mission_key = f"{type_key}|{mt_name}"
                missions[mission_key] = []
                for m in mt.get("mission_list", []) or []:
                    mv = m.get("mission_name", "")
                    if not mv:
                        continue
                    missions[mission_key].append({
                        "value": mv,
                        "label": label(m, "mission_name"),
                    })

    result = {
        "tabs": tabs,
        "categories": categories,
        "missionTypes": mission_types,
        "missions": missions,
        "levels": ["默认等级"],
        "cardNums": ["默认数量"],
        "autoBattleConfigs": ["全配队通用"],
    }
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print(f"tabs={len(tabs)} categories={len(categories)}")


if __name__ == "__main__":
    main()
