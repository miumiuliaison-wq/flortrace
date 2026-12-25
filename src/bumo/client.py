# -*- coding: utf-8 -*-
"""业务客户端。

对外只暴露若干语义化方法（登录、取任务、开跑、传点、结束），
信封与签名细节封装在 :mod:`bumo.crypto`。
"""
from __future__ import annotations

import json
import os
import gzip
import ssl
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit
from typing import Any, Dict, Optional

from . import crypto

DEFAULT_BASE_URL = "https://sports.aiyyd.com:9011/api/"
SCHOOL_LIST_PATH = "app/lisshtcool"
LOGIN_PATHS = {"100": "login/appLoginHGD", "106": "login/appLoginCHZU"}
CA_BUNDLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor", "cacert.pem")


def _ssl_context() -> ssl.SSLContext:
    """Android 的 OpenSSL 可能没有系统 CA 路径，补充随包 Mozilla 根证书。"""
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=CA_BUNDLE)
    return context


class ApiError(Exception):
    """服务端返回了业务错误（code 非 200）。"""

    def __init__(self, code: Any, message: str, *, kind="business", http_status=None, path="", destination=""):
        super().__init__("code=%s msg=%s" % (code, message))
        self.code = code
        self.message = message
        self.kind, self.http_status, self.path, self.destination = kind, http_status, path, destination


def normalize_base(url):
    try:
        value = str(url).strip()
        if any(c.isspace() for c in value):
            raise ValueError()
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError()
        parts.port
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/", "", ""))
    except ValueError:
        raise ApiError("BAD_URL", "服务地址无效，请检查接口配置", kind="configuration") from None


def safe_origin(url):
    try:
        p = urlsplit(str(url))
        if p.scheme not in ("http", "https") or not p.hostname:
            return "invalid"
        return "%s://%s%s" % (p.scheme, p.hostname, (":" + str(p.port)) if p.port else "")
    except ValueError:
        return "invalid"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ApiError(code, "服务地址发生重定向，请检查服务地址；未转发登录信息",
                       kind="redirect", http_status=code, destination=safe_origin(newurl))


def _post(url: str, data: bytes, headers: Dict[str, str], timeout: int) -> tuple:
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        context = _ssl_context() if url.lower().startswith("https://") else None
        handlers = [NoRedirect()]
        if context is not None:
            handlers.append(urllib.request.HTTPSHandler(context=context))
        with urllib.request.build_opener(*handlers).open(request, timeout=timeout) as response:
            return response.getcode(), response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:  # pragma: no cover - 读失败也要给出状态码
            pass
        return exc.code, body


class ApiClient:
    """一个账号 + 一台设备对应一个实例。"""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, token: str = "",
                 device_id: str = "0123456789abcdef", device_name: str = "Xiaomi(MI 9)",
                 school_id: Optional[str] = None, timeout: int = 20,
                 app_version: str = crypto.APP_VERSION, sys_version: str = "11", observer=None):
        self.base_url = normalize_base(base_url)
        self.token = token
        self.device_id = device_id
        self.device_name = device_name
        self.school_id = school_id
        self.timeout = timeout
        self.app_version = app_version
        self.sys_version = sys_version
        self.observer = observer

    def _event(self, path, status=None, code=None, kind="", destination=""):
        if self.observer:
            self.observer(self, {"path": path, "server": safe_origin(self.base_url),
                                "http_status": status, "business_code": code,
                                "error_kind": kind, "redirect_to": destination})

    # ---------------------------------------------------------- 底层
    def url_for(self, path: str) -> str:
        return self.base_url + path.lstrip("/")

    def call_raw(self, path: str, payload: Optional[dict] = None) -> dict:
        """发一次请求并返回完整响应 JSON（不校验 code）。"""
        body = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"))
        request_key = None
        if path in crypto.RAW_ENDPOINTS:
            data = body.encode()
        else:
            request_key = os.urandom(16)
            envelope = crypto.wrap_body(body, gzip_first=path in crypto.GZIP_ENDPOINTS, key=request_key)
            data = json.dumps(envelope, separators=(",", ":")).encode()
        headers = crypto.build_headers(self.token, self.device_id, self.device_name,
                                       version=self.app_version, sys_version=self.sys_version)
        if path == SCHOOL_LIST_PATH:
            headers.pop("token", None)
        self._event(path)
        try:
            status, text = _post(self.url_for(path), data, headers, self.timeout)
        except ApiError as exc:
            self._event(path, exc.http_status, exc.code, exc.kind, exc.destination)
            raise
        except (urllib.error.URLError, OSError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            kind = "tls" if isinstance(reason, ssl.SSLError) else "timeout" if isinstance(reason, (TimeoutError, socket.timeout)) else "dns" if isinstance(reason, socket.gaierror) else "network"
            message = {"tls":"证书或 TLS 验证失败", "timeout":"请求超时", "dns":"域名解析失败", "network":"网络连接或请求头失败"}[kind]
            self._event(path, kind=kind)
            raise ApiError("NETWORK", path + " " + message, kind=kind, path=path) from None
        if status != 200:
            self._event(path, status, kind="http")
            if status == 401:
                self.token = ""
            raise ApiError(status, "登录已失效，请重新登录并检查" if status == 401 else "%s HTTP 请求失败" % path,
                           kind="http", http_status=status, path=path)
        try:
            result = json.loads(text)
        except ValueError:
            result = None
        if not isinstance(result, dict) and request_key is not None:
            # 原版拦截器：非明文 JSON 响应用本次请求的 SM4 密钥解密。
            try:
                blob = result if isinstance(result, str) else text.strip()
                decoded = crypto.sm4_decrypt_b64(request_key, blob)
                if path == "run/crsReocordInfo":
                    decoded = gzip.decompress(decoded)
                result = json.loads(decoded)
            except (ValueError, TypeError, IndexError, OSError):
                self._event(path, status, kind="response")
                raise ApiError(status, "响应无法解密或不是有效 JSON", kind="response", http_status=status, path=path) from None
        if not isinstance(result, dict):
            self._event(path, status, kind="response")
            raise ApiError(status, "响应不是 JSON 对象", kind="response", http_status=status, path=path)
        self._event(path, status, result.get("code"), "" if str(result.get("code")) == "200" else "business")
        if str(result.get("code")) == "401":
            self.token = ""
        return result

    def call(self, path: str, payload: Optional[dict] = None) -> Any:
        """发一次请求并返回 data 字段；code 非 200 抛 :class:`ApiError`。"""
        body = self.call_raw(path, payload)
        code = body.get("code")
        if code not in (200, "200"):
            raise ApiError(code, "登录已失效，请重新登录并检查" if str(code) == "401" else body.get("msg") or body.get("message") or "业务请求失败",
                           http_status=200, path=path)
        return body.get("data")

    # ---------------------------------------------------------- 业务
    def school_list(self) -> list:
        """登录前的学校目录：签名明文请求，不带 token。"""
        data = self.call(SCHOOL_LIST_PATH, {})
        if not isinstance(data, list):
            raise ApiError(200, "学校目录结构未识别")
        return data

    def select_school(self, schools: list, school_id: str = "", school_name: str = "") -> dict:
        """精确选校；有歧义或没有匹配时停止，不尝试其他学校的账号。"""
        matches = []
        for school in schools:
            if not isinstance(school, dict):
                continue
            sid = str(school.get("schoolId") or school.get("id") or "")
            name = school.get("schoolName") or school.get("title") or ""
            if school_id and sid != str(school_id):
                continue
            if school_name and name != school_name:
                continue
            if school_id or school_name:
                matches.append(school)
        if len(matches) != 1:
            raise ApiError(200, "学校匹配数量为 %d，请核对学校名称或学校ID" % len(matches))
        school = matches[0]
        self.school_id = str(school.get("schoolId") or school.get("id") or "")
        if not self.school_id:
            raise ApiError(200, "学校目录缺少学校ID")
        if school.get("schoolUrl"):
            self.base_url = normalize_base(school["schoolUrl"])
        return school

    def login(self, user: str, password: str, school_id: Optional[str] = None,
              login_type: str = "1", path: Optional[str] = None) -> dict:
        sid = str(school_id if school_id is not None else (self.school_id or ""))
        path = path or LOGIN_PATHS.get(sid, "login/appLogin")
        data = self.call(path, {
            "userName": user,
            "password": password,
            "schoolId": sid,
            "type": str(login_type),
        })
        if not isinstance(data, dict) or not isinstance(data.get("token"), str) or not data["token"].strip():
            raise ApiError(200, "登录响应缺少有效令牌", kind="response", http_status=200)
        try:
            data["token"].encode("latin-1")
            if any(ord(c) < 32 or ord(c) == 127 for c in data["token"]):
                raise ValueError()
        except (UnicodeEncodeError, ValueError):
            raise ApiError(200, "登录响应令牌格式无效", kind="response", http_status=200) from None
        school = data.get("schoolInfo") or {}
        if isinstance(school, dict):
            returned_id = str(school.get("schoolId") or school.get("id") or sid)
            if returned_id != sid:
                self.token = ""
                raise ApiError("SCHOOL_MISMATCH", "登录返回学校与选择学校不一致，已停止", kind="configuration")
            if school.get("schoolUrl"):
                self.base_url = normalize_base(school["schoolUrl"])
            self.school_id = returned_id
        self.token = data["token"]
        return data

    def running_task(self) -> Any:
        return self.call("run/getHomeRunInfo", {})

    def start_run(self, ra_id: Any, ra_area: Any, ra_type: Any, is_morning: str = "N") -> Any:
        return self.call("run/start", {
            "raId": str(ra_id),
            "raRunArea": str(ra_area),
            "raType": str(ra_type),
            "isMorning": str(is_morning),
        })

    def send_points(self, model: dict) -> Any:
        return self.call("run/splitPointCheating", model)

    def finish_run(self, payload: dict) -> Any:
        return self.call("run/finish", payload)

    def today_data(self) -> Any:
        return self.call("run/myInfoCrsRunInfo", {})

    def record_list(self, **extra) -> Any:
        return self.call("run/crsReocordInfoList", extra or {})
