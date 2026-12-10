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
VERSION = '1.0.3'
TAG = 'v1.0.3'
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
    if not any(p.is_file() and 'Additional Conditions for this Windows binary build' in p.read_text(encoding='utf-8-sig') for p in candidates[:2]):
        raise RuntimeError('Official CPython Windows binary license with Microsoft conditions not found')
    if not any(p.is_file() for p in candidates[2:]):summary['warnings'].append('Tcl/Tk license files not located; obtain the applicable official licenses before public release.')
    summary['warnings'].append('Review actual native-library versions and Microsoft redistribution conditions before publication; source and signature checks are not a legal audit.')
    if platform.python_version() != '3.13.17':
        summary['warnings'].append('Supplemental native notices were reviewed against Python 3.13.17; verify versions for this build.')
    return summary



# Target: Windows 10/11 x64. These API-set contracts and the UCRT are
# serviced by Windows, not by this application's private DLL directory.
VC_RUNTIME = frozenset(('vcruntime140.dll', 'vcruntime140_1.dll'))
NATIVE_SUFFIXES = frozenset(('.dll', '.pyd', '.exe', '.ocx'))


def native_name(value):
    return str(value).replace('\\', '/').rsplit('/', 1)[-1].lower()


def is_os_runtime(value):
    name = native_name(value)
    return name == 'ucrtbase.dll' or (name.endswith('.dll') and
           name.startswith(('api-ms-win-core-', 'api-ms-win-crt-')))


def system_paths():
    # Do not take the system directory from inherited PATH or JAVA_HOME.
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetWindowsDirectoryW(buf, len(buf))
    if not 0 < n < len(buf):
        raise RuntimeError('Cannot locate Windows directory')
    windows = Path(buf.value).resolve(strict=True)
    system = windows / 'System32'
    return [system, windows, system/'Wbem', system/'WindowsPowerShell/v1.0']


def isolated_environment(build=True):
    paths = system_paths()
    if build:
        base = Path(sys.base_prefix).resolve(strict=True)
        paths = [Path(sys.prefix)/'Scripts', base, base/'DLLs'] + paths
    env = os.environ.copy()
    for key in list(env):
        upper = key.upper()
        if upper in ('PATH', 'PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE',
                     'JAVA_HOME', 'JDK_HOME', 'JRE_HOME', 'TCL_LIBRARY', 'TK_LIBRARY'):
            env.pop(key)
    env['PATH'] = os.pathsep.join(str(p) for p in paths if p.is_dir())
    env['PYTHONNOUSERSITE'] = '1'
    return env


def filter_native_entries(binaries, datas, base, prefix):
    """Filter the Analysis TOCs before EXE/COLLECT; reject unknown native origins."""
    base, prefix = Path(base).resolve(strict=True), Path(prefix).resolve(strict=True)
    allowed_dirs = [base/'DLLs', base/'tcl', prefix/'Lib/site-packages']
    # Resolve each file, not the allow-list directories: reject junctions or
    # symlinks whose actual target is outside the declared Python roots.
    expected_vc = {name: base/name for name in VC_RUNTIME}
    kept, excluded, rejected = [], [], []
    seen = set()
    outputs = []
    for group, entries in (('binaries', binaries), ('datas', datas)):
        result = []
        for dest, source, kind in entries:
            dn, sn = native_name(dest), native_name(source)
            native = kind in ('BINARY', 'EXTENSION') or Path(dn).suffix in NATIVE_SUFFIXES or Path(sn).suffix in NATIVE_SUFFIXES
            if not native:
                result.append((dest, source, kind))
                continue
            record = {'destination': dest, 'source': str(source), 'type': kind, 'group': group}
            if is_os_runtime(dest) or is_os_runtime(source):
                if dn != sn or not is_os_runtime(dest):
                    rejected.append(dict(record, reason='OS runtime renamed'))
                else:
                    excluded.append(record)
                continue
            try:
                path = Path(source).resolve(strict=True)
            except (OSError, RuntimeError):
                rejected.append(dict(record, reason='source missing or unresolved'))
                continue
            if dn in VC_RUNTIME or sn in VC_RUNTIME:
                # No replacement from JDK, System32, SDK, or another Python.
                if dn != sn or path != expected_vc.get(dn) or not path.is_file():
                    rejected.append(dict(record, reason='VC runtime must be the original CPython root file'))
                    continue
                if dn in seen:
                    rejected.append(dict(record, reason='duplicate VC runtime'))
                    continue
                seen.add(dn)
            elif not path.is_file() or not (path.parent == base or any(path.is_relative_to(d) for d in allowed_dirs)):
                rejected.append(dict(record, reason='outside approved Python native directories'))
                continue
            kept.append(dict(record, resolved_source=str(path), sha256=sha(path)))
            result.append((dest, source, kind))
        outputs.append(result)
    for name in sorted(VC_RUNTIME-seen):
        rejected.append({'destination': name, 'reason': 'required CPython VC runtime not collected'})
    return outputs[0], outputs[1], {'retained': kept, 'excluded_os_runtime': excluded, 'rejected': rejected}


def enforce_native_policy(analysis, report_path):
    binaries, datas, report = filter_native_entries(analysis.binaries, analysis.datas, sys.base_prefix, sys.prefix)
    # Private only: original source paths are necessary for provenance review.
    Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    if report['rejected']:
        raise RuntimeError('Unexpected native dependency origin; see private DLL provenance report')
    analysis.binaries, analysis.datas = binaries, datas


def patch_spec(spec, report_path):
    content = spec.read_text(encoding='utf-8')
    marker = 'pyz = PYZ(a.pure)'
    if content.count(marker) != 1:
        raise RuntimeError('Unexpected PyInstaller spec template; review before building')
    block = (f'import sys\nsys.path.insert(0, {str(ROOT)!r})\n'
             f'from build_windows import enforce_native_policy\n'
             f'enforce_native_policy(a, {str(report_path)!r})\n')
    spec.write_text(content.replace(marker, block + marker, 1), encoding='utf-8')


def verify_native_payload(exe, mode, provenance):
    """Check the final payload, not just Analysis. VC DLL bytes must be unchanged."""
    if mode == 'onedir':
        payload = [(p.relative_to(exe.parent).as_posix(), p.read_bytes())
                   for p in exe.parent.rglob('*') if p.is_file() and p != exe
                   and p.suffix.lower() in NATIVE_SUFFIXES]
    else:
        payload = [(n.split('!', 1)[1], b) for n, b in iter_embedded(exe.read_bytes(), exe.name)
                   if n.count('!') == 1 and Path(native_name(n)).suffix in NATIVE_SUFFIXES]
    if any(is_os_runtime(n) for n, _ in payload):
        raise RuntimeError('OS runtime unexpectedly present in final payload')
    # The path in onedir has an _internal prefix; onefile uses the TOC name.
    expected = {str(r['destination']).replace('\\','/').lower(): r for r in provenance['retained']}
    actual = {}
    for name, data in payload:
        key = name.replace('\\','/').lower()
        if mode == 'onedir' and key.startswith('_internal/'):
            key = key[len('_internal/'):]
        if key in actual or key not in expected:
            raise RuntimeError('Unexpected or duplicate native payload: '+name)
        actual[key] = hashlib.sha256(data).hexdigest()
    if actual.keys() != expected.keys():
        raise RuntimeError('Native payload does not match approved Analysis entries')
    vc_hashes = {}
    for key, digest in actual.items():
        name = native_name(key)
        if name in VC_RUNTIME:
            if digest != expected[key]['sha256']:
                raise RuntimeError('CPython VC runtime bytes changed: '+name)
            vc_hashes[name] = digest
    if vc_hashes.keys() != VC_RUNTIME:
        raise RuntimeError('Missing VC runtime in final payload')
    return {'status':'PASS', 'excluded_os_runtime_count':len(provenance['excluded_os_runtime']),
            'native_payload_count':len(actual), 'vc_runtime_sha256':vc_hashes,
            'vc_runtime_origin':'CPython base installation root; source and payload hashes match'}


def check_vc_signatures(env):
    """Record Authenticode evidence for the two original CPython runtime files."""
    powershell = system_paths()[0]/'WindowsPowerShell/v1.0/powershell.exe'
    script = ("$ErrorActionPreference='Stop'; "
              "$s=Get-AuthenticodeSignature -LiteralPath $env:AOE2_RUNTIME_CHECK; "
              "[PSCustomObject]@{status=[string]$s.Status; "
              "subject=[string]$s.SignerCertificate.Subject; "
              "thumbprint=[string]$s.SignerCertificate.Thumbprint} | ConvertTo-Json -Compress")
    signatures = {}
    for name in sorted(VC_RUNTIME):
        path = Path(sys.base_prefix)/name
        before = sha(path)
        child_env = dict(env, AOE2_RUNTIME_CHECK=str(path))
        proc = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script],
                              env=child_env, capture_output=True, timeout=90, check=True)
        info = json.loads(proc.stdout.decode('utf-8-sig'))
        if info.get('status') != 'Valid' or 'O=Microsoft Corporation' not in info.get('subject', ''):
            raise RuntimeError('Microsoft Authenticode verification failed: '+name+' ('+str(info.get('status'))+')')
        if sha(path) != before:
            raise RuntimeError('VC runtime changed during signature verification: '+name)
        signatures[name] = dict(info, sha256=before)
    return signatures


def main():
    if os.name != 'nt' or sys.version_info[:2] != (3,13) or struct.calcsize('P') != 8 or platform.machine().upper() not in ('AMD64','X86_64'):
        raise SystemExit('Build requires Windows x64 with Python 3.13 x64.')
    if Path(sys.prefix).resolve() == Path(sys.base_prefix).resolve():
        raise SystemExit('Build requires an isolated virtual environment; use Build_Windows.cmd.')
    if sys.getwindowsversion().major < 10:
        raise SystemExit('Build requires Windows 10/11 x64.')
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
    build_env=isolated_environment()
    smoke_env=isolated_environment(build=False)
    signatures=check_vc_signatures(smoke_env)
    provenance_path=reports/('DLL_PROVENANCE_'+stamp+'.json')
    args=[sys.executable,'-I','-m','PyInstaller.utils.cliutils.makespec','--noupx','--windowed','--'+mode,'--name',APP,
          '--specpath',str(stage/'spec'),
          '--collect-submodules','fontTools.ttLib.tables','--collect-submodules','fontTools.encodings']
    for name in BUNDLE_DATA:args+=['--add-data',str(ROOT/name)+':.']
    args+=['--add-data',str(notices)+':licenses',str(ROOT/'launch.py')]
    log=reports/('build_'+stamp+'.log')
    with log.open('w',encoding='utf-8') as f:
        proc=subprocess.run(args,cwd=ROOT,env=build_env,stdout=f,stderr=subprocess.STDOUT)
        if proc.returncode:raise SystemExit('PyInstaller makespec failed. See '+str(log))
        spec=stage/'spec'/(APP+'.spec')
        patch_spec(spec, provenance_path)
        proc=subprocess.run([sys.executable,'-I','-m','PyInstaller','--noconfirm','--clean','--distpath',str(stage/'frozen'),
                             '--workpath',str(stage/'work'),str(spec)],cwd=ROOT,env=build_env,stdout=f,stderr=subprocess.STDOUT)
    if proc.returncode:raise SystemExit('PyInstaller failed. See '+str(log))
    frozen=stage/'frozen'; exe=frozen/(APP+'.exe') if mode=='onefile' else frozen/APP/(APP+'.exe')
    with exe.open('rb') as f:
        if f.read(2)!=b'MZ':raise RuntimeError('Expected Windows PE executable')
        f.seek(0x3c);offset=struct.unpack('<I',f.read(4))[0];f.seek(offset)
        if f.read(4)!=b'PE\0\0' or struct.unpack('<H',f.read(2))[0]!=0x8664:raise RuntimeError('Expected x64 PE executable')
    provenance=json.loads(provenance_path.read_text(encoding='utf-8'))
    native_audit=verify_native_payload(exe, mode, provenance)
    if any(signatures[n]['sha256'] != native_audit['vc_runtime_sha256'][n] for n in VC_RUNTIME):
        raise RuntimeError('VC runtime changed after signature verification')
    native_audit['vc_runtime_authenticode']=signatures
    # Test in a fresh, writable directory with spaces and non-ASCII characters.
    smoke=stage/'smoke 폰트'; smoke.mkdir()
    if mode=='onedir':shutil.copytree(exe.parent,smoke/'portable');test_exe=smoke/'portable'/exe.name
    else:test_exe=smoke/exe.name;shutil.copy2(exe,test_exe)
    report=reports/('self_test_'+stamp+'.json')
    proc=subprocess.run([str(test_exe),'--self-test',str(report)],cwd=smoke,env=smoke_env,timeout=600)
    result=json.loads(report.read_text(encoding='utf-8')) if report.exists() else {}
    required_checks=('Pillow small UI atlas conversion','Windows PowerShell/WPF','process guard regression','Windows live tasklist game guard','build compatibility regression','retained-result regression','Windows WPF DDS linear RGB','storage codec regression')
    if proc.returncode or result.get('status')!='PASS' or result.get('frozen') is not True or result.get('version')!=VERSION or result.get('pillow')!='13.0.0' or not all(any(required in x for x in result.get('checks',[])) for required in required_checks):
        raise SystemExit('Frozen Windows smoke test failed. See '+str(report))
    for n in ('Backup','Output','settings.json','atlas_settings.json','retention_settings.json','ui_preferences.json'):
        if (test_exe.parent/n).exists():raise RuntimeError('Unexpected persistent test file: '+n)
    if mode=='onedir':shutil.copytree(exe.parent,out)
    else:out.mkdir();shutil.copy2(exe,out/exe.name)
    shutil.copytree(notices,out/'licenses')
    for n in ('README.md','LICENSE','CHANGELOG.md'):
        shutil.copy2(ROOT/n,out/n)
    # Recheck the actual release copy after smoke testing and notice collection.
    if verify_native_payload(out/exe.name, mode, provenance)['vc_runtime_sha256'] != native_audit['vc_runtime_sha256']:
        raise RuntimeError('Release VC runtime differs from tested payload')
    # Build report has versions, hashes and checks, but no local paths.
    privacy=audit_release(out, [ROOT, Path.home(), Path(sys.prefix), Path(sys.base_prefix)])
    # Private report only: paths in PyInstaller's Analysis-00.toc may contain local information.
    manifest={'privacy_check':privacy,'native_dependency_check':native_audit,'version':VERSION,'mode':mode,'python':platform.python_version(),'build_dependencies':list(BUILD_PINS),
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
    print('Private DLL provenance report:',provenance_path)
    print('Review actual binaries, native-library licenses and privacy before release. No files were uploaded.')

if __name__=='__main__':main()
