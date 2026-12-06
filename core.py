from pathlib import Path
import csv, hashlib, json, os, re, sys, tempfile, subprocess, xml.etree.ElementTree as ET
from converters import normalize, alias, patch, convert, sha
from runtime_paths import BASE, RESOURCES, system_dll_search
EXPECTED=json.loads((RESOURCES/'baseline.json').read_text())
P='resources/_common/wpfg/'
D=P+'fonts/'
W=P+'WPFUI/Common/Resources/Fonts/'
S='resources/_common/fonts/'
FNT=S+'basic_bold_16.fnt'; DDS=S+'basic_bold_16.dds'
EXTRAS=[D+'AoE2CustomUI.ttf', W+'AoE2CustomUI.ttf']
TARGETS=[x for x in EXPECTED if x!=FNT]+EXTRAS
KEYS={P+'SystemResourcesFont.xaml': {'TrajanPro','MalgunGothic','BookAntiqua','Georgia','Body','Body2','BodyAlt'}, P+'WPFUI/Common/Resources/Fonts.xaml': {'FontInter','FontJostThin','FontTimesNewRoman','FontTrajanPro','FontMalgunGothic','FontSansSerif'}}
BUILD='26272505'
def digest(b): return None if b is None else sha(b)
def read(p): return p.read_bytes() if p.is_file() else None
def atomic(p,b):
    if b is None:
        if p.exists(): p.unlink()
        return
    p.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.aoe2font_',suffix='.tmp',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(b); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def xaml(b,rel):
    # Ignore comments; replace only active FontFamily nodes, retaining text formatting.
    text=b.decode('utf-8-sig'); seen=set()
    def sub(m):
        t=m.group(0)
        if t.startswith('<!--'): return t
        key=re.search(r'\bx:Key="([^"]+)"',t).group(1)
        if key not in KEYS[rel]: return t
        seen.add(key)
        return re.sub(r'(?<=#)[^<]+(?=</FontFamily>)','AoE2CustomUI',t)
    new=re.sub(r'<!--.*?-->|<FontFamily\b[^>]*x:Key="[^"]+"[^>]*>[^<]*</FontFamily>',sub,text,flags=re.S)
    if seen!=KEYS[rel]: raise ValueError('Unexpected XAML keys: '+rel)
    tree=ET.fromstring(new); ns='{http://schemas.microsoft.com/winfx/2006/xaml}Key'
    for e in tree:
        if e.attrib.get(ns) in seen and not e.text.endswith('#AoE2CustomUI'): raise ValueError('Invalid font reference')
    return (b'\xef\xbb\xbf' if b.startswith(b'\xef\xbb\xbf') else b'')+new.encode('utf-8')
# Match only the image-name column; a frozen customizer is not the game.
GAME_PROCESS_NAMES=frozenset(('aoe2de_s.exe','aoe2de.exe'))
def check_game_processes(data):
    rows=list(csv.reader((line for line in data.splitlines() if line.strip()),strict=True))
    # An unfiltered tasklist always contains processes. Do not silently allow
    # writes if the command did not return a usable process list.
    if not rows or any(len(row)!=5 or not row[0].strip() or not row[1].strip().isdigit() for row in rows):
        raise RuntimeError('Could not verify running processes. No changes.')
    if any(row[0].strip().casefold() in GAME_PROCESS_NAMES for row in rows):
        raise RuntimeError('Close AoE2 DE before applying/restoring.')
def game_closed():
    if os.name=='nt':
        tasklist=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/tasklist.exe'
        with system_dll_search():
            data=subprocess.check_output([str(tasklist),'/FO','CSV','/NH'],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,errors='replace',creationflags=0x08000000)
        check_game_processes(data)
def build_id(root):
    manifest=root.parent.parent/'appmanifest_813780.acf'
    if manifest.is_file():
        m=re.search(r'"buildid"\s+"(\d+)"',manifest.read_text(encoding='utf-8',errors='replace'),re.I)
        return m.group(1) if m else None
    return None
class Session:
    def __init__(self,root,backup_root=None):
        self.root=Path(root).resolve()
        if not self.root.is_dir() or not (self.root/'resources/_common/wpfg').is_dir(): raise ValueError('Select the AoE2DE installation folder.')
        self.store=(Path(backup_root) if backup_root else BASE/'Backup')/sha(str(self.root).lower().encode())[:16]
        self.mp=self.store/'state.json'; self.log=self.store/'activity.log'
    def note(self,s):
        self.store.mkdir(parents=True,exist_ok=True)
        from datetime import datetime
        with self.log.open('a',encoding='utf-8') as f: f.write(datetime.now().isoformat(timespec='seconds')+' '+s+'\n')
    def blob(self,h):
        if h is None:return None
        if not re.fullmatch('[0-9a-f]{64}',h): raise ValueError('Invalid backup hash')
        b=(self.store/'blobs'/h).read_bytes()
        if sha(b)!=h: raise ValueError('Backup damaged: '+h)
        return b
    def saveblob(self,b):
        h=digest(b)
        if h is not None:
            p=self.store/'blobs'/h
            if not p.exists(): atomic(p,b)
            elif self.blob(h)!=b: raise ValueError('Backup mismatch')
        return h
    def state(self):
        if not self.mp.exists():return None
        s=json.loads(self.mp.read_text(encoding='utf-8'))
        if s.get('root')!=str(self.root) or s.get('version')!=1:raise ValueError('Backup belongs to another installation/version.')
        for k in ('original','current'):
            if set(s[k])!=set(TARGETS):raise ValueError('Invalid backup manifest')
        if 'pending' in s and set(s['pending'])!=set(TARGETS):raise ValueError('Invalid pending transaction')
        return s
    def save(self,s): atomic(self.mp,json.dumps(s,ensure_ascii=False,indent=2).encode('utf-8'))
    def snapshot(self):return {k:read(self.root/k) for k in TARGETS}
    def hashes(self,snap):return {k:digest(v) for k,v in snap.items()}
    def baseline(self,snap):
        problems=[]
        self.note('Steam Build ID: '+str(build_id(self.root) or 'unavailable')+' | reference: '+BUILD+' (informational)')
        for k,v in EXPECTED.items():
            b=read(self.root/k) if k==FNT else snap[k]
            if digest(b)!=v:problems.append(k+' | expected '+v+' | actual '+str(digest(b)))
        for k in EXTRAS:
            if snap[k] is not None:problems.append('Unexpected existing custom file: '+k)
        if problems:raise RuntimeError('Original files do not match alpha baseline. No changes.\n'+'\n'.join(problems))
    def preflight(self):
        s=self.state(); snap=self.snapshot(); hashes=self.hashes(snap)
        if s:
            if 'pending' in s:raise RuntimeError('Interrupted transaction. Use Restore to recover.')
            if hashes!=s['current']:raise RuntimeError('Files changed outside this program. No overwrite. Check log / Steam update.')
            orig={k:self.blob(v) for k,v in s['original'].items()}
            if any(digest(orig[k])!=EXPECTED[k] for k in EXPECTED if k!=FNT):raise RuntimeError('Original backup does not match baseline.')
            if any(orig[k] is not None for k in EXTRAS):raise RuntimeError('Unexpected backup file.')
            self.note('Steam Build ID: '+str(build_id(self.root) or 'unavailable')+' | reference: '+BUILD+' (informational)')
            if digest(read(self.root/FNT))!=EXPECTED[FNT]:raise RuntimeError('Unexpected FNT. No changes.')
            return s,snap,orig
        self.baseline(snap); return None,snap,snap
    def commit(self,s,snap,orig,desired):
        game_closed()
        if self.hashes(self.snapshot())!=self.hashes(snap):raise RuntimeError('Files changed during conversion. No changes.')
        current={k:self.saveblob(v) for k,v in snap.items()}; original={k:self.saveblob(v) for k,v in orig.items()}; target={k:self.saveblob(v) for k,v in desired.items()}
        journal={'version':1,'root':str(self.root),'original':original,'current':current,'pending':target}; self.save(journal)
        try:
            for k in TARGETS:
                if current[k]==target[k]:continue
                if digest(read(self.root/k))!=current[k]:raise RuntimeError('File changed during write: '+k)
                atomic(self.root/k,desired[k])
            if self.hashes(self.snapshot())!=target:raise RuntimeError('Write verification failed')
        except Exception:
            # Leave journal intact if automatic rollback cannot safely finish.
            try:
                self.recover(to_original=False)
            except Exception as exc: self.note('ROLLBACK BLOCKED: '+str(exc))
            raise
        journal['current']=target; journal.pop('pending'); self.save(journal)
    def recover(self,to_original=True):
        game_closed(); s=self.state()
        if not s:return False
        snap=self.snapshot(); hashes=self.hashes(snap)
        # All files must be known original/current/pending versions before any overwrite.
        for k in TARGETS:
            valid={s['original'][k],s['current'][k]}
            if 'pending' in s:valid.add(s['pending'][k])
            if hashes[k] not in valid: raise RuntimeError('External change; refusing restore: '+k)
        target=s['original'] if to_original else s['current']; desired={k:self.blob(v) for k,v in target.items()}
        # Maintain recovery journal across interruption of restore itself.
        if 'pending' not in s: s['pending']=target; self.save(s)
        for k in TARGETS:
            if hashes[k]!=target[k]:
                if digest(read(self.root/k))!=hashes[k]:raise RuntimeError('External change during restore: '+k)
                atomic(self.root/k,desired[k])
        if self.hashes(self.snapshot())!=target:raise RuntimeError('Restore verification failed')
        s['current']=target; s.pop('pending',None); self.save(s)
        self.note('Restored '+('original' if to_original else 'previous state'));return True
    def apply(self,fontpath,progress=lambda x:None):
        game_closed(); s,snap,orig=self.preflight(); progress('Checking and normalizing source font...')
        source=normalize(Path(fontpath).read_bytes()); progress('Creating UI font and Korean fallback...')
        named=alias(source,'AoE2CustomUI','AoE2CustomUI'); malgun=alias(source,'Malgun Gothic','MalgunGothic')
        desired=dict(orig)
        for rel in EXTRAS:desired[rel]=named
        for rel in (D+'MalgunGothic.ttf', W+'MalgunGothic.ttf'):desired[rel]=malgun
        for rel in KEYS:desired[rel]=xaml(orig[rel],rel)
        progress('Replacing Georgia/Xbox letters and digits...')
        counts={}
        for rel in (D+'Georgia.ttf',D+'XBOX LOGO.ttf'):desired[rel],counts[rel]=patch(source,orig[rel])
        progress('Rendering small UI atlas...')
        desired[DDS],counts['small_atlas']=convert(orig[DDS],(self.root/FNT).read_bytes(),source)
        progress('Backing up and applying verified files...'); self.commit(s,snap,orig,desired)
        self.note('Applied '+Path(fontpath).name+' '+json.dumps(counts,ensure_ascii=False));return counts
    def status(self):
        s=self.state(); snap=self.snapshot()
        if s and 'pending' in s:return 'Interrupted / use Restore'
        if s and self.hashes(snap)!=s['current']:return 'External changes detected'
        if s and s['current']!=s['original']:return 'Custom font applied'
        self.baseline(snap);return 'Original baseline verified'


def migrate_legacy(session):
    """Called with the new store locked. Copy only verified, referenced legacy blobs."""
    if session.mp.exists(): return False
    legacy=Session(session.root,Path.home()/'Downloads'/'AOE'/'AoE2DE_FontCustomizer_Backup')
    if legacy.store.resolve()==session.store.resolve() or not legacy.mp.exists():return False
    with (legacy.store/'lock').open('a+b') as lock:
        if os.name=='nt':
            import msvcrt
            lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        old=legacy.state()
        if not old:return False
        # A restored old session need not be migrated: the new session verifies the actual baseline.
        if 'pending' not in old and old['original']==old['current']:return False
        for k in TARGETS:
            h=old['original'][k]
            if h!=EXPECTED.get(k):raise ValueError('Legacy backup does not match original baseline: '+k)
        for key in ('original','current','pending'):
            for h in old.get(key,{}).values():
                if h is not None:session.saveblob(legacy.blob(h))
        session.save(old)
        session.note('Migrated verified legacy state from '+str(legacy.store)+'; legacy files left untouched.')
        return True
