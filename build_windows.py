"""Build locally on Windows x64. No upload, no game access, no user files packaged."""
import hashlib
import importlib.metadata as metadata
import json
import io
import marshal
import zlib
import os
import platform
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = 'AoE2DE_Font_Customizer'
VERSION = 'Release 1.0.1'
TAG = 'v1.0.1'
BUNDLE_DATA = ('AtlasGenerator.cs', 'GenerateAtlas.ps1', 'atlas.py', 'baseline.json', 'atlas_baseline.json')
BUILD_PINS = ('PyInstaller==6.22.3', 'Pillow==13.0.0', 'fonttools==4.63.0')


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


# Accept text documents with conventional license/notice basenames only.
# A directory called "licenses" may contain executable Python code.
NOTICE_BASES = {'license', 'licence', 'copying', 'notice', 'copyright', 'authors'}
NOTICE_CASE_MAP = str.maketrans({'İ': 'i', 'ı': 'i', 'ſ': 's', 'K': 'k'})
NOTICE_CHARS = frozenset('abcdefghijklmnopqrstuvwxyz0123456789_-')


def is_notice_name(name):
    # Preserve the four additional Unicode letters accepted by re.I for [a-z].
    name = name.translate(NOTICE_CASE_MAP).lower()
    cut = next((i for i, ch in enumerate(name) if ch in '._-'), len(name))
    if name[:cut] not in NOTICE_BASES:
        return False
    if cut == len(name):
        return True
    # The first separator can be dot, underscore or hyphen. Subsequent
    # underscores/hyphens are ordinary suffix characters; dots delimit runs.
    return all(part and all(ch in NOTICE_CHARS for ch in part)
               for part in name[cut+1:].split('.'))
NOTICE_SUFFIX = {'', '.txt', '.md', '.rst', '.terms', '.apache', '.bsd', '.external', '.mit', '.gpl', '.lgpl'}


def is_notice(p):
    if not is_notice_name(p.name) or p.suffix.lower() not in NOTICE_SUFFIX:
        return False
    try:
        data = p.read_bytes()
        data.decode('utf-8-sig')
        return bool(data) and b'\0' not in data
    except (OSError, UnicodeError):
        return False


def iter_embedded(data, name):
    """Inspect compressed ZIP and PyInstaller modules without executing them."""
    yield name, data
    if data.startswith(b'PK\x03\x04') and name.lower().endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if not info.is_dir():
                    yield from iter_embedded(z.read(info), name+'!'+info.filename)
    elif data.startswith(b'PYZ\0'):
        offset = struct.unpack('!i', data[8:12])[0]
        toc = marshal.loads(data[offset:])  # only the archive's table of contents, not code objects
        for mod, (_, pos, length) in (toc.items() if isinstance(toc, dict) else toc):
            if length:
                yield name+'!'+mod, zlib.decompress(data[pos:pos+length])
    elif data.startswith(b'MZ') and name.lower().endswith('.exe'):
        marker = data.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')
        if marker < 0:
            raise RuntimeError('Expected PyInstaller archive: '+name)
        _, total, off, size, _, _ = struct.unpack('!8sIIII64s', data[marker:marker+88])
        start = marker + 88 - total
        pos, end = start+off, start+off+size
        while pos < end:
            record, loc, packed, unpacked, compressed, kind = struct.unpack('!IIIIBc', data[pos:pos+18])
            if record < 18 or pos+record > end:
                raise RuntimeError('Invalid archive table: '+name)
            entry = data[pos+18:pos+record].split(b'\0',1)[0].decode('utf-8','replace')
            if packed:
                raw = data[start+loc:start+loc+packed]
                if compressed:
                    raw = zlib.decompress(raw)
                if len(raw) != unpacked:
                    raise RuntimeError('Invalid archive entry size: '+entry)
                yield from iter_embedded(raw, name+'!'+entry)
            pos += record


def audit_release(out, private_roots):
    # Exact known local paths, plus their alternate separators / encodings.
    markers = set()
    for root in private_roots:
        value = str(root).rstrip('/\\')
        if len(value) < 6:
            continue
        for spelling in (value, value.replace('\\','/'), value.replace('/','\\')):
            for encoding in ('utf-8','utf-16le','utf-16be'):
                markers.add(spelling.lower().encode(encoding))
    hits, scanned = [], 0
    forbidden = {'backup','output','blobs','settings.json','atlas_settings.json','retention_settings.json','ui_preferences.json','state.json','activity.log','startup_error.log','build_reports','build_work','.build_venv'}
    for p in sorted(out.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(out)
        if forbidden.intersection(x.lower() for x in rel.parts) or p.suffix.lower() in ('.ttf','.otf','.ttc','.dds','.box','.fnt','.log'):
            raise RuntimeError('Unexpected private or game file: '+rel.as_posix())
        if 'licenses' in rel.parts and p.suffix.lower() in ('.py','.pyc','.pyo','.pyd','.dll','.exe'):
            raise RuntimeError('Unexpected executable code in notices: '+rel.as_posix())
        for name, data in iter_embedded(p.read_bytes(), rel.as_posix()):
            scanned += 1
            lower = data.lower()
            if any(m in lower for m in markers):
                hits.append(name)
    if hits:
        raise RuntimeError('Private build path found in: '+', '.join(hits[:20]))
    return {'status':'PASS','objects_scanned':scanned,'scope':'known local paths, forbidden package files, compressed module data; not a security audit'}


def collect_notices(dst):
    dst.mkdir(parents=True, exist_ok=False)
    shutil.copy2(ROOT/'licenses/FontGenerator-MIT.txt', dst/'FontGenerator-MIT.txt')
    shutil.copy2(ROOT/'licenses/README.txt', dst/'README.txt')
    shutil.copytree(ROOT/'licenses/native', dst/'native')
    summary = {'packages': {}, 'python_tcl_tk': [], 'warnings': []}
    # Include license files of build dependencies too, even when not shipped as runtime modules.
    for d in sorted(metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
        name = d.metadata['Name']; version = d.version
        if not name: continue
        found = []
        for f in d.files or ():
            p = Path(d.locate_file(f))
            if p.is_file() and is_notice(p):
                # Do not embed absolute paths; store using safe relative filenames only.
                target = dst/name/(str(len(found)+1)+'_'+p.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p,target); found.append(str(target.relative_to(dst)))
        summary['packages'][name]={'version':version,'license_files':found}
        if name.lower() in ('pillow','fonttools','pyinstaller') and not found:
            summary['warnings'].append('Missing package license file: '+name)
    base = Path(sys.base_prefix)
    candidates = [base/'LICENSE.txt', base/'LICENSE']
    if (base/'tcl').is_dir():
        candidates += [p for p in (base/'tcl').rglob('*') if p.is_file() and is_notice(p)]
    for p in candidates:
        if not p.is_file():continue
        target=dst/'Python_Tcl_Tk'/(str(len(summary['python_tcl_tk'])+1)+'_'+p.name)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
        summary['python_tcl_tk'].append(str(target.relative_to(dst)))
    if not any(p.is_file() for p in candidates[:2]):summary['warnings'].append('Python LICENSE file not located; obtain official license before public release.')
    if not any(p.is_file() for p in candidates[2:]):summary['warnings'].append('Tcl/Tk license files not located; obtain the applicable official licenses before public release.')
    summary['warnings'].append('Review actual native-library versions and Microsoft DLL provenance / redistribution rights before publication; automatic collection is not a legal audit.')
    if platform.python_version() != '3.13.17':
        summary['warnings'].append('Supplemental native notices were reviewed against Python 3.13.17; verify versions for this build.')
    return summary


def main():
    if os.name != 'nt' or sys.version_info[:2] != (3,13) or struct.calcsize('P') != 8 or platform.machine().upper() not in ('AMD64','X86_64'):
        raise SystemExit('Build requires Windows x64 with Python 3.13 x64.')
    mode = sys.argv[1] if len(sys.argv)>1 else 'onedir'
    if mode not in ('onedir','onefile'):raise SystemExit('Expected onedir or onefile')
    for pin in BUILD_PINS:
        name,version=pin.split('==')
        if metadata.version(name)!=version:raise SystemExit('Unexpected dependency version: '+name)
    stamp=time.strftime('%Y%m%d_%H%M%S')+'_'+str(os.getpid())
    stage=ROOT/'build_work'/stamp; stage.mkdir(parents=True)
    reports=ROOT/'build_reports'; reports.mkdir(exist_ok=True)
    dist=ROOT/'dist'; dist.mkdir(exist_ok=True)
    candidate_dir=dist/stamp; candidate_dir.mkdir()
    out=candidate_dir/(APP+'_'+TAG+('' if mode=='onedir' else '_onefile'))
    notices=stage/'notices'; inventory=collect_notices(notices)
    # Explicit allow-list: neither the working folder nor any backup/game/font files are bundled.
    args=[sys.executable,'-m','PyInstaller','--noconfirm','--clean','--noupx','--windowed','--'+mode,'--name',APP,
          '--distpath',str(stage/'frozen'),'--workpath',str(stage/'work'),'--specpath',str(stage/'spec'),
          '--collect-submodules','fontTools.ttLib.tables','--collect-submodules','fontTools.encodings']
    for name in BUNDLE_DATA:args+=['--add-data',str(ROOT/name)+':.']
    args+=['--add-data',str(notices)+':licenses',str(ROOT/'launch.py')]
    log=reports/('build_'+stamp+'.log')
    with log.open('w',encoding='utf-8') as f:
        proc=subprocess.run(args,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
    if proc.returncode:raise SystemExit('PyInstaller failed. See '+str(log))
    frozen=stage/'frozen'; exe=frozen/(APP+'.exe') if mode=='onefile' else frozen/APP/(APP+'.exe')
    with exe.open('rb') as f:
        if f.read(2)!=b'MZ':raise RuntimeError('Expected Windows PE executable')
        f.seek(0x3c);offset=struct.unpack('<I',f.read(4))[0];f.seek(offset)
        if f.read(4)!=b'PE\0\0' or struct.unpack('<H',f.read(2))[0]!=0x8664:raise RuntimeError('Expected x64 PE executable')
    # Test in a fresh, writable directory with spaces and non-ASCII characters.
    smoke=stage/'smoke 폰트'; smoke.mkdir()
    if mode=='onedir':shutil.copytree(exe.parent,smoke/'portable');test_exe=smoke/'portable'/exe.name
    else:test_exe=smoke/exe.name;shutil.copy2(exe,test_exe)
    report=reports/('self_test_'+stamp+'.json')
    proc=subprocess.run([str(test_exe),'--self-test',str(report)],cwd=smoke,timeout=600)
    result=json.loads(report.read_text(encoding='utf-8')) if report.exists() else {}
    required_checks=('Pillow small UI atlas conversion','Windows PowerShell/WPF','process guard regression','Windows live tasklist game guard','build compatibility regression')
    if proc.returncode or result.get('status')!='PASS' or result.get('frozen') is not True or result.get('version')!=VERSION or result.get('pillow')!='13.0.0' or not all(any(required in x for x in result.get('checks',[])) for required in required_checks):
        raise SystemExit('Frozen Windows smoke test failed. See '+str(report))
    for n in ('Backup','Output','settings.json','atlas_settings.json','retention_settings.json','ui_preferences.json'):
        if (test_exe.parent/n).exists():raise RuntimeError('Unexpected persistent test file: '+n)
    if mode=='onedir':shutil.copytree(exe.parent,out)
    else:out.mkdir();shutil.copy2(exe,out/exe.name)
    shutil.copytree(notices,out/'licenses')
    for n in ('README.md','LICENSE','CHANGELOG.md'):
        shutil.copy2(ROOT/n,out/n)
    # Build report has versions, hashes and checks, but no local paths.
    privacy=audit_release(out, [ROOT, Path.home(), Path(sys.prefix), Path(sys.base_prefix)])
    # Private report only: paths in PyInstaller's Analysis-00.toc may contain local information.
    manifest={'privacy_check':privacy,'version':VERSION,'mode':mode,'python':platform.python_version(),'build_dependencies':list(BUILD_PINS),
              'exe_sha256':sha(out/exe.name),'source_sha256':{n:sha(ROOT/n) for n in BUNDLE_DATA},
              'smoke_test':result,'license_review_warnings':inventory['warnings'],
              'status':'RELEASE CANDIDATE - actual binary package review required',
              'notice_inventory':inventory,
              'files':[{'path':p.relative_to(out).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p)} for p in sorted(out.rglob('*')) if p.is_file()]}
    zip_path=Path(str(out)+'.zip')
    with zipfile.ZipFile(zip_path,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(out.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(out))
    manifest['zip_sha256']=sha(zip_path)
    (reports/('BUILD_REPORT_'+stamp+'.json')).write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    (candidate_dir/'SHA256SUMS.txt').write_text(manifest['zip_sha256']+'  '+zip_path.name+'\n',encoding='ascii')
    print('Portable executable:',out/exe.name)
    print('Release candidate ZIP:',zip_path)
    print('Checksum:',candidate_dir/'SHA256SUMS.txt')
    print('Windows smoke test report:',report)
    print('Review actual binaries, native-library licenses and privacy before release. No files were uploaded.')

if __name__=='__main__':main()
