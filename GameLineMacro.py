# -*- coding: utf-8 -*-
"""Game Line Macro: small, dependency-free Windows keyboard/mouse recorder."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import logging
from logging.handlers import RotatingFileHandler
import traceback
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

if sys.platform != "win32":
    raise SystemExit("This program runs on Windows only.")

# Windows low-level input capture and SendInput; no third-party packages needed.
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MOUSEMOVE = 0x200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x201, 0x202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x204, 0x205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x207, 0x208
WM_MOUSEWHEEL = 0x20A
WM_QUIT = 0x12
VK_F8, VK_F9, VK_F10, VK_F11, VK_F12 = 0x77, 0x78, 0x79, 0x7A, 0x7B
CONTROL_KEYS = {VK_F8: "start", VK_F9: "finish", VK_F10: "replay", VK_F11: "bind", VK_F12: "stop"}
LLKHF_EXTENDED, LLKHF_INJECTED, LLMHF_INJECTED = 0x01, 0x10, 0x01
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x1, 0x2, 0x4
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x8, 0x10
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x20, 0x40
MOUSEEVENTF_WHEEL = 0x800
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def set_dpi_awareness():
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def foreground():
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    if hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    length = user32.GetWindowTextLengthW(hwnd) if hwnd else 0
    buf = ctypes.create_unicode_buffer(length + 1)
    if hwnd:
        user32.GetWindowTextW(hwnd, buf, length + 1)
    return int(pid.value), buf.value or "（无标题窗口）"


def foreground_pid():
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    if hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def screen_bounds():
    return [
        int(user32.GetSystemMetrics(i))
        for i in (SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN)
    ]


def send_input(item):
    if user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)) != 1:
        raise OSError(
            f"SendInput failed (Windows error {ctypes.get_last_error()}); check game permissions"
        )


def send_key(event, down):
    scan = int(event.get("scan", 0))
    flags = KEYEVENTF_EXTENDEDKEY if event.get("extended") else 0
    if not down:
        flags |= KEYEVENTF_KEYUP
    if scan:
        flags |= KEYEVENTF_SCANCODE
    ki = KEYBDINPUT(0 if scan else int(event["vk"]), scan, flags, 0, 0)
    item = INPUT(type=INPUT_KEYBOARD)
    item.u.ki = ki
    send_input(item)


def send_move(x, y):
    sx, sy, sw, sh = screen_bounds()
    dx = round((int(x) - sx) * 65535 / max(1, sw - 1))
    dy = round((int(y) - sy) * 65535 / max(1, sh - 1))
    item = INPUT(type=INPUT_MOUSE)
    item.u.mi = MOUSEINPUT(
        dx, dy, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0
    )
    send_input(item)


def send_mouse_button(button, down):
    mapping = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    }
    flags = mapping[button][0 if down else 1]
    item = INPUT(type=INPUT_MOUSE)
    item.u.mi = MOUSEINPUT(0, 0, 0, flags, 0, 0)
    send_input(item)


def send_wheel(delta):
    item = INPUT(type=INPUT_MOUSE)
    item.u.mi = MOUSEINPUT(0, 0, int(delta) & 0xFFFFFFFF, MOUSEEVENTF_WHEEL, 0, 0)
    send_input(item)


def validate_macro(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("文件格式不正确或版本不支持。")
    events = data.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= 6000:
        raise ValueError("动作列表为空或过大。")
    bounds = data.get("screen")
    if (
        not isinstance(bounds, list)
        or len(bounds) != 4
        or any(not isinstance(x, int) for x in bounds)
    ):
        raise ValueError("屏幕信息无效。")
    last_t = -1
    for e in events:
        if not isinstance(e, dict) or e.get("kind") not in {"key", "move", "mouse", "wheel"}:
            raise ValueError("存在未知动作。")
        t = e.get("t")
        if not isinstance(t, (int, float)) or not 0 <= t <= 120 or t < last_t:
            raise ValueError("动作时间异常。")
        last_t = t
        if e["kind"] in ("move", "mouse", "wheel"):
            if not all(
                isinstance(e.get(axis), int) and abs(e[axis]) <= 200000 for axis in ("x", "y")
            ):
                raise ValueError("鼠标坐标异常。")
        if e["kind"] == "key":
            if not (
                isinstance(e.get("vk"), int)
                and 0 <= e["vk"] <= 255
                and isinstance(e.get("scan"), int)
                and 0 <= e["scan"] <= 65535
                and isinstance(e.get("down"), bool)
            ):
                raise ValueError("键盘动作异常。")
        if e["kind"] == "mouse":
            if e.get("button") not in ("left", "right", "middle") or not isinstance(
                e.get("down"), bool
            ):
                raise ValueError("鼠标按键动作异常。")
        if e["kind"] == "wheel" and (
            not isinstance(e.get("delta"), int) or abs(e["delta"]) > 10000
        ):
            raise ValueError("滚轮动作异常。")
    return data


class MacroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("游戏切线动作录制器 · 1.0")
        self.root.geometry("760x710")
        self.root.minsize(740, 690)
        self.ui_queue = queue.SimpleQueue()
        self.lock = threading.RLock()
        self.mode = "idle"
        self.events = []
        self.started_at = None
        self.last_move_t = -1.0
        self.target_pid = 0
        self.target_title = ""
        self.saved_screen = screen_bounds()
        self.target_hwnd = 0
        self.target_rect = None
        self.physical = set()
        self.swallowed = set()
        self.record_gate = False
        self.ready = False
        self.worker = None
        self.bind_identity = None
        self.hotkey_held = set()
        self.stop_event = threading.Event()
        self.hook_thread_id = None
        self.hook_thread = None
        self.hooks = (None, None)
        self.kb_proc = HOOKPROC(self.keyboard_hook)
        self.ms_proc = HOOKPROC(self.mouse_hook)
        self.max_events = 6000
        self.closed = False

        self.speed = tk.StringVar(value="4.0")
        self.repeat = tk.StringVar(value="100")
        self.interval = tk.StringVar(value="0.5")
        self.status = tk.StringVar(value="正在初始化全局热键…")
        self.info = tk.StringVar(value="尚未录制")
        self.target = tk.StringVar(value="绑定窗口：尚未指定")
        self.build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.hook_thread = threading.Thread(target=self.hook_worker, daemon=True)
        self.hook_thread.start()
        self.root.after(40, self.pump)

    def build_ui(self):
        outer = ttk.Frame(self.root, padding=17)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text="游戏切换线路 · 鼠标键盘宏", font=("Microsoft YaHei UI", 16, "bold")
        ).pack(anchor="w")
        ttk.Label(
            outer,
            text="只记录实际输入，不读取游戏数据；运行期间保持游戏在前台。",
            foreground="#555555",
        ).pack(anchor="w", pady=(4, 11))

        group = ttk.LabelFrame(outer, text="游戏内热键", padding=10)
        group.pack(fill="x")
        ttk.Label(
            group,
            text="开始录制热键 录制    结束录制热键 结束    回放热键 回放/停止    绑定热键 绑定游戏    急停热键 急停",
            font=("Microsoft YaHei UI", 10),
        ).pack(anchor="w")
        ttk.Label(
            group,
            text="录制示例：开始录制热键 → F7 → 鼠标移动/双击选线 → 双击目标线路 → 结束录制热键",
            foreground="#555555",
        ).pack(anchor="w", pady=(6, 0))

        opts = ttk.LabelFrame(outer, text="回放设置", padding=10)
        opts.pack(fill="x", pady=(12, 0))
        ttk.Label(opts, text="速度").grid(row=0, column=0, sticky="w")
        ttk.Combobox(
            opts,
            textvariable=self.speed,
            state="readonly",
            width=8,
            values=["1.0", "1.5", "2.0", "3.0", "4.0"],
        ).grid(row=0, column=1, padx=(8, 19))
        ttk.Label(opts, text="最多尝试").grid(row=0, column=2, sticky="w")
        ttk.Entry(opts, textvariable=self.repeat, width=8).grid(row=0, column=3, padx=(8, 19))
        ttk.Label(opts, text="两次间隔(秒)").grid(row=0, column=4, sticky="w")
        ttk.Entry(opts, textvariable=self.interval, width=7).grid(row=0, column=5, padx=(8, 0))
        ttk.Label(
            opts, text="建议先 1× 测试，再调到 2×；过快可能让游戏漏掉双击。", foreground="#555555"
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(9, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(13, 0))
        ttk.Button(buttons, text="保存动作", command=self.save).pack(side="left")
        ttk.Button(buttons, text="载入动作", command=self.load).pack(side="left", padx=8)
        ttk.Button(buttons, text="停止 急停热键", command=self.stop).pack(side="right")

        ttk.Separator(outer).pack(fill="x", pady=(14, 11))
        ttk.Label(
            outer,
            textvariable=self.status,
            font=("Microsoft YaHei UI", 10, "bold"),
            wraplength=500,
        ).pack(anchor="w")
        ttk.Label(outer, textvariable=self.info, wraplength=500).pack(anchor="w", pady=(6, 0))
        ttk.Label(outer, textvariable=self.target, wraplength=500).pack(anchor="w", pady=(6, 0))
        ttk.Label(
            outer,
            text="注意：成功切线后请按 急停热键；当前版本不会自动识别成功。",
            foreground="#9a5215",
            wraplength=500,
        ).pack(anchor="w", pady=(13, 0))

    def post(self, kind, *values):
        if kind != "action":
            logging.info("%s %s", kind, values)
        self.ui_queue.put((kind, *values))

    def pump(self):
        if self.closed:
            return
        while True:
            try:
                item = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            kind, *values = item
            if kind == "action":
                if values[0] == "start":
                    self.start_recording()
                elif values[0] == "finish":
                    self.finish_recording()
                elif values[0] == "replay":
                    self.toggle_replay()
                elif values[0] == "bind":
                    self.bind_game()
                elif values[0] == "stop":
                    self.stop()
            elif kind == "status":
                self.status.set(values[0])
            elif kind == "error":
                self.status.set("错误：" + values[0])
            elif kind == "idle":
                with self.lock:
                    self.mode = "idle"
                self.status.set(values[0])
        self.root.after(40, self.pump)

    def keyboard_hook(self, code, wparam, lparam):
        if code < 0:
            return user32.CallNextHookEx(None, code, wparam, lparam)
        try:
            k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if k.flags & LLKHF_INJECTED:
                return user32.CallNextHookEx(None, code, wparam, lparam)
            vk = int(k.vkCode)
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            up = wparam in (WM_KEYUP, WM_SYSKEYUP)
            if vk in CONTROL_KEYS and (down or up):
                if down and vk not in self.hotkey_held:
                    self.hotkey_held.add(vk)
                    if vk == VK_F12:
                        self.stop_event.set()  # emergency stop, no GUI latency
                    self.post("action", CONTROL_KEYS[vk])
                elif up:
                    self.hotkey_held.discard(vk)
                return 1  # Hotkeys are not passed through to the game/recording.
            if down or up:
                with self.lock:
                    if self.mode == "recording":
                        self.append_event(
                            {
                                "kind": "key",
                                "vk": vk,
                                "scan": int(k.scanCode),
                                "extended": bool(k.flags & LLKHF_EXTENDED),
                                "down": bool(down),
                            }
                        )
        except Exception as exc:
            self.post("error", f"键盘监听：{exc}")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def mouse_hook(self, code, wparam, lparam):
        if code < 0:
            return user32.CallNextHookEx(None, code, wparam, lparam)
        try:
            m = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if m.flags & LLMHF_INJECTED:
                return user32.CallNextHookEx(None, code, wparam, lparam)
            with self.lock:
                if self.mode == "recording":
                    x, y = int(m.pt.x), int(m.pt.y)
                    if wparam == WM_MOUSEMOVE:
                        t = time.perf_counter()
                        if t - self.last_move_t >= 0.022:
                            self.last_move_t = t
                            self.append_event({"kind": "move", "x": x, "y": y}, now=t)
                    else:
                        pairs = {
                            WM_LBUTTONDOWN: ("left", True),
                            WM_LBUTTONUP: ("left", False),
                            WM_RBUTTONDOWN: ("right", True),
                            WM_RBUTTONUP: ("right", False),
                            WM_MBUTTONDOWN: ("middle", True),
                            WM_MBUTTONUP: ("middle", False),
                        }
                        if wparam in pairs:
                            b, d = pairs[wparam]
                            self.append_event(
                                {"kind": "mouse", "button": b, "down": d, "x": x, "y": y}
                            )
                        elif wparam == WM_MOUSEWHEEL:
                            delta = ctypes.c_short((m.mouseData >> 16) & 0xFFFF).value
                            self.append_event({"kind": "wheel", "delta": delta, "x": x, "y": y})
        except Exception as exc:
            self.post("error", f"鼠标监听：{exc}")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def append_event(self, event, now=None):
        # Caller holds lock. Hooks must return quickly.
        if len(self.events) >= self.max_events:
            return
        # Never record input typed in other applications after an Alt+Tab.
        if foreground_pid() != self.target_pid:
            return
        event["t"] = round((now or time.perf_counter()) - self.started_at, 5)
        self.events.append(event)

    def hook_worker(self):
        self.hook_thread_id = kernel32.GetCurrentThreadId()
        module = kernel32.GetModuleHandleW(None)
        kh = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self.kb_proc, module, 0)
        mh = user32.SetWindowsHookExW(WH_MOUSE_LL, self.ms_proc, module, 0)
        self.hooks = (kh, mh)
        if not kh or not mh:
            err = ctypes.get_last_error()
            self.post("error", f"无法安装系统输入监听（错误码 {err}）。尝试关闭冲突工具后重启。")
            if kh:
                user32.UnhookWindowsHookEx(kh)
            if mh:
                user32.UnhookWindowsHookEx(mh)
            return
        self.ready = True
        self.post("status", "就绪。请使用上方自定义热键，或倒计时按钮。")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(kh)
        user32.UnhookWindowsHookEx(mh)

    def start_recording(self):
        with self.lock:
            if self.mode == "playing":
                self.status.set("正在回放，请先按 急停热键 停止。")
                return
            pid, title = foreground()
            if not pid or pid == os.getpid():
                self.status.set("请先切到游戏窗口，再按 开始录制热键。不要在本程序窗口中录制。")
                return
            self.mode = "recording"
            self.events = []
            self.started_at = time.perf_counter()
            self.last_move_t = -1.0
            self.target_pid, self.target_title = pid, title
            self.saved_screen = screen_bounds()
            self.stop_event.clear()
        self.status.set("● 录制中……操作一次完整的切线流程，按 结束录制热键 结束。")
        self.info.set("已清空旧动作，正在录制新动作。")
        self.target.set(f"绑定窗口：{title}（PID {pid}）")

    def finish_recording(self):
        with self.lock:
            if self.mode != "recording":
                return
            self.mode = "idle"
            count = len(self.events)
            duration = self.events[-1]["t"] if self.events else 0.0
        self.info.set(f"已录制：{count} 个输入事件，时长 {duration:.2f} 秒。")
        self.status.set(
            "录制完成。切回相同游戏窗口，按 回放热键 开始；按 急停热键 停止。"
            if count
            else "没有录到动作。"
        )

    def bind_game(self):
        """Trust the currently focused process for an already recorded/loaded macro."""
        with self.lock:
            if self.mode != "idle":
                self.status.set("录制或回放期间不能重新绑定游戏。")
                return
            if not self.events:
                self.status.set("请先录制或载入动作，再按 绑定热键 绑定游戏。")
                return
            pid, title = foreground()
            if not pid or pid == os.getpid():
                self.status.set("请切到游戏窗口按 绑定热键，不要在本软件窗口绑定。")
                return
            if screen_bounds() != self.saved_screen:
                self.status.set("屏幕布局与录制时不同，无法绑定：请重新录制。")
                return
            self.target_pid, self.target_title = pid, title
        self.target.set(f"绑定窗口：{title}（PID {pid}）")
        self.status.set("已绑定当前游戏窗口。按 回放热键 回放，急停热键 随时停止。")

    def toggle_replay(self):
        if self.mode == "playing":
            self.stop()
            return
        if self.mode == "recording":
            self.status.set("请先按 结束录制热键 结束录制。")
            return
        with self.lock:
            events = [dict(e) for e in self.events]
        if not events:
            self.status.set("没有动作：请先 开始录制热键 录制一次完整流程。")
            return
        if screen_bounds() != self.saved_screen:
            self.status.set("屏幕分辨率/多显示器布局与录制时不同，请重新录制。")
            return
        pid, _ = foreground()
        if not self.target_pid or pid != self.target_pid:
            self.status.set("前台不是录制时的游戏窗口。切回游戏后按 回放热键。")
            return
        try:
            speed = float(self.speed.get())
            repeats = int(self.repeat.get())
            interval = float(self.interval.get())
            if not (1 <= speed <= 4 and 1 <= repeats <= 1000 and 0.5 <= interval <= 15):
                raise ValueError()
        except ValueError:
            self.status.set("设置无效：速度 1–4×、尝试 1–1000 次、间隔 0.5–15 秒。")
            return
        self.stop_event.clear()
        with self.lock:
            self.mode = "playing"
        self.status.set("▶ 正在循环回放。切线成功后立即按 急停热键。")
        threading.Thread(
            target=self.replay_worker,
            args=(events, speed, repeats, interval, self.target_pid),
            daemon=True,
        ).start()

    def sleep_interruptible(self, seconds):
        return not self.stop_event.wait(max(0, seconds))

    def replay_worker(self, events, speed, repeats, interval, pid):
        active_keys = {}
        active_buttons = set()
        result = "回放已结束。"
        try:
            for attempt in range(1, repeats + 1):
                if self.stop_event.is_set():
                    result = "已停止。"
                    break
                self.post("status", f"▶ 第 {attempt}/{repeats} 次切线尝试。急停热键 随时停止。")
                prev_t = 0.0
                last_button_up = {}  # preserve detectable presses at high speed
                for e in events:
                    if self.stop_event.is_set():
                        result = "已停止。"
                        break
                    if foreground_pid() != pid:
                        result = "已停止：游戏失去前台焦点，避免误点其他窗口。"
                        self.stop_event.set()
                        break
                    delay = max(0.0, (e["t"] - prev_t) / speed)
                    prev_t = e["t"]
                    if e["kind"] == "mouse":
                        b = e["button"]
                        if not e["down"] and b in active_buttons:
                            delay = max(delay, 0.035)
                        elif e["down"] and b in last_button_up:
                            delay = max(delay, 0.045)
                    elif e["kind"] == "key" and not e["down"]:
                        delay = max(delay, 0.03)
                    if not self.sleep_interruptible(delay):
                        result = "已停止。"
                        break
                    # Focus may change while waiting.
                    if foreground_pid() != pid:
                        result = "已停止：游戏失去前台焦点。"
                        self.stop_event.set()
                        break
                    if e["kind"] == "key":
                        send_key(e, e["down"])
                        key = (e["vk"], e.get("scan", 0), bool(e.get("extended")))
                        if e["down"]:
                            active_keys[key] = e
                        else:
                            active_keys.pop(key, None)
                    elif e["kind"] == "move":
                        send_move(e["x"], e["y"])
                    elif e["kind"] == "mouse":
                        send_move(e["x"], e["y"])
                        send_mouse_button(e["button"], e["down"])
                        if e["down"]:
                            active_buttons.add(e["button"])
                        else:
                            active_buttons.discard(e["button"])
                            last_button_up[e["button"]] = time.perf_counter()
                    elif e["kind"] == "wheel":
                        send_move(e["x"], e["y"])
                        send_wheel(e["delta"])
                if self.stop_event.is_set():
                    break
                if attempt < repeats and not self.sleep_interruptible(interval):
                    result = "已停止。"
                    break
            else:
                result = f"已完成 {repeats} 次尝试。是否成功请以游戏画面为准。"
        except Exception as exc:
            result = f"回放错误：{exc}"
        finally:
            # Release only synthetic keys/buttons we pressed, including emergency abort.
            for e in active_keys.values():
                try:
                    send_key(e, False)
                except OSError:
                    pass
            for b in active_buttons:
                try:
                    send_mouse_button(b, False)
                except OSError:
                    pass
            self.post("idle", result)

    def stop(self):
        self.stop_event.set()
        if self.mode == "recording":
            self.finish_recording()
            self.status.set("已停止录制。")
        elif self.mode == "playing":
            self.status.set("正在停止，松开程序模拟的按键…")
        else:
            self.status.set("当前没有运行中的回放。")

    def save(self):
        if self.mode != "idle":
            self.status.set("请先结束录制或回放，再保存。")
            return
        if not self.events:
            self.status.set("没有可保存的动作。")
            return
        path = filedialog.asksaveasfilename(
            title="保存录制动作",
            defaultextension=".json",
            filetypes=[("动作文件", "*.json")],
            initialfile="切线动作.json",
        )
        if path:
            try:
                Path(path).write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "events": self.events,
                            "screen": self.saved_screen,
                            "title": self.target_title,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                self.status.set("动作已保存。")
            except OSError as exc:
                self.status.set(f"保存失败：{exc}")

    def load(self):
        if self.mode != "idle":
            self.status.set("请先结束录制或回放。")
            return
        path = filedialog.askopenfilename(
            title="载入录制动作", filetypes=[("动作文件", "*.json")]
        )
        if path:
            try:
                if os.path.getsize(path) > 1_000_000:
                    raise ValueError("文件过大。")
                data = validate_macro(json.loads(Path(path).read_text(encoding="utf-8")))
                self.events = data["events"]
                self.saved_screen = data["screen"]
                self.target_title = str(data.get("title", "未知游戏"))[:200]
                self.target_pid = 0  # Old process IDs must never be reused as trusted target.
                self.info.set(
                    f"已载入 {len(self.events)} 个事件，时长 {self.events[-1]['t']:.2f} 秒。"
                )
                self.target.set("绑定窗口：未绑定（切到游戏窗口后按 绑定热键）")
                self.status.set(
                    "载入成功。切到游戏按 绑定热键 绑定当前窗口，再按 回放热键 回放。"
                )
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                self.status.set(f"载入失败：{exc}")

    def on_close(self):
        if self.mode == "playing":
            messagebox.showinfo("先停止", "请按 急停热键 停止当前回放，再关闭程序。")
            return
        self.closed = True
        self.stop_event.set()
        if self.hook_thread_id:
            user32.PostThreadMessageW(self.hook_thread_id, WM_QUIT, 0, 0)
        if self.hook_thread:
            self.hook_thread.join(timeout=1)
        self.root.destroy()


def main():
    set_dpi_awareness()
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    MacroApp(root)
    root.mainloop()


# v1.1: portable launcher, configurable controls and explicit window binding.
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "GameLineMacro"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = DATA_DIR / "GameLineMacro.log"
_handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
logging.basicConfig(
    level=logging.INFO, handlers=[_handler], format="%(asctime)s %(levelname)s %(message)s"
)
CONFIG = DATA_DIR / "settings.json"
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ScreenToClient.restype = wintypes.BOOL
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel32.GetProcessTimes.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
MODIFIERS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
DEFAULT_KEYS = ["Ctrl+Alt+1", "Ctrl+Alt+2", "Ctrl+Alt+3", "Ctrl+Alt+4", "Ctrl+Alt+5"]
ACTIONS = ["start", "finish", "replay", "bind", "stop"]


def parse_hotkey(text):
    parts = text.upper().replace(" ", "").split("+")
    if not parts or len(parts) != len(set(parts)):
        raise ValueError("热键格式无效")
    modifiers = frozenset(parts[:-1])
    if not modifiers <= {"CTRL", "ALT", "SHIFT"}:
        raise ValueError("修饰键只能用 Ctrl、Alt、Shift")
    key = parts[-1]
    extended = {
        "PGUP": 0x21,
        "PAGEUP": 0x21,
        "PGDN": 0x22,
        "PAGEDOWN": 0x22,
        "HOME": 0x24,
        "END": 0x23,
        "INSERT": 0x2D,
        "INS": 0x2D,
        "DELETE": 0x2E,
        "DEL": 0x2E,
        "PAUSE": 0x13,
        "SCROLLLOCK": 0x91,
    }
    if key in extended:
        vk = extended[key]
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif len(key) == 1 and key.isascii() and key.isalnum() and modifiers:
        vk = ord(key)
    else:
        raise ValueError("支持 PgUp/PgDn/Home/End/Insert/Delete、F1–F24及 Ctrl/Alt/Shift 组合")
    return modifiers, vk


def window_rect(hwnd):
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (r.left, r.top, r.right, r.bottom)


def identity(hwnd):
    if not hwnd or not user32.IsWindow(hwnd):
        raise ValueError("绑定窗口已关闭，请重新绑定")
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        raise OSError("无法确认目标进程身份，请检查权限并重新绑定")
    times = [wintypes.FILETIME() for _ in range(4)]
    try:
        if not kernel32.GetProcessTimes(h, *[ctypes.byref(t) for t in times]):
            raise ctypes.WinError(ctypes.get_last_error())
        return (pid.value, times[0].dwHighDateTime, times[0].dwLowDateTime)
    finally:
        kernel32.CloseHandle(h)


BaseApp = MacroApp


class MacroApp(BaseApp):
    def build_ui(self):
        self.root.title("GameLineMacro · 游戏切线录制器 v1.1")
        self.hotkeys = [tk.StringVar(value=k) for k in DEFAULT_KEYS]
        self.hk_map = {parse_hotkey(k): a for k, a in zip(DEFAULT_KEYS, ACTIONS)}
        self.transport = tk.StringVar(value="前台输入（推荐）")
        try:
            config = json.loads(CONFIG.read_text(encoding="utf-8"))
            keys = config["hotkeys"]
            if len(keys) != 5 or len({parse_hotkey(k) for k in keys}) != 5:
                raise ValueError("热键必须为五组互不重复的组合")
            self.hk_map = {parse_hotkey(k): a for k, a in zip(keys, ACTIONS)}
            for v, k in zip(self.hotkeys, keys):
                v.set(k)
        except FileNotFoundError:
            pass
        except Exception:
            logging.exception("Invalid settings; defaults restored")
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text="游戏切线动作录制器  v1.1", font=("Microsoft YaHei UI", 17, "bold")
        ).pack(anchor="w")
        ttk.Label(outer, text="先以 1 倍速、1 次回放验证；成功切线后手动停止。").pack(
            anchor="w", pady=5
        )
        hot = ttk.LabelFrame(outer, text="自定义全局热键（填写后点应用）", padding=10)
        hot.pack(fill="x", pady=6)
        for i, label in enumerate(
            ["开始录制", "结束录制", "回放 / 停止", "绑定当前游戏", "紧急停止"]
        ):
            ttk.Label(hot, text=label).grid(row=i // 3 * 2, column=i % 3 * 2, sticky="w", padx=5)
            ttk.Entry(hot, textvariable=self.hotkeys[i], width=17).grid(
                row=i // 3 * 2 + 1, column=i % 3 * 2, padx=5, pady=3
            )
        ttk.Button(hot, text="应用并保存", command=self.apply_hotkeys).grid(row=3, column=4)
        ttk.Label(
            hot, text="支持 Ctrl+Alt+字母/数字、Shift 组合及 F1–F24；组合键可能被其他软件占用。"
        ).grid(row=4, column=0, columnspan=6, sticky="w", pady=5)
        opts = ttk.LabelFrame(outer, text="回放设置", padding=10)
        opts.pack(fill="x", pady=6)
        for i, (name, var) in enumerate(
            [
                ("速度 1–4×", self.speed),
                ("次数 1–1000", self.repeat),
                ("间隔 0.5–15 秒", self.interval),
            ]
        ):
            ttk.Label(opts, text=name).grid(row=0, column=i * 2, padx=4)
            ttk.Entry(opts, textvariable=var, width=8).grid(row=0, column=i * 2 + 1, padx=4)
        ttk.Combobox(
            opts,
            textvariable=self.transport,
            state="readonly",
            width=36,
            values=["前台输入（推荐）", "后台窗口消息（实验，不保证游戏支持）"],
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=8)
        ttk.Label(
            opts, text="前台：切走即停止。后台：不移动真实鼠标，不自动抢焦点；最小化即停止。"
        ).grid(row=2, column=0, columnspan=6, sticky="w")
        btn = ttk.Frame(outer)
        btn.pack(fill="x", pady=8)
        for text, cmd in [
            ("3秒后录制", lambda: self.countdown("start")),
            ("结束录制", self.finish_recording),
            ("3秒后绑定", lambda: self.countdown("bind")),
            ("3秒后回放", lambda: self.countdown("replay")),
            ("停止", self.stop),
        ]:
            ttk.Button(btn, text=text, command=cmd).pack(side="left", padx=2)
        btn = ttk.Frame(outer)
        btn.pack(fill="x", pady=3)
        for text, cmd in [
            ("保存动作", self.save),
            ("载入动作", self.load),
            ("打开日志", lambda: os.startfile(str(LOG_PATH))),
            ("打开使用说明", self.open_help),
        ]:
            ttk.Button(btn, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Separator(outer).pack(fill="x", pady=12)
        for var in [self.status, self.info, self.target]:
            ttk.Label(outer, textvariable=var, wraplength=690).pack(anchor="w", pady=4)
        ttk.Label(
            outer,
            text="不会识别是否切线成功。后台消息返回成功只代表入队，不代表游戏接受。\n录制期间不要输入密码；窗口移动、缩放或游戏重启后请重新录制/绑定。",
            foreground="#955018",
            wraplength=690,
        ).pack(anchor="w", pady=10)
        self.root.report_callback_exception = self.ui_error

    def open_help(self):
        base = (
            Path(sys.executable).parent
            if getattr(sys, "frozen", False)
            else Path(__file__).parent
        )
        path = base / "使用说明.txt"
        if path.exists():
            os.startfile(str(path))
        else:
            messagebox.showinfo("使用说明", "请查阅压缩包内的使用说明.txt。")

    def ui_error(self, typ, value, tb):
        logging.error("GUI exception", exc_info=(typ, value, tb))
        self.stop_event.set()
        messagebox.showerror("操作失败", f"{value}\n\n日志：{LOG_PATH}")

    def apply_hotkeys(self):
        if self.mode != "idle":
            messagebox.showinfo("请先停止", "录制或回放期间不能修改热键。")
            return
        try:
            keys = [v.get().strip() for v in self.hotkeys]
            parsed = [parse_hotkey(k) for k in keys]
            if len(set(parsed)) != 5:
                raise ValueError("五组热键不能重复")
            temp = CONFIG.with_suffix(".tmp")
            temp.write_text(json.dumps({"hotkeys": keys}, ensure_ascii=False), encoding="utf-8")
            temp.replace(CONFIG)
            self.hk_map = dict(zip(parsed, ACTIONS))
            self.status.set("热键已应用并保存；若被其他软件占用，请改用其他组合或倒计时按钮。")
            logging.info("Hotkeys updated: %s", keys)
        except Exception as e:
            messagebox.showerror("热键无效", str(e))

    def countdown(self, action):
        if self.mode != "idle":
            self.status.set("请先停止当前录制或回放。")
            return
        self.count_token = getattr(self, "count_token", 0) + 1
        token = self.count_token

        def tick(n):
            if self.closed or token != self.count_token:
                return
            if n:
                self.status.set(f"{n} 秒后执行，请切到游戏窗口…")
                self.root.after(1000, lambda: tick(n - 1))
            else:
                {
                    "start": self.start_recording,
                    "bind": self.bind_game,
                    "replay": self.toggle_replay,
                }[action]()

        tick(3)

    def keyboard_hook(self, code, wparam, lparam):
        if code < 0:
            return user32.CallNextHookEx(None, code, wparam, lparam)
        try:
            k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if k.flags & LLKHF_INJECTED:
                return user32.CallNextHookEx(None, code, wparam, lparam)
            vk = int(k.vkCode)
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            up = wparam in (WM_KEYUP, WM_SYSKEYUP)
            if not (down or up):
                return user32.CallNextHookEx(None, code, wparam, lparam)
            was = vk in self.physical
            if down:
                self.physical.add(vk)
            else:
                self.physical.discard(vk)
            mods = set()
            if self.physical & {0x11, 0xA2, 0xA3}:
                mods.add("CTRL")
            if self.physical & {0x12, 0xA4, 0xA5}:
                mods.add("ALT")
            if self.physical & {0x10, 0xA0, 0xA1}:
                mods.add("SHIFT")
            action = self.hk_map.get((frozenset(mods), vk)) if down else None
            if action:
                self.record_gate = bool(self.physical & MODIFIERS)
                self.swallowed.add(vk)
                if not was:
                    if action in ("stop", "replay") and self.mode == "playing":
                        self.stop_event.set()
                    # Strip the control chord's trailing modifier-down events.
                    with self.lock:
                        if self.mode == "recording":
                            while (
                                self.events
                                and self.events[-1]["kind"] == "key"
                                and self.events[-1]["vk"] in MODIFIERS
                                and self.events[-1]["down"]
                            ):
                                self.events.pop()
                    self.action_windows[action] = int(user32.GetForegroundWindow() or 0)
                    self.post("action", action)
                return 1
            if vk in self.swallowed:
                if up:
                    self.swallowed.discard(vk)
                return 1
            if self.record_gate:
                if not self.physical & MODIFIERS:
                    self.record_gate = False
                return user32.CallNextHookEx(None, code, wparam, lparam)
            with self.lock:
                if self.mode == "recording":
                    self.append_event(
                        {
                            "kind": "key",
                            "vk": vk,
                            "scan": int(k.scanCode),
                            "extended": bool(k.flags & LLKHF_EXTENDED),
                            "down": bool(down),
                        }
                    )
        except Exception:
            logging.exception("Keyboard hook")
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def bind_target(self):
        hwnd = user32.GetForegroundWindow()
        if not hwnd or foreground_pid() == os.getpid():
            raise ValueError("请切到游戏窗口再操作")
        self.bind_identity = identity(hwnd)
        self.target_hwnd = hwnd
        self.target_rect = window_rect(hwnd)
        self.target_pid = self.bind_identity[0]
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        self.target_title = buf.value or "（无标题窗口）"
        self.target.set(f"绑定：{self.target_title}  PID={self.target_pid}  HWND={hwnd}")
        logging.info("Bound HWND=%s PID=%s rect=%s", hwnd, self.target_pid, self.target_rect)

    def start_recording(self):
        if not self.ready:
            self.status.set("监听尚未就绪，请查看日志。")
            return
        if self.mode != "idle":
            self.status.set("请先停止当前操作。")
            return
        try:
            self.bind_target()
        except Exception as e:
            self.status.set(str(e))
            return
        self.record_gate = bool(self.physical & MODIFIERS)
        with self.lock:
            self.mode = "recording"
            self.events = []
            self.started_at = time.perf_counter()
            self.last_move_t = -1
            self.saved_screen = screen_bounds()
            self.stop_event.clear()
        self.info.set("已清空旧动作，正在录制新动作。")
        self.status.set("录制中：完成切线操作后，使用“结束录制”热键。最长120秒/6000事件。")

    def pump(self):
        if self.mode == "recording" and (
            time.perf_counter() - self.started_at > 120
            or len(self.events) >= 6000
            or user32.GetForegroundWindow() != self.target_hwnd
        ):
            self.finish_recording()
        BaseApp.pump(self)

    def append_event(self, event, now=None):
        if self.record_gate:
            return
        if user32.GetForegroundWindow() != self.target_hwnd:
            self.post("action", "finish")
            return
        if window_rect(self.target_hwnd) != self.target_rect:
            self.post("action", "finish")
            return
        if len(self.events) >= 6000 or time.perf_counter() - self.started_at > 120:
            self.post("action", "finish")
            return
        BaseApp.append_event(self, event, now)

    def finish_recording(self):
        BaseApp.finish_recording(self)
        if self.mode == "idle" and self.events:
            self.status.set("录制结束。先以1倍速、1次回放验证；使用当前设置的回放/急停热键。")

    def bind_game(self):
        if self.mode != "idle":
            self.status.set("请先停止当前操作。")
            return
        if not self.events:
            self.status.set("请先录制或载入动作。")
            return
        if screen_bounds() != self.saved_screen:
            self.status.set("屏幕布局已变，请重新录制。")
            return
        try:
            self.bind_target()
            self.status.set("绑定成功；载入旧动作后，请确认游戏窗口位置、尺寸和录制时一致。")
        except Exception as e:
            self.status.set(str(e))

    def check_target(self, background):
        if identity(self.target_hwnd) != self.bind_identity:
            raise ValueError("目标进程已变化，请重新绑定")
        if user32.IsIconic(self.target_hwnd):
            raise ValueError("目标窗口已最小化，回放停止")
        if (
            screen_bounds() != self.saved_screen
            or window_rect(self.target_hwnd) != self.target_rect
        ):
            raise ValueError("窗口位置/尺寸或屏幕布局已变化，请重新录制")
        if not background and user32.GetForegroundWindow() != self.target_hwnd:
            raise ValueError("游戏失去前台焦点，已停止以避免误操作")

    def toggle_replay(self):
        if self.mode == "playing":
            self.stop()
            return
        if self.mode != "idle":
            self.status.set("请先结束录制。")
            return
        if not self.ready:
            self.status.set("监听未就绪，不能启动回放。")
            return
        try:
            speed = float(self.speed.get())
            repeats = int(self.repeat.get())
            interval = float(self.interval.get())
            if not (1 <= speed <= 4 and 1 <= repeats <= 1000 and 0.5 <= interval <= 15):
                raise ValueError("速度1–4、次数1–1000、间隔0.5–15秒")
            validate_macro({"version": 1, "events": self.events, "screen": self.saved_screen})
            background = self.transport.get().startswith("后台")
            self.check_target(background)
            # Background starts directly; compatibility guidance is in help.
            self.stop_event.clear()
            self.mode = "playing"
            self.worker = threading.Thread(
                target=self.replay_worker,
                args=([dict(e) for e in self.events], speed, repeats, interval, background),
                daemon=True,
            )
            self.worker.start()
        except Exception as e:
            self.status.set(f"不能回放：{e}")
            logging.warning("Replay rejected: %s", e)

    def background_send(self, e, buttons, double=False, cleanup=False):
        if cleanup:
            if identity(self.target_hwnd) != self.bind_identity:
                return
        else:
            self.check_target(True)
        hwnd = self.target_hwnd
        if cleanup and e["kind"] == "mouse" and hasattr(self, "last_mouse_event"):
            e = dict(self.last_mouse_event, down=False, button=e["button"])
        if not cleanup and e["kind"] == "mouse":
            self.last_mouse_event = dict(e)
        kind = e["kind"]
        wp = 0
        lp = 0
        if kind != "key" and "_rx" in e:
            g = client_geometry(hwnd)
            e = dict(e, x=e["_rx"] + g[0], y=e["_ry"] + g[1])
        if kind != "key" and "route" in e:
            child, route = child_route(hwnd, e["x"], e["y"])
            if route != e["route"]:
                raise ValueError("目标子窗口结构与录制时不一致")
            hwnd = child
        if kind == "key":
            msg = WM_KEYDOWN if e["down"] else WM_KEYUP
            lp = 1 | (int(e.get("scan", 0)) << 16) | (int(bool(e.get("extended"))) << 24)
            if not e["down"]:
                lp |= (1 << 30) | (1 << 31)
            wp = e["vk"]
        else:
            pt = POINT(e["x"], e["y"])
            if not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
                raise ctypes.WinError(ctypes.get_last_error())
            r = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(r))
            if not cleanup and not (0 <= pt.x < r.right and 0 <= pt.y < r.bottom):
                raise ValueError("后台鼠标动作超出绑定窗口客户区")
            lp = (pt.x & 0xFFFF) | ((pt.y & 0xFFFF) << 16)
            wp = sum(
                flag for b, flag in [("left", 1), ("right", 2), ("middle", 16)] if b in buttons
            )
            if kind == "move":
                msg = WM_MOUSEMOVE
            elif kind == "wheel":
                msg = WM_MOUSEWHEEL
                wp |= (e["delta"] & 0xFFFF) << 16
                lp = (e["x"] & 0xFFFF) | ((e["y"] & 0xFFFF) << 16)
            else:
                msg = {"left": WM_LBUTTONDOWN, "right": WM_RBUTTONDOWN, "middle": WM_MBUTTONDOWN}[
                    e["button"]
                ]
                if not e["down"]:
                    msg += 1
                elif double:
                    msg += 2
        if not user32.PostMessageW(hwnd, msg, wp, lp):
            raise ctypes.WinError(ctypes.get_last_error())

    def replay_worker(self, events, speed, repeats, interval, background):
        keys = {}
        buttons = set()
        last_click = {}
        result = "已停止。"
        try:
            # Allow the physical hotkey modifiers to be released before input injection.
            deadline = time.perf_counter() + 3
            while self.physical:
                if self.stop_event.wait(0.02):
                    return
                if time.perf_counter() > deadline:
                    raise ValueError("请松开所有热键后再回放")
            for attempt in range(1, repeats + 1):
                prev = 0
                last_click.clear()
                self.post("status", f"回放 {attempt}/{repeats}；请用设置的急停热键停止。")
                for e in events:
                    delay = max(0, (e["t"] - prev) / speed)
                    prev = e["t"]
                    if e["kind"] in ("key", "mouse"):
                        delay = max(delay, 0.035)
                    end = time.perf_counter() + delay
                    while time.perf_counter() < end:
                        if self.stop_event.wait(min(0.02, max(0, end - time.perf_counter()))):
                            return
                        self.check_target(background)
                    if self.stop_event.is_set():
                        return
                    self.check_target(background)
                    double = False
                    if e["kind"] == "key":
                        if e["down"]:
                            keys[e["vk"]] = e
                    if e["kind"] == "mouse":
                        self.last_mouse = (e["x"], e["y"])
                        b = e["button"]
                        if e["down"]:
                            buttons.add(b)
                            old = last_click.get(b)
                            double = bool(
                                old
                                and time.perf_counter() - old[0] <= 0.5
                                and abs(e["x"] - old[1]) <= 4
                                and abs(e["y"] - old[2]) <= 4
                            )
                            if double:
                                last_click.pop(b, None)
                            else:
                                last_click[b] = (time.perf_counter(), e["x"], e["y"])
                        else:
                            buttons.discard(b)
                    if background:
                        self.background_send(e, buttons, double)
                    elif e["kind"] == "key":
                        send_key(e, e["down"])
                    elif e["kind"] == "move":
                        send_move(e["x"], e["y"])
                    elif e["kind"] == "mouse":
                        send_move(e["x"], e["y"])
                        send_mouse_button(e["button"], e["down"])
                    elif e["kind"] == "wheel":
                        send_move(e["x"], e["y"])
                        send_wheel(e["delta"])
                    if e["kind"] == "key" and not e["down"]:
                        keys.pop(e["vk"], None)
                # Release unbalanced input before each new attempt as well as on stop.
                self.release_inputs(keys, buttons, background)
                if attempt < repeats:
                    end = time.perf_counter() + interval
                    while time.perf_counter() < end:
                        if self.stop_event.wait(min(0.02, max(0, end - time.perf_counter()))):
                            return
                        self.check_target(background)
            result = f"已执行 {repeats} 次动作；是否切线成功需看游戏画面。"
        except Exception as e:
            result = f"回放停止：{e}"
            logging.exception("Replay stopped")
        finally:
            self.release_inputs(keys, buttons, background)
            self.post("idle", result)

    def release_inputs(self, keys, buttons, background):
        for e in list(keys.values()):
            try:
                if background:
                    self.background_send(dict(e, down=False), set(), cleanup=True)
                else:
                    send_key(e, False)
            except Exception:
                logging.exception("Release key")
        for b in list(buttons):
            try:
                if background:
                    self.background_send(
                        {
                            "kind": "mouse",
                            "button": b,
                            "down": False,
                            "x": getattr(
                                self,
                                "last_mouse",
                                (self.target_rect[0] + 20, self.target_rect[1] + 50),
                            )[0],
                            "y": getattr(
                                self,
                                "last_mouse",
                                (self.target_rect[0] + 20, self.target_rect[1] + 50),
                            )[1],
                        },
                        set(),
                        cleanup=True,
                    )
                else:
                    send_mouse_button(b, False)
            except Exception:
                logging.exception("Release mouse")
        keys.clear()
        buttons.clear()

    def stop(self):
        self.count_token = getattr(self, "count_token", 0) + 1
        BaseApp.stop(self)

    def load(self):
        BaseApp.load(self)
        if self.target_pid == 0:
            self.target_hwnd = 0
            self.bind_identity = None

    def on_close(self):
        if self.mode == "playing":
            self.stop()
            self.root.after(60, self.on_close)
            return
        self.count_token = getattr(self, "count_token", 0) + 1
        BaseApp.on_close(self)


user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetDpiForWindow.restype = wintypes.UINT
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]


def client_geometry(hwnd):
    r = wintypes.RECT()
    pt = POINT(0, 0)
    if not user32.GetClientRect(hwnd, ctypes.byref(r)) or not user32.ClientToScreen(
        hwnd, ctypes.byref(pt)
    ):
        raise ValueError("无法读取客户区")
    return (pt.x, pt.y, r.right, r.bottom, int(user32.GetDpiForWindow(hwnd)))


def window_signature(hwnd):
    pid = identity(hwnd)[0]
    h = kernel32.OpenProcess(0x1000, False, pid)
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            raise ValueError("无法确认游戏程序路径")
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        return [buf.value.casefold(), cls.value]
    finally:
        kernel32.CloseHandle(h)


user32.ChildWindowFromPointEx.argtypes = [wintypes.HWND, POINT, wintypes.UINT]
user32.ChildWindowFromPointEx.restype = wintypes.HWND


def child_route(hwnd, x, y):
    route = []
    for _ in range(16):
        pt = POINT(x, y)
        if not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
            raise ValueError("子窗口坐标转换失败")
        child = user32.ChildWindowFromPointEx(hwnd, pt, 7)
        if not child or child == hwnd:
            return hwnd, route
        if identity(child) != identity(hwnd):
            raise ValueError("拒绝跨进程子窗口")
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(child, buf, 256)
        route.append(buf.value)
        hwnd = child
    raise ValueError("子窗口层级过深")


LegacyApp = MacroApp


class MacroApp(LegacyApp):
    def build_ui(self):
        self.action_windows = {}
        self.relative_meta = None
        self.root.title("键鼠录制器 · 作者 ELIO · v1.2")
        self.root.geometry("800x780")
        self.root.minsize(800, 780)
        self.hotkeys = [tk.StringVar(value=k) for k in DEFAULT_KEYS]
        try:
            keys = json.loads(CONFIG.read_text(encoding="utf-8"))["hotkeys"]
            if len(keys) != 5 or len(set(map(parse_hotkey, keys))) != 5:
                raise ValueError()
            for v, k in zip(self.hotkeys, keys):
                v.set(k)
        except Exception:
            pass
        self.hk_map = dict(zip([parse_hotkey(v.get()) for v in self.hotkeys], ACTIONS))
        self.transport = tk.StringVar(value="后台窗口消息（实验）")
        style = ttk.Style()
        style.configure("TButton", padding=(10, 7))
        style.configure("TLabel", font=("Microsoft YaHei UI", 10))
        outer = ttk.Frame(self.root, padding=22)
        outer.pack(fill="both", expand=True)
        head = ttk.Frame(outer)
        head.pack(fill="x", pady=(0, 18))
        ttk.Label(head, text="键鼠录制器", font=("Microsoft YaHei UI", 23, "bold")).pack(
            side="left"
        )
        ttk.Label(head, text="作者 ELIO", foreground="#64748b").pack(
            side="left", padx=14, pady=(10, 0)
        )
        card = tk.Frame(outer, bg="#142b49", padx=18, pady=16)
        card.pack(fill="x", pady=(0, 16))
        tk.Label(
            card, text="运行状态", fg="#8ec5ff", bg="#142b49", font=("Microsoft YaHei UI", 10)
        ).pack(anchor="w")
        tk.Label(
            card,
            textvariable=self.status,
            fg="white",
            bg="#142b49",
            font=("Microsoft YaHei UI", 13, "bold"),
            wraplength=690,
            justify="left",
        ).pack(anchor="w", pady=7)
        for var in (self.info, self.target):
            tk.Label(
                card, textvariable=var, fg="#cedbeb", bg="#142b49", wraplength=690, justify="left"
            ).pack(anchor="w", pady=2)
        opts = ttk.LabelFrame(outer, text="01  回放设置", padding=12)
        opts.pack(fill="x", pady=6)
        for i, (label, var) in enumerate(
            [("速度 ×", self.speed), ("次数", self.repeat), ("间隔 秒", self.interval)]
        ):
            ttk.Label(opts, text=label).grid(row=0, column=i * 2, padx=7)
            ttk.Entry(opts, textvariable=var, width=9).grid(row=0, column=i * 2 + 1, padx=7)
        ttk.Combobox(
            opts,
            textvariable=self.transport,
            state="readonly",
            width=30,
            values=["后台窗口消息（实验）", "前台输入"],
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Button(opts, text="单次测试（1×）", command=self.single_test).grid(
            row=1, column=3, columnspan=3, pady=(12, 0)
        )
        hot = ttk.LabelFrame(outer, text="02  全局热键", padding=12)
        hot.pack(fill="x", pady=8)
        for i, label in enumerate(
            ["开始录制", "结束录制", "回放 / 停止", "绑定当前窗口", "紧急停止"]
        ):
            ttk.Label(hot, text=label).grid(row=(i // 3) * 2, column=i % 3, sticky="w", padx=7)
            ttk.Entry(hot, textvariable=self.hotkeys[i], width=23).grid(
                row=(i // 3) * 2 + 1, column=i % 3, padx=7, pady=(3, 10)
            )
        ttk.Button(hot, text="应用并保存", command=self.apply_hotkeys).grid(row=3, column=2)
        ttk.Label(
            hot,
            text="支持 PgUp / PgDn / Home / End / Insert / Delete 及 Ctrl、Alt、Shift 组合",
            foreground="#64748b",
        ).grid(row=4, column=0, columnspan=3, sticky="w")
        bar = ttk.Frame(outer)
        bar.pack(fill="x", pady=10)
        for label, cmd in [
            ("3秒后录制", lambda: self.countdown("start")),
            ("结束录制", self.finish_recording),
            ("3秒后回放", lambda: self.countdown("replay")),
            ("停止", self.stop),
        ]:
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=3)
        bar = ttk.Frame(outer)
        bar.pack(fill="x")
        for label, cmd in [
            ("保存动作", self.save),
            ("载入动作", self.load),
            ("日志", lambda: os.startfile(str(LOG_PATH))),
            ("使用说明", self.open_help),
        ]:
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=3)
        self.root.report_callback_exception = self.ui_error
        try:
            self.root.iconbitmap(str(Path(__file__).with_name("recorder.ico")))
        except Exception:
            pass

    def bind_target(self):
        hwnd = (
            self.action_windows.get("replay")
            or self.action_windows.get("start")
            or self.action_windows.get("bind")
            or int(user32.GetForegroundWindow() or 0)
        )
        self.action_windows.clear()
        if not hwnd or identity(hwnd)[0] == os.getpid():
            raise ValueError("请先点击目标游戏客户区，再按热键")
        self.bind_identity = identity(hwnd)
        self.target_hwnd = hwnd
        self.target_pid = self.bind_identity[0]
        self.target_rect = window_rect(hwnd)
        self.bound_geometry = client_geometry(hwnd)
        self.bound_signature = window_signature(hwnd)
        self.record_origin = self.bound_geometry[:2]
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        self.target_title = buf.value
        self.target.set(f"目标：{self.target_title}  ·  PID {self.target_pid}  ·  窗口 {hwnd}")
        logging.info(
            "Target hwnd=%s identity=%s client=%s", hwnd, self.bind_identity, self.bound_geometry
        )

    def start_recording(self):
        self.action_windows["start"] = self.action_windows.pop("start", None) or int(
            user32.GetForegroundWindow() or 0
        )
        # bind_target chooses start even when replacing an existing recording.
        self.action_windows["replay"] = self.action_windows["start"]
        LegacyApp.start_recording(self)
        if self.mode == "recording":
            self.relative_meta = {
                "signature": self.bound_signature,
                "geometry": list(self.bound_geometry[2:]),
            }
            self.record_origin = self.bound_geometry[:2]

    def append_event(self, event, now=None):
        if event["kind"] != "key":
            x, y = event["x"] - self.record_origin[0], event["y"] - self.record_origin[1]
            if not (0 <= x < self.bound_geometry[2] and 0 <= y < self.bound_geometry[3]):
                self.post("action", "finish")
                return
            _, route = child_route(self.target_hwnd, event["x"], event["y"])
            event = dict(event, x=x, y=y, route=route)
        LegacyApp.append_event(self, event, now)

    def check_target(self, background):
        if identity(self.target_hwnd) != self.bind_identity:
            raise ValueError("目标已关闭或进程已变化")
        if user32.IsIconic(self.target_hwnd):
            raise ValueError("目标最小化，已停止")
        g = client_geometry(self.target_hwnd)
        if g[2:] != self.bound_geometry[2:]:
            raise ValueError("窗口大小或 DPI 已变化，请重新录制")
        if not background and g[:2] != self.bound_geometry[:2]:
            raise ValueError("前台窗口移动，已停止")
        if not background and user32.GetForegroundWindow() != self.target_hwnd:
            raise ValueError("目标失去焦点，已停止")
        if not self.relative_meta:
            if (
                window_rect(self.target_hwnd) != self.target_rect
                or screen_bounds() != self.saved_screen
            ):
                raise ValueError("旧录制需要原屏幕布局")

    def toggle_replay(self):
        if self.mode == "playing":
            return self.stop()
        if self.mode != "idle":
            return
        try:
            if not self.relative_meta:
                if not getattr(self, "legacy_authorized", False):
                    raise ValueError("旧动作需在原位置按绑定热键确认；多客户端功能需要重新录制")
                return LegacyApp.toggle_replay(self)
            self.bind_target()
            if self.bound_signature != self.relative_meta["signature"]:
                raise ValueError("所选窗口与录制程序或窗口类型不匹配")
            if list(self.bound_geometry[2:]) != self.relative_meta["geometry"]:
                raise ValueError("客户区大小或 DPI 不一致，请调整为录制时大小")
        except Exception as e:
            self.status.set(f"不能回放：{e}")
            return
        LegacyApp.toggle_replay(self)

    def replay_worker(self, events, speed, repeats, interval, background):
        # Materialize screen coordinates per event, using the current client origin.
        app = self

        class Positioned:
            def __iter__(self):
                for event in events:
                    e = dict(event)
                    if e["kind"] != "key" and app.relative_meta:
                        g = client_geometry(app.target_hwnd)
                        e["_rx"] = e["x"]
                        e["_ry"] = e["y"]
                        e["x"] += g[0]
                        e["y"] += g[1]
                    yield e

        LegacyApp.replay_worker(self, Positioned(), speed, repeats, interval, background)

    def bind_game(self):
        if self.mode != "idle" or not self.events:
            return
        self.legacy_authorized = False
        try:
            if not self.relative_meta and screen_bounds() != self.saved_screen:
                raise ValueError("旧录制的屏幕布局已变，请重新录制")
            self.bind_target()
            self.legacy_authorized = not bool(self.relative_meta)
            self.status.set(
                "旧版屏幕坐标：仅在原窗口位置使用；换客户端请重新录制"
                if self.legacy_authorized
                else "目标已绑定，回放时将核对客户端信息"
            )
        except Exception as e:
            self.status.set(str(e))

    def single_test(self):
        if self.mode != "idle":
            return
        old = (self.speed.get(), self.repeat.get())
        self.speed.set("1")
        self.repeat.set("1")
        self.countdown("replay")
        self.root.after(3300, lambda: (self.speed.set(old[0]), self.repeat.set(old[1])))

    def save(self):
        if self.mode != "idle" or not self.events:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("动作文件", "*.json")]
        )
        if path:
            Path(path).write_text(
                json.dumps(
                    {
                        "version": 1,
                        "events": self.events,
                        "screen": self.saved_screen,
                        "title": self.target_title,
                        "client_v2": self.relative_meta,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            self.status.set("动作已保存")

    def load(self):
        if self.mode != "idle":
            return
        path = filedialog.askopenfilename(filetypes=[("动作文件", "*.json")])
        if not path:
            return
        try:
            if Path(path).stat().st_size > 1000000:
                raise ValueError("文件过大")
            data = validate_macro(json.loads(Path(path).read_text(encoding="utf-8")))
            meta = data.get("client_v2")
            if meta:
                if (
                    not isinstance(meta, dict)
                    or len(meta["signature"]) != 2
                    or len(meta["geometry"]) != 3
                ):
                    raise ValueError("客户区信息无效")
                if not all(isinstance(v, int) and v > 0 for v in meta["geometry"]):
                    raise ValueError("客户区尺寸无效")
                for e in data["events"]:
                    if e["kind"] != "key" and not (
                        0 <= e["x"] < meta["geometry"][0] and 0 <= e["y"] < meta["geometry"][1]
                    ):
                        raise ValueError("动作超出客户区")
            self.legacy_authorized = False
            self.events = data["events"]
            self.saved_screen = data["screen"]
            self.relative_meta = meta
            self.target_pid = 0
            self.target_hwnd = 0
            self.bind_identity = None
            self.info.set(
                f"已载入 {len(self.events)} 个事件 · "
                + ("客户区坐标" if meta else "旧版屏幕坐标")
            )
            self.target.set("目标：按回放热键时自动选择当前游戏窗口")
            self.status.set("载入成功" if meta else "旧动作已载入；请重新录制以启用多客户端回放")
        except Exception as e:
            self.status.set(f"载入失败：{e}")


def main():
    logging.info(
        "START v1.2 Python=%s Windows=%s frozen=%s",
        sys.version,
        sys.getwindowsversion(),
        getattr(sys, "frozen", False),
    )
    set_dpi_awareness()
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    mutex = kernel32.CreateMutexW(None, False, "Local\\GameLineMacro_v1_1")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel32.CloseHandle(mutex)
        user32.MessageBoxW(None, "程序已在运行，请找到已打开的窗口。", "GameLineMacro", 0x40)
        return
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    app = MacroApp(root)
    if "--self-test" in sys.argv:
        root.withdraw()
        deadline = time.perf_counter() + 5
        while not app.ready and time.perf_counter() < deadline:
            root.update()
            time.sleep(0.02)
        report = {
            "version": "1.2",
            "windows": list(sys.getwindowsversion()),
            "frozen": bool(getattr(sys, "frozen", False)),
            "tk": tk.TkVersion,
            "input_size": ctypes.sizeof(INPUT),
            "hooks_ready": app.ready,
            "gui_created": True,
        }
        (DATA_DIR / "self-test.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        app.on_close()
        kernel32.CloseHandle(mutex)
        if not app.ready:
            raise RuntimeError("Input hooks failed")
        return
    root.mainloop()
    kernel32.CloseHandle(mutex)
    logging.info("EXIT")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Fatal startup error")
        user32.MessageBoxW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.UINT,
        ]
        user32.MessageBoxW(
            None,
            f"启动失败。请查看日志：\n{LOG_PATH}\n\n{traceback.format_exc()[-1500:]}",
            "键鼠录制器 v1.2",
            0x10,
        )
        sys.exit(1)
