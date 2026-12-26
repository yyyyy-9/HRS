"""Read the release identity used by the server, build and maintenance tools."""
import hashlib, json, re
from functools import cache
from pathlib import Path

SOURCE_SPEC = 'source_format_v1.md'


def load_release(path=None):
    data=json.loads(Path(path or Path(__file__).with_name('release.json')).read_text('utf8'))
    version=data.get('version');revision=data.get('package_revision')
    if not isinstance(version,str) or not re.fullmatch(r'\d+\.\d+\.\d+',version):raise ValueError('程序版本格式无效')
    if not isinstance(revision,str) or not re.fullmatch(r'R[1-9]\d*',revision):raise ValueError('包修订格式无效')
    python_version=version if revision=='R1' else version+'.post'+revision[1:]
    return {'version':version,'package_revision':revision,'python_version':python_version,'release':f'v{version} {revision}',
            'version_label':f'v{version}','stem':f'HTMLReportStudio_v{version}_{revision}'}


@cache
def runtime_identity():
    """Pin the running build, including its manifest, before any in-place upgrade."""
    info = load_release()
    path = Path(__file__).with_name('MANIFEST.json')
    fingerprint = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return info['version'], info['package_revision'], info['release'], fingerprint
