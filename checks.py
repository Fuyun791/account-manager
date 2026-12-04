"""检查工具：体力/悬赏检查、城募赠礼识别、compendium 下拉选项。"""
import csv
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from core import (BASE_DIR, load_config, read_flat_yaml, app_context,
                  parse_instance_registry, registry_path, resolve_check_python,
                  find_onedragon_roots)

# ---------------------------------------------------------------- 检查工具（体力/悬赏）

# 体力异常阈值：当前体力 >= 该值判为「异常」（没刷干净）。检查脚本与网站默认均为 60。
DEFAULT_STAMINA_THRESHOLD = 60


def normalize_threshold(value, default=DEFAULT_STAMINA_THRESHOLD):
    """把前端传来的阈值解析为 1~999 的整数；非法值回退默认值。"""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return n if 1 <= n <= 999 else default


def _tool_context(cfg, tool_id, folder):
    """取检查工具的解释器、脚本和截图目录，并校验可用性。"""
    tools = cfg.get("check_tools", {})
    tool = tools.get(tool_id)
    if not tool:
        raise ValueError(f"未配置的检查工具: {tool_id}")
    python_exe = Path(tools.get("python", ""))
    script = Path(tool.get("script", ""))
    target = Path(folder or "")
    if not python_exe.is_file():
        raise ValueError(f"检查用 Python 不存在: {python_exe}")
    if not script.is_file():
        raise ValueError(f"检查脚本不存在: {script}")
    if not target.is_dir():
        raise ValueError(f"截图目录不存在: {target}")
    return tool, python_exe, script, target


def _check_summary(text):
    """从脚本输出或检查结果.txt 里抽取适合展示的汇总行。"""
    lines = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if any(k in s for k in ("账号", "正常", "异常", "达标", "未达标", "截图", "扫描目录", "报告目录")):
            lines.append(s)
        if len(lines) >= 12:
            break
    return lines


def _read_csv_rows(csv_path):
    rows = []
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append(r)
    return rows


def enabled_accounts_for_tool(cfg, tool_id):
    """取该检查工具关联软件的「参与运行」账号编号集合。

    关联的软件由 check_tools.{tool_id}.app 指定（如 stamina→daily、bounty→kongdong）。
    注意：悬赏检查的账号基线必须取 kongdong（ZZZ-OD-kongdong/config），
    不能用 daily / ZZZ-OD 的账号集合——两个软件的账号启用与编号并不一致。
    返回规范化为两位数字的编号集合；无法确定的工具返回空集合。
    """
    tools = cfg.get("check_tools", {})
    tool = tools.get(tool_id) or {}
    app_id = tool.get("app") or ""
    if not app_id:
        return set()
    try:
        app = app_context(cfg, app_id)
    except Exception:
        return set()
    # root_path 可能未由 load_config 填充，这里兜底
    if not app.get("root_path"):
        app = dict(app)
        app["root_path"] = Path(app.get("root", ""))
    entries, _, _ = parse_instance_registry(registry_path(app))
    root = app.get("root_path")
    # name 是真正的账号标识（报告 CSV 账号列口径），idx 仅是实例顺序、用于定位文件夹。
    # 收集每个参与运行实例的：显示编号 name、文件夹（idx）、是否配置了账密。
    candidates = []
    for e in entries:
        if str(e.get("active_in_od", "true")).strip().lower() != "true":
            continue
        raw = str(e.get("name", "") or e.get("idx", "")).strip()
        digits = re.sub(r"\D", "", raw)
        if not digits:
            continue
        no = int(digits)  # 用 name 的数字部分作账号编号
        idx_raw = str(e.get("idx", "")).strip()
        configured = False
        if root and idx_raw.isdigit():
            ga = root / str(int(idx_raw)).zfill(2) / "game_account.yml"
            if ga.is_file():
                acc = read_flat_yaml(ga)
                # 有账号（或 B 服 UID）且有密码才算配置了账密
                identity = str(acc.get("account", "") or "").strip() or \
                           str(acc.get("bilibili_account_name", "") or "").strip()
                configured = bool(identity and str(acc.get("password", "") or "").strip())
        candidates.append({"no": no, "acct": str(no).zfill(2), "configured": configured})

    if not candidates:
        return set()
    # OneDragon 账号列表末尾固定留一个占位空号：编号最大且未配置任何账密。
    # 仅排除这一种；编号最大但确实配了账密的（如 kongdong 02 / fangwei 12）要保留。
    max_no = max(c["no"] for c in candidates)
    enabled = set()
    for c in candidates:
        if c["no"] == max_no and not c["configured"]:
            continue
        enabled.add(c["acct"])
    return enabled


# ---------------------------------------------------------------- 咖啡检测（体力检查附属）

COFFEE_CACHE = "coffee_check.json"   # 咖啡检测结果缓存文件名（落在 report 目录）

def coffee_context(cfg):
    """取咖啡检测所需的解释器与脚本，跨机自动发现 OneDragon。"""
    script = BASE_DIR / "tools" / "coffee_check.py"
    if not script.is_file():
        raise ValueError(f"咖啡检测脚本不存在：{script}")
    python_exe, od_root = resolve_check_python(cfg)
    onedragon = str(od_root) if od_root else ""
    if not onedragon:
        roots = find_onedragon_roots(cfg)
        if roots:
            onedragon = str(roots[0])
    return python_exe, script, onedragon


def run_coffee_check(cfg, folder, report_dir=None):
    """对截图目录做咖啡检测（OCR 日常面板任务卡片区）。

    返回按账号聚合的结果 dict；失败时返回 {"ok": False, "error": ...}，不抛异常，
    以免拖垮主检查。若 report_dir 可写则缓存结果供「读报告」时复用。
    """
    try:
        python_exe, script, onedragon = coffee_context(cfg)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    with tempfile.TemporaryDirectory(prefix="am_coffee_") as tmp:
        out = Path(tmp) / COFFEE_CACHE
        cmd = [str(python_exe), str(script), str(folder), "--json", str(out)]
        if onedragon:
            cmd += ["--onedragon", onedragon]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "咖啡检测超时（超过 10 分钟）"}
        except Exception as exc:
            return {"ok": False, "error": f"咖啡检测启动失败：{exc}"}
        if not out.is_file():
            msg = (proc.stdout or "") + (proc.stderr or "")
            return {"ok": False, "error": f"咖啡检测未生成结果：{msg[-300:]}"}
        try:
            result = json.loads(out.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            return {"ok": False, "error": f"咖啡检测结果解析失败：{exc}"}

    result["ok"] = bool(result.get("ok"))
    # 缓存到 report 目录，读已保存报告时无需重跑 OCR
    if report_dir:
        try:
            Path(report_dir).mkdir(parents=True, exist_ok=True)
            (Path(report_dir) / COFFEE_CACHE).write_text(
                json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    return result


def load_coffee_cache(report_dir):
    """读取已缓存的咖啡检测结果；不存在或损坏返回 None。"""
    if not report_dir:
        return None
    path = Path(report_dir) / COFFEE_CACHE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if data.get("ok") else None
    except Exception:
        return None


def merge_coffee(accounts, coffee, source):
    """把日常面板检测结果（咖啡 + 日常领取）合并进账号聚合结果。

    - 没喝咖啡（no_coffee_accounts）：标注 coffee='未喝咖啡'，计入待处理。
    - 日常未领取（unclaimed_accounts）：标注 claim='未领取'，计入待处理。
      这与体力数值无关——即使体力打完，只要没领日常也要检出。
    - 两项都异常：结论显示「日常未完成」，备注列全，各自计数都 +1。
    - 有 dality 截图且正常：coffee='已喝' / claim='已领取'（供明细展示）。
    - 无 dality 截图或检测失败：不打标，保持原判定。
    """
    empty = {"accounts": accounts, "no_coffee_count": 0, "unclaimed_count": 0,
             "error": (coffee or {}).get("error", "")}
    if not coffee or not coffee.get("ok"):
        return empty
    no_coffee = set(coffee.get("no_coffee_accounts") or [])
    unclaimed = set(coffee.get("unclaimed_accounts") or [])
    acc_map = coffee.get("accounts") or {}
    for a in accounts:
        acct = str(a.get("account", "")).strip().zfill(2)
        info = acc_map.get(acct, {})
        miss_coffee = acct in no_coffee
        miss_claim = acct in unclaimed
        if not (miss_coffee or miss_claim) and acct not in acc_map:
            continue  # 无 dality 截图，保持原判定

        issues = []
        if miss_coffee:
            a["coffee"] = "未喝咖啡"
            a["coffeeText"] = info.get("text", "")
            issues.append("未喝咖啡（日常面板出现品尝咖啡提示）")
        else:
            a["coffee"] = "已喝"
        if miss_claim:
            a["claim"] = "未领取"
            a["claimRed"] = info.get("red", 0)
            issues.append("日常奖励未领取（活跃度节点有红色感叹号）")
        else:
            a["claim"] = "已领取"

        if issues:
            a["note"] = (a.get("note", "") + "；" if a.get("note") else "") + "；".join(issues)
            # 体力正常但日常没做完也要标为待处理
            if a.get("conclusion") in ("正常", "达标", "OK"):
                a["conclusion"] = "日常未完成" if (miss_coffee and miss_claim) else \
                                  ("未喝咖啡" if miss_coffee else "日常未领取")
            a["source"] = source
    return {"accounts": accounts, "no_coffee_count": len(no_coffee),
            "unclaimed_count": len(unclaimed), "error": ""}


def build_check_result(tool, tool_id, target, rows, summary_lines, source,
                       report_dir="", enabled_accounts=None, coffee=None,
                       threshold=DEFAULT_STAMINA_THRESHOLD):
    """把逐张 CSV 记录聚合为页面展示结果（口径与脚本 account_finals 一致）。"""
    # 按账号聚合，口径与脚本 account_finals 一致：
    # 取「最后一次能识别出数字的截图」，无体力/进度显示的截图跳过。
    value_key = "当前体力" if tool_id == "stamina" else "当前积分"
    by_account = {}       # acct -> 有效结论（数值非空）
    latest_any = {}       # acct -> 任意最后一张（用于备注）
    all_by_account = {}   # acct -> 全部行
    for r in rows:
        acct = (r.get("账号") or "").strip()
        if not acct:
            continue
        stamp = (r.get("时间") or "").strip()
        entry = {
            "account": acct,
            "time": stamp,
            "screen": (r.get("界面") or "").strip(),
            "value": (r.get("识别结果") or "").strip(),
            "conclusion": (r.get("结论") or "").strip(),
            "stamina": (r.get(value_key) or "").strip(),
            "note": (r.get("备注") or "").strip(),
            "file": (r.get("文件") or "").strip(),
        }
        all_by_account.setdefault(acct, []).append(entry)
        old_any = latest_any.get(acct)
        if old_any is None or stamp > old_any["time"]:
            latest_any[acct] = entry
        if (r.get(value_key) or "").strip():
            old = by_account.get(acct)
            if old is None or stamp > old["time"]:
                by_account[acct] = entry

    def _shots_of(acct):
        return [{"time": e["time"], "screen": e["screen"], "value": e["value"],
                 "conclusion": e["conclusion"], "file": e["file"]}
                for e in all_by_account.get(acct, [])]

    def _rejudge(entry):
        """按当前阈值重判单条体力结论；无体力数字的行保持脚本原结论。"""
        raw = str(entry.get("stamina", "")).strip()
        if not raw.isdigit():
            return entry
        entry["conclusion"] = "异常" if int(raw) >= threshold else "正常"
        return entry

    accounts = []
    for acct, final in sorted(by_account.items(), key=lambda kv: kv[0].zfill(4)):
        final = dict(final)
        final["shots"] = [_rejudge(dict(s)) for s in _shots_of(acct)]
        if tool_id == "stamina":
            _rejudge(final)
        last_any = latest_any.get(acct)
        if last_any and last_any is not final:
            final["note"] = (final["note"] + "；" if final["note"] else "") + \
                f"最后一张({last_any['time'][11:]})无数字，按 {final['time'][11:]} 判定"
        accounts.append(final)
    # 全都没有识别出数字的账号：标为无法判定
    for acct in sorted(all_by_account):
        if acct in by_account:
            continue
        last_any = latest_any[acct]
        accounts.append({
            "account": acct, "time": last_any["time"], "screen": last_any["screen"],
            "value": "", "conclusion": "无法判定", "note": "该账号所有截图均未识别出数字",
            "file": last_any["file"], "shots": _shots_of(acct),
        })
    accounts.sort(key=lambda x: x["account"].zfill(4))

    # 参与运行但没有截图的账号：也要列为待处理，避免只看「有图的账号」而漏掉
    present = {str(a["account"]).strip().zfill(2) for a in accounts}
    missing = []
    for acct in sorted(enabled_accounts or set()):
        if acct in present:
            continue
        missing.append({
            "account": acct, "time": "", "screen": "", "value": "",
            "conclusion": "未截图",
            "note": "该账号参与运行，但本次检查目录中没有找到它的截图",
            "file": "", "shots": [], "no_shot": True,
        })
    if missing:
        accounts.extend(missing)
        accounts.sort(key=lambda x: x["account"].zfill(4))

    # 合并日常面板检测结果（仅体力检查传入；没喝咖啡/未领取日常的账号标为待处理）
    coffee_info = {"no_coffee_count": 0, "unclaimed_count": 0, "error": ""}
    if tool_id == "stamina" and coffee:
        coffee_info = merge_coffee(accounts, coffee, source)

    bad = [a for a in accounts if a["conclusion"] not in ("正常", "达标", "OK")]

    return {
        "ok": True,
        "tool": tool_id,
        "name": tool.get("name", tool_id),
        "folder": str(target),
        "source": source,                  # fresh=本次检查，report=读取已保存报告
        "threshold": threshold,
        "reportDir": str(report_dir or ""),
        "total_images": len(rows),
        "total_accounts": len(accounts),
        "bad_count": len(bad),
        "bad": bad,
        "accounts": accounts,
        "missing_count": len(missing),
        "no_coffee_count": coffee_info.get("no_coffee_count", 0),
        "unclaimed_count": coffee_info.get("unclaimed_count", 0),
        "coffee_error": coffee_info.get("error", ""),
        "summary": summary_lines,
    }


def read_check_report(cfg, tool_id, folder, threshold=DEFAULT_STAMINA_THRESHOLD):
    """读取 <截图目录>\\report 下已保存的 CSV 报告，不重新跑检查。"""
    tool, _, _, target = _tool_context(cfg, tool_id, folder)
    csv_path = target / "report" / tool.get("csv_name", "")
    if not csv_path.is_file():
        raise ValueError("该目录还没有已保存的检查报告，请点击「开始检查」生成")
    rows = _read_csv_rows(csv_path)
    report_dir = csv_path.parent
    text_path = report_dir / "检查结果.txt"
    summary = _check_summary(text_path.read_text(encoding="utf-8-sig", errors="replace")) \
        if text_path.is_file() else []
    # 体力检查：读缓存的咖啡检测结果（若该报告生成时未做咖啡检测则为 None）
    coffee = load_coffee_cache(report_dir) if tool_id == "stamina" else None
    result = build_check_result(tool, tool_id, target, rows, summary,
                                "report", report_dir,
                                enabled_accounts=enabled_accounts_for_tool(cfg, tool_id),
                                coffee=coffee, threshold=threshold)
    result["reportTime"] = datetime.fromtimestamp(csv_path.stat().st_mtime) \
        .strftime("%Y-%m-%d %H:%M:%S")
    return result


def run_check_tool(cfg, tool_id, folder, threshold=DEFAULT_STAMINA_THRESHOLD):
    """重新检查并把报告写入 <截图目录>\\report，返回聚合结果。"""
    tool, python_exe, script, target = _tool_context(cfg, tool_id, folder)

    # 报告默认落进截图目录的 report 子目录；不可写时退回临时目录
    report_dir = target / "report"
    temp_dir = None
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        if not os.access(report_dir, os.W_OK):
            raise OSError("目录不可写")
        out = report_dir
    except OSError:
        temp_dir = tempfile.TemporaryDirectory(prefix="am_check_")
        out = Path(temp_dir.name)

    try:
        # 只写 CSV 到 report 目录，避免额外生成大量标框图
        csv_path = out / tool.get("csv_name", "")
        cmd = [str(python_exe), str(script), str(target), "--csv", str(csv_path), "--quiet"]
        if tool_id == "stamina":
            cmd += ["--threshold", str(threshold)]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=600, cwd=str(script.parent),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("检查超时（超过 10 分钟）")
        except Exception as exc:
            raise ValueError(f"检查脚本启动失败: {exc}")

        if not csv_path.is_file():
            msg = (proc.stdout or "") + (proc.stderr or "")
            raise ValueError(f"检查脚本未生成报告: {msg[-300:]}")
        rows = _read_csv_rows(csv_path)
        summary = _check_summary(proc.stdout)
    finally:
        if temp_dir:
            temp_dir.cleanup()

    # 体力检查：额外跑一次咖啡检测（dality 截图 OCR），失败不影响主检查
    coffee = None
    if tool_id == "stamina":
        coffee = run_coffee_check(cfg, target, report_dir=None if temp_dir else out)

    result = build_check_result(tool, tool_id, target, rows, summary,
                                "fresh", "" if temp_dir else out,
                                enabled_accounts=enabled_accounts_for_tool(cfg, tool_id),
                                coffee=coffee, threshold=threshold)
    result["reportTime"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if temp_dir:
        result["warning"] = "截图目录的 report 不可写，本次结果未保存"
    else:
        # 同时落一份可读清单，下次选中目录时可直接展示
        lines = [f"需要处理的账号（{result['bad_count']} 个）"]
        for a in result["bad"]:
            lines.append(f"账号 {a['account']}：{a['value'] or '无法判定'} · {a['conclusion']} · {a['file']}")
        lines += ["", "检查结果汇总", *result["summary"]]
        (out / "检查结果.txt").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return result


def check_image(cfg, folder, relative):
    """读取检查工具报告里引用的截图，限制在本次检查目录内。"""
    base = Path(folder or "").resolve()
    rel = str(relative or "").strip()
    if not base.is_dir():
        raise ValueError(f"截图目录不存在：{base}")
    if not rel:
        raise ValueError("未提供截图文件名")
    candidate = Path(rel)
    candidate = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
    if candidate != base and base not in candidate.parents:
        raise ValueError("截图路径不在本次检查目录内")
    if not candidate.is_file():
        raise ValueError(f"截图不存在：{candidate.name}")
    return candidate



# ---------------------------------------------------------------- 体力计划下拉选项

DEFAULT_COMPENDIUM = Path(r"C:\hero\OneDragon\ZZZ-OD\assets\game_data\compendium_data.yml")


def load_compendium_options(cfg):
    """从 compendium_data.yml 生成级联下拉选项。"""
    yaml_path = Path(cfg.get("compendium", {}).get("yaml") or DEFAULT_COMPENDIUM)
    if not yaml_path.is_file():
        raise ValueError(f"训练资料数据不存在：{yaml_path}")
    python_exe = Path(cfg.get("check_tools", {}).get("python", ""))
    script = BASE_DIR / "tools" / "read_compendium.py"
    if not python_exe.is_file():
        raise ValueError(f"解析用 Python 不存在：{python_exe}")
    if not script.is_file():
        raise ValueError(f"选项脚本不存在：{script}")
    with tempfile.TemporaryDirectory(prefix="am_compendium_") as tmp:
        out = Path(tmp) / "options.json"
        try:
            proc = subprocess.run(
                [str(python_exe), str(script), "--yaml", str(yaml_path), "--json", str(out)],
                capture_output=True, text=True, timeout=60,
            )
        except Exception as exc:
            raise ValueError(f"读取训练资料失败：{exc}")
        if not out.is_file():
            raise ValueError((proc.stderr or proc.stdout or "读取失败")[-300:])
        return json.loads(out.read_text(encoding="utf-8"))



# ---------------------------------------------------------------- 城募赠礼检测

def city_gift_context(cfg, folder=""):
    """取城募检测的 Python / 脚本 / 截图目录。"""
    python_exe = Path(cfg.get("check_tools", {}).get("python", ""))
    tool_cfg = cfg.get("city_gift", {})
    default_script = BASE_DIR / "tools" / "city_gift_check.py"
    script = Path(tool_cfg.get("script") or default_script)
    target = Path(folder or tool_cfg.get("default_dir", ""))
    if not python_exe.is_file():
        raise ValueError(f"检测用 Python 不存在: {python_exe}")
    if not script.is_file():
        raise ValueError(f"检测脚本不存在: {script}")
    if not target.is_dir():
        raise ValueError(f"截图目录不存在: {target}")
    return python_exe, script, target, tool_cfg


def run_city_gift_check(cfg, folder=""):
    """扫描截图，识别城募赠礼页签上的红色可领取标记。"""
    python_exe, script, target, _ = city_gift_context(cfg, folder)
    with tempfile.TemporaryDirectory(prefix="am_city_") as tmp:
        out = Path(tmp) / "result.json"
        cmd = [str(python_exe), str(script), str(target), "--json", str(out)]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=600, cwd=str(script.parent),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("检测超时（超过 10 分钟）")
        except Exception as exc:
            raise ValueError(f"检测脚本启动失败: {exc}")
        if not out.is_file():
            msg = (proc.stdout or "") + (proc.stderr or "")
            raise ValueError(f"检测脚本未生成结果: {msg[-300:]}")
        try:
            result = json.loads(out.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            raise ValueError(f"检测结果解析失败: {exc}")
    result["ok"] = True
    result["source"] = "fresh"
    return result


