"""Fetch pinned upstream browser bundles and retain hashes and licences."""
import base64
import hashlib
import io
import json
import tarfile
import urllib.request
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "src/bumo/assets/web/vendor"


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "bumo-map-build/2.1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1)


def main():
    records = []
    for package, version, folder, selected in (
        ("leaflet", "1.9.4", "leaflet", ["dist/leaflet.js", "dist/leaflet.css", "LICENSE",
            "dist/images/marker-icon.png", "dist/images/marker-icon-2x.png", "dist/images/marker-shadow.png",
            "dist/images/layers.png", "dist/images/layers-2x.png"]),
        ("@geoman-io/leaflet-geoman-free", "2.18.3", "geoman", [
            "dist/leaflet-geoman.js", "dist/leaflet-geoman.css", "LICENSE"]),
    ):
        meta = json.loads(get("https://registry.npmjs.org/%s/%s" % (package, version)))
        blob = get(meta["dist"]["tarball"])
        algorithm, digest = meta["dist"]["integrity"].split("-", 1)
        assert base64.b64encode(hashlib.new(algorithm, blob).digest()).decode() == digest
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
            for name in selected:
                output = DEST / folder / ("LICENSE.txt" if name == "LICENSE" else name.removeprefix("dist/"))
                output.parent.mkdir(parents=True, exist_ok=True)
                data = archive.extractfile("package/" + name).read()
                output.write_bytes(data)
            for member in archive.getmembers():
                if member.isfile() and member.name.startswith("package/dist/") and "LICENSE" in member.name:
                    (DEST / folder / Path(member.name).name).write_bytes(archive.extractfile(member).read())
        records.append({"package": package, "version": version, "url": meta["dist"]["tarball"],
                        "integrity": meta["dist"]["integrity"], "sha256": hashlib.sha256(blob).hexdigest()})
    commit = "606c6f3b57b6f1d60458793fea39928d2b11b637"
    upstream = ROOT / "_runtime/map-upstream"
    upstream.mkdir(parents=True, exist_ok=True)
    for name in ("index.js", "LICENSE"):
        content = json.loads(get("https://api.github.com/repos/wandergis/coordtransform/contents/%s?ref=%s" % (name, commit)))
        data = base64.b64decode(content["content"])
        (upstream / name).write_bytes(data)
        if name == "LICENSE":
            (ROOT / "src/bumo/vendor/coordtransform-LICENSE.txt").write_bytes(data)
    records.append({"repository": "https://github.com/wandergis/coordtransform", "commit": commit,
                    "index_js_sha256": hashlib.sha256((upstream / "index.js").read_bytes()).hexdigest()})
    (ROOT / "docs/map-dependencies.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
