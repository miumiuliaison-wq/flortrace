"""Pinned Leaflet providers and missing-tile fallback, with upstream licences."""
import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from fetch_map_assets import get, ROOT, DEST


def main():
    record_path = ROOT / "docs/map-dependencies.json"
    records = json.loads(record_path.read_text(encoding="utf-8"))
    for package, version, folder in (("leaflet-providers", "2.0.0", "providers"),
                                      ("leaflet.tilelayer.fallback", "1.0.4", "fallback")):
        meta = json.loads(get("https://registry.npmjs.org/%s/%s" % (package, version)))
        blob = get(meta["dist"]["tarball"])
        algorithm, digest = meta["dist"]["integrity"].split("-", 1)
        assert base64.b64encode(hashlib.new(algorithm, blob).digest()).decode() == digest
        output = DEST / folder
        output.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
            for member in archive.getmembers():
                name = Path(member.name).name
                if not member.isfile():
                    continue
                if name in ("leaflet-providers.js", "leaflet.tilelayer.fallback-src.js"):
                    (output / name).write_bytes(archive.extractfile(member).read())
                if name.lower() in ("license", "licence.md", "license.md", "license.txt"):
                    (output / "LICENSE.txt").write_bytes(archive.extractfile(member).read())
        assert (output / "LICENSE.txt").exists()
        records = [r for r in records if r.get("package") != package]
        records.append({"package":package,"version":version,"url":meta["dist"]["tarball"],
                        "integrity":meta["dist"]["integrity"],"sha256":hashlib.sha256(blob).hexdigest()})
    record_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(records[-2:], indent=2))


if __name__ == "__main__":
    main()
