"""配置模板：列表/保存/批量应用。"""
import json
import re
import shutil
import subprocess
from pathlib import Path

from core import BASE_DIR, load_config, backup_file

# ---------------------------------------------------------------- 配置模板批量应用

TEMPLATE_DIR = BASE_DIR / "templates"


def _template_file(template_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(template_id)):
        raise ValueError("模板 ID 不合法")
    return TEMPLATE_DIR / f"{template_id}.json"


def list_templates(cfg):
    items = []
    TEMPLATE_DIR.mkdir(exist_ok=True)
    for path in sorted(TEMPLATE_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        items.append({
            "id": path.stem, "name": data.get("name", path.stem),
            "desc": data.get("desc", ""), "content": data,
        })
    # 模板可应用到全部三个软件（日常/空洞/防卫战），启动功能由所选模板决定
    roots = [{"id": a["id"], "name": a["name"], "root": str(a["root_path"])}
             for a in cfg["apps"]]
    return {"ok": True, "templates": items, "roots": roots}


def save_template(template_id, content):
    if not isinstance(content, dict):
        raise ValueError("模板内容必须是 JSON 对象")
    if not isinstance(content.get("app_list"), list):
        raise ValueError("模板必须包含 app_list 列表")
    for key in ("files", "shared_files"):
        if key in content and not isinstance(content[key], dict):
            raise ValueError(f"{key} 必须是对象")
    path = _template_file(template_id)
    backup_file(path)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def apply_template(cfg, template_id, config_root, accounts=""):
    path = _template_file(template_id)
    if not path.is_file():
        raise ValueError("模板不存在")
    target = Path(config_root or "")
    if not target.is_dir():
        raise ValueError(f"配置目录不存在：{target}")
    python_exe = Path(cfg.get("check_tools", {}).get("python", ""))
    script = BASE_DIR / "tools" / "apply_config_template.py"
    if not python_exe.is_file():
        raise ValueError(f"执行用 Python 不存在：{python_exe}")
    if not script.is_file():
        raise ValueError(f"应用脚本不存在：{script}")
    cmd = [str(python_exe), str(script), "--template", str(path), "--config", str(target)]
    if accounts:
        cmd += ["--accounts", str(accounts)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        raise ValueError("应用模板超时")
    except Exception as exc:
        raise ValueError(f"应用脚本启动失败：{exc}")
    if proc.returncode != 0:
        raise ValueError((proc.stderr or proc.stdout or "应用失败")[-500:])
    try:
        result = json.loads(proc.stdout)
    except Exception as exc:
        raise ValueError(f"应用结果解析失败：{exc}")
    result["ok"] = True
    return result


