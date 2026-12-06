"""Separate durable user files from read-only bundled program resources."""
import os
import sys
from pathlib import Path
from contextlib import contextmanager

FROZEN = bool(getattr(sys, 'frozen', False))
BASE = Path(sys.executable if FROZEN else __file__).resolve().parent
RESOURCES = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)).resolve() if FROZEN else BASE

@contextmanager
def system_dll_search():
    """Do not give Windows system programs the frozen application's DLL search path."""
    if not (FROZEN and os.name == 'nt'):
        yield
        return
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    set_directory = kernel.SetDllDirectoryW
    set_directory.argtypes = [ctypes.c_wchar_p]
    set_directory.restype = ctypes.c_int
    if not set_directory(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        if not set_directory(str(RESOURCES)):
            raise ctypes.WinError(ctypes.get_last_error())
