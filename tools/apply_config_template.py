"""按 JSON 模板批量写入 OneDragon 账号配置（替代三个散落的 my_tools 脚本）。

用法：
    python apply_config_template.py --template <模板.json> --config <config目录> \
        [--accounts 01,02,03]

用 OneDragon 的 .venv 执行（需要 PyYAML）。覆盖前会生成带时间戳的 .bak。
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import yaml


def backup(path):
    if not path.is_file():
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, path.with_name(path.name + f".{stamp}.bak"))
    for old in sorted(path.parent.glob(path.name + ".*.bak"))[:-5]:
        old.unlink()


def dump_yaml(path, data):
    backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--accounts", default="")
    args = ap.parse_args()

    template = json.loads(Path(args.template).read_text(encoding="utf-8-sig"))
    root = Path(args.config).resolve()
    if not root.is_dir():
        raise SystemExit(f"配置目录不存在：{root}")

    wanted = None
    if args.accounts.strip():
        wanted = {x.strip().zfill(2) for x in args.accounts.split(",") if x.strip()}

    dirs = sorted((p for p in root.iterdir()
                   if p.is_dir() and re.fullmatch(r"\d{1,4}", p.name)),
                  key=lambda p: int(p.name))
    if wanted is not None:
        dirs = [p for p in dirs if p.name in wanted or str(int(p.name)) in wanted]

    written = []
    for folder in dirs:
        group = folder / "one_dragon" / "_group.yml"
        if group.is_file():
            data = yaml.safe_load(group.read_text(encoding="utf-8-sig")) or {}
            data["app_list"] = template.get("app_list", [])
            dump_yaml(group, data)
            written.append(str(group.relative_to(root)))
        for rel, content in (template.get("files") or {}).items():
            target = folder / rel
            dump_yaml(target, content)
            written.append(str(target.relative_to(root)))

    created = []
    for rel, content in (template.get("shared_files") or {}).items():
        target = root / rel
        if target.is_file():
            continue  # 与原脚本一致：已存在则跳过
        dump_yaml(target, content)
        created.append(str(target.relative_to(root)))

    print(json.dumps({
        "ok": True,
        "template": template.get("name", ""),
        "config": str(root),
        "accounts": [p.name for p in dirs],
        "written": written,
        "created": created,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
