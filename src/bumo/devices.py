"""Installation-scoped identity. Never reads a hardware identifier."""
import os
import re
import uuid

from .routes import atomic_json

IDENTITY_FILE = "device-identity.json"
PLACEHOLDER = "0123456789abcdef"


def resolve(base, cfg):
    """Return effective settings without rewriting the user's configuration."""
    import json
    out = dict(cfg)
    automatic = cfg.get("_device_mode") == "auto" or not cfg.get("device_id") or cfg.get("device_id") == PLACEHOLDER
    if not automatic:
        out["_device_source"] = "custom"
        return out
    path = os.path.join(base, IDENTITY_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            identity = json.load(handle)["id"]
        if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity):
            raise ValueError("invalid installation identifier")
    except FileNotFoundError:
        identity = uuid.uuid4().hex
        atomic_json(path, {"id": identity})
    out.update(device_id=identity, _device_mode="auto")
    name = os.environ.get("FLORTRACE_DEVICE_NAME", "").strip()
    version = os.environ.get("FLORTRACE_SYS_VERSION", "").strip()
    # HTTP headers must not contain control characters or unsupported Unicode.
    try:
        name.encode("latin-1")
        valid = bool(name and version and not any(ord(c) < 32 or ord(c) == 127 for c in name + version))
    except UnicodeEncodeError:
        valid = False
    if valid:
        out.update(device_name=name, sys_edition=version, _device_source="installation/android")
    else:
        out["_device_source"] = "installation/compatibility-defaults"
    return out
