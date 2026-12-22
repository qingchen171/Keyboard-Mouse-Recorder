import sys, ctypes, time, json, subprocess, importlib.util
from pathlib import Path

base = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("m", base / "GameLineMacro.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
root = m.tk.Tk()
a = m.MacroApp(root)
results = []


def pump(t=0.15):
    end = time.perf_counter() + t
    while time.perf_counter() < end:
        root.update()
        time.sleep(0.01)


def check(name, fn):
    try:
        assert fn()
        results.append({"test": name, "result": "PASS"})
    except Exception as e:
        results.append({"test": name, "result": "FAIL", "error": repr(e)})


pump(0.4)
check("GUI and low level hooks ready", lambda: a.ready)
check(
    "defaults 4x 100 0.5",
    lambda: (a.speed.get(), a.repeat.get(), a.interval.get()) == ("4.0", "100", "0.5"),
)
for k, v in [
    ("PgUp", 33),
    ("PgDn", 34),
    ("Home", 36),
    ("End", 35),
    ("Insert", 45),
    ("Delete", 46),
    ("Ctrl+Alt+PgUp", 33),
    ("Shift+Home", 36),
    ("F24", 135),
]:
    check("hotkey " + k, lambda k=k, v=v: m.parse_hotkey(k)[1] == v)
f = base / "tests/receiver_v12.hwnd"
f.unlink(missing_ok=True)
p = subprocess.Popen(
    [sys.executable, str(base / "tests/receiver_v12.py"), str(f)], creationflags=0x08000000
)
try:
    for _ in range(100):
        if f.exists():
            break
        pump(0.03)
    h1, h2 = json.loads(f.read_text())
    pump(0.8)

    def bind(h):
        a.action_windows["replay"] = h
        a.bind_target()

    bind(h1)
    g = a.bound_geometry
    a.relative_meta = {"signature": a.bound_signature, "geometry": list(g[2:])}
    a.record_origin = g[:2]
    a.events = [
        {"kind": "move", "x": 40, "y": 50, "route": [], "t": 0},
        {
            "kind": "mouse",
            "button": "left",
            "down": True,
            "x": 40,
            "y": 50,
            "route": [],
            "t": 0.05,
        },
        {
            "kind": "mouse",
            "button": "left",
            "down": False,
            "x": 40,
            "y": 50,
            "route": [],
            "t": 0.10,
        },
        {"kind": "key", "vk": 0x76, "scan": 0x41, "extended": False, "down": True, "t": 0.15},
        {"kind": "key", "vk": 0x76, "scan": 0x41, "extended": False, "down": False, "t": 0.20},
    ]
    m.user32.GetCursorPos.argtypes = [ctypes.POINTER(m.POINT)]
    pt = m.POINT()
    m.user32.GetCursorPos(ctypes.byref(pt))
    before = (pt.x, pt.y)
    fg = m.user32.GetForegroundWindow()
    native_send = m.send_input
    native_calls = []
    m.send_input = lambda item: native_calls.append(item)
    a.stop_event.clear()
    a.replay_worker(a.events, 1, 1, 0.5, True)
    pump()
    m.send_input = native_send

    def ev():
        return json.loads(f.with_suffix(".events.json").read_text())

    check(
        "background click exact client coordinates",
        lambda: any(e[0] == 0x201 and e[2] == (40 | (50 << 16)) and e[3] == h1 for e in ev()),
    )
    check(
        "background F7 down and up delivered",
        lambda: all(
            any(e[0] == msg and e[1] == 0x76 and e[3] == h1 for e in ev())
            for msg in (0x100, 0x101)
        ),
    )
    check(
        "background uses no system input and preserves foreground",
        lambda: not native_calls and fg == m.user32.GetForegroundWindow(),
    )
    bind(h2)
    a.stop_event.clear()
    a.replay_worker(a.events, 4, 3, 0.5, True)
    pump()
    check(
        "same process second window three repetitions",
        lambda: len([e for e in ev() if e[0] == 0x201 and e[3] == h2]) == 3,
    )
    check(
        "same process windows retain separate HWND identities",
        lambda: h1 != h2 and m.identity(h1) == m.identity(h2),
    )
    m.user32.MoveWindow.argtypes = [
        m.wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        m.wintypes.BOOL,
    ]
    m.user32.MoveWindow(h2, 900, 240, 440, 300, True)
    pump()
    a.stop_event.clear()
    a.replay_worker(a.events, 1, 1, 0.5, True)
    pump()
    check(
        "moved client retains relative click",
        lambda: len(
            [e for e in ev() if e[0] == 0x201 and e[2] == (40 | (50 << 16)) and e[3] == h2]
        )
        == 4,
    )

    def refused_route():
        try:
            a.background_send(dict(child_event, route=["invalid"]), set())
            return False
        except ValueError:
            return True

    child = int(f.with_suffix(".child").read_text())
    bind(h2)
    cg = m.client_geometry(h2)
    chosen, route = m.child_route(h2, cg[0] + 200, cg[1] + 120)
    check("nested child selected inside target root", lambda: chosen == child and len(route) == 1)
    child_event = {
        "kind": "mouse",
        "button": "left",
        "down": True,
        "x": cg[0] + 200,
        "y": cg[1] + 120,
        "route": route,
        "t": 0,
    }
    a.background_send(child_event, {"left"})
    a.background_send(dict(child_event, down=False), set())
    pump()
    check(
        "child receives child-local mouse coordinates",
        lambda: any(e[0] == 0x201 and e[2] == (20 | (20 << 16)) and e[3] == child for e in ev()),
    )
    check("changed child route refused", lambda: refused_route())
    m.user32.MoveWindow(h2, 900, 240, 500, 350, True)

    def refused(fn):
        try:
            fn()
            return False
        except ValueError:
            return True

    check("resize rejected", lambda: refused(lambda: a.check_target(True)))
    bind(h2)
    m.user32.ShowWindow(h2, 6)
    check("minimized rejected", lambda: refused(lambda: a.check_target(True)))
    m.user32.ShowWindow(h2, 9)
    a.stop_event.set()
    n = len(ev())
    a.replay_worker(a.events, 1, 100, 0.5, True)
    pump()
    check("pre-set emergency stop sends no input", lambda: len(ev()) == n)

    m.user32.MoveWindow(h2, 650, 160, 440, 300, True)
    pump()
    bind(h2)
    a.relative_meta = {"signature": a.bound_signature, "geometry": list(a.bound_geometry[2:])}
    a.transport.set("后台窗口消息（实验）")
    a.speed.set("4")
    a.repeat.set("1")
    a.action_windows["replay"] = h2
    a.mode = "idle"
    oldask = m.messagebox.askokcancel
    m.messagebox.askokcancel = lambda *args: (_ for _ in ()).throw(
        AssertionError("Unexpected confirmation")
    )
    a.toggle_replay()
    check("replay starts immediately without confirmation", lambda: a.mode == "playing")
    while a.mode == "playing":
        pump(0.05)
    m.messagebox.askokcancel = oldask
    bad = list(a.relative_meta["signature"])
    a.relative_meta["signature"] = ["wrong.exe", "bad"]
    a.action_windows["replay"] = h1
    a.toggle_replay()
    check(
        "wrong application signature refused",
        lambda: a.mode == "idle" and "不匹配" in a.status.get(),
    )
    a.relative_meta["signature"] = bad
    olddpi = a.bound_geometry
    a.bound_geometry = (*olddpi[:4], olddpi[4] + 1)
    check("DPI mismatch refused", lambda: refused(lambda: a.check_target(True)))
    a.bound_geometry = olddpi
    tmp = base / "tests/roundtrip.json"
    oldsave = m.filedialog.asksaveasfilename
    oldload = m.filedialog.askopenfilename
    m.filedialog.asksaveasfilename = lambda **kw: str(tmp)
    m.filedialog.askopenfilename = lambda **kw: str(tmp)
    a.save()
    a.events = []
    a.load()
    check(
        "client coordinate save/load roundtrip",
        lambda: len(a.events) == 5 and a.relative_meta["signature"] == bad,
    )
    data = json.loads(tmp.read_text(encoding="utf-8"))
    data.pop("client_v2")
    tmp.write_text(json.dumps(data))
    a.load()
    check("v1 recordings remain loadable", lambda: len(a.events) == 5 and a.relative_meta is None)
    a.toggle_replay()
    check(
        "v1 playback requires explicit original-layout binding",
        lambda: a.mode == "idle" and "绑定" in a.status.get(),
    )
    m.filedialog.asksaveasfilename = oldsave
    m.filedialog.askopenfilename = oldload
    a.target_hwnd = h2
    a.bind_identity = m.identity(h2)
    m.user32.PostMessageW(h2, 0x10, 0, 0)
    pump()
    check("closed target refused", lambda: refused(lambda: a.check_target(True)))
    # Screenshot only our own GUI.
    root.deiconify()
    root.attributes("-topmost", True)
    root.lift()
    pump(0.3)
    from PIL import ImageGrab

    x = root.winfo_rootx()
    y = root.winfo_rooty()
    ImageGrab.grab().crop((x, y, x + root.winfo_width(), y + root.winfo_height())).save(
        base / "GUI预览.png"
    )
finally:
    p.terminate()
    p.wait()
    a.on_close()
(base / "test-results-v1.2.json").write_text(
    json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
)
print(json.dumps(results, indent=2, ensure_ascii=False))
sys.exit(any(r["result"] == "FAIL" for r in results))
