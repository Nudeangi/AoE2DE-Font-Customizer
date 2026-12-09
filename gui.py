import os, sys, threading, queue, traceback, io, json, subprocess, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog
from PIL import Image, ImageDraw, ImageFont, ImageTk
from fontTools.ttLib import TTFont
from core import Session, BASE, migrate_legacy, atomic
import atlas, retention
from manager import Manager, locked, GROUPS, FAMILIES
from i18n import T, LANGS, initial_language, save_language

VERSION='Release 1.0.2'
BOLD=('Segoe UI',10,'bold')
UI_PREFS=BASE/'ui_preferences.json'
FONT_GENERATOR_URL='https://github.com/sgjsakura/AOE2DE-FontGenerator/releases'

STATUS={'Original baseline verified':'original','Custom font applied':'custom','Interrupted / use Restore':'interrupted','External changes detected':'external'}
class App:
    def __init__(self,win):
        self.win=win; self.lang=initial_language();self.lang_name=tk.StringVar(value=LANGS[self.lang]);self.root=tk.StringVar(value=self.detect());self.font=tk.StringVar();self.rights=tk.BooleanVar();self.q=queue.Queue();self.busy=False;self.pic=None;self.details=[];self.last_status='ready';self.preview_info=None;self.backup_path=tk.StringVar(master=win,value=str(BASE/'Backup'))
        self.fit_job=None;self.first_fit=True;
        try:self.show_examples=json.loads(UI_PREFS.read_text(encoding='utf-8')).get('show_examples',True) is not False
        except (OSError,ValueError,AttributeError):self.show_examples=True
        style=ttk.Style(win);style.configure('Bold.TLabelframe.Label',font=BOLD);style.configure('Bold.TCheckbutton',font=BOLD)
        self.apply_buttons=[];self.atlas_config=atlas.read_settings();self.last_output=None
        win.protocol('WM_DELETE_WINDOW',self.close)
        self.viewport=ttk.Frame(win);self.viewport.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(self.viewport,highlightthickness=0,borderwidth=0,background=ttk.Style().lookup('TFrame','background') or '#eeeeee')
        self.scroll=ttk.Scrollbar(self.viewport,orient='vertical',command=self.canvas.yview);self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.pack(side='left',fill='both',expand=True)
        self.frame=ttk.Frame(self.canvas,padding=12);self.frame_id=self.canvas.create_window((0,0),window=self.frame,anchor='nw')
        self.canvas.bind('<Configure>',self.canvas_resize);self.frame.bind('<Configure>',lambda e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.win.bind_all('<MouseWheel>',self.wheel,add='+')
        self.rights.trace_add('write',lambda *_:self.refresh_controls())
        self.font.trace_add('write',lambda *_:self.rights.set(False))
        self.render();win.after(100,self.poll)
    def detect(self):
        paths=[Path(os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)'))/'Steam/steamapps/common/AoE2DE',Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Steam/steamapps/common/AoE2DE']
        try:
            import winreg,re
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as k: steam=Path(winreg.QueryValueEx(k,'SteamPath')[0]);paths.insert(0,steam/'steamapps/common/AoE2DE')
            vdf=steam/'steamapps/libraryfolders.vdf'
            if vdf.is_file():
                for v in re.findall(r'"path"\s+"([^"]+)"',vdf.read_text(encoding='utf-8',errors='replace')):paths.append(Path(v.replace('\\\\','\\'))/'steamapps/common/AoE2DE')
        except Exception:pass
        return str(next((p for p in paths if p.is_dir()),paths[0]))
    def tr(self,k):return T[self.lang][k]
    def change_language(self,event=None):
        if self.busy:return
        self.lang=next(k for k,v in LANGS.items() if v==self.lang_name.get());self.render()
        try:save_language(self.lang)
        except OSError as e:self.dialog('settings_failed',str(e))
        if self.font.get():self.preview(quiet=True)
    def schedule_fit(self):
        if self.fit_job is not None:self.win.after_cancel(self.fit_job)
        self.fit_job=self.win.after_idle(self.fit_window)
    def canvas_resize(self,event):
        self.canvas.itemconfigure(self.frame_id,width=max(event.width,self.frame.winfo_reqwidth()))
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
    def wheel(self,event):
        if self.scroll.winfo_ismapped() and event.widget.winfo_toplevel()==self.win:
            self.canvas.yview_scroll(-int(event.delta/120),'units')
    def fit_window(self):
        self.fit_job=None;self.win.update_idletasks()
        width=max(820,self.frame.winfo_reqwidth(),880 if self.first_fit else self.win.winfo_width())
        height=self.frame.winfo_reqheight()
        limit=max(320,self.win.winfo_screenheight()-100)
        if height>limit:
            self.scroll.pack(side='right',fill='y',before=self.canvas);width=max(width,self.frame.winfo_reqwidth()+20)
        else:self.scroll.pack_forget();self.canvas.yview_moveto(0)
        self.win.minsize(min(width,820),min(height,limit))
        self.win.geometry(f'{width}x{min(height,limit)}')
        self.first_fit=False
    def refresh_controls(self):
        for w,state in getattr(self,'controls',[]):
            w.config(state='disabled' if self.busy else state)
        for w in self.apply_buttons:
            w.config(state='normal' if self.rights.get() and not self.busy else 'disabled')
        if hasattr(self,'rights_border') and self.rights_border.winfo_exists():
            accepted=self.rights.get()
            self.rights_border.config(highlightbackground='#888888' if accepted else '#c62828',highlightcolor='#888888' if accepted else '#c62828')
            self.rights_status.config(text=self.tr('license_done' if accepted else 'license_needed'),foreground='#555555' if accepted else '#b71c1c')
    def operation_row(self,parent,items):
        row=ttk.Frame(parent);row.pack(fill='x',pady=(2,3))
        for i,(k,op) in enumerate(items):
            btn=ttk.Button(row,text=self.tr(k),command=lambda op=op:self.run(op))
            btn.pack(side='left',fill='x',expand=True,padx=(0,6) if i==0 else 0)
            self.controls.append((btn,'normal'))
            if op.startswith('apply'):self.apply_buttons.append(btn)
    def atlas_summary(self):
        cfg=self.atlas_config
        names=' / '.join(self.tr(k) for k in ('normal','sans') if cfg[k])
        return f"{names} · {self.tr('scale_short')} {float(cfg['scale']):.2f} / {self.tr('offset_short')} {float(cfg['offset']):.2f}"
    def render(self):
        for w in self.frame.winfo_children():w.destroy()
        self.controls=[];self.apply_buttons=[];self.win.title(self.tr('title')+' · '+VERSION);head=ttk.Frame(self.frame);head.pack(fill='x');ttk.Label(head,text=self.tr('title')+' · '+VERSION,font=('Segoe UI',14,'bold')).pack(side='left')
        cb=ttk.Combobox(head,textvariable=self.lang_name,values=list(LANGS.values()),width=14,state='readonly');cb.pack(side='right');self.controls.append((cb,'readonly'));ttk.Label(head,text=self.tr('language')).pack(side='right',padx=8);cb.bind('<<ComboboxSelected>>',self.change_language)
        ttk.Label(self.frame,text=self.tr('steps'),wraplength=740,justify='left').pack(anchor='w',pady=(4,1))
        for key,var,fn in [('game',self.root,self.pickroot),('font',self.font,self.pickfont)]:
            title_row=ttk.Frame(self.frame);title_row.pack(fill='x',pady=(8,3))
            ttk.Label(title_row,text=self.tr(key),font=BOLD).pack(side='left')
            if key=='game':ttk.Label(title_row,text=self.tr('game_suffix')).pack(side='left',padx=(4,0))
            row=ttk.Frame(self.frame);row.pack(fill='x');entry=ttk.Entry(row,textvariable=var);entry.pack(side='left',fill='x',expand=True);btn=ttk.Button(row,text=self.tr('browse'),command=fn);btn.pack(side='left',padx=(8,0));self.controls.extend([(entry,'normal'),(btn,'normal')])
        row=ttk.Frame(self.frame);row.pack(fill='x',pady=5)
        for k,fn in [('inspect',self.preview),('check',lambda:self.run('check'))]:
            btn=ttk.Button(row,text=self.tr(k),command=fn);btn.pack(side='left',padx=(0,8));self.controls.append((btn,'normal'))
        ttk.Label(row,text=self.tr('check_hint'),wraplength=340,justify='left').pack(side='left',fill='x',expand=True)
        self.preview_area=ttk.Frame(self.frame);self.preview_area.pack(fill='x')
        self.previewlabel=ttk.Label(self.preview_area,anchor='center');self.cover=ttk.Label(self.preview_area,text='',wraplength=740)
        self.rights_border=tk.Frame(self.frame,highlightthickness=2,borderwidth=0,highlightbackground='#c62828');self.rights_border.pack(fill='x',pady=(6,5))
        rights_panel=ttk.Frame(self.rights_border,padding=(10,7));rights_panel.pack(fill='x')
        ttk.Label(rights_panel,text=self.tr('license_title'),font=('Segoe UI',10,'bold')).pack(anchor='w')
        rightsrow=ttk.Frame(rights_panel);rightsrow.pack(fill='x',pady=(4,2))
        right=ttk.Checkbutton(rightsrow,variable=self.rights);right.pack(side='left',anchor='n')
        rightslabel=ttk.Label(rightsrow,text=self.tr('rights'),wraplength=740,justify='left');rightslabel.pack(side='left',fill='x',expand=True)
        rightslabel.bind('<Button-1>',lambda e:self.rights.set(not self.rights.get()) if not self.busy else None);self.controls.append((right,'normal'))
        self.rights_status=ttk.Label(rights_panel);self.rights_status.pack(anchor='w',padx=24)
        ui=ttk.LabelFrame(self.frame,text=self.tr('ui_group'),style='Bold.TLabelframe',padding=(8,4));ui.pack(fill='x',pady=(3,2))
        ttk.Label(ui,text=self.tr('scope'),wraplength=740,justify='left').pack(anchor='w')
        self.operation_row(ui,[('ui_only','apply_ui'),('restore','restore_ui')])
        game=ttk.LabelFrame(self.frame,text=self.tr('game_group'),style='Bold.TLabelframe',padding=(8,4));game.pack(fill='x',pady=2)
        ttk.Label(game,text=self.tr('game_scope'),wraplength=740,justify='left').pack(anchor='w')
        row=ttk.Frame(game);row.pack(fill='x',pady=2)
        btn=ttk.Button(row,text=self.tr('atlas_settings'),command=self.atlas_dialog);btn.pack(side='left',padx=(0,8));self.controls.append((btn,'normal'))
        self.atlas_summary_label=ttk.Label(row,text=self.atlas_summary(),wraplength=340);self.atlas_summary_label.pack(side='left',fill='x',expand=True)
        btn=ttk.Button(row,text=self.tr('open_output'),command=self.open_output);btn.pack(side='right');self.controls.append((btn,'normal'))
        self.operation_row(game,[('game_apply','apply_game'),('restore','restore_game')])
        hint=self.tr('all_hint');split=max(hint.find(':'),hint.find('：'))+1
        row=ttk.Frame(self.frame);row.pack(fill='x',pady=(3,0));ttk.Label(row,text=hint[:split],font=BOLD).pack(side='left',anchor='n');ttk.Label(row,text=hint[split:].strip(),wraplength=690,justify='left').pack(side='left',padx=(4,0),fill='x',expand=True)
        self.operation_row(self.frame,[('all_apply','apply_all'),('all_restore','restore_all')])
        ttk.Label(self.frame,text=self.tr('note'),wraplength=740).pack(anchor='w',pady=(2,4))
        row=ttk.Frame(self.frame);row.pack(fill='x',pady=(6,2));ttk.Label(row,text=self.tr('backup_title'),font=BOLD).pack(side='left');ttk.Label(row,text=self.tr('backup_suffix')).pack(side='left',padx=(4,0));row=ttk.Frame(self.frame);row.pack(fill='x');ttk.Entry(row,state='readonly',textvariable=self.backup_path).pack(side='left',fill='x',expand=True);btn=ttk.Button(row,text=self.tr('open_backup'),command=self.open_backup);btn.pack(side='left',padx=(8,0));self.controls.append((btn,'normal'))
        row=ttk.Frame(self.frame);row.pack(anchor='e',pady=(3,1))
        btn=ttk.Button(row,text=self.tr('saved_results'),command=self.saved_dialog);btn.pack(side='left',padx=(0,8),fill='y');self.controls.append((btn,'normal'))
        btn=ttk.Button(row,text=self.tr('manage_backups'),command=self.backup_dialog);btn.pack(side='left',fill='y');self.controls.append((btn,'normal'))
        self.progress=ttk.Progressbar(self.frame,mode='determinate',value=0);self.progress.pack(fill='x',pady=5);row=ttk.Frame(self.frame);row.pack(fill='x');self.statuslabel=ttk.Label(row,text=self.tr(self.last_status),wraplength=650);self.statuslabel.pack(side='left',fill='x',expand=True);ttk.Button(row,text=self.tr('details'),command=self.show_details).pack(side='right')
        ttk.Separator(self.frame).pack(fill='x',pady=(7,5))
        footer=ttk.Frame(self.frame);footer.pack(fill='x')
        self.credit(footer,compact=True)
        ttk.Button(self.frame,text=self.tr('about'),command=self.about).pack(anchor='e',pady=(4,0))
        self.refresh_controls();self.schedule_fit()
    def credit(self,parent,compact=False):
        row=ttk.Frame(parent);row.pack(fill='x')
        if compact:
            ttk.Label(row,text='응유',font=('Segoe UI',10,'bold')).pack(side='right',padx=(5,0))
            ttk.Label(row,text=self.tr('creator_short')).pack(side='right')
        else:
            ttk.Label(row,text=self.tr('creator_short'),wraplength=600,justify='left').pack(side='left')
            ttk.Label(row,text='응유',font=('Segoe UI',10,'bold')).pack(side='left',padx=(5,0))
        ttk.Label(parent,text=self.tr('developer'),wraplength=740,justify='right' if compact else 'left').pack(anchor='e' if compact else 'w',pady=(2,0))
        if compact:ttk.Label(parent,text=self.tr('atlas_credit')+' Sakura Iris',wraplength=740,justify='right').pack(anchor='e',pady=(2,0))
    def about(self):
        d=tk.Toplevel(self.win);d.title(self.tr('about'));d.transient(self.win);box=ttk.Frame(d,padding=20);box.pack(fill='both',expand=True)
        ttk.Label(box,text='AoE2 DE Font Customizer',font=('Segoe UI',14,'bold')).pack(anchor='w')
        ttk.Label(box,text=VERSION+' · '+self.tr('note')).pack(anchor='w',pady=(2,12))
        self.credit(box)
        ttk.Separator(box).pack(fill='x',pady=12)
        ttk.Label(box,text=self.tr('scope'),wraplength=620,justify='left').pack(anchor='w')
        ttk.Label(box,text=self.tr('game_scope'),wraplength=620,justify='left').pack(anchor='w',pady=(8,4))
        ttk.Label(box,text=self.tr('atlas_credit'),font=BOLD).pack(anchor='w',pady=(5,2))
        ttk.Label(box,text='Sakura Iris (sgjsakura)',font=BOLD).pack(anchor='w')
        link=tk.Label(box,text='AOE2DE-FontGenerator 1.1.0',fg='#1769ad',cursor='hand2',font=('Segoe UI',10,'underline'),takefocus=True)
        link.pack(anchor='w');link.bind('<Button-1>',lambda e:webbrowser.open(FONT_GENERATOR_URL));link.bind('<Return>',lambda e:webbrowser.open(FONT_GENERATOR_URL))
        ttk.Label(box,text='Copyright © 2020 Sakura Iris · MIT License').pack(anchor='w',pady=(4,0))
        ttk.Label(box,text=self.tr('credit_adapted'),wraplength=620,justify='left').pack(anchor='w',pady=(4,0))
        ttk.Label(box,text=self.tr('unofficial'),wraplength=620,justify='left').pack(anchor='w',pady=(10,12))
        ttk.Button(box,text=self.tr('close'),command=d.destroy).pack(anchor='e')
        d.bind('<Escape>',lambda e:d.destroy());d.update_idletasks();d.geometry(f'+{self.win.winfo_rootx()+40}+{self.win.winfo_rooty()+40}');d.grab_set();d.wait_window()
    def open_backup(self):
        try:
            p=BASE/'Backup';p.mkdir(exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:subprocess.Popen(['xdg-open',str(p)])
        except Exception as e:self.dialog('failed',str(e))
    def append(self,s):self.details.append(str(s))
    def show_details(self):self.dialog('log','\n'.join(self.details),show_initial=True)
    def dialog(self,key,details=None,confirm=False,show_initial=False):
        d=tk.Toplevel(self.win);d.title(self.tr('error') if key in ('failed','preview_failed','settings_failed') else self.tr('title'));d.transient(self.win);d.resizable(True,True);box=ttk.Frame(d,padding=18);box.pack(fill='both',expand=True);ttk.Label(box,text=self.tr(key),wraplength=490,justify='left').pack(fill='x',pady=(0,12));row=ttk.Frame(box);row.pack(fill='x');result=[False]
        def finish(v=False):result[0]=v;d.destroy()
        def reveal():
            if getattr(d,'revealed',False):return
            d.revealed=True;area=ttk.Frame(box);area.pack(fill='both',expand=True,pady=(10,0));scroll=ttk.Scrollbar(area);scroll.pack(side='right',fill='y');txt=tk.Text(area,height=13,width=70,wrap='word',yscrollcommand=scroll.set);txt.pack(fill='both',expand=True);scroll.config(command=txt.yview);txt.insert('1.0',details or '');txt.config(state='disabled');d.update_idletasks()
        if details is not None and not show_initial:ttk.Button(row,text=self.tr('details'),command=reveal).pack(side='left')
        if confirm:ttk.Button(row,text=self.tr('no'),command=finish).pack(side='right',padx=4)
        ttk.Button(row,text=self.tr('yes' if confirm else 'ok'),command=lambda:finish(True)).pack(side='right');d.protocol('WM_DELETE_WINDOW',finish);d.bind('<Escape>',lambda e:finish());
        if show_initial:reveal()
        d.update_idletasks();d.geometry(f'+{self.win.winfo_rootx()+60}+{self.win.winfo_rooty()+80}');d.grab_set();d.wait_window();return result[0]
    def pickroot(self):
        if self.busy:return
        p=filedialog.askdirectory(parent=self.win,title=self.tr('game'),initialdir=self.root.get() if Path(self.root.get()).is_dir() else None)
        if p:self.root.set(p)
    def pickfont(self):
        if self.busy:return
        p=filedialog.askopenfilename(parent=self.win,title=self.tr('font'),filetypes=[(self.tr('font_files'),'*.ttf *.otf'),(self.tr('all_files'),'*.*')]);
        if p:self.font.set(p);self.rights.set(False);self.preview()
    def preview(self,quiet=False):
        if self.busy:return
        if not self.font.get():
            if not quiet:self.dialog('pick')
            return
        try:
            raw=Path(self.font.get()).read_bytes()
            with TTFont(io.BytesIO(raw)) as f:
                fam=f['name'].getDebugName(1);kind='TTF / glyf' if 'glyf' in f else 'OTF / CFF' if 'CFF ' in f else '—'
            self.cover.config(text=f'{fam} | {kind}')
            im=Image.new('RGB',(690,78),'#f6f3ed');d=ImageDraw.Draw(im);font=ImageFont.truetype(io.BytesIO(raw),25);d.text((12,9),self.tr('sample'),font=font,fill='#222222');d.text((12,42),'Age of Empires II  0123456789  +20%',font=font,fill='#222222');self.pic=ImageTk.PhotoImage(im);self.previewlabel.config(image=self.pic);self.previewlabel.pack(fill='x');self.cover.pack(anchor='w',pady=3)
        except Exception as e:
            self.cover.config(text='');self.previewlabel.config(image='');self.cover.pack_forget();self.previewlabel.pack_forget();self.pic=None;self.append(traceback.format_exc())
            if not quiet:self.dialog('preview_failed',str(e))
        finally:self.schedule_fit()
    def open_output(self):
        try:
            p=self.last_output if self.last_output and self.last_output.is_dir() else BASE/'Output';p.mkdir(exist_ok=True)
            if os.name=='nt':os.startfile(str(p))
            else:subprocess.Popen(['xdg-open',str(p)])
        except Exception as e:self.dialog('failed',str(e))
    def atlas_dialog(self):
        if self.busy:return
        d=tk.Toplevel(self.win);d.title(self.tr('atlas_settings'));d.transient(self.win);d.resizable(False,False)
        outer=ttk.Frame(d,padding=12);outer.pack(fill='both',expand=True)
        body=ttk.Frame(outer);body.pack(fill='both',expand=True)
        canvas=tk.Canvas(body,highlightthickness=0,borderwidth=0,background=ttk.Style().lookup('TFrame','background') or '#eeeeee')
        scroll=ttk.Scrollbar(body,orient='vertical',command=canvas.yview);canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        panel=ttk.Frame(canvas,padding=4);item=canvas.create_window((0,0),window=panel,anchor='nw')
        panel.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(item,width=e.width))
        d.bind('<MouseWheel>',lambda e:canvas.yview_scroll(-int(e.delta/120),'units'))
        ttk.Label(panel,text=self.tr('manual_values'),wraplength=520).pack(anchor='w',pady=(4,8))
        vars={k:(tk.BooleanVar(d,value=v) if isinstance(v,bool) else tk.StringVar(d,value=v)) for k,v in self.atlas_config.items()}
        for k in ('normal','sans'):
            ttk.Checkbutton(panel,text=self.tr(k),variable=vars[k],style='Bold.TCheckbutton').pack(anchor='w',pady=(2,0))
            ttk.Label(panel,text=self.tr(k+'_desc'),wraplength=520).pack(anchor='w',padx=24)
        show=tk.BooleanVar(d,value=self.show_examples);diagrams=[]
        def toggle_examples():
            self.show_examples=show.get()
            for diagram in diagrams:
                if self.show_examples:diagram.pack(fill='x',pady=(2,4))
                else:diagram.pack_forget()
            d.update_idletasks();canvas.config(height=min(panel.winfo_reqheight(),max(260,d.winfo_screenheight()-160)));canvas.configure(scrollregion=canvas.bbox('all'))
            try:atomic(UI_PREFS,json.dumps({'show_examples':self.show_examples}).encode('utf-8'))
            except OSError as e:self.dialog('settings_failed',str(e))
        ttk.Checkbutton(panel,text=self.tr('examples'),variable=show,command=toggle_examples).pack(anchor='w',pady=(6,0))
        specs=[('scale',0.05,2,0.05),('offset',-1,1,0.05),('texture',1024,4096,1024),('glyph',8,128,1),('space',2,64,1)]
        for title,items in [('display_group',specs[:2]),('advanced_group',specs[2:])]:
            group=ttk.LabelFrame(panel,text=self.tr(title),style='Bold.TLabelframe',padding=(8,5));group.pack(fill='x',pady=4)
            if title=='advanced_group':ttk.Label(group,text=self.tr('advanced_note'),wraplength=540,justify='left').pack(anchor='w',pady=(0,4))
            for k,lo,hi,inc in items:
                line=ttk.Frame(group);line.pack(fill='x',pady=(3,0))
                ttk.Label(line,text=self.tr(k),font=BOLD).pack(side='left')
                ttk.Label(line,text=f'({lo} – {hi})' if k!='texture' else '(px)').pack(side='right')
                if k=='texture':widget=ttk.Combobox(line,textvariable=vars[k],values=('1024','2048','4096'),width=12,state='readonly')
                else:widget=ttk.Spinbox(line,textvariable=vars[k],from_=lo,to=hi,increment=inc,width=13,format='%.2f' if k in ('scale','offset') else '%.0f')
                widget.pack(side='right',padx=8)
                ttk.Label(group,text=self.tr(k+'_help'),wraplength=540,justify='left').pack(anchor='w',pady=(0,3))
                if k in ('scale','offset'):
                    slot=ttk.Frame(group);slot.pack(fill='x');diagram=ttk.Frame(slot);diagrams.append(diagram)
                    self.draw_example(diagram,k)
                    if self.show_examples:diagram.pack(fill='x',pady=(2,4))
        row=ttk.Frame(outer);row.pack(fill='x',pady=(8,0))
        def reset():
            for k,v in atlas.DEFAULTS.items():vars[k].set(v)
        def start():
            cfg={k:v.get() for k,v in vars.items()}
            try:
                scale=float(cfg['scale'].replace(',','.'));offset=float(cfg['offset'].replace(',','.'));texture=int(cfg['texture']);glyph=int(cfg['glyph']);space=int(cfg['space'])
                if not (0.05<=scale<=2 and -1<=offset<=1 and texture in (1024,2048,4096) and 8<=glyph<=128 and 2<=space<=64 and (cfg['normal'] or cfg['sans'])):raise ValueError('Out of range')
                cfg['scale']=str(scale);cfg['offset']=str(offset)
                atlas.save_settings(cfg);self.atlas_config=cfg
            except (OSError,ValueError) as e:self.dialog('bad_settings',str(e));return
            self.atlas_summary_label.config(text=self.atlas_summary());self.schedule_fit();d.destroy()
        ttk.Button(row,text=self.tr('defaults'),command=reset).pack(side='left')
        ttk.Button(row,text=self.tr('cancel'),command=d.destroy).pack(side='right')
        ttk.Button(row,text=self.tr('ok'),command=start).pack(side='right',padx=6)
        d.bind('<Escape>',lambda e:d.destroy());d.update_idletasks()
        canvas.config(width=max(585,panel.winfo_reqwidth()),height=min(panel.winfo_reqheight(),max(260,d.winfo_screenheight()-160)))
        d.update_idletasks();d.geometry(f'+{max(0,min(self.win.winfo_rootx()+30,d.winfo_screenwidth()-d.winfo_reqwidth()-20))}+{max(0,min(self.win.winfo_rooty()+40,d.winfo_screenheight()-d.winfo_reqheight()-60))}');d.grab_set();d.wait_window()
    def draw_example(self,parent,key):
        bg=ttk.Style().lookup('TFrame','background') or '#eeeeee'
        c=tk.Canvas(parent,width=480,height=88,background=bg,highlightthickness=0);c.pack(anchor='w')
        for i,v in enumerate((0.8,1,1.2) if key=='scale' else (-0.15,0,0.15)):
            x=5+i*158;mid=x+74;y=51
            c.create_rectangle(x,3,x+148,83,outline='#888888',fill='#ffffff')
            c.create_line(x+10,y,x+138,y,fill='#4587ad',dash=(4,3))
            if key=='scale':
                c.create_text(mid,y,text='Aa',anchor='s',font=('Segoe UI',int(26*v)),fill='#222222')
            else:
                dy=int(v*75);c.create_text(mid,y+dy,text='Aa',anchor='s',font=('Segoe UI',25),fill='#222222')
                if dy:c.create_line(x+130,y,x+130,y+dy,fill='#246f9b',arrow='last',width=2)
            c.create_text(mid,74,text=f'{v:.2f}' if key=='scale' or v==0 else f'{v:+.2f}',font=('Segoe UI',9),fill='#333333')
        ttk.Label(parent,text=self.tr('example_note'),wraplength=540).pack(anchor='w')
    def backup_dialog(self):
        if self.busy:return
        d=tk.Toplevel(self.win);d.title(self.tr('manage_backups'));d.transient(self.win);d.resizable(False,False)
        panel=ttk.Frame(d,padding=16);panel.pack(fill='both',expand=True)
        p=retention.read_settings();enabled=tk.BooleanVar(d,value=p['enabled'])
        ttk.Label(panel,text=self.tr('protect_note'),wraplength=520,justify='left').pack(anchor='w',pady=(0,8))
        ttk.Checkbutton(panel,text=self.tr('auto_clean'),variable=enabled).pack(anchor='w')
        opts=list(retention.OPTIONS[:-1])+[self.tr('keep_all')];vs={}
        for key,label in [('backups','keep_backups'),('outputs','keep_outputs')]:
            row=ttk.Frame(panel);row.pack(fill='x',pady=4);ttk.Label(row,text=self.tr(label),wraplength=390).pack(side='left')
            vs[key]=tk.StringVar(d,value=self.tr('keep_all') if p[key]=='all' else str(p[key]))
            ttk.Combobox(row,textvariable=vs[key],values=opts,width=15,state='readonly').pack(side='right',padx=(8,0))
        info_label=ttk.Label(panel,wraplength=520,justify='left');info_label.pack(anchor='w',pady=(5,0))
        def refresh_inventory(*_):
            try:
                m=Manager(self.root.get(),log=lambda _:None)
                if m.mp.exists():
                    raw=json.loads(m.mp.read_text(encoding='utf-8'));state=m.validate_state(raw) if raw.get('version')==2 else {'current':{}}
                else:state={'current':{}}
                policy={'enabled':enabled.get(),**{k:'all' if v.get()==self.tr('keep_all') else int(v.get()) for k,v in vs.items()}}
                info=retention.inventory(m,state,policy)
                info_label.config(text='\n'.join(self.tr('output_'+k)+': '+str(len(info[k])) for k in ('active','previous','eligible','untracked','protected')))
            except Exception:info_label.config(text=self.tr('output_unavailable'))
        for v in vs.values():v.trace_add('write',refresh_inventory)
        refresh_inventory()
        orphan=tk.BooleanVar(d,value=False)
        ttk.Checkbutton(panel,text=self.tr('clean_untracked'),variable=orphan).pack(anchor='w',pady=(5,0))
        ttk.Label(panel,text=self.tr('retention_note'),wraplength=520,justify='left').pack(anchor='w',pady=6)
        ttk.Label(panel,text=self.tr('usage')+f": {retention.size_of(BASE/'Backup')/1048576:.1f} / {retention.size_of(BASE/'Output')/1048576:.1f} MiB",wraplength=520).pack(anchor='w',pady=4)
        row=ttk.Frame(panel);row.pack(fill='x',pady=(8,0))
        def save(clean=False):
            if clean:
                if not self.root.get():self.dialog('root');return
                if not self.dialog('clean_confirm',confirm=True):return
                if orphan.get() and not self.dialog('clean_untracked_confirm',confirm=True):return
            try:retention.save_settings({'enabled':enabled.get(),**{k:'all' if v.get()==self.tr('keep_all') else int(v.get()) for k,v in vs.items()}})
            except (OSError,ValueError) as e:self.dialog('settings_failed',str(e));return
            include_untracked=orphan.get();d.destroy()
            if clean:self.run('cleanup',include_untracked=include_untracked)
        ttk.Button(row,text=self.tr('clean_now'),command=lambda:save(True)).pack(side='left')
        ttk.Button(row,text=self.tr('cancel'),command=d.destroy).pack(side='right')
        ttk.Button(row,text=self.tr('ok'),command=save).pack(side='right',padx=6)
        d.bind('<Escape>',lambda e:d.destroy());d.grab_set();d.wait_window()
    def saved_dialog(self):
        if self.busy:return
        if not self.root.get():self.dialog('root');return
        try:
            m=Manager(self.root.get(),log=lambda _:None)
            with locked(BASE/'Backup'/'.global'),locked(m.store):records=m.list_results()
        except Exception as e:self.dialog('failed',str(e));return
        if not records:self.dialog('no_saved_results');return
        d=tk.Toplevel(self.win);d.title(self.tr('saved_results'));d.transient(self.win)
        box=ttk.Frame(d,padding=12);box.pack(fill='both',expand=True)
        ttk.Label(box,text=self.tr('saved_hint'),wraplength=660,justify='left').pack(anchor='w',pady=(0,6))
        area=ttk.Frame(box);area.pack(fill='both',expand=True)
        tree=ttk.Treeview(area,columns=('date','font','scope','settings'),show='headings',selectmode='browse',height=7)
        for col,key,width in [('date','saved_date',145),('font','saved_font',170),('scope','saved_scope',180),('settings','atlas_settings',135)]:
            tree.heading(col,text=self.tr(key));tree.column(col,width=width,minwidth=70,stretch=True)
        scroll=ttk.Scrollbar(area,orient='vertical',command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(side='left',fill='both',expand=True)
        horizontal=ttk.Scrollbar(box,orient='horizontal',command=tree.xview);tree.configure(xscrollcommand=horizontal.set);horizontal.pack(fill='x')
        labels={'ui':'ui_group','combined':'normal','combined_sansserif':'sans'}
        data=dict(records)
        for ident,r in records:
            scope=' / '.join(self.tr(labels[g]) for g in GROUPS if g in r['groups'])
            cfg=r['settings'];values=f"{cfg.get('scale','—')} / {cfg.get('offset','—')}" if any(g in FAMILIES for g in r['groups']) else '—'
            tree.insert('', 'end',iid=ident,values=(r['created'],r['font'],scope,values))
        detail=ttk.Label(box,wraplength=660,justify='left');detail.pack(fill='x',pady=5)
        row=ttk.Frame(box);row.pack(fill='x')
        def selection(event=None):
            sel=tree.selection();apply_btn.config(state='normal' if sel else 'disabled')
            if sel:
                r=data[sel[0]];cfg=r['settings'];scope=' / '.join(self.tr(labels[g]) for g in GROUPS if g in r['groups'])
                extra=''
                if any(g in FAMILIES for g in r['groups']):extra='\n'+' / '.join(self.tr(k)+': '+str(cfg.get(k,'—')) for k in ('scale','offset','texture','glyph','space'))
                detail.config(text=r['font']+'\n'+scope+extra)
        def apply_selected():
            sel=tree.selection()
            if not sel:return
            ident=sel[0];d.destroy();self.run('reapply',saved=(ident,data[ident]['groups']))
        ttk.Button(row,text=self.tr('cancel'),command=d.destroy).pack(side='right')
        apply_btn=ttk.Button(row,text=self.tr('saved_apply'),command=apply_selected,state='disabled');apply_btn.pack(side='right',padx=6)
        tree.bind('<<TreeviewSelect>>',selection);tree.selection_set(records[0][0]);selection()
        d.bind('<Escape>',lambda e:d.destroy());d.grab_set();d.wait_window()
    def run(self,op,include_untracked=False,saved=None):
        if self.busy:return
        root=self.root.get();font=self.font.get();cfg=dict(self.atlas_config)
        if not root:self.dialog('root');return
        selected=tuple(k for k,on in zip(FAMILIES,(cfg['normal'],cfg['sans'])) if on)
        if op.startswith('apply'):
            if not font:self.dialog('pick');return
            if not self.rights.get():self.dialog('license');return
            if op!='apply_ui' and not selected:self.dialog('bad_settings');return
            if not self.dialog('confirm_all' if op=='apply_all' else 'confirm',confirm=True):return
        if op=='reapply':
            if not self.rights.get():self.dialog('license');return
            if not saved or not self.dialog('saved_confirm',confirm=True):return
        if op.startswith('restore'):
            if not self.dialog({'restore_ui':'restore_ui_confirm','restore_game':'restore_game_confirm','restore_all':'restore_all_confirm'}[op],confirm=True):return
        groups={'apply_ui':('ui',),'apply_game':selected,'apply_all':('ui',)+selected,
                'restore_ui':('ui',),'restore_game':FAMILIES,'restore_all':GROUPS,'check':GROUPS,'cleanup':(),'reapply':()}[op]
        self.busy=True;self.details=[];self.last_status='busy';self.statuslabel.config(text=self.tr('busy'));self.refresh_controls()
        self.progress.configure(mode='indeterminate',value=0);self.progress.start(12)
        def worker():
            manager=None
            try:
                manager=Manager(root,log=lambda s:self.q.put(('log',s)))
                with locked(BASE/'Backup'/'.global'), locked(manager.store):
                    manager.log('Backup/log: '+str(manager.store))
                    if op=='check':key=manager.status()
                    elif op=='cleanup':
                        result=manager.cleanup(manual=True,include_untracked=include_untracked)
                        if result:self.q.put(('cleanup_result',result))
                        key='cleaned'
                    elif op=='reapply':
                        result=manager.reapply(*saved)
                        if result:self.q.put(('output',str(result)))
                        key='applied'
                    elif op.startswith('apply'):
                        result=manager.apply(groups,font,cfg)
                        if result:self.q.put(('output',str(result)))
                        key='applied'
                    else:key='restored' if manager.restore(groups) else 'no_changes'
                self.q.put(('done',key))
            except Exception:
                detail=traceback.format_exc()
                if manager:
                    try:manager.legacy.note(detail)
                    except Exception:pass
                self.q.put(('log',detail));self.q.put(('done','failed'))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                kind,s=self.q.get_nowait()
                if kind=='log':self.append(s)
                elif kind=='migration':self.append(self.tr('migrated'))
                elif kind=='output':self.last_output=Path(s)
                elif kind=='cleanup_result':self.append(self.tr('clean_result').format(blobs=s[0],outputs=s[1],mib=s[2]/1048576))
                elif kind=='done':
                    self.busy=False;self.progress.stop();self.progress.configure(mode='determinate',value=0);self.last_status=s;self.statuslabel.config(text=self.tr(s))
                    self.refresh_controls()
                    self.dialog(s,'\n'.join(self.details))
        except queue.Empty:pass
        self.win.after(100,self.poll)
    def close(self):
        if not self.busy:self.win.destroy()
if __name__=='__main__':
    win=tk.Tk();App(win);win.mainloop()
