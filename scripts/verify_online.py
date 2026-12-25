"""线上只读验收；凭据来自 --home/config.json，输出仅含脱敏摘要。"""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bumo import __version__, config
from bumo import client as client_mod

ALLOWED = {"app/lisshtcool", "login/appLoginHGD", "run/getHomeRunInfo",
           "run/myInfoCrsRunInfo", "run/crsReocordInfoList"}


def summarize(value):
    if isinstance(value, dict):
        return {"type": "dict", "keys": sorted(value),
                "list_counts": {k: len(v) for k, v in value.items() if isinstance(v, list)}}
    return {"type": type(value).__name__, "count": len(value) if isinstance(value, list) else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    cfg = config.load(str(Path(args.home) / "config.json"))
    if not (cfg.get("user") and cfg.get("password")):
        raise SystemExit("缺少本地账号配置")
    original_post = client_mod._post
    report = {"client_version": __version__, "mode": "online-read-only", "requests": [], "checks": {}}

    def guarded_post(url, data, headers, timeout):
        endpoint = next((p for p in ALLOWED if urlsplit(url).path.endswith("/" + p)), None)
        if endpoint is None:
            raise RuntimeError("线上验收禁止此接口")
        report["requests"].append(endpoint)
        status, text = original_post(url, data, headers, timeout)
        if endpoint == "login/appLoginHGD":
            try:
                body = json.loads(text)
                value = body.get("data") if isinstance(body, dict) else None
                report["login_response_schema"] = {
                    "http_status": status, "response": summarize(body), "data": summarize(value),
                    "business_code": body.get("code") if isinstance(body, dict) else None,
                    "message": body.get("msg") if isinstance(body, dict) else None,
                }
            except ValueError:
                report["login_response_schema"] = {"http_status": status, "format": "non-json"}
        return status, text

    client_mod._post = guarded_post
    client = client_mod.ApiClient(base_url=cfg["base_url"], device_id=cfg["device_id"],
                                  device_name=cfg["device_name"], app_version=cfg["app_version"],
                                  sys_version=cfg["sys_edition"], timeout=20)
    stage = "school"
    try:
        schools = client.school_list()
        school = client.select_school(schools, str(cfg.get("school_id") or ""), cfg.get("school_name") or "")
        report["checks"][stage] = {"ok": True, "catalog_count": len(schools),
                                    "school_name": school.get("schoolName") or school.get("title"),
                                    "school_id": client.school_id, "base_url": client.base_url}
        cfg["school_id"] = client.school_id
        config.save(str(Path(args.home) / "config.json"), cfg)
        stage = "login"
        client.login(cfg["user"], cfg["password"], client.school_id, cfg["login_type"])
        report["checks"][stage] = {"ok": True, "base_url": client.base_url}
        for name, method in (("task", client.running_task), ("today", client.today_data), ("records", client.record_list)):
            stage = name
            try:
                report["checks"][stage] = {"ok": True, **summarize(method())}
            except Exception as exc:
                report["checks"][stage] = {"ok": False, "error_type": type(exc).__name__,
                                           "code": getattr(exc, "code", None)}
    except Exception as exc:
        report["checks"][stage] = {"ok": False, "error_type": type(exc).__name__,
                                   "code": getattr(exc, "code", None)}
    finally:
        client_mod._post = original_post
    report["passed"] = all(report["checks"].get(k, {}).get("ok") for k in ("school", "login", "task", "today", "records"))
    output = Path(args.report)
    output.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    for secret in (cfg.get("password"), client.token):
        if secret:
            text = text.replace(secret, "[redacted]")
    output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
