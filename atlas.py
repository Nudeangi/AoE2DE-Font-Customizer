"""Experimental FontGenerator adapter. Generates into a new private output folder only."""
import os, sys, math, re, json, struct, shutil, subprocess, tempfile, time
from pathlib import Path
from runtime_paths import BASE, RESOURCES, system_dll_search
HEADER=struct.Struct('<IIIf'); RECORD=struct.Struct('<6fi3f'); MAP=struct.Struct('<HH')

def validate_box(data, allow_legacy_empty=False):
    if len(data)<16: raise ValueError('Truncated BOX')
    version,count,pages,size=HEADER.unpack_from(data)
    if version!=2 or not 0<count<=65535 or not 0<pages<=256 or not math.isfinite(size) or size<=0 or len(data)!=16+44*count: raise ValueError('Invalid BOX header/length')
    recs=list(RECORD.iter_unpack(data[16:16+40*count])); seen=set()
    for w,h,u,s,v,t,page,x,y,adv in recs:
        if not all(map(math.isfinite,(w,h,u,s,v,t,x,adv))) or (not math.isfinite(y) and not (allow_legacy_empty and w==h==0)) or not (w>=0 and h>=0 and 0<=u<=s<=1 and 0<=v<=t<=1 and 0<=page<pages): raise ValueError('Invalid BOX glyph record')
    ids=set()
    for cp,index in MAP.iter_unpack(data[16+40*count:]):
        if cp in seen or index>=count: raise ValueError('Invalid BOX character mapping')
        seen.add(cp);ids.add(index)
    # Original game BOX may intentionally reuse glyph records; generated files must map one-to-one.
    if not allow_legacy_empty and len(ids)!=count: raise ValueError('Generated BOX mappings are not one-to-one')
    return count,pages,size

def validate_dds(path, texture):
    with path.open('rb') as f: header=f.read(128)
    if len(header)!=128: raise ValueError('Truncated DDS')
    h=struct.unpack('<32I',header)
    if h[0]!=0x20534444 or h[1]!=124 or h[3:6]!=(texture,texture,texture*4) or h[7]!=1 or h[19:27]!=(32,65,0,32,0xff0000,0xff00,0xff,0xff000000) or path.stat().st_size!=128+texture*texture*4: raise ValueError('Invalid generated DDS: '+path.name)

def validate_generated(folder, texture):
    folder=Path(folder); count,pages,size=validate_box((folder/'combined.box').read_bytes())
    expected={'combined.box'}|{f'combined_{i:04d}.DDS' for i in range(pages)}
    if {p.name for p in folder.iterdir()}!=expected: raise ValueError('Generated file set does not match BOX page count')
    for i in range(pages): validate_dds(folder/f'combined_{i:04d}.DDS',texture)
    return count,pages,size

def generate(font, scale, offset, texture=4096, glyph=64, space=8, families=('combined',), progress=print):
    if os.name!='nt': raise RuntimeError('This experimental WPF generator requires Windows.')
    font=Path(font).resolve(strict=True)
    if not font.is_file() or font.suffix.lower() not in ('.ttf','.otf'): raise ValueError('Select a TTF or OTF file')
    if not families or not set(families)<= {'combined','combined_sansserif'} or len(set(families))!=len(families): raise ValueError('Invalid atlas selection')
    scale=float(scale); offset=float(offset); texture=int(texture); glyph=int(glyph); space=int(space)
    if not (0.05<=scale<=2 and -1<=offset<=1 and texture in (1024,2048,4096) and 8<=glyph<=128 and 2<=space<=64): raise ValueError('Invalid generation settings')
    output=BASE/'Output'; output.mkdir(exist_ok=True)
    pending=Path(tempfile.mkdtemp(prefix='.pending_',dir=output)); staging=pending/'render'; staging.mkdir()
    try:
        ps=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        if not ps.is_file(): raise RuntimeError('Windows PowerShell 5.1 not found')
        # No shell interpolation; source font and output path passed as separate arguments.
        args=[str(ps),'-NoProfile','-NonInteractive','-STA','-ExecutionPolicy','Bypass','-File',str(RESOURCES/'GenerateAtlas.ps1'),'-Font',str(font),'-Output',str(staging),'-Texture',str(texture),'-Glyph',str(glyph),'-Space',str(space),'-Scale',str(scale),'-Offset',str(offset)]
        progress('Generating BOX/DDS using WPF...')
        with system_dll_search():
            p=subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,encoding='utf-8',errors='replace',creationflags=0x08000000,timeout=1800)
        if p.stdout: progress(p.stdout.strip())
        if p.stderr: progress(p.stderr.strip())
        if p.returncode: raise RuntimeError('Atlas generator failed (exit '+str(p.returncode)+')')
        count,pages,size=validate_generated(staging,texture)
        if size!=glyph: raise ValueError('Unexpected glyph size in generated BOX')
        for family in families:
            dest=pending/family;dest.mkdir()
            for f in staging.iterdir(): shutil.copyfile(f,dest/f.name.replace('combined',family,1))
        shutil.rmtree(staging)
        meta={'font':font.name,'scale':scale,'offset':offset,'texture':texture,'glyph':glyph,'space':space,'families':list(families),'mappings':count,'pages_per_family':pages}
        (pending/'generation.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
        final=output/('Generation_'+time.strftime('%Y%m%d_%H%M%S')+'_'+pending.name[-8:]);pending.rename(final)
        progress('Verified output: '+str(final));return final
    except BaseException:
        shutil.rmtree(pending,ignore_errors=True);raise

DEFAULTS={'scale':'1.00','offset':'0.00','texture':'4096','glyph':'64','space':'8','normal':True,'sans':False}
SETTINGS=BASE/'atlas_settings.json'
def read_settings():
    try:
        data=json.loads(SETTINGS.read_text(encoding='utf-8'))
        if not isinstance(data,dict):return dict(DEFAULTS)
        return {k:data.get(k,v) if isinstance(data.get(k,v),type(v)) else v for k,v in DEFAULTS.items()}
    except (OSError,ValueError):return dict(DEFAULTS)
def save_settings(data):
    fd,tmp=tempfile.mkstemp(prefix='.atlas_',dir=BASE)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,SETTINGS)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
