import hashlib, io, struct, unicodedata
from pathlib import Path
def sha(b): return hashlib.sha256(b).hexdigest()
DDS_SHA='935368e992eceb819b5c2263422a5500222188feaeab6f6976e75c47a3d79e52'
FNT_SHA='ff1d4fce9cf6d67055baeb851d5580d7c51a67f36f19596f094fe9596730a79b'
def patch(source, original):
    from fontTools.ttLib import TTFont
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    s = TTFont(io.BytesIO(source)); t = TTFont(io.BytesIO(original))
    sc, tc = s.getBestCmap(), t.getBestCmap()
    assert all(cp in sc and cp in tc for cp in range(48,58)), 'Digits missing'
    assert 'glyf' in s and ('glyf' in t or 'CFF ' in t)
    scale = t['head'].unitsPerEm / s['head'].unitsPerEm
    gs = s.getGlyphSet(); changed = {}; glyf = t['glyf'] if 'glyf' in t else None
    for cp in range(33,127):
        if cp not in sc or cp not in tc: continue
        sn, tn = sc[cp], tc[cp]
        if tn in changed and changed[tn] != sn: raise ValueError('Conflicting glyph aliases: '+tn)
        if tn in changed: continue
        pen = DecomposingRecordingPen(gs); gs[sn].draw(pen)
        advance = round(s['hmtx'][sn][0]*scale)
        if glyf is not None:
            out = TTGlyphPen(None); pen.replay(TransformPen(out,(scale,0,0,scale,0,0)))
            g = out.glyph(); glyf[tn] = g; g.recalcBounds(glyf)
            lsb = getattr(g,'xMin',0)
        else:
            from fontTools.pens.t2CharStringPen import T2CharStringPen
            from fontTools.pens.qu2cuPen import Qu2CuPen
            cff = t['CFF '].cff; cs = cff.topDictIndex[0].CharStrings
            private = cs[tn].private
            width = None if advance == private.defaultWidthX else advance-private.nominalWidthX
            out = T2CharStringPen(width, None)
            pen.replay(TransformPen(Qu2CuPen(out,0.5,all_cubic=True,reverse_direction=True),(scale,0,0,scale,0,0)))
            g = out.getCharString(private=private,globalSubrs=cff.GlobalSubrs)
            cs[tn] = g
            bounds = g.calcBounds(None); lsb = round(bounds[0]) if bounds else 0
        t['hmtx'][tn] = (advance, lsb)
        changed[tn] = sn
    # Remove stale per-glyph device metrics and invalidated signature only.
    for tag in ('DSIG','LTSH','VDMX','hdmx','PCLT'):
        if tag in t: del t[tag]
    out = io.BytesIO(); t.save(out); result = out.getvalue()
    check = TTFont(io.BytesIO(result))
    assert check.getBestCmap() == tc
    assert check.getGlyphOrder() == t.getGlyphOrder()
    assert check['name'].compile(check) == t['name'].compile(t)
    assert all(check['hmtx'][tc[cp]][0] == round(s['hmtx'][sc[cp]][0]*scale) for cp in range(48,58))
    # Xbox-only symbol must retain its original glyph data and metrics.
    if 0x2573 in tc:
        old = TTFont(io.BytesIO(original)); gname = tc[0x2573]
        assert check['glyf'][gname].compile(check['glyf']) == old['glyf'][gname].compile(old['glyf'])
        assert check['hmtx'][gname] == old['hmtx'][gname]
    return result, len(changed)

def rects(f,d):
    if sha(f)!=FNT_SHA or sha(d)!=DDS_SHA: raise RuntimeError('Original font hash mismatch.')
    h,w=struct.unpack_from('<II',d,12); n,r=struct.unpack_from('<II',f,24); start=32+12*r
    if f[:4]!=b'FNT\0' or d[:4]!=b'DDS ' or (w,h,n,r,len(d),len(f))!=(2048,1024,7749,4905,128+2048*1024,370536): raise RuntimeError('Unexpected font layout.')
    occ=bytearray(w*h); result={}
    for i in range(n):
        z=struct.unpack_from('<I9f',f,start+40*i); cp=z[0]
        a,b,c,e=tuple(round(v*m) for v,m in zip(z[6:],(w,h,w,h)))
        if cp in result or not (0<=a<=c<=w and 0<=b<=e<=h): raise RuntimeError('Invalid glyph rectangle.')
        if a<c and b<e:
            for j in range(b,e):
                l=j*w+a; u=j*w+c
                if any(occ[l:u]): raise RuntimeError('Overlapping glyph rectangles.')
                occ[l:u]=b'\1'*(u-l)
        result[cp]=(a,b,c,e)
    return w,h,result

def convert(d,f,source):
    from PIL import Image, ImageFont
    from fontTools.ttLib import TTFont
    w,h,rect=rects(f,d)
    with TTFont(io.BytesIO(source)) as tt: cmap=tt.getBestCmap()
    font=ImageFont.truetype(io.BytesIO(source),96)
    atlas=Image.frombytes('L',(w,h),d[128:]); original=atlas.copy()
    counts={'changed':0,'hangul':0,'ascii':0,'other':0,'preserved':0,'empty':0}
    for cp,(x,y,X,Y) in rect.items():
        ch=chr(cp); a,b=X-x,Y-y
        # Keep non-text symbols, control characters and unmatched glyphs intact.
        if not a or not b or cp not in cmap or not (unicodedata.category(ch)[0] in 'LN' or 33<=cp<=126):
            counts['preserved']+=1; continue
        old=atlas.crop((x,y,X,Y)); oldbox=old.getbbox()
        mask=font.getmask(ch,mode='L'); im=Image.frombytes('L',mask.size,bytes(mask)); bbox=im.getbbox()
        if not oldbox or not bbox:
            counts['empty']+=1; continue
        im=im.crop(bbox); l,t,r,v=oldbox; aw,ah=r-l,v-t
        scale=min(aw/im.width,ah/im.height)
        nw=max(1,min(aw,round(im.width*scale))); nh=max(1,min(ah,round(im.height*scale)))
        im=im.resize((nw,nh),Image.Resampling.LANCZOS)
        if not im.getbbox(): counts['empty']+=1; continue
        tile=Image.new('L',(a,b)); tile.paste(im,(l+(aw-nw)//2,t+(ah-nh)//2))
        if tile.tobytes()==old.tobytes(): counts['preserved']+=1; continue
        atlas.paste(tile,(x,y)); counts['changed']+=1
        counts['hangul' if 0xac00<=cp<=0xd7a3 else 'ascii' if 33<=cp<=126 else 'other']+=1
    result=d[:128]+atlas.tobytes()
    if len(result)!=len(d) or result[:128]!=d[:128] or not counts['changed']: raise RuntimeError('Output validation failed.')
    return result,counts


# Source font normalization. No font binaries are shipped.
def normalize(raw):
    from fontTools.ttLib import TTFont
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    if raw[:4] == b'ttcf': raise ValueError('TTC collections are not supported in alpha.')
    f=TTFont(io.BytesIO(raw),recalcTimestamp=False)
    if any(k in f for k in ('fvar','CFF2','COLR','CBDT','sbix','SVG ')): raise ValueError('Variable/color fonts are not supported in alpha.')
    if 'OS/2' not in f or not f.getBestCmap(): raise ValueError('No supported Unicode mapping/metrics.')
    if not all(cp in f.getBestCmap() for cp in range(48,58)): raise ValueError('Source font must contain ASCII digits 0-9.')
    if 'glyf' not in f:
        if 'CFF ' not in f: raise ValueError('Unsupported outline format.')
        order=f.getGlyphOrder(); gs=f.getGlyphSet(); glyphs={}
        for name in order:
            rec=DecomposingRecordingPen(gs); gs[name].draw(rec)
            p=TTGlyphPen(None); rec.replay(Cu2QuPen(p, max_err=max(0.5,f['head'].unitsPerEm/1000),reverse_direction=True)); glyphs[name]=p.glyph()
        del f['CFF ']
        for tag in ('VORG','DSIG','LTSH','VDMX','hdmx','PCLT'):
            if tag in f: del f[tag]
        f.sfntVersion='\x00\x01\x00\x00'; f['head'].glyphDataFormat=0; f['head'].indexToLocFormat=0
        fb=FontBuilder(font=f); fb.isTTF=True; f.setGlyphOrder(order); fb.setupGlyf(glyphs); fb.setupMaxp()
        post=f['post']; attrs={k:getattr(post,k) for k in ('italicAngle','underlinePosition','underlineThickness','isFixedPitch')}; fb.setupPost(**attrs)
        for name,g in glyphs.items(): f['hmtx'][name]=(f['hmtx'][name][0],getattr(g,'xMin',0))
    if 'DSIG' in f: del f['DSIG']
    out=io.BytesIO(); f.save(out); result=out.getvalue(); check=TTFont(io.BytesIO(result)); assert 'glyf' in check and check.getBestCmap()==f.getBestCmap();return result

def alias(source,family,ps):
    from fontTools.ttLib import TTFont
    f=TTFont(io.BytesIO(source),recalcTimestamp=False)
    # Match the proven single-face, family-name substitution. Keep copyright/license records.
    n=f['name']; keys={1,2,3,4,6,16,17,18,21,22,25}; n.names=[x for x in n.names if x.nameID not in keys]
    for k,v in {1:family,2:'Regular',3:ps+';AoE2Local',4:family,6:ps,16:family,17:'Regular'}.items():
        n.setName(v,k,3,1,1033); n.setName(v,k,1,0,0)
    # A selected face is treated as a standalone regular family, retaining the actual outlines.
    os2=f['OS/2']; os2.usWeightClass=400; os2.fsSelection=(os2.fsSelection & ~((1<<0)|(1<<5)|(1<<9))) | (1<<6)
    f['head'].macStyle &= ~3
    if 'DSIG' in f: del f['DSIG']
    out=io.BytesIO(); f.save(out); result=out.getvalue(); check=TTFont(io.BytesIO(result)); assert check['name'].getDebugName(1)==family and check.getBestCmap()==f.getBestCmap(); return result
