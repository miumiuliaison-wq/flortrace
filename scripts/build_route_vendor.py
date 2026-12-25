"""Rebuild the offline Turf buffer bundle from the checked-in npm lockfile.

Build dependencies stay in _runtime, outside the shipped source tree.
Usage: python scripts/build_route_vendor.py
"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/route-vendor'
WORK = ROOT / '_runtime/route-vendor-build'
DEST = ROOT / 'src/bumo/assets/web/vendor/route-buffer'


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    DEST.mkdir(parents=True, exist_ok=True)
    for name in ('package.json', 'package-lock.json', 'entry.js'):
        shutil.copy2(SOURCE / name, WORK / name)
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    node = shutil.which('node')
    subprocess.run([npm, 'ci', '--no-audit', '--no-fund'], cwd=WORK, check=True)
    subprocess.run([node, str(WORK / 'node_modules/esbuild/bin/esbuild'),
                    'entry.js', '--bundle', '--format=iife', '--target=es2018',
                    '--minify', '--legal-comments=inline', '--outfile=' + str(DEST / 'buffer.js')],
                   cwd=WORK, check=True)
    # Retain runtime transitive licences, including JSTS and d3 packages.
    lock = json.loads((WORK / 'package-lock.json').read_text())
    licences, dependencies = [], []
    for name, meta in sorted(lock['packages'].items()):
        if not name or meta.get('dev'):
            continue
        folder = WORK / name
        dependencies.append({'package': name.removeprefix('node_modules/'),
                             'version': meta['version'], 'integrity': meta.get('integrity'),
                             'license': meta.get('license')})
        found = [p for p in folder.iterdir() if p.is_file() and p.name.lower().startswith(('license', 'licence', 'copying'))]
        if not found and name in ('node_modules/jsts', 'node_modules/@turf/jsts'):
            # Both npm distributions omit their upstream EDL/EPL texts.
            found = sorted(SOURCE.glob('jsts-*license*.txt')) + sorted(SOURCE.glob('jsts-LICENSE*.txt'))
        if not found:
            raise RuntimeError('Missing licence: ' + name)
        for file in sorted(found):
            licences.append('\n===== %s %s / %s =====\n%s' %
                            (name, meta['version'], file.name, file.read_text(encoding='utf-8')))
    (DEST / 'LICENSES.txt').write_text('\n'.join(licences), encoding='utf-8')
    record = {'package': '@turf/buffer', 'version': '7.2.0',
              'source': 'https://github.com/Turfjs/turf/tree/v7.2.0/packages/turf-buffer',
              'bundle_sha256': hashlib.sha256((DEST / 'buffer.js').read_bytes()).hexdigest(),
              'jsts_licences': json.loads((SOURCE / 'jsts-licences.json').read_text()),
              'dependencies': dependencies}
    (ROOT / 'docs/route-buffer-dependencies.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    print(json.dumps({'bundle_bytes': (DEST / 'buffer.js').stat().st_size,
                      'runtime_dependencies': len(dependencies), 'sha256': record['bundle_sha256']}))


if __name__ == '__main__':
    main()
