import subprocess,sys,os
from pathlib import Path
from i18n import T,initial_language
base=Path(__file__).resolve().parent
tr=T[initial_language()]
for package,module in [('fonttools','fontTools'),('Pillow','PIL')]:
    check = 'import '+module
    if module == 'PIL':
        package = 'Pillow==13.0.0'
        check += "; raise SystemExit(PIL.__version__ != '13.0.0')"
    if subprocess.call([sys.executable,'-c',check],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL):
        if input(tr['install_dep'].format(package=package)+' [y/N] ').lower().strip()!='y':sys.exit(0)
        try:
            print(tr['installing']);subprocess.check_call([sys.executable,'-m','pip','install','--user',package]);subprocess.check_call([sys.executable,'-c',check])
        except Exception:
            print(tr['install_failed']);raise
raise SystemExit(subprocess.call([sys.executable,str(base/'gui.py')]))
