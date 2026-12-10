"""Single-file lossless storage. No archive paths or external codecs."""
import hashlib, os, struct, tempfile, zlib
from pathlib import Path

MAGIC=b'A2FZ0001'
HEADER=struct.Struct('<8sQ32s')
LIMIT=128+4096*4096*4
BOX_LIMIT=16+44*65535
CHUNK=256*1024
SUFFIX='.zlib'

def safe_directory(p):
    p=Path(p)
    for q in (p,*p.parents):
        try:st=q.lstat()
        except FileNotFoundError:continue
        if q.is_symlink() or getattr(st,'st_file_attributes',0)&0x400 or not q.is_dir():
            raise ValueError('Unsafe storage directory: '+str(q))
    return p

def safe_file(p):
    p=Path(p)
    # Refuse junctions/symlinks on the file and its ancestors.
    for q in (p,*p.parents):
        st=q.lstat()
        if q.is_symlink() or getattr(st,'st_file_attributes',0)&0x400:
            raise ValueError('Unsafe storage path: '+str(q))
    if not p.is_file():raise ValueError('Not a regular storage file: '+str(p))
    return p

def is_packed(p):
    if not p.exists():return False
    with safe_file(p).open('rb') as f:return f.read(len(MAGIC))==MAGIC

def scan(p, expected=None, writer=None, capture=0, max_size=LIMIT):
    """Stream, enforce hard byte limits, require a complete single zlib stream."""
    p=safe_file(p)
    if p.stat().st_size>LIMIT+1024*1024:raise ValueError('Compressed input exceeds limit')
    with p.open('rb') as r:
        head=r.read(HEADER.size)
        if len(head)!=HEADER.size:raise ValueError('Truncated storage header')
        magic,size,want=HEADER.unpack(head)
        if magic!=MAGIC or not 0<size<=min(LIMIT,max_size):raise ValueError('Invalid storage size/header')
        if expected is not None and want.hex()!=expected:raise ValueError('Storage hash header mismatch')
        d=zlib.decompressobj();h=hashlib.sha256();total=0;prefix=bytearray();consumed=0
        while True:
            block=r.read(CHUNK)
            if not block:break
            consumed+=len(block)
            if consumed>LIMIT+1024*1024:raise ValueError('Compressed input exceeds limit')
            if d.eof:raise ValueError('Trailing compressed data')
            while block:
                data=d.decompress(block,min(CHUNK,size-total+1))
                total+=len(data)
                if total>size or d.unused_data:raise ValueError('Compressed size or trailing data mismatch')
                h.update(data)
                if len(prefix)<capture:prefix.extend(data[:capture-len(prefix)])
                if writer is not None:writer.write(data)
                block=d.unconsumed_tail
        if not d.eof or total!=size or h.digest()!=want:raise ValueError('Incomplete or damaged compressed file')
        return size,bytes(prefix),h.hexdigest()

def atomic_target(target, fn):
    target=Path(target);safe_directory(target.parent);target.parent.mkdir(parents=True,exist_ok=True);safe_directory(target.parent)
    if target.exists() or target.is_symlink():safe_file(target)
    fd,tmp=tempfile.mkstemp(prefix='.aoe2trial_',suffix='.tmp',dir=target.parent)
    try:
        with os.fdopen(fd,'wb') as w:fn(w);w.flush();os.fsync(w.fileno())
        return Path(tmp)
    except BaseException:
        Path(tmp).unlink(missing_ok=True);raise

def pack(source,target,expected):
    source=safe_file(source);size=source.stat().st_size
    if not 0<size<=LIMIT:raise ValueError('Unsupported generated file size')
    def write(w):
        w.write(HEADER.pack(MAGIC,size,bytes.fromhex(expected)))
        c=zlib.compressobj(6);h=hashlib.sha256();n=0
        with source.open('rb') as r:
            for b in iter(lambda:r.read(CHUNK),b''):
                n+=len(b)
                if n>size:raise ValueError('Source grew during compression')
                h.update(b);w.write(c.compress(b))
        w.write(c.flush())
        if n!=size or h.hexdigest()!=expected:raise ValueError('Source changed during compression')
    tmp=atomic_target(target,write)
    try:scan(tmp,expected);os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)

def unpack(source,target,expected):
    tmp=atomic_target(target,lambda w:scan(source,expected,writer=w))
    try:os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)
