"""Vendor pinned UI & map helper bundles; verify npm integrity and retain licences."""
import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from fetch_map_assets import get, ROOT, DEST

LICENSES_DIR = ROOT / "licenses"

PACKAGES = [
    (
        "mdui",
        "2.1.5",
        "https://github.com/zdhxiong/mdui",
        "MIT",
        "mdui",
        "MDUI-MIT.txt",
        [
            ("package/mdui.css", "mdui.css"),
            ("package/mdui.global.js", "mdui.global.js"),
            ("package/LICENSE", "LICENSE.txt"),
        ],
    ),
    (
        "lucide",
        "1.96.0",
        "https://github.com/lucide-icons/lucide",
        "ISC",
        "lucide",
        "Lucide-ISC.txt",
        [
            ("package/dist/umd/lucide.min.js", "lucide.min.js"),
            ("package/LICENSE", "LICENSE.txt"),
        ],
    ),
    (
        "leaflet.locatecontrol",
        "0.91.0",
        "https://github.com/domoritz/leaflet-locatecontrol",
        "MIT",
        "locate",
        "Leaflet-LocateControl-MIT.txt",
        [
            ("package/dist/L.Control.Locate.min.js", "L.Control.Locate.min.js"),
            ("package/dist/L.Control.Locate.min.css", "L.Control.Locate.min.css"),
            ("package/LICENSE", "LICENSE.txt"),
        ],
    ),
]


def main():
    records = []
    LICENSES_DIR.mkdir(parents=True, exist_ok=True)
    for name, version, repo, license_name, folder, license_file, files in PACKAGES:
        meta = json.loads(get(f"https://registry.npmjs.org/{name}/{version}"))
        blob = get(meta["dist"]["tarball"])
        algorithm, digest = meta["dist"]["integrity"].split("-", 1)
        assert base64.b64encode(hashlib.new(algorithm, blob).digest()).decode() == digest
        output = DEST / folder
        output.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
            names = set(archive.getnames())
            for source, target in files:
                actual = source
                if actual not in names and target == "LICENSE.txt":
                    actual = next((n for n in sorted(names) if n.startswith("package/LICENSE") or n.startswith("package/license")), source)
                data = archive.extractfile(actual).read()
                (output / target).write_bytes(data)
                if target == "LICENSE.txt":
                    (LICENSES_DIR / license_file).write_bytes(data)
        records.append({
            "package": name,
            "version": version,
            "repository": repo,
            "url": meta["dist"]["tarball"],
            "integrity": meta["dist"]["integrity"],
            "sha256": hashlib.sha256(blob).hexdigest(),
            "license": license_name,
        })
    (ROOT / "docs/ui-dependencies.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
