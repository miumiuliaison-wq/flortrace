"""Vendor the fixed MDUI global bundle; verify npm integrity and retain licence."""
import base64
import hashlib
import io
import json
import tarfile
from fetch_map_assets import get, ROOT, DEST


def main():
    meta = json.loads(get('https://registry.npmjs.org/mdui/2.1.5'))
    blob = get(meta['dist']['tarball'])
    algorithm, digest = meta['dist']['integrity'].split('-', 1)
    assert base64.b64encode(hashlib.new(algorithm, blob).digest()).decode() == digest
    output = DEST / 'mdui'
    output.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as archive:
        for source, target in [('package/mdui.css','mdui.css'), ('package/mdui.global.js','mdui.global.js'), ('package/LICENSE','LICENSE.txt')]:
            (output / target).write_bytes(archive.extractfile(source).read())
    record = {'package':'mdui','version':'2.1.5','repository':'https://github.com/zdhxiong/mdui',
              'url':meta['dist']['tarball'],'integrity':meta['dist']['integrity'],
              'sha256':hashlib.sha256(blob).hexdigest(), 'license':'MIT'}
    (ROOT / 'docs/ui-dependencies.json').write_text(json.dumps([record], indent=2), encoding='utf-8')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
