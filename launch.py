"""Entry point for the portable Windows build. No pip or bootstrap at runtime."""
import sys
import traceback
from pathlib import Path
from runtime_paths import BASE


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        from self_test import run
        return run(Path(sys.argv[2]).resolve())
    if len(sys.argv) != 1:
        return 2
    try:
        import tempfile
        # Fail before touching a game if the portable location is read-only.
        with tempfile.TemporaryFile(dir=BASE) as f:
            f.write(b'write test')
        import tkinter as tk
        from gui import App
        win = tk.Tk()
        App(win)
        win.mainloop()
        return 0
    except Exception:
        detail = traceback.format_exc()
        try:
            (BASE / 'startup_error.log').write_text(detail, encoding='utf-8')
        except OSError:
            pass
        if sys.platform == 'win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, '프로그램을 시작할 수 없습니다. 쓰기 가능한 폴더에 압축을 풀어 실행하세요.\nCould not start. Extract to a writable folder.\n\n' + detail[-3000:], 'AoE2 DE Font Customizer', 0x10)
        else:
            print(detail, file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
