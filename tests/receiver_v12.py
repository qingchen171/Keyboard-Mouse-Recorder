import ctypes, json, sys
from ctypes import wintypes as W
from pathlib import Path

u = ctypes.WinDLL("user32", use_last_error=True)
k = ctypes.WinDLL("kernel32", use_last_error=True)
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WC(ctypes.Structure):
    _fields_ = [
        ("style", W.UINT),
        ("proc", PROC),
        ("cls", ctypes.c_int),
        ("wnd", ctypes.c_int),
        ("inst", W.HINSTANCE),
        ("icon", W.HICON),
        ("cursor", W.HANDLE),
        ("background", W.HBRUSH),
        ("menu", W.LPCWSTR),
        ("name", W.LPCWSTR),
    ]


u.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
u.DefWindowProcW.restype = ctypes.c_ssize_t
u.CreateWindowExW.argtypes = [
    W.DWORD,
    W.LPCWSTR,
    W.LPCWSTR,
    W.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    W.HWND,
    W.HMENU,
    W.HINSTANCE,
    ctypes.c_void_p,
]
u.CreateWindowExW.restype = W.HWND
u.DestroyWindow.argtypes = [W.HWND]
u.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
k.GetModuleHandleW.restype = W.HMODULE
path = Path(sys.argv[1])
events = []


@PROC
def proc(hwnd, msg, wp, lp):
    if msg in (
        0x100,
        0x101,
        0x104,
        0x105,
        0x200,
        0x201,
        0x202,
        0x203,
        0x204,
        0x205,
        0x206,
        0x20A,
    ):
        events.append([msg, int(wp), int(lp), int(hwnd)])
        path.with_suffix(".events.json").write_text(json.dumps(events))
    if msg == 0x10:
        u.DestroyWindow(hwnd)
        return 0
    if msg == 2:
        u.PostQuitMessage(0)
        return 0
    return u.DefWindowProcW(hwnd, msg, wp, lp)


inst = k.GetModuleHandleW(None)
wc = WC(8, proc, 0, 0, inst, None, None, 6, None, "GameLineMacroTestReceiver")
u.RegisterClassW(ctypes.byref(wc))
hwnd = u.CreateWindowExW(
    0, wc.name, "GameLineMacro test receiver", 0xCF0000, 80, 80, 440, 300, None, None, inst, None
)
assert hwnd
u.ShowWindow(hwnd, 5)
hwnd2 = u.CreateWindowExW(
    0, wc.name, "Second client", 0xCF0000, 650, 160, 440, 300, None, None, inst, None
)
u.ShowWindow(hwnd2, 5)
child = u.CreateWindowExW(
    0, wc.name, "Child", 0x50000000, 180, 100, 100, 80, hwnd2, None, inst, None
)
path.with_suffix(".child").write_text(str(int(child)))
path.write_text(json.dumps([int(hwnd), int(hwnd2)]))
msg = W.MSG()
while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
    u.TranslateMessage(ctypes.byref(msg))
    u.DispatchMessageW(ctypes.byref(msg))
