"""Retention policy for managed data only. Original/current/journal blobs are protected."""
import json, os, re, shutil
from pathlib import Path
import core
DEFAULTS={'enabled':True,'backups':3,'outputs':3}
SETTINGS=core.BASE/'retention_settings.json'
OPTIONS=('0','1','3','5','10','all')
GEN=re.compile(r'Generation_\d{8}_\d{6}_[a-zA-Z0-9_]{8}')
def valid_policy(p):
    return isinstance(p,dict) and type(p.get('enabled')) is bool and all(p.get(k)=='all' or type(p.get(k)) is int and str(p[k]) in OPTIONS for k in ('backups','outputs'))
def read_settings():
    try:
        p=json.loads(SETTINGS.read_text(encoding='utf-8'))
        if valid_policy(p):return p
        # Invalid settings must not cause unexpected deletion.
        return dict(DEFAULTS,enabled=False)
    except FileNotFoundError:return dict(DEFAULTS)
    except (OSError,ValueError):return dict(DEFAULTS,enabled=False)
def save_settings(p):
    if not valid_policy(p):raise ValueError('Invalid retention policy')
    core.atomic(SETTINGS,json.dumps(p,indent=2).encode('utf-8'))
def keep_recent(items,n):
    return list(items) if n=='all' else list(items[-n:]) if n else []
def size_of(path):
    if not path.exists():return 0
    total=0
    for root,dirs,files in os.walk(path,followlinks=False):
        for name in files:
            p=Path(root)/name
            try:
                if not p.is_symlink():total+=p.stat().st_size
            except OSError:pass
    return total

def unsafe(p):
    # Includes Windows junctions and other reparse points, not just symbolic links.
    try:return p.is_symlink() or bool(getattr(p.lstat(),'st_file_attributes',0)&0x400)
    except FileNotFoundError:return False

def verified_generation(p):
    import atlas, storage_codec as storage
    if not GEN.fullmatch(p.name) or unsafe(p) or not p.is_dir():raise ValueError('Unsafe generation directory')
    meta=p/'generation.json'
    if unsafe(meta) or not meta.is_file() or meta.stat().st_size>65536:raise ValueError('Invalid generation metadata')
    data=json.loads(meta.read_text(encoding='utf-8'))
    families=data.get('families');pages=data.get('pages_per_family');texture=data.get('texture');glyph=data.get('glyph')
    if not isinstance(families,list) or not families or len(set(families))!=len(families) or not set(families)<={'combined','combined_sansserif'} or type(pages) is not int or not 1<=pages<=256 or texture not in (1024,2048,4096) or type(glyph) is not int or not 8<=glyph<=128:raise ValueError('Unexpected generation metadata')
    if {x.name for x in p.iterdir()}!=set(families)|{'generation.json'}:raise ValueError('Unexpected files in generation directory')
    packed=data.get('storage')=='trial-zlib-v1'
    if 'storage' in data and not packed:raise ValueError('Unknown generation storage')
    suffix=storage.SUFFIX if packed else ''
    for g in families:
        sub=p/g;expected={g+'.box'}|{f'{g}_{i:04d}.DDS' for i in range(pages)}
        expected={name+suffix for name in expected}
        if unsafe(sub) or not sub.is_dir() or {x.name for x in sub.iterdir()}!=expected or any(unsafe(x) or not x.is_file() for x in sub.iterdir()):raise ValueError('Unexpected files in generation family')
        box=sub/(g+'.box'+suffix)
        count,np,size=atlas.validate_box(storage.scan(box,capture=storage.BOX_LIMIT,max_size=storage.BOX_LIMIT)[1] if packed else box.read_bytes())
        if np!=pages or size!=glyph or count!=data.get('mappings'):raise ValueError('BOX metadata mismatch')
        for i in range(pages):
            page=sub/(f'{g}_{i:04d}.DDS'+suffix)
            if packed:
                import struct
                length,header,_=storage.scan(page,capture=128,max_size=128+texture*texture*4)
                if len(header)!=128:raise ValueError('Truncated DDS')
                h=struct.unpack('<32I',header)
                if h[0]!=0x20534444 or h[1]!=124 or h[3:6]!=(texture,texture,texture*4) or h[7]!=1 or h[19:27]!=(32,65,0,32,0xff0000,0xff00,0xff,0xff000000) or length!=128+texture*texture*4:raise ValueError('Invalid packed DDS')
            else:atlas.validate_dds(page,texture)
    return True

def read_other_refs(m):
    # Output is shared by installations in this program directory. Never clean a
    # result referenced by another manifest. If another state is unreadable,
    # refuse output deletion rather than guess what it protects.
    refs=set();active=set();folder=m.store.parent
    if unsafe(folder):raise ValueError('Unsafe backup directory')
    if folder.exists():
        for sub in folder.iterdir():
            if not re.fullmatch(r'[0-9a-f]{16}',sub.name) or sub==m.store:continue
            if unsafe(sub):raise ValueError('Unsafe installation backup directory')
            state=sub/'state.json'
            if not state.exists():continue
            if unsafe(state) or not state.is_file():raise ValueError('Unsafe installation manifest')
            data=json.loads(state.read_text(encoding='utf-8'))
            if data.get('storage_trial')!=1:raise ValueError('Incompatible backup manifest in program directory')
            if 'pending' in data:raise RuntimeError('Another installation has an interrupted transaction; output cleanup refused.')
            out=data.get('outputs',[]);act=data.get('active_outputs',{})
            if data.get('version')!=3 or not isinstance(out,list) or not isinstance(act,dict) or any(not isinstance(n,str) or not GEN.fullmatch(n) for n in out) or any(n not in out for n in act.values()):raise ValueError('Unrecognized installation manifest')
            refs.update(out);active.update(act.values())
    return refs,active

def inventory(m,s,policy):
    output=core.BASE/'Output'
    if unsafe(output):raise ValueError('Unsafe Output directory')
    other,other_active=read_other_refs(m)
    current=set(s.get('active_outputs',{}).values());registered=set(s.get('outputs',[]))
    dirs={p.name:p for p in output.iterdir() if p.is_dir() or unsafe(p)} if output.is_dir() else {}
    active=set(dirs)&(current|other_active)
    previous=[n for n in s.get('outputs',[]) if n in dirs and n not in current and n not in other]
    keep=set(keep_recent(previous,policy['outputs']))
    eligible=[];untracked=[];protected=[];reasons={}
    for n,p in dirs.items():
        if n in active:reasons[n]='active';continue
        if n in other:protected.append(n);reasons[n]='other installation';continue
        if n in keep:reasons[n]='retained';continue
        try:verified_generation(p)
        except Exception as e:protected.append(n);reasons[n]=str(e);continue
        if n in registered:eligible.append(n);reasons[n]='eligible'
        else:untracked.append(n);reasons[n]='unregistered'
    return dict(active=sorted(active),previous=previous,eligible=eligible,untracked=untracked,protected=protected,reasons=reasons,missing=sorted(registered-set(dirs)-current-other))

def clean(m,s,policy,original,include_untracked=False):
    if not valid_policy(policy):raise ValueError('Invalid retention policy')
    if 'pending' in s:raise RuntimeError('Interrupted transaction: restore before cleanup.')
    for g,files in s['current'].items():
        if m.scan(g)!=files:raise RuntimeError('Current files differ; cleanup refused: '+g)
    if include_untracked:
        # Verify even unmanaged scopes are original before allowing orphan cleanup.
        for g,files in original.items():
            if m.scan(g)!=s['current'].get(g,files):raise RuntimeError('Unmanaged modification; orphan cleanup refused: '+g)
            if g!='ui' and s['current'].get(g,files)!=files and g not in s.get('active_outputs',{}):raise RuntimeError('Unidentified active generation; orphan cleanup refused: '+g)
    history=keep_recent(s.get('history',[]),policy['backups'])
    protect=set(h for files in original.values() for h in files.values())
    for g,files in s['current'].items():
        for h in set(files.values())|set(original[g].values()):m.blob(h)
        protect.update(files.values())
    for entry in history:
        for files in entry.values():
            for h in files.values():m.blob(h);protect.add(h)
    removed_blobs=removed_outputs=freed=0
    if m.mp.exists():
        s['history']=history;m.save(s)
        folder=m.store/'blobs'
        if policy['backups']!='all' and folder.is_dir() and not unsafe(folder):
            for p in folder.iterdir():
                if re.fullmatch(r'[0-9a-f]{64}',p.name) and p.name not in protect and p.is_file() and not unsafe(p):
                    from manager import digest
                    try:m.blob(p.name)
                    except (ValueError,RuntimeError,OSError):continue
                    else:
                        sz=p.stat().st_size;p.unlink();removed_blobs+=1;freed+=sz
    output=core.BASE/'Output'
    info=inventory(m,s,policy)
    # Missing inactive records should not consume retention slots. Keep any
    # active reference even if its external copy has been manually removed.
    for n in info['missing']:
        s['outputs'].remove(n)
    if info['missing'] and m.mp.exists():m.save(s)
    for n in info['eligible']+(info['untracked'] if include_untracked else []):
        p=output/n
        try:
            verified_generation(p)
            sz=size_of(p);shutil.rmtree(p);removed_outputs+=1;freed+=sz
            if n in s.get('outputs',[]):s['outputs'].remove(n);m.save(s)
            m.log('Removed generation: '+n)
        except Exception as e:
            m.log('Generation kept or cleanup incomplete: '+n+' | '+str(e))
    for n in info['protected']+([] if include_untracked else info['untracked']):m.log('Generation kept: '+n+' | '+info['reasons'][n])
    log=m.legacy.log;previous_log=log.with_name('activity.previous.log')
    if log.is_file() and not unsafe(log) and log.stat().st_size>5*1024*1024 and not unsafe(previous_log):os.replace(log,previous_log)
    m.log(f'Cleanup: {removed_blobs} unreferenced blobs, {removed_outputs} previous generations removed; {freed} bytes freed.')
    return removed_blobs,removed_outputs,freed
