"""HTTP 层：路由分发与静态文件服务。"""
import json
import mimetypes
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from core import (STATIC_DIR, FIELD_DEFS, FIELD_KEYS, BOOL_KEYS, SECRET_KEYS,
                  INSTANCE_RE, load_config, app_context, set_app_root,
                  normalize_account_values,
                  instance_path, read_flat_yaml, write_flat_yaml,
                  read_top_int_list, write_top_int_list, write_top_bools,
                  set_instance_active, set_instance_active_in_od)
from accounts import (list_instances, collect_instance, create_instance,
                      load_card_expire, scan_card_expire, clear_card_expire,
                      scan_uid, clear_uid_record,
                      build_sync_plan, execute_sync, apply_sync_app_list,
                      resolve_sync_template)
from features import feature_config, parse_yaml_list, write_yaml_list
from checks import (run_check_tool, read_check_report, check_image, normalize_threshold,
                    load_compendium_options, run_city_gift_check, city_gift_context)
from folders import pick_folder, browse_folders
from run_accounts import build_run_plan, run_accounts
from templates import list_templates, save_template, apply_template

# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "LocalAccountManager/1.0"

    def log_message(self, fmt, *args):
        print(f"[{datetime.now():%H:%M:%S}] {self.address_string()} {fmt % args}")

    def _send(self, status, body, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _authorized(self, cfg):
        return self.headers.get("X-Token") == cfg["token"]

    def do_GET(self):
        cfg = self.server.cfg
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        params = parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("__TOKEN__", cfg["token"])
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/bootstrap":
                self._json({
                    "apps": [{"id": a["id"], "name": a["name"], "desc": a["desc"],
                              "root": str(a["root_path"])} for a in cfg["apps"]],
                    "fields": FIELD_DEFS,
                })
            elif path == "/api/card-expire/list":
                self._json({"ok": True, "records": load_card_expire()})
            elif path == "/api/templates":
                self._json(list_templates(cfg))
            elif path == "/api/compendium/options":
                self._json({"ok": True, **load_compendium_options(cfg)})
            elif path == "/api/instances":
                app = app_context(cfg, params.get("app", [None])[0])
                self._json({"app": app["id"], "root": str(app["root_path"]),
                            "instances": list_instances(app)})
            elif path.startswith("/api/features/"):
                # /api/features/{app}/{id}
                parts = path.strip("/").split("/")
                if len(parts) != 4:
                    self._json({"error": "路径格式错误"}, 400)
                    return
                app = app_context(cfg, parts[2])
                self._json(feature_config(app, parts[3]))
            elif path.startswith("/api/instance/"):
                parts = path.strip("/").split("/")
                # /api/instance/{app}/{id}
                if len(parts) != 4:
                    self._json({"error": "路径格式错误"}, 400)
                    return
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                self._json(collect_instance(app, instance_path(app, instance_id), detail=True))
            elif path.startswith("/static/"):
                name = path[len("/static/"):]
                target = (STATIC_DIR / name).resolve()
                if STATIC_DIR.resolve() not in target.parents or not target.is_file():
                    self._json({"error": "文件不存在"}, 404)
                else:
                    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    self._send(200, target.read_bytes(), f"{mime}; charset=utf-8")
            else:
                self._json({"error": "未找到接口"}, 404)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:
            self._json({"error": str(exc)}, 500)

    def do_POST(self):
        cfg = self.server.cfg
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not self._authorized(cfg):
            self._json({"error": "令牌校验失败，请刷新页面重试"}, 403)
            return
        try:
            data = self._body()
            parts = path.strip("/").split("/")
            if path == "/api/check":
                tool_id = data.get("tool", "")
                tools = cfg.get("check_tools", {})
                tool = tools.get(tool_id, {})
                folder = data.get("folder") or tool.get("default_dir", "")
                self._json(run_check_tool(cfg, tool_id, folder,
                                          normalize_threshold(data.get("threshold"))))
            elif path == "/api/apps/root":
                self._json(set_app_root(cfg, data.get("app", ""), data.get("root", "")))
            elif path == "/api/templates/save":
                save_template(data.get("id", ""), data.get("content"))
                self._json({"ok": True, "id": data.get("id")})
            elif path == "/api/templates/apply":
                self._json(apply_template(cfg, data.get("id", ""),
                                          data.get("configRoot", ""),
                                          data.get("accounts", "")))
            elif path == "/api/city-gift/defaults":
                _, _, _, tool_cfg = city_gift_context(cfg)
                self._json({"ok": True, "folder": tool_cfg.get("default_dir", "")})
            elif path == "/api/city-gift/scan":
                self._json(run_city_gift_check(cfg, data.get("folder", "")))
            elif path == "/api/check/report":
                # 直接读取目录下 report 里已保存的检查结果
                self._json(read_check_report(cfg, data.get("tool", ""), data.get("folder", ""),
                                             normalize_threshold(data.get("threshold"))))
            elif path == "/api/check/image":
                # 返回检查报告对应的本地截图，供页面显示缩略图 / 打开原图
                shot = check_image(cfg, data.get("folder", ""), data.get("file", ""))
                mime = mimetypes.guess_type(shot.name)[0] or "image/png"
                self._send(200, shot.read_bytes(), mime)
            elif path == "/api/check/defaults":
                tools = cfg.get("check_tools", {})
                result = {}
                for key, tool in tools.items():
                    if isinstance(tool, dict) and "script" in tool:
                        result[key] = {"name": tool.get("name", key),
                                       "folder": tool.get("default_dir", ""),
                                       "app": tool.get("app", "")}
                self._json({"ok": True, "tools": result})
            elif path == "/api/run-accounts/plan":
                # 只预览：把输入的账号名转成 idx 并检查启动器，不真正启动
                self._json(build_run_plan(cfg, data.get("app", ""), data.get("names", "")))
            elif path == "/api/run-accounts":
                # 真正启动 OneDragon-Launcher.exe --onedragon -i <idx 列表>
                self._json(run_accounts(cfg, data.get("app", ""), data.get("names", "")))
            elif path == "/api/folder/pick":
                # 系统原生「浏览文件夹」窗口
                available, picked, error = pick_folder(cfg, data.get("initial", ""))
                self._json({"ok": available, "path": picked, "error": error})
            elif path == "/api/folder/browse":
                # 网页版目录浏览（原生弹窗不可用时的降级方案）
                self._json({"ok": True, **browse_folders(data.get("path", ""))})
            elif path == "/api/accounts/reveal":
                # 返回该应用所有实例的明文账号密码（供全局显示开关使用）
                app = app_context(cfg, data.get("app"))
                root = app["root_path"]
                accounts = {}
                if root.is_dir():
                    for folder in root.iterdir():
                        if not folder.is_dir() or not INSTANCE_RE.fullmatch(folder.name):
                            continue
                        acc = read_flat_yaml(folder / "game_account.yml")
                        accounts[folder.name] = {
                            "account": acc.get("account", ""),
                            "password": acc.get("password", ""),
                        }
                self._json({"ok": True, "app": app["id"], "accounts": accounts})
            elif path == "/api/instances":
                app = app_context(cfg, data.get("app"))
                new_id = create_instance(app)
                self._json({"ok": True, "id": new_id, "app": app["id"],
                            "instance": collect_instance(app, instance_path(app, new_id), detail=True)})
            elif path in ("/api/sync", "/api/sync/apply"):
                src = app_context(cfg, data.get("from"))
                dst = app_context(cfg, data.get("to"))
                if src["id"] == dst["id"]:
                    self._json({"error": "源和目标不能是同一个应用"}, 400)
                    return
                plan = build_sync_plan(src, dst, cfg)
                template_id = resolve_sync_template(cfg, dst["id"])
                if path == "/api/sync":
                    self._json({"ok": True, "from": src["id"], "to": dst["id"],
                                "fromName": src["name"], "toName": dst["name"],
                                "template": template_id, "plan": plan})
                else:
                    selected = data.get("ids")
                    if selected is not None:
                        if not isinstance(selected, list):
                            self._json({"error": "ids 必须是列表"}, 400)
                            return
                        selected = {str(x) for x in selected}
                    applied = execute_sync(src, dst, plan, selected)
                    app_list_result = apply_sync_app_list(dst, plan, selected, cfg)
                    self._json({"ok": True, "from": src["id"], "to": dst["id"],
                                "applied": applied,
                                "template": app_list_result["template"],
                                "appListApplied": app_list_result["applied"]})
            elif len(parts) == 5 and parts[:2] == ["api", "instance"] and parts[4] == "reveal":
                # /api/instance/{app}/{id}/reveal
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                folder = instance_path(app, instance_id)
                value = read_flat_yaml(folder / "game_account.yml").get("password", "")
                self._json({"ok": True, "password": value})
            elif len(parts) == 5 and parts[:2] == ["api", "instance"] and parts[4] == "active":
                # /api/instance/{app}/{id}/active  切换当前执行账号（active，单选语义）
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                active = bool(data.get("active"))
                set_instance_active(app, instance_id, active)
                self._json({"ok": True, "id": instance_id, "active": active})
            elif len(parts) == 5 and parts[:2] == ["api", "instance"] and parts[4] == "active-in-od":
                # /api/instance/{app}/{id}/active-in-od  切换启用状态（active_in_od）
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                enabled = bool(data.get("enabled"))
                set_instance_active_in_od(app, instance_id, enabled)
                self._json({"ok": True, "id": instance_id, "activeInOd": enabled})
            elif len(parts) == 4 and parts[:2] == ["api", "features"]:
                # /api/features/{app}/{id}  保存功能配置
                app = app_context(cfg, parts[2])
                folder = instance_path(app, parts[3])
                section, value = data.get("section"), data.get("value")
                if section == "apps":
                    _, lines = parse_yaml_list(folder / "one_dragon" / "_group.yml", "app_list")
                    items = [{"app_id": x["id"], "enabled": bool(x["enabled"])} for x in value]
                    write_yaml_list(folder / "one_dragon" / "_group.yml", "app_list", items,
                                    field_order=["app_id", "enabled"])
                elif section == "plans":
                    items = value
                    charge_path = folder / "one_dragon" / "charge_plan.yml"
                    write_yaml_list(charge_path, "plan_list", items,
                                    field_order=["tab_name", "category_name", "mission_type_name",
                                                 "mission_name", "level", "auto_battle_config",
                                                 "run_times", "plan_times", "card_num",
                                                 "predefined_team_idx", "notorious_hunt_buff_num",
                                                 "plan_id"])
                    opts = data.get("options") or {}
                    if opts:
                        write_top_bools(charge_path, {
                            "loop": bool(opts.get("loop", True)),
                            "skip_plan": bool(opts.get("skipPlan", False)),
                        })
                elif section == "notorious":
                    items = value
                    write_yaml_list(folder / "one_dragon" / "notorious_hunt.yml", "plan_list", items,
                                    field_order=["tab_name", "category_name", "mission_type_name",
                                                 "mission_name", "level", "auto_battle_config",
                                                 "run_times", "plan_times", "predefined_team_idx",
                                                 "notorious_hunt_buff_num", "plan_id"])
                elif section == "roomTeams":
                    rooms = [int(i) for i in value][:3]
                    while len(rooms) < 3:
                        rooms.append(-1)
                    # 有的实例（如刚同步账密的号）还没有 one_dragon 目录，先建好再写；
                    # 网站这里只写 room_team_idx_list，软件运行时会自行载入预备阵容。
                    shiyu_path = folder / "one_dragon" / "shiyu_defense.yml"
                    shiyu_path.parent.mkdir(parents=True, exist_ok=True)
                    write_top_int_list(shiyu_path, "room_team_idx_list", rooms)
                elif section == "teams":
                    write_yaml_list(folder / "team.yml", "team_list", value,
                                    field_order=["name", "auto_battle", "agent_id_list"])
                else:
                    self._json({"error": "未知配置类型"}, 400)
                    return
                self._json({"ok": True, "section": section,
                            "config": feature_config(app, parts[3])})
            elif len(parts) == 5 and parts[:2] == ["api", "instance"] and parts[4] == "card-expire":
                # /api/instance/{app}/{id}/card-expire  截屏识别 / 清空小月卡
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                instance_path(app, instance_id)  # 校验实例存在
                if data.get("action") == "clear":
                    removed = clear_card_expire(app["id"], instance_id)
                    self._json({"ok": True, "removed": removed})
                else:
                    try:
                        info, detail = scan_card_expire(cfg, app["id"], instance_id)
                        self._json({"ok": True, "cardExpire": info,
                                    "days": detail["days"], "text": detail.get("text", ""),
                                    "image": info.get("image", "")})
                    except ValueError as exc:
                        self._json({"error": str(exc)}, 400)
            elif len(parts) == 5 and parts[:2] == ["api", "instance"] and parts[4] == "uid":
                # /api/instance/{app}/{id}/uid  截屏识别右下角 UID 并写回 UID账号字段
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                instance_path(app, instance_id)  # 校验实例存在
                if data.get("action") == "clear":
                    removed = clear_uid_record(app["id"], instance_id)
                    self._json({"ok": True, "removed": removed})
                else:
                    try:
                        info = scan_uid(cfg, app["id"], instance_id)
                        self._json({"ok": True, "uid": info["uid"],
                                    "previous": info["previous"], "uidInfo": info["uidInfo"],
                                    "image": info["image"], "text": info["text"]})
                    except ValueError as exc:
                        self._json({"error": str(exc)}, 400)
            elif len(parts) == 4 and parts[:2] == ["api", "instance"]:
                # /api/instance/{app}/{id}
                app = app_context(cfg, parts[2])
                instance_id = parts[3]
                folder = instance_path(app, instance_id)
                updates = data.get("fields", {})
                unknown = set(updates) - FIELD_KEYS
                if unknown:
                    self._json({"error": f"未知字段: {', '.join(sorted(unknown))}"}, 400)
                    return
                clean = {}
                for key, value in updates.items():
                    if key in BOOL_KEYS:
                        clean[key] = bool(value)
                    elif key in SECRET_KEYS and (value is None or value == ""):
                        continue  # 密码留空 = 保持不变
                    else:
                        clean[key] = "" if value is None else str(value)
                if clean:
                    write_flat_yaml(folder / "game_account.yml",
                                    normalize_account_values(clean))
                self._json({"ok": True,
                            "instance": collect_instance(app, folder, detail=True)})
            else:
                self._json({"error": "未找到接口"}, 404)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:
            self._json({"error": str(exc)}, 500)


def main():
    cfg = load_config()
    server = ThreadingHTTPServer(("127.0.0.1", cfg["port"]), Handler)
    server.cfg = cfg
    print(f"[ready] 账号管理已启动: http://127.0.0.1:{cfg['port']}")
    for app in cfg["apps"]:
        mark = "ok" if app["root_path"].is_dir() else "MISSING"
        print(f"[app  ] {app['name']:<8} [{app['id']}] {app['root_path']} ({mark})")
    print("[stop ] 按 Ctrl+C 退出")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[stop] 服务已关闭")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
