# -*- coding: utf-8 -*-
"""传输编解码。

请求体统一走一层"信封"：

    {"content": base64(SM4(json)), "cipherKey": base64(SM2(base64(sm4_key)))}

签名规则（三条固定字段按字典序拼，再接密钥做 MD5）：

    md5("platform=android&utc=<秒>&uuid=<大写UUID4>&appsecret=<APP_SECRET>")

密钥与常量见 APP_SECRET / SERVER_PUBLIC_KEY；SM 算法实现来自随包携带的
``vendor/gmssl``（纯 Python，不依赖第三方库）。
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
import os
import time
import uuid as uuidlib
from typing import Dict

# 使用应用自己的命名空间，避免 Android 构建缓存中的同名包抢占导入。
from .vendor.gmssl import sm2 as _sm2
from .vendor.gmssl import sm3 as _sm3
from .vendor.gmssl.sm4 import SM4_DECRYPT, SM4_ENCRYPT, CryptSM4

APP_PACKAGE = "com.yunzhi.tiyu"
APP_VERSION = "3.6.7"

# 应用侧请求密钥
APP_SECRET = os.environ.get("FLORTRACE_APP_SECRET", "")
# 服务端 SM2 公钥（仅用于封装 SM4 会话密钥）
SERVER_PUBLIC_KEY = (
    "BDdKFsuBf51UObke1pEgfER17biBg/5r8slqE4s8oOa8lVesWgIUxsRc+"
    "AmZ72GcuJ56f7avnyJe3CJY4n00LU4="
)

# 不套信封、直接发原始 JSON 的接口
RAW_ENDPOINTS = ("dfs/uploadPub", "app/lisshtcool")
# 先 gzip 再加密的接口（大报文）
GZIP_ENDPOINTS = (
    "run/splitPointCheating",
    "run/splitPointBreakpoint",
    "aiSport/student/taskImgUpload",
)


# ----------------------------------------------------------------- SM4
def sm4_encrypt_b64(key: bytes, plain: bytes) -> str:
    cipher = CryptSM4()
    cipher.set_key(key, SM4_ENCRYPT)
    return base64.b64encode(cipher.crypt_ecb(plain)).decode()


def sm4_decrypt_b64(key: bytes, blob: str) -> bytes:
    cipher = CryptSM4()
    cipher.set_key(key, SM4_DECRYPT)
    return cipher.crypt_ecb(base64.b64decode(blob))


# ----------------------------------------------------------------- SM2
def _kdf(z_hex: str, length: int) -> bytes:
    z = bytes.fromhex(z_hex)
    out = b""
    counter = 1
    while len(out) < length:
        out += bytes.fromhex(_sm3.sm3_hash(list(z + counter.to_bytes(4, "big"))))
        counter += 1
    return out[:length]


def _sm2_encrypt(public_key_hex: str, data: bytes) -> bytes:
    """SM2 加密，输出 04||C1||C3||C2（与常见 Java 实现一致）。"""
    sender = _sm2.CryptSM2(private_key=None, public_key=public_key_hex, mode=1)
    order = int(sender.ecc_table["n"], 16)
    while True:
        k = int.from_bytes(os.urandom(32), "big")
        if k == 0 or k >= order:
            continue
        c1 = sender._kg(k, sender.ecc_table["g"])
        shared = sender._kg(k, public_key_hex)
        if len(c1) < 128 or len(shared) < 128:
            continue
        x2, y2 = shared[:64], shared[64:]
        mask = _kdf(x2 + y2, len(data))
        if int(mask.hex(), 16) == 0:
            continue
        c2 = bytes(a ^ b for a, b in zip(data, mask))
        c3 = bytes.fromhex(_sm3.sm3_hash(list(bytes.fromhex(x2) + data + bytes.fromhex(y2))))
        return bytes.fromhex("04" + c1 + c3.hex() + c2.hex())


def sm2_encrypt_b64(text: str) -> str:
    public_hex = base64.b64decode(SERVER_PUBLIC_KEY).hex()[2:]  # 去掉 04 前缀
    return base64.b64encode(_sm2_encrypt(public_hex, text.encode())).decode()


# ------------------------------------------------------------- 信封/签名
def make_uuid() -> str:
    return str(uuidlib.uuid4()).upper()


def load_app_secret() -> str:
    """Read private deployment configuration without storing it in Git."""
    secret = APP_SECRET or os.environ.get("FLORTRACE_APP_SECRET", "")
    if secret:
        return secret
    configured = os.environ.get("FLORTRACE_PROTOCOL_CONFIG")
    paths = [Path(configured)] if configured else [
        Path(__file__).resolve().parents[2] / "protocol.local.json",
        Path(__file__).resolve().parent / "protocol.local.json",
    ]
    for path in paths:
        try:
            settings = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            raise RuntimeError("无法读取本机协议配置，请检查 protocol.local.json") from None
        secret = settings.get("app_secret") if isinstance(settings, dict) else None
        if isinstance(secret, str) and secret.strip():
            return secret
        raise RuntimeError("本机协议配置缺少 app_secret")
    raise RuntimeError("请先配置 FLORTRACE_APP_SECRET 或本机 protocol.local.json")


def sign(utc: int, uid: str) -> str:
    raw = "platform=android&utc=%d&uuid=%s&appsecret=%s" % (utc, uid, load_app_secret())
    return hashlib.md5(raw.encode()).hexdigest()


def wrap_body(payload_json: str, gzip_first: bool = False, key: bytes = None) -> Dict[str, str]:
    """把业务 JSON 装进信封。"""
    key = key if key is not None else os.urandom(16)
    data = payload_json.encode()
    if gzip_first:
        data = gzip.compress(data)
    return {
        "content": sm4_encrypt_b64(key, data),
        "cipherKey": sm2_encrypt_b64(base64.b64encode(key).decode()),
    }


def build_headers(token: str, device_id: str, device_name: str,
                  version: str = APP_VERSION, utc: int = None, uid: str = None,
                  sys_version: str = "11") -> Dict[str, str]:
    utc = int(utc if utc is not None else time.time())
    uid = uid or make_uuid()
    return {
        "Content-Type": "application/json",
        "token": token or "",
        "isApp": "app",
        "deviceId": device_id,
        "deviceName": device_name,
        "version": version,
        "sysVersion": sys_version,
        "platform": "android",
        "uuid": uid,
        "utc": str(utc),
        "sign": sign(utc, uid),
    }
