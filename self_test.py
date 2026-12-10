"""Non-destructive build smoke test: no game installation is opened or modified."""
import hashlib
import io
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path


def test_font(cff=False):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    names = ['.notdef'] + ['g%d' % i for i in range(48, 58)] + ['g65']
    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({int(n[1:]): n for n in names[1:]})
    shapes = {}
    for n in names:
        p = T2CharStringPen(600, None) if cff else TTGlyphPen(None)
        if n != '.notdef':
            p.moveTo((50, 0)); p.lineTo((500, 0)); p.lineTo((500, 700)); p.lineTo((50, 700)); p.closePath()
        shapes[n] = p.getCharString() if cff else p.glyph()
    if cff:
        fb.setupCFF('AoE2Test', {'FullName': 'AoE2 Test', 'FamilyName': 'AoE2 Test', 'Weight': 'Regular'}, shapes, {})
    else:
        fb.setupGlyf(shapes)
    fb.setupHorizontalMetrics({n: (600, 50 if n != '.notdef' else 0) for n in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({'familyName': 'AoE2 Test', 'styleName': 'Regular', 'uniqueFontIdentifier': 'AoE2 Test', 'fullName': 'AoE2 Test', 'psName': 'AoE2Test'})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    out = io.BytesIO(); fb.save(out); return out.getvalue()


def test_pillow_atlas_conversion():
    # Exercise the real conversion path with synthetic pixel data. Only the
    # game-specific layout/hash parser is substituted; no game files are needed.
    from unittest.mock import patch
    from PIL import Image
    import converters
    width, height = 48, 24
    original = Image.new('L', (width, height))
    original.paste(128, (2, 3, 14, 19))
    original.paste(192, (26, 3, 38, 19))
    header = bytes(128)
    dds = header + original.tobytes()
    layout = (width, height, {65: (0, 0, 24, 24), 0x2603: (24, 0, 48, 24)})
    for cff in (False, True):
        source = converters.normalize(test_font(cff))
        with patch.object(converters, 'rects', return_value=layout):
            output, counts = converters.convert(dds, b'', source)
        assert len(output) == len(dds) and output[:128] == header
        assert counts['changed'] == 1 and counts['preserved'] == 1
        converted = Image.frombytes('L', (width, height), output[128:])
        assert converted.crop((0, 0, 24, 24)).getbbox()
        assert converted.crop((24, 0, 48, 24)).tobytes() == original.crop((24, 0, 48, 24)).tobytes()


def test_game_process_guard():
    from core import check_game_processes
    import csv
    def listing(*names):
        buf=io.StringIO()
        writer=csv.writer(buf,quoting=csv.QUOTE_ALL)
        for pid,name in enumerate(names,100):
            writer.writerow((name,str(pid),'Console','1','10,000 K'))
        return buf.getvalue()
    for names in (('AoE2DE_Font_Customizer.exe',),
                  ('AoE2DE_Font_Customizer.exe','aoe2de_helper.exe','python.exe'),
                  ('AOE2DE_S.exe.bak','NotAoE2DE.exe')):
        check_game_processes(listing(*names))
    check_game_processes('\r\n'+listing('AoE2DE_Font_Customizer.exe')+'\r\n')
    # Match image names only, never a different CSV field.
    check_game_processes('"python.exe","100","AoE2DE_s.exe","1","10,000 K"')
    for name in ('AoE2DE_s.exe','AOE2DE_S.EXE','AoE2DE.exe','aoe2de.EXE'):
        try:
            check_game_processes(listing('AoE2DE_Font_Customizer.exe',name))
        except RuntimeError as exc:
            assert str(exc)=='Close AoE2 DE before applying/restoring.'
        else:
            raise AssertionError('Game process not blocked: '+name)
    for invalid in ('','INFO: No tasks','"python.exe","not a PID","Console","1","1 K"'):
        try:
            check_game_processes(invalid)
        except RuntimeError as exc:
            assert str(exc)=='Could not verify running processes. No changes.'
        else:
            raise AssertionError('Invalid process list allowed')


def test_build_compatibility():
    # Synthetic installation: real hashes, manifests, backup and transaction
    # logic, but no actual game files and no generator invocation.
    from unittest.mock import patch
    import core, manager
    from manager import Manager, GROUPS, ORIGINAL, digest
    with tempfile.TemporaryDirectory(prefix='aoe2-build-guard-') as tmp:
        base=Path(tmp); root=base/'steamapps'/'common'/'AoE2DE'
        manifest=root.parent.parent/'appmanifest_813780.acf'
        original_bytes={k:('fixture:'+k).encode() for m in ORIGINAL.values() for k in m}
        original_bytes[core.FNT]=b'fixture FNT'
        fixture={g:{k:hashlib.sha256(original_bytes[k]).hexdigest() for k in m} for g,m in ORIGINAL.items()}
        ui_hashes={**fixture['ui'],core.FNT:hashlib.sha256(original_bytes[core.FNT]).hexdigest()}
        for k,b in original_bytes.items():
            p=root/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
        def set_build(value):
            if value is None:manifest.unlink(missing_ok=True)
            else:manifest.write_text('"buildid" "'+value+'"\n"TargetBuildID" "'+value+'"',encoding='utf-8')
        def new():return Manager(root,base/'backup',log=lambda _:None)
        def blocked(fn, text):
            try:fn()
            except RuntimeError as exc:assert text in str(exc),str(exc)
            else:raise AssertionError('Unexpectedly allowed: '+text)
        def snapshot():return {k:digest(root/k) for k in original_bytes}
        with patch.object(manager,'ORIGINAL',fixture), patch.object(core,'EXPECTED',ui_hashes), patch.object(core,'game_closed',lambda:None), patch.object(Manager,'auto_cleanup',lambda self:True):
            for value in (core.BUILD,'26249352','99999999',None):
                set_build(value);m=new();s=m.load();before=m.preflight(s,GROUPS)
                assert before==fixture and m.status()=='original'
                assert 'reference: '+core.BUILD in m.legacy.log.read_text(encoding='utf-8')
            set_build('26249352'); m=new(); s=m.load(); before=m.preflight(s,GROUPS)
            m.ensure_backups(s,before)
            # Real journaled write and restore with a synthetic custom atlas page.
            g='combined'; k=next(k for k in fixture[g] if k.endswith('.DDS'))
            after={g:dict(before[g])};after[g][k]=m.stash_bytes(b'fixture custom page')
            m.commit(s,{g:before[g]},after)
            assert new().status()=='custom'
            assert new().restore((g,)) and snapshot()=={k:hashlib.sha256(b).hexdigest() for k,b in original_bytes.items()}
            # Same or unknown build must never permit a mismatching managed file.
            for value in (core.BUILD,'26249352','99999999'):
                set_build(value); p=root/k;p.write_bytes(b'changed externally'); old=snapshot(); m=new()
                blocked(lambda:m.preflight(m.load(),(g,)),'baseline mismatch')
                blocked(lambda:m.restore((g,)),'baseline mismatch')
                assert snapshot()==old and m.status()=='external';p.write_bytes(original_bytes[k])
            set_build('26249352');p=root/core.FNT;p.write_bytes(b'changed FNT');m=new()
            blocked(lambda:m.preflight(m.load(),('ui',)),'Unexpected basic_bold_16.fnt');p.write_bytes(original_bytes[core.FNT])
            extra=root/(core.S+'combined_9999.DDS');extra.write_bytes(b'external page');m=new()
            blocked(lambda:m.preflight(m.load(),(g,)),'baseline mismatch');assert extra.exists();extra.unlink()
            m=new();s=m.load();before=m.preflight(s,(g,)); h=fixture[g][k];blob=m.blob(h);blob.write_bytes(b'corrupt backup')
            blocked(lambda:m.ensure_backups(s,before),'Missing/damaged backup');blob.write_bytes(original_bytes[k])
            m=new();m.check_build();set_build('99999999')
            blocked(m.check_build,'Steam build changed during operation')



def test_retained_results():
    from unittest.mock import patch
    import struct
    import core, manager, atlas, retention
    from manager import Manager, GROUPS, ORIGINAL, digest
    with tempfile.TemporaryDirectory(prefix='aoe2-result-test-') as tmp:
        base=Path(tmp);root=base/'game';output=base/'Output';output.mkdir()
        original_bytes={k:('original:'+k).encode() for m in ORIGINAL.values() for k in m}
        original_bytes[core.FNT]=b'original FNT'
        orig={g:{k:hashlib.sha256(original_bytes[k]).hexdigest() for k in m} for g,m in ORIGINAL.items()}
        ui_hashes={**orig['ui'],core.FNT:hashlib.sha256(original_bytes[core.FNT]).hexdigest()}
        for k,b in original_bytes.items():
            p=root/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
        def new():return Manager(root,base/'Backup',log=lambda _:None)
        def snapshot():return {g:new().scan(g) for g in GROUPS}
        def blocked(fn):
            try:fn()
            except (RuntimeError,ValueError):return
            raise AssertionError('Unsafe replay was not blocked')
        def synthetic_ui(m,font,progress):
            files=dict(orig['ui']);files[core.EXTRAS[0]]=m.stash_bytes(font.read_bytes());return files
        def synthetic_atlas(font,scale,offset,texture,glyph,space,families,progress):
            name='Generation_20261209_000000_'+('aaaaaaaa' if font.name=='A.ttf' else 'bbbbbbbb')
            dest=output/name;dest.mkdir()
            header=[0x20534444,124,0x2100f,texture,texture,texture*4,1,1]+[0]*11+[32,65,0,32,0xff0000,0xff00,0xff,0xff000000,4096,0,0,0,0]
            assert len(header)==32
            box=atlas.HEADER.pack(2,1,1,float(glyph))+atlas.RECORD.pack(1,1,0,1/texture,0,1/texture,0,0,0,1)+atlas.MAP.pack(65,0)
            for g in families:
                folder=dest/g;folder.mkdir();(folder/(g+'.box')).write_bytes(box)
                value=65 if font.name=='A.ttf' else 66
                (folder/(g+'_0000.DDS')).write_bytes(struct.pack('<32I',*header)+bytes((value,value,value,255))*texture*texture)
            meta=dict(font=font.name,scale=scale,offset=offset,texture=texture,glyph=glyph,space=space,families=list(families),mappings=1,pages_per_family=1)
            (dest/'generation.json').write_text(json.dumps(meta),encoding='utf-8')
            return dest
        policy={'enabled':True,'backups':3,'outputs':0}
        with patch.object(manager,'ORIGINAL',orig),patch.object(core,'EXPECTED',ui_hashes),patch.object(core,'game_closed',lambda:None),patch.object(manager,'BASE',base),patch.object(core,'BASE',base),patch.object(retention,'read_settings',lambda:policy),patch.object(Manager,'prepare_ui',synthetic_ui),patch.object(atlas,'generate',synthetic_atlas):
            a=base/'A.ttf';b=base/'B.ttf';a.write_bytes(b'A');b.write_bytes(b'B');cfg=dict(atlas.DEFAULTS,texture='1024')
            assert not new().list_results()
            old=new().apply(GROUPS,a,cfg);first=snapshot();ident,record=new().list_results()[0];assert record['groups']==first
            hashes={h:digest(new().blob(h)) for g in GROUPS for h in orig[g].values()}
            new().apply(GROUPS,b,cfg);second=snapshot();assert first!=second and not old.exists() # output retention independent
            a.unlink();b.unlink() # no source fonts needed for replay
            # Reapply full result, recreate cleaned output from retained verified blobs.
            result=new().reapply(ident,first);assert snapshot()==first and result.exists();assert retention.verified_generation(result)
            assert all(new().load()['active_outputs'][g]==result.name for g in GROUPS if g!='ui')
            assert hashes=={h:digest(new().blob(h)) for h in hashes}
            import storage_codec as st
            for g in GROUPS[1:]:
                for k,h in first[g].items():
                    assert st.is_packed(new().blob(h))
                    assert st.scan(result/g/(Path(k).name+st.SUFFIX),h)[0]==(root/k).stat().st_size
            # A damaged compressed backup must block replay before touching the game.
            g=GROUPS[1];h=next(iter(first[g].values()));blob=new().blob(h);saved=blob.read_bytes();blob.write_bytes(saved[:-1]);blocked(lambda:new().reapply(ident,first));assert snapshot()==first;blob.write_bytes(saved)
            # Reusing same output must not duplicate generation registration.
            assert new().reapply(ident,first)==result
            assert new().load()['outputs'].count(result.name)==1
            # Game guard, external file edits, invalid selection, corrupt backup block any write.
            with patch.object(core,'game_closed',side_effect=RuntimeError('game running')):blocked(lambda:new().reapply(ident,first))
            target=root/core.EXTRAS[0];saved=target.read_bytes();target.write_bytes(b'external');blocked(lambda:new().reapply(ident,first));assert target.read_bytes()==b'external';target.write_bytes(saved)
            blocked(lambda:new().reapply(ident,{'ui':first['ui']}))
            h=first['ui'][core.EXTRAS[0]];blob=new().blob(h);saved=blob.read_bytes();blob.write_bytes(b'damaged');blocked(lambda:new().reapply(ident,first));blob.write_bytes(saved);assert snapshot()==first
            new().restore(GROUPS);assert snapshot()==orig;assert hashes=={h:digest(new().blob(h)) for h in hashes}
            # Reapply after restore; retained snapshot stays available under existing policy.
            new().reapply(ident,first);assert snapshot()==first
            # Existing retention policy 0 removes previous result metadata and protects active data.
            policy['backups']=0;new().cleanup(manual=True);assert all(r['groups']==first for _,r in new().list_results())
            new().restore(GROUPS);assert snapshot()==orig and not new().list_results();blocked(lambda:new().reapply(ident,first))
            assert hashes=={h:digest(new().blob(h)) for h in hashes}


def test_storage_codec():
    import storage_codec as st
    import zlib
    from unittest.mock import patch
    with tempfile.TemporaryDirectory(prefix='aoe2-storage-test-') as tmp:
        base=Path(tmp);raw=base/'raw';packed=base/'packed';dest=base/'dest'
        content=(b'12345678'*131072)+b'END';raw.write_bytes(content);h=hashlib.sha256(content).hexdigest()
        st.pack(raw,packed,h);assert packed.stat().st_size<raw.stat().st_size
        st.unpack(packed,dest,h);assert dest.read_bytes()==content
        good=packed.read_bytes();sentinel=b'unchanged destination';dest.write_bytes(sentinel)
        def blocked(data,expected=h):
            packed.write_bytes(data)
            try:st.unpack(packed,dest,expected)
            except (ValueError,OSError,zlib.error):pass
            else:raise AssertionError('Invalid compressed data accepted')
            assert dest.read_bytes()==sentinel
            assert not list(base.glob('.aoe2trial_*.tmp'))
        blocked(good[:-1]);blocked(good+b'trailing');blocked(good+good[st.HEADER.size:])
        blocked(good[:st.HEADER.size]+b'broken');blocked(good,'0'*64)
        blocked(st.HEADER.pack(st.MAGIC,st.LIMIT+1,bytes.fromhex(h))+good[st.HEADER.size:])
        blocked(st.HEADER.pack(st.MAGIC,32,bytes.fromhex(h))+good[st.HEADER.size:])
        blocked(st.HEADER.pack(st.MAGIC,len(content),bytes.fromhex('0'*64))+good[st.HEADER.size:],'0'*64)
        packed.write_bytes(good)
        with patch.object(st.os,'replace',side_effect=OSError('simulated failed replace')):
            try:st.unpack(packed,dest,h)
            except OSError:pass
            else:raise AssertionError('Replace failure ignored')
        assert dest.read_bytes()==sentinel and not list(base.glob('.aoe2trial_*.tmp'))
        with patch.object(st,'scan',side_effect=OSError('simulated write/read failure')):
            try:st.pack(raw,packed,h)
            except OSError:pass
            else:raise AssertionError('Verification failure ignored')
        assert packed.read_bytes()==good and not list(base.glob('.aoe2trial_*.tmp'))
        if os.name!='nt':
            link=base/'link';link.symlink_to(packed)
            try:st.unpack(link,dest,h)
            except ValueError:pass
            else:raise AssertionError('Symlink accepted')
            assert dest.read_bytes()==sentinel


def run(report):
    results = {'frozen': bool(getattr(sys, 'frozen', False)), 'checks': []}
    try:
        import tkinter as tk
        from PIL import Image, ImageDraw, ImageFont, ImageTk
        from fontTools.ttLib import TTFont
        import PIL, fontTools
        import atlas, core, manager, retention, i18n, converters
        from gui import App, VERSION
        from runtime_paths import BASE, RESOURCES, FROZEN
        results.update(version=VERSION, python=sys.version.split()[0], pillow=PIL.__version__, fonttools=fontTools.__version__)
        if FROZEN:
            assert PIL.__version__ == '13.0.0', 'Unexpected bundled Pillow version'
        assert BASE == (Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent)
        assert core.BASE == atlas.BASE == manager.BASE == BASE
        assert i18n.SETTINGS.parent == atlas.SETTINGS.parent == retention.SETTINGS.parent == BASE
        if FROZEN:
            assert RESOURCES != BASE or os.name == 'nt'
        for n in ('AtlasGenerator.cs','GenerateAtlas.ps1','atlas.py','baseline.json','atlas_baseline.json','licenses/FontGenerator-MIT.txt'):
            assert (RESOURCES/n).is_file(), n
        assert len(i18n.LANGS)==10 and all(set(t)==set(i18n.T['en']) for t in i18n.T.values())
        results['checks'].append('bundled resources, data paths, ten translations')
        test_pillow_atlas_conversion()
        results['checks'].append('Pillow small UI atlas conversion: synthetic TTF/OTF, preserved unmatched glyph, output size and header')
        test_game_process_guard()
        results['checks'].append('process guard regression: exact game image names, customizer allowed, invalid listing blocked')
        test_build_compatibility()
        results['checks'].append('build compatibility regression: reference/different/missing build, managed hashes, backup protection, journaled apply/restore, mid-operation build change')
        test_retained_results()
        results['checks'].append('retained-result regression: real journal, reuse and recreation, original protection, cleanup, stale selection and damaged backup guards')
        test_storage_codec()
        results['checks'].append('storage codec regression: bounded lossless zlib, corrupt/trailing/oversize/hash rejection, atomic failure protection')
        if os.name == 'nt':
            # In the frozen smoke test the real EXE name is present in tasklist.
            # Keep AoE2 DE closed while building. This does not touch game files.
            core.game_closed()
            results['checks'].append('Windows live tasklist game guard (game closed)')
        root = tk.Tk(); root.withdraw()
        try:
            app = App(root)
            for lang in i18n.LANGS:
                app.lang = lang; app.render(); root.update_idletasks()
            results['checks'].append('Tk main window in all ten languages')
            for cff in (False, True):
                raw = test_font(cff); normalized = converters.normalize(raw)
                assert 'glyf' in TTFont(io.BytesIO(normalized))
                aliased = converters.alias(normalized, 'AoE2CustomUI', 'AoE2CustomUI')
                assert TTFont(io.BytesIO(aliased))['name'].getDebugName(1)=='AoE2CustomUI'
                img = Image.new('RGB',(150,70),'white')
                ImageDraw.Draw(img).text((0,0),'0123456789',font=ImageFont.truetype(io.BytesIO(raw),20),fill='black')
                photo=ImageTk.PhotoImage(img,master=root)
                assert photo.width()==150
            results['checks'].append('synthetic TTF/OTF normalization, alias and Pillow/Tk preview')
        finally:
            root.destroy()
        with tempfile.TemporaryDirectory(prefix='aoe2-self-test-') as tmp:
            old = atlas.BASE
            try:
                atlas.BASE=Path(tmp)
                path=Path(tmp)/'test.ttf'; path.write_bytes(test_font())
                if os.name == 'nt':
                    # Uses the real original WPF generator, not a mock, with no game files.
                    out=atlas.generate(path,0.8,0.1,1024,64,8,('combined',),lambda s:None)
                    n,pages,size=atlas.validate_generated(out/'combined',1024)
                    assert n>0 and pages>0 and size==64
                    results['checks'].append('Windows PowerShell/WPF synthetic TTF atlas generation')
                    # Every color channel must belong to the 8-bit linear RGB lookup range.
                    # The test font has opaque white interiors and antialiased edges.
                    lut={round((v/255/12.92 if v/255<=0.04045 else ((v/255+0.055)/1.055)**2.4)*255) for v in range(256)}
                    colors=set()
                    for i in range(pages):
                        raw=(out/'combined'/f'combined_{i:04d}.DDS').read_bytes()[128:]
                        assert set(raw[3::4])=={255},'DDS alpha changed'
                        for c in range(3):colors.update(raw[c::4])
                    assert colors<=lut and {0,255}<=colors and len(colors)>2,'Unexpected DDS RGB transfer'
                    results['checks'].append('Windows WPF DDS linear RGB and opaque alpha regression')
                else:
                    results['checks'].append('Windows WPF skipped (non-Windows)')
            finally:
                atlas.BASE=old
        results['status']='PASS'
    except BaseException:
        results['status']='FAIL'; results['error']=traceback.format_exc()
    report.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    return 0 if results['status']=='PASS' else 1
