"""Unified, journaled file management. No game files are bundled."""
import hashlib, json, os, re, shutil, tempfile, time, uuid
from pathlib import Path
from contextlib import contextmanager
import core, atlas, retention, storage_codec as storage
BASE=core.BASE
ATLAS=json.loads((core.RESOURCES/'atlas_baseline.json').read_text(encoding='utf-8'))
FAMILIES=('combined','combined_sansserif')
GROUPS=('ui',)+FAMILIES
S=core.S
ORIGINAL={'ui':{k:v for k,v in core.EXPECTED.items() if k!=core.FNT}}
for f in FAMILIES:
    ORIGINAL[f]={k:v for k,v in ATLAS.items() if re.fullmatch(re.escape(S+f)+r'(?:\.box|_\d{4}\.DDS)',k,re.I)}
HASH=re.compile(r'[0-9a-f]{64}')
def digest(p):
    if not p.exists(): return None
    if not p.is_file() or p.is_symlink(): raise ValueError('Not a regular file: '+str(p))
    h=hashlib.sha256()
    with p.open('rb') as r:
        for b in iter(lambda:r.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def valid_name(g,k):
    if g=='ui': return k in core.TARGETS
    return bool(re.fullmatch(re.escape(S+g)+r'(?:\.box|_\d{4}\.DDS)',k))
def canonical(g,n):
    m=re.fullmatch(re.escape(g)+r'(\.box|_\d{4}\.dds)',n,re.I)
    if not m:return None
    suffix=m.group(1)
    return S+g+('.box' if suffix.lower()=='.box' else suffix[:-4]+'.DDS')
def copy_atomic(source,target,expected):
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.aoe2font_',suffix='.tmp',dir=target.parent)
    try:
        with os.fdopen(fd,'wb') as w,source.open('rb') as r:
            shutil.copyfileobj(r,w,1024*1024);w.flush();os.fsync(w.fileno())
        if digest(Path(tmp))!=expected:raise RuntimeError('Copy hash mismatch: '+str(target))
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
@contextmanager
def locked(store):
    store.mkdir(parents=True,exist_ok=True)
    with (store/'lock').open('a+b') as f:
        f.seek(0);f.write(b'0');f.flush();f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
class Manager:
    def __init__(self,root,backup_root=None,log=print):
        self.legacy=core.Session(root,backup_root)
        self.root=self.legacy.root;self.store=self.legacy.store;self.mp=self.legacy.mp
        self.log_callback=log
        self._build_observed=False;self._observed_build=None
        self.fontdir=self.root/S
        if not self.fontdir.is_dir():raise ValueError('Missing game fonts directory')
    def log(self,s):
        self.legacy.note(str(s));self.log_callback(str(s))
    def check_build(self):
        # Build IDs describe the Steam package, not the managed file bytes.
        # Only a change during this operation is unsafe; an initially different
        # or missing ID is informational. All file and backup checks still apply.
        actual=core.build_id(self.root)
        if self._build_observed:
            if actual!=self._observed_build:
                raise RuntimeError('Steam build changed during operation; no further writes. Check game files before restoring.')
            return
        self._build_observed=True;self._observed_build=actual
        self.log('Steam Build ID: '+str(actual or 'unavailable')+' | reference: '+core.BUILD)
        if actual!=core.BUILD:
            self.log('Build differs or is unavailable; compatibility determined by managed-file and backup checks, not the build ID. Game engine compatibility is not guaranteed.')
    def paths(self,g):
        if g=='ui':return {k:self.root/k for k in core.TARGETS if (self.root/k).exists()}
        result={}
        for p in self.fontdir.iterdir():
            k=canonical(g,p.name)
            if k:
                if k in result:raise ValueError('Duplicate case-insensitive filename: '+k)
                result[k]=p
        return result
    def scan(self,g):
        return {k:digest(p) for k,p in self.paths(g).items()}
    def retained_results(self,s):
        # Metadata only: no new protected blobs and no change to retention counts.
        snapshots=[s['current']]+s.get('history',[])
        records={}
        for ident,record in s.get('result_records',{}).items():
            maps={g:m for g,m in record['groups'].items()
                  if m!=ORIGINAL[g] and any(entry.get(g)==m for entry in snapshots)}
            if maps:records[ident]={**record,'groups':maps}
        return records
    def save(self,s):
        if 'result_records' in s:s['result_records']=self.retained_results(s)
        core.atomic(self.mp,json.dumps(s,ensure_ascii=False,indent=2,sort_keys=True).encode('utf-8'))
    def validate_map(self,g,m):
        if not isinstance(m,dict) or any(not valid_name(g,k) or not isinstance(h,str) or not HASH.fullmatch(h) for k,h in m.items()):
            raise ValueError('Invalid manifest mapping: '+g)
        if g=='ui':
            if not set(ORIGINAL[g])<=set(m):raise ValueError('Incomplete UI mapping')
        else:
            box=S+g+'.box'
            if box not in m or len(m)<2:raise ValueError('Incomplete atlas mapping')
            if len(m)>257 or set(m)!={box}|{S+g+f'_{i:04d}.DDS' for i in range(len(m)-1)}:raise ValueError('Invalid atlas page list')
    def validate_state(self,s):
        if s.get('version')!=3 or s.get('storage_trial')!=1 or s.get('root')!=str(self.root):raise ValueError('Incompatible backup format or game path. Restore with the previous version before switching to a new program folder.')
        current=s.get('current')
        if not isinstance(current,dict) or not set(current)<=set(GROUPS):raise ValueError('Invalid backup scope')
        for g,m in current.items():self.validate_map(g,m)
        if 'pending' in s:
            q=s['pending']
            if not isinstance(q,dict) or set(q)!= {'before','after'} or not q['before'] or set(q['before'])!=set(q['after']) or not set(q['before'])<=set(current):raise ValueError('Invalid journal')
            for g in q['before']:
                self.validate_map(g,q['before'][g]);self.validate_map(g,q['after'][g])
                if current[g]!=q['before'][g]:raise ValueError('Journal mismatch')
        history=s.get('history',[])
        if not isinstance(history,list):raise ValueError('Invalid backup history')
        for entry in history:
            if not isinstance(entry,dict) or not entry or not set(entry)<=set(current):raise ValueError('Invalid history scope')
            for g,m in entry.items():self.validate_map(g,m)
        outputs=s.get('outputs',[]);active=s.get('active_outputs',{})
        if not isinstance(outputs,list) or any(not isinstance(n,str) or not retention.GEN.fullmatch(n) for n in outputs) or len(set(outputs))!=len(outputs):raise ValueError('Invalid generation history')
        if not isinstance(active,dict) or not set(active)<=set(FAMILIES) or any(n not in outputs for n in active.values()):raise ValueError('Invalid current generation reference')
        records=s.get('result_records',{})
        if not isinstance(records,dict):raise ValueError('Invalid result metadata')
        for ident,r in records.items():
            if not isinstance(ident,str) or not HASH.fullmatch(ident) or not isinstance(r,dict) or set(r)!= {'font','created','groups','generation','settings'}:raise ValueError('Invalid result record')
            if not isinstance(r['font'],str) or not isinstance(r['created'],str) or not isinstance(r['groups'],dict) or not r['groups'] or not set(r['groups'])<=set(GROUPS):raise ValueError('Invalid result label/scope')
            if r['generation'] is not None and (not isinstance(r['generation'],str) or not retention.GEN.fullmatch(r['generation'])):raise ValueError('Invalid result generation')
            if not isinstance(r['settings'],dict):raise ValueError('Invalid result settings')
            for g,m in r['groups'].items():self.validate_map(g,m)
        return s
    def load(self):
        # Keep the tested storage schema and reject incompatible backups; no automatic migration.
        if not self.mp.exists():return {'version':3,'storage_trial':1,'root':str(self.root),'current':{}}
        return self.validate_state(json.loads(self.mp.read_text(encoding='utf-8')))
    def blob(self,h):
        if not HASH.fullmatch(h):raise ValueError('Invalid blob hash')
        p=self.store/'blobs'/h
        try:
            if storage.is_packed(p):
                if any(h in m.values() for m in ORIGINAL.values()):raise ValueError('Original backup must remain raw')
                storage.scan(p,h)
            elif digest(p)!=h:raise ValueError('Hash mismatch')
        except (OSError,ValueError,storage.zlib.error) as e:raise RuntimeError('Missing/damaged backup: '+h) from e
        return p
    def blob_size(self,h):
        p=self.blob(h)
        return storage.scan(p,h)[0] if storage.is_packed(p) else p.stat().st_size
    def copy_blob(self,h,target):
        p=self.blob(h)
        if storage.is_packed(p):storage.unpack(p,target,h)
        else:copy_atomic(p,target,h)
    def stash_file(self,p,h,compress=False):
        dest=self.store/'blobs'/h
        if dest.exists():self.blob(h)
        elif compress and not any(h in m.values() for m in ORIGINAL.values()):storage.pack(p,dest,h)
        else:copy_atomic(p,dest,h)
        return h
    def stash_bytes(self,b):
        h=hashlib.sha256(b).hexdigest();p=self.store/'blobs'/h
        if p.exists():self.blob(h)
        else:core.atomic(p,b)
        return h
    def preflight(self,s,groups):
        self.check_build()
        if 'pending' in s:raise RuntimeError('Interrupted transaction. Use Restore before applying.')
        before={}
        for g in groups:
            actual=self.scan(g);expected=s['current'].get(g,ORIGINAL[g])
            if actual!=expected:
                differences=[k for k in sorted(set(actual)|set(expected)) if actual.get(k)!=expected.get(k)]
                raise RuntimeError('External change / baseline mismatch: '+g+'\n'+'\n'.join(differences)+'\nRestore original game files or use the backup belonging to the active version.')
            if g=='ui' and digest(self.root/core.FNT)!=core.EXPECTED[core.FNT]:raise RuntimeError('Unexpected basic_bold_16.fnt')
            before[g]=actual
            self.log(g+': managed file hashes match expected state.')
        return before
    def ensure_backups(self,s,before):
        for g,m in before.items():
            paths=self.paths(g)
            if g not in s['current']:
                # On first use preflight requires exact original bytes, never adopts a mod.
                for k,h in ORIGINAL[g].items():self.stash_file(paths[k],h)
            for h in ORIGINAL[g].values():self.blob(h)
            for k,h in m.items():self.stash_file(paths[k],h)
    def prepare_ui(self,font,progress):
        # Same conversion steps as core.Session.apply in Alpha 0.5.
        orig={k:self.blob(h).read_bytes() for k,h in ORIGINAL['ui'].items()}
        orig.update({k:None for k in core.EXTRAS})
        progress('Checking and normalizing source font...')
        source=core.normalize(Path(font).read_bytes());progress('Creating UI font and Korean fallback...')
        named=core.alias(source,'AoE2CustomUI','AoE2CustomUI');malgun=core.alias(source,'Malgun Gothic','MalgunGothic')
        desired=dict(orig)
        for rel in core.EXTRAS:desired[rel]=named
        for rel in (core.D+'MalgunGothic.ttf',core.W+'MalgunGothic.ttf'):desired[rel]=malgun
        for rel in core.KEYS:desired[rel]=core.xaml(orig[rel],rel)
        progress('Replacing Georgia/Xbox letters and digits...')
        counts={}
        for rel in (core.D+'Georgia.ttf',core.D+'XBOX LOGO.ttf'):desired[rel],counts[rel]=core.patch(source,orig[rel])
        progress('Rendering small UI atlas...')
        desired[core.DDS],counts['small_atlas']=core.convert(orig[core.DDS],(self.root/core.FNT).read_bytes(),source)
        progress(str(counts))
        return {k:self.stash_bytes(b) for k,b in desired.items() if b is not None}
    def prepare_atlas(self,out,g,texture,glyph):
        folder=Path(out)/g
        count,pages,size=atlas.validate_box((folder/(g+'.box')).read_bytes())
        if size!=glyph:raise ValueError('Unexpected glyph size')
        expected={g+'.box'}|{f'{g}_{i:04d}.DDS' for i in range(pages)}
        if {p.name for p in folder.iterdir()}!=expected:raise ValueError('Unexpected generated file list')
        for i in range(pages):atlas.validate_dds(folder/f'{g}_{i:04d}.DDS',texture)
        result={}
        for n in sorted(expected):
            p=folder/n;h=digest(p);result[S+n]=self.stash_file(p,h,compress=True)
        self.log(f'{g}: {count} mappings, {pages} DDS')
        return result
    def write_groups(self,before,after):
        # Validate the complete journal before touching a single game file.
        core.game_closed();self.check_build()
        actual={}
        for g in before:
            if g=='ui' and digest(self.root/core.FNT)!=core.EXPECTED[core.FNT]:raise RuntimeError('Unexpected basic_bold_16.fnt')
            for h in ORIGINAL[g].values():self.blob(h)
            actual[g]=self.scan(g)
            if not set(actual[g])<=set(before[g])|set(after[g]):raise RuntimeError('Unknown external file; no overwrite: '+g)
            for k in set(before[g])|set(after[g]):
                if actual[g].get(k) not in (before[g].get(k),after[g].get(k)):raise RuntimeError('Unknown external change: '+k)
            for h in set(before[g].values())|set(after[g].values()):self.blob(h)
        # Install pages first, BOX last; remove obsolete pages after new BOX.
        for g,target in after.items():
            paths=self.paths(g)
            keys=sorted(set(actual[g])|set(target),key=lambda k:(0 if k in target and not k.endswith('.box') else 1 if k in target else 2,k))
            for k in keys:
                a=actual[g].get(k);h=target.get(k)
                if a==h:continue
                core.game_closed();self.check_build()
                p=paths.get(k,self.root/k)
                if digest(p)!=a:raise RuntimeError('File changed during write: '+k)
                if h is None:p.unlink()
                else:self.copy_blob(h,p)
        for g,m in after.items():
            if self.scan(g)!=m:raise RuntimeError('Write verification failed: '+g)
    def commit(self,s,before,after,output=None,record=None,record_id=None):
        core.game_closed();self.check_build()
        for g,m in before.items():
            if g=='ui' and digest(self.root/core.FNT)!=core.EXPECTED[core.FNT]:raise RuntimeError('Unexpected basic_bold_16.fnt')
            if self.scan(g)!=m:raise RuntimeError('Files changed during conversion: '+g)
            self.validate_map(g,after[g])
            for h in set(m.values())|set(after[g].values()):self.blob(h)
        # Check temporary-copy headroom before changing game files.
        # Conservative: allow all new files while old files are still present.
        needed=sum(self.blob_size(h) for g,m in after.items() for k,h in m.items() if before[g].get(k)!=h)
        if shutil.disk_usage(self.root).free<needed:raise RuntimeError('Insufficient free space for safe file replacement.')
        s['current'].update(before);s['pending']={'before':before,'after':after};self.save(s)
        try:self.write_groups(before,after)
        except Exception:
            try:
                self.write_groups(after,before)
                s.pop('pending');self.save(s);self.log('Rolled back interrupted write.')
            except Exception as e:self.log('Rollback blocked; use Restore after resolving error: '+str(e))
            raise
        s['current'].update(after);s.pop('pending')
        if before!=after:s.setdefault('history',[]).append(before)
        active=s.setdefault('active_outputs',{})
        for g in after:
            if g in FAMILIES:
                if output is not None:active[g]=output.name
                else:active.pop(g,None)
        if output is not None and output.name not in s.setdefault('outputs',[]):s['outputs'].append(output.name)
        if record is not None:
            # Content-addressed operation ID avoids duplicate entries for identical results.
            ident=hashlib.sha256(json.dumps(after,sort_keys=True).encode('utf-8')).hexdigest()
            s.setdefault('result_records',{})[ident]={**record,'groups':after,'generation':output.name if output is not None else None}
        if record_id is not None and output is not None:s['result_records'][record_id]['generation']=output.name
        self.save(s)
    def cleanup(self,manual=False,include_untracked=False):
        policy=retention.read_settings()
        if not manual and not policy['enabled']:return
        self.check_build()
        return retention.clean(self,self.load(),policy,ORIGINAL,include_untracked=manual and include_untracked)
    def auto_cleanup(self):
        try:self.cleanup()
        except Exception as e:
            self.log('Cleanup skipped or incomplete; applied/restored files are unchanged: '+str(e))
            return False
        return True
    def apply(self,groups,font,cfg):
        core.game_closed();s=self.load();before=self.preflight(s,groups)
        if Path(font).suffix.lower() not in ('.ttf','.otf'):raise ValueError('Select a TTF or OTF font.')
        self.ensure_backups(s,before)
        result=None;after={}
        # UI retains immutable snapshot; atlas uses the original source path as in 0.5.
        with tempfile.TemporaryDirectory(prefix='font_input_',dir=self.store) as tmp:
            source=Path(font).resolve(strict=True);source_hash=digest(source)
            f=Path(tmp)/source.name;shutil.copyfile(source,f)
            if digest(f)!=source_hash:raise RuntimeError('Source font changed during copy')
            if 'ui' in groups:after['ui']=self.prepare_ui(f,self.log)
            families=tuple(g for g in groups if g!='ui')
            if families:
                storage.safe_directory(BASE/'Output')
                args=(float(cfg['scale']),float(cfg['offset']),int(cfg['texture']),int(cfg['glyph']),int(cfg['space']))
                self.log('Atlas source SHA-256: '+source_hash)
                self.log('Atlas arguments (scale, offset, texture, glyph, space): '+repr(args))
                for n in ('AtlasGenerator.cs','GenerateAtlas.ps1','atlas.py'):self.log(n+' SHA-256: '+digest(core.RESOURCES/n))
                if digest(source)!=source_hash:raise RuntimeError('Source font changed before generation')
                result=atlas.generate(source,*args,families,self.log)
                if digest(source)!=source_hash:raise RuntimeError('Source font changed during generation')
                for g in families:
                    after[g]=self.prepare_atlas(result,g,int(cfg['texture']),int(cfg['glyph']))
                    for name,h in after[g].items():self.log(name+' SHA-256: '+h)
        self.log('Applying verified files...')
        settings=json.loads((result/'generation.json').read_text(encoding='utf-8')) if result else {}
        record={'font':Path(font).name,'created':time.strftime('%Y-%m-%d %H:%M:%S'),'settings':settings}
        if result is not None:
            raw=result
            result=self.create_packed_output(settings,after)
            retention.verified_generation(raw)
            shutil.rmtree(raw)
        self.commit(s,before,after,result,record)
        self.log('Applied: '+Path(font).name+' | '+', '.join(groups))
        self.auto_cleanup()
        return result
    def list_results(self):
        s=self.load()
        if 'pending' in s:raise RuntimeError('Interrupted transaction. Use Restore before applying.')
        return sorted(self.retained_results(s).items(),key=lambda item:(item[1]['created'],item[0]),reverse=True)
    def result_output(self,s,record,after):
        families=[g for g in FAMILIES if g in after]
        if not families:return None
        output=BASE/'Output'
        if retention.unsafe(output):raise ValueError('Unsafe Output directory')
        output.mkdir(exist_ok=True)
        name=record['generation']
        if name and name in s.get('outputs',[]):
            existing=output/name
            if existing.exists():
                retention.verified_generation(existing)
                for g in families:
                    for k,h in after[g].items():
                        p=existing/g/(Path(k).name+storage.SUFFIX)
                        storage.scan(p,h)
                return existing
        return self.create_packed_output(record['settings'],after)
    def create_packed_output(self,settings,after):
        families=[g for g in FAMILIES if g in after]
        output=BASE/'Output'
        if retention.unsafe(output):raise ValueError('Unsafe Output directory')
        output.mkdir(exist_ok=True)
        settings=dict(settings);settings['families']=families;settings['storage']='trial-zlib-v1'
        final=output/('Generation_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8])
        staging=Path(tempfile.mkdtemp(prefix='.pending_',dir=output))
        try:
            for g in families:
                folder=staging/g;folder.mkdir()
                for k,h in after[g].items():
                    p=self.blob(h);dest=folder/(Path(k).name+storage.SUFFIX)
                    if storage.is_packed(p):copy_atomic(p,dest,digest(p));storage.scan(dest,h)
                    else:storage.pack(p,dest,h)
            (staging/'generation.json').write_text(json.dumps(settings,ensure_ascii=False,indent=2),encoding='utf-8')
            staging.rename(final)
            try:retention.verified_generation(final)
            except Exception:shutil.rmtree(final);raise
            return final
        finally:
            if staging.exists():shutil.rmtree(staging)
    def reapply(self,ident,expected):
        core.game_closed();s=self.load()
        record=self.retained_results(s).get(ident)
        if record is None or record['groups']!=expected:raise RuntimeError('Saved result changed or is no longer retained. Reopen the list.')
        after=record['groups'];groups=tuple(g for g in GROUPS if g in after)
        before=self.preflight(s,groups)
        for files in after.values():
            for h in files.values():self.blob(h)
        self.ensure_backups(s,before)
        result=self.result_output(s,record,after)
        # Use the normal journal. As with an ordinary apply, a failed operation
        # may leave a verified unregistered output for the existing manual cleanup.
        self.commit(s,before,after,result,record_id=ident)
        self.log('Reapplied saved result: '+record['font']+' | '+', '.join(groups))
        self.auto_cleanup()
        return result
    def restore(self,groups):
        core.game_closed();self.check_build();s=self.load()
        recovered=False
        if 'pending' in s:
            # Recover the entire interrupted transaction first, even for a single-scope request.
            q=s['pending'];self.write_groups(q['after'],q['before'])
            s.pop('pending');self.save(s);recovered=True;self.log('Recovered interrupted transaction to previous state.')
        for g in groups:
            if g not in s['current'] and self.scan(g)!=ORIGINAL[g]:
                raise RuntimeError('Unmanaged modified files: '+g+'; restore using the original backup or Steam integrity check.')
        selected=tuple(g for g in groups if g in s['current'])
        if not selected:
            if recovered:self.auto_cleanup()
            return recovered
        before=self.preflight(s,selected)
        after={g:ORIGINAL[g] for g in selected}
        if before==after:
            if recovered:self.auto_cleanup()
            return recovered
        self.ensure_backups(s,before)
        self.commit(s,before,after);self.log('Restored: '+', '.join(selected));self.auto_cleanup();return True
    def status(self):
        self.check_build();s=self.load()
        if 'pending' in s:return 'interrupted'
        keys=[]
        for g in GROUPS:
            actual=self.scan(g);expected=s['current'].get(g,ORIGINAL[g])
            if actual!=expected or (g=='ui' and digest(self.root/core.FNT)!=core.EXPECTED[core.FNT]):
                key='external'
                for k in sorted(set(actual)|set(expected)):
                    if actual.get(k)!=expected.get(k):self.log('Mismatch: '+k)
            else:key='custom' if actual!=ORIGINAL[g] else 'original'
            self.log(g+': '+key);keys.append(key)
        return 'external' if 'external' in keys else 'custom' if 'custom' in keys else 'original'
