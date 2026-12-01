#!/usr/bin/env python3
"""Agent Buddy: a small pixel-art assistant that floats above your windows.

It watches the same agent sessions as the park (via park_state.State) and
speaks up in a bubble when an agent asks you something, needs permission, finishes, fails, or a
usage window runs high. Drag it anywhere; it remembers where. Click the bubble
or one of the dots under it to jump to that agent's Konsole tab, and
right-click for Do not disturb, sound, desktop notifications, autostart and
quit.

On Wayland it runs through XWayland by default, because Wayland lets no
client keep itself above other windows or choose its own position. Pass
--wayland to run natively anyway (dragging works; staying on top is up to the
compositor, e.g. a KWin "Keep above" window rule).

Usage: python3 buddy.py [--demo] [--wayland] [--screenshot PNG [--scene NAME]]
Needs PySide6 (pacman -S pyside6, or pip install PySide6).
"""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
import threading
import time

from buddy_events import (EXTRA_KEYS, KINDS, Inbox, Notice, Steady, Tracker, face_for, focus_agent, mood,
                          pose_keys, still_motion, summary)

ROOT = Path(__file__).resolve().parent
APP_ID = "agent-buddy"
SOUNDS = Path("/usr/share/sounds/freedesktop/stereo")
SOUND_FOR = {"ask": "message-new-instant", "wait": "message-new-instant", "fail": "dialog-error", "done": "complete"}
SOUND_GAP = 2.0  # seconds between sounds, so a burst of finishes is one chime
ACCENT = {"ask": "#0ea5e9", "wait": "#f59e0b", "fail": "#ef4444", "done": "#10b981", "quota": "#8b5cf6",
          "join": "#3b82f6", "leave": "#64748b", "info": "#3b82f6"}
PIP = {"work": "#34d399", "wait": "#fbbf24", "idle": "#94a3b8"}
STATUS_WORD = {"work": "working", "wait": "waiting for you", "idle": "idle"}
SCALE = 6  # screen pixels per sprite pixel
WIDTH, HEIGHT = 300, 350
STYLES = ("chibi", "cartoon", "pixel", "image")
CARTOON_SIZE = 112
CHIBI_SIZE = (106, 170)  # the chibi is drawn in a 100x160 box
IMAGE_BOX = (230, 230)  # most room your own avatar pictures get
# Your own avatar images: one per face; missing faces fall back to idle.
SKIN_FACES = ("idle", "work", "alert", "sleep", "happy", "sad")
SKIN_KEYS = SKIN_FACES + EXTRA_KEYS
SKIN_FALLBACK = {"happy": "idle", "sad": "idle", "alert": "idle", "work": "idle", "sleep": "idle"}
SKIN_TYPES = ("gif", "webp", "png", "apng", "svg", "jpg", "jpeg")
BUBBLE_WIDTH = 270
MAX_PIPS = 10
FRAME_MS = 100


def shade(hex_color, factor):
    """#rrggbb scaled toward black (factor < 1) or white (factor > 1)."""
    value = hex_color.lstrip("#")
    rgb = [int(value[i:i + 2], 16) for i in (0, 2, 4)]
    if factor < 1:
        rgb = [int(c * factor) for c in rgb]
    else:
        rgb = [int(c + (255 - c) * (factor - 1)) for c in rgb]
    return "#" + "".join(f"{min(255, max(0, c)):02x}" for c in rgb)


def palette(fur):
    """Sprite letters -> colours, matching the terminal park's palette."""
    return {"F": fur, "L": "#ffffd7", "S": shade(fur, 0.62), "C": "#ffd7af", "E": "#1c1c1c",
            "P": "#ff87af", "M": "#875f00", "K": "#262626", "H": "#eeeeee"}


def skin_file(folder, face):
    """folder/<face>.<type>, first supported type wins; None when absent."""
    for kind in SKIN_TYPES:
        path = Path(folder) / f"{face}.{kind}"
        if path.is_file():
            return path
    return None


def skin_options(folder):
    """Optional folder/skin.json, e.g. {"tilt": false} for a figure on a stand."""
    options = {"tilt": True}
    try:
        with open(Path(folder) / "skin.json") as file:
            data = json.load(file)
        if isinstance(data, dict) and isinstance(data.get("tilt"), bool):
            options["tilt"] = data["tilt"]
    except (OSError, ValueError, TypeError):
        pass
    return options


def x11_tidy(window_id):
    """Keep the buddy off the taskbar and pager and stop it asking for attention.

    Qt has no flag for these on X11, so ask the window manager directly with
    EWMH _NET_WM_STATE client messages through libX11. Best effort: False if
    libX11 or the display is unavailable.
    """
    import ctypes
    import ctypes.util
    name = ctypes.util.find_library("X11")
    if not name:
        return False
    x11 = ctypes.cdll.LoadLibrary(name)
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
    x11.XFlush.argtypes = x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

    class ClientMessage(ctypes.Structure):
        _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                    ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                    ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]

    class Event(ctypes.Union):
        _fields_ = [("xclient", ClientMessage), ("pad", ctypes.c_long * 24)]

    display = x11.XOpenDisplay(None)
    if not display:
        return False
    try:
        atom = lambda text: x11.XInternAtom(display, text.encode(), 0)  # noqa: E731
        root = x11.XDefaultRootWindow(display)
        state = atom("_NET_WM_STATE")
        add, remove = 1, 0
        for action, first, second in ((add, "_NET_WM_STATE_SKIP_TASKBAR", "_NET_WM_STATE_SKIP_PAGER"),
                                      (remove, "_NET_WM_STATE_DEMANDS_ATTENTION", None)):
            event = Event()
            event.xclient.type = 33  # ClientMessage
            event.xclient.send_event = 1
            event.xclient.window = window_id
            event.xclient.message_type = state
            event.xclient.format = 32
            event.xclient.data[:4] = [action, atom(first), atom(second) if second else 0, 1]
            x11.XSendEvent(display, root, 0, (1 << 19) | (1 << 20), ctypes.byref(event))
        x11.XFlush(display)
        return True
    finally:
        x11.XCloseDisplay(display)


def make_state(**monitor_args):
    """park_state.State whose agent monitor also keeps each hook's event name,
    so a failed stop (StopFailure) can be told apart from a finished one."""
    import json
    from park_state import State
    from screensaver import AgentMonitor

    class EventMonitor(AgentMonitor):
        def hook_status(self, pid, kind, busy):
            status = super().hook_status(pid, kind, busy)
            meta = self.status_meta.get(pid)
            if meta and meta.get("source") == "hook":
                try:
                    with open(f"{self.state_dir}/{pid}.json") as file:
                        meta["event"] = json.load(file).get("event")
                except (OSError, ValueError):
                    pass
            return status

    return State(agents=EventMonitor(**monitor_args))


def autostart_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "autostart" / f"{APP_ID}.desktop"


def autostart_entry(python=sys.executable, script=ROOT / "buddy.py"):
    return ("[Desktop Entry]\nType=Application\nName=Agent Buddy\n"
            "Comment=Pixel assistant that tells you what your AI agents are doing\n"
            f"Exec=\"{python}\" \"{script}\"\nIcon=dialog-information\nTerminal=false\n"
            "X-GNOME-Autostart-enabled=true\n")


# A scripted day at the office for --demo and screenshots: (seconds, agents).
def demo_agent(key, kind, name, status, project, color, event=None, activity="", question=""):
    species = {"claude": "kucing", "codex": "anjing", "opencode": "kelinci"}[kind]
    return {"id": key, "kind": kind, "name": name, "species": species, "color": color,
            "status": status, "model": "", "subagents": [],
            "context": {"project": project, "last_action": activity, "activity": activity,
                        **({"question": question} if question else {})},
            "status_info": {"source": "hook", "event": event}}


def demo_snapshots():
    claude, codex, opencode = "#ff8700", "#00afff", "#af87ff"
    steps = [
        ("work", "work", "idle", None),
        ("work", "wait", "idle", None),
        ("idle", "wait", "work", None),
        ("idle", "work", "work", None),
        ("idle", "idle", "idle", "StopFailure"),
        ("wait", "idle", "idle", None),
    ]
    for one, two, three, event in steps:
        question = "Should the buddy also read the question aloud? (Yes / No / Only at night)" if one == "wait" else ""
        yield [demo_agent("101", "claude", "Claude", one, "screensaver", claude, activity="Editing a file",
                          question=question),
               demo_agent("202", "codex", "Codex", two, "nimbus", codex, activity="Running tests"),
               demo_agent("303", "opencode", "OpenCode", three, "caas", opencode,
                          event=event, activity="Thinking")]


SCENES = {  # --scene -> index into demo_snapshots() whose change is shown
    "work": 0, "wait": 1, "done": 2, "fail": 4, "idle": 4, "ask": 5, "sleep": None,
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--demo", action="store_true", help="play scripted agents instead of real ones")
    parser.add_argument("--wayland", action="store_true", help="run as a native Wayland client")
    parser.add_argument("--screenshot", metavar="PNG", help="render one frame to a file and exit")
    parser.add_argument("--scene", choices=sorted(SCENES), default="wait", help="what --screenshot shows")
    parser.add_argument("--style", choices=STYLES[:3], help="avatar look (remembered): chibi, cartoon or pixel")
    parser.add_argument("--skin", metavar="DIR", help="use your own images: idle.png, work.gif, ... (remembered)")
    args = parser.parse_args(argv)

    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    elif (not args.wayland and os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY")
          and "QT_QPA_PLATFORM" not in os.environ):
        os.environ["QT_QPA_PLATFORM"] = "xcb"  # see the module docstring
    try:
        from PySide6 import QtCore  # noqa: F401
    except ImportError:
        print("Agent Buddy needs PySide6: sudo pacman -S pyside6  (or: pip install PySide6)", file=sys.stderr)
        return 1
    return run(args)


def run(args):
    from PySide6.QtCore import QLockFile, QObject, QPoint, QPointF, QProcess, QRect, QRectF, QSettings, Qt, QTimer, Signal
    from PySide6.QtGui import (QAction, QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter,
                               QPainterPath, QPen, QPolygonF, QRegion)
    from PySide6.QtGui import QActionGroup, QMovie, QPixmap
    from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QToolTip, QWidget

    import buddy_cartoon
    import buddy_chibi

    from terminal_pixels import SCENERY, pixels

    class Skin:
        """Your own avatar: one image per face in a folder, animated GIF/WebP welcome."""

        def __init__(self, folder):
            self.folder = Path(folder).expanduser() if folder else None
            self.frames = {}
            self.cache = {}
            self.options = skin_options(self.folder)
            if not self.folder or not self.folder.is_dir():
                return
            for face in SKIN_KEYS:
                path = skin_file(self.folder, face)
                if not path:
                    continue
                movie = QMovie(str(path))
                if movie.isValid() and movie.frameCount() > 1:
                    movie.setCacheMode(QMovie.CacheAll)
                    movie.start()
                    self.frames[face] = movie
                else:
                    pixmap = QPixmap(str(path))
                    if not pixmap.isNull():
                        self.frames[face] = pixmap

        @property
        def valid(self):
            return "idle" in self.frames

        def pick(self, keys):
            """The first of keys this skin has a picture for (idle at worst)."""
            return next((key for key in keys if key in self.frames), "idle")

        def size(self, box):
            """The avatar box: the idle picture's shape, fitted into box."""
            image = self.pixmap("idle")
            if image is None or image.isNull():
                return box
            ratio = min(box[0] / image.width(), box[1] / image.height())
            return round(image.width() * ratio), round(image.height() * ratio)

        def frame(self, face):
            return self.frames.get(face) or self.frames.get(SKIN_FALLBACK.get(face, "idle")) or self.frames.get("idle")

        def animated(self, face):
            return isinstance(self.frame(face), QMovie)

        def pixmap(self, face):
            frame = self.frame(face)
            return frame.currentPixmap() if isinstance(frame, QMovie) else frame

        def scaled(self, face, size):
            """The picture fitted to size; still pictures are scaled once and kept."""
            image = self.pixmap(face)
            if image is None or image.isNull():
                return None
            if self.animated(face):
                return image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            key = (face, size.width(), size.height())
            if key not in self.cache:
                self.cache[key] = image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            return self.cache[key]

    class Bridge(QObject):
        snapshot = Signal(dict)
        focused = Signal(bool, str)

    class Poller(threading.Thread):
        """Reads the park's state off the GUI thread, once per AGENT_POLL."""

        def __init__(self, bridge, demo=False):
            super().__init__(daemon=True)
            self.bridge, self.demo = bridge, demo

        def run(self):
            if self.demo:
                steps = list(demo_snapshots())
                index = 0
                while True:
                    self.bridge.snapshot.emit({"agents": steps[index % len(steps)], "usage": [], "terminals": {}})
                    index += 1
                    time.sleep(4)
            from screensaver import AGENT_POLL
            state = make_state()
            while True:
                try:
                    snap = state.poll(time.time())
                    snap["terminals"] = {str(key): target for key, target in state.agents.terminals.items()}
                    self.bridge.snapshot.emit(snap)
                except Exception as error:  # keep watching; one bad read is not fatal
                    print(f"agent-buddy: poll failed: {error}", file=sys.stderr)
                time.sleep(AGENT_POLL)

    class Buddy(QWidget):
        def __init__(self, settings, demo=False):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                             | Qt.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setMouseTracking(True)
            self.setFixedSize(WIDTH, HEIGHT)
            self.setWindowTitle("Agent Buddy")
            self.settings = settings
            self.demo = demo
            self.tracker = Tracker()
            self.inbox = Inbox()
            self.agents, self.usage, self.terminals = [], [], {}
            self.tick = 0
            self.press = None
            self.dragging = False
            self.last_sound = 0.0
            self.hops = 0  # frames of excited hopping left
            self.shape = None
            self.hits = {}  # name -> QRect for clicks
            self.pip_hits = []  # (QRect, agent)
            self.bridge = Bridge()
            self.bridge.snapshot.connect(self.on_snapshot)
            self.bridge.focused.connect(self.on_focused)
            self.save_timer = QTimer(self, singleShot=True, interval=600, timeout=self.save_position)
            self.frame = QTimer(self, interval=FRAME_MS, timeout=self.animate)
            self.frame.start()
            self.steady = Steady()
            self.input = None  # user_activity.InputWatcher, started on first need
            self.skin = Skin(self.settings.value("skin", "") if self.style == "image" else None)
            if self.style == "image" and not self.skin.valid:
                self.settings.setValue("style", "chibi")

        @property
        def style(self):
            value = self.settings.value("style", "chibi")
            return value if value in STYLES else "chibi"

        def set_style(self, style, folder=None):
            if style == "image":
                skin = Skin(folder)
                if not skin.valid:
                    self.say(Notice("info", "No avatar images found",
                                    f"Put idle.png (or .gif/.webp/.svg) in {folder}; see README."))
                    return
                self.skin = skin
                self.settings.setValue("skin", str(folder))
            self.settings.setValue("style", style)
            self.shape = None
            self.update()

        def choose_skin(self):
            folder = QFileDialog.getExistingDirectory(None, "Folder with avatar images",
                                                      self.settings.value("skin", str(Path.home())))
            if folder:
                self.set_style("image", folder)

        # ----- settings -----
        def awake(self):
            """You at the keyboard or mouse: True/False, or None when not watched."""
            if self.demo or not self.flag("wake_on_input", True):
                return None
            if self.input is None:
                from user_activity import InputWatcher
                self.input = InputWatcher()
            return bool(self.input.active)  # unknown counts as away: the buddy dozes

        def flag(self, name, default):
            return self.settings.value(name, default, type=bool)

        def set_flag(self, name, value):
            self.settings.setValue(name, value)

        def place(self):
            saved = self.settings.value("pos")
            screens = [screen.availableGeometry() for screen in QGuiApplication.screens()]
            if isinstance(saved, QPoint) and any(area.intersects(QRect(saved, self.size())) for area in screens):
                self.move(saved)
                return
            area = QGuiApplication.primaryScreen().availableGeometry()
            self.move(area.right() - WIDTH - 24, area.bottom() - HEIGHT - 24)

        def save_position(self):
            self.settings.setValue("pos", self.pos())

        def moveEvent(self, event):
            self.save_timer.start()
            super().moveEvent(event)

        # ----- state -----
        def on_snapshot(self, snap, now=None):
            now = time.time() if now is None else now
            notices = self.tracker.update(snap, now)
            self.agents = snap.get("agents", [])
            self.usage = snap.get("usage") or []
            self.terminals = snap.get("terminals") or {}
            self.inbox.prune(self.agents, now)
            quiet = self.flag("dnd", False)
            for notice in notices:
                if quiet:
                    continue
                self.inbox.push(notice)
                if notice.kind in ("wait", "ask"):
                    self.hops = 14
                self.announce(notice, now)
            self.update()

        def announce(self, notice, now):
            if notice.kind not in SOUND_FOR:
                return
            if self.flag("sound", True) and now - self.last_sound >= SOUND_GAP and not self.demo:
                sound = SOUNDS / f"{SOUND_FOR[notice.kind]}.oga"
                player = shutil.which("paplay") or shutil.which("pw-play")
                if player and sound.exists():
                    QProcess.startDetached(player, [str(sound)])
                    self.last_sound = now
            if self.flag("desktop", False) and shutil.which("notify-send"):
                icon = {"ask": "dialog-question", "wait": "dialog-question", "fail": "dialog-error"}.get(notice.kind, "dialog-information")
                QProcess.startDetached("notify-send", ["-a", "Agent Buddy", "-i", icon, notice.title, notice.text])

        def animate(self):
            self.tick += 1
            if self.hops:
                self.hops -= 1
            if self.tick % 10 == 0:
                self.inbox.prune(self.agents, time.time())
            self.update()

        # ----- focusing a terminal -----
        def focus(self, agent_id):
            agent = next((a for a in self.agents if a["id"] == agent_id), None)
            name = agent["name"] if agent else "That agent"
            target = self.terminals.get(agent_id)
            if not target:
                self.say(Notice("info", f"{name}: no Konsole tab known",
                                "Only sessions started in Konsole can be opened from here."))
                return
            from terminal_sessions import focus_terminal

            def work():
                ok, message = focus_terminal(target)
                self.bridge.focused.emit(ok, message)
            threading.Thread(target=work, daemon=True).start()

        def on_focused(self, ok, message):
            if not ok or message != "Conversation tab selected.":
                self.say(Notice("info", "Konsole" if ok else "Could not open the tab", message))

        def say(self, notice):
            notice.created = time.time()
            self.inbox.push(notice)
            self.update()

        # ----- geometry -----
        def avatar_rect(self):
            if self.style in ("chibi", "image"):
                width, height = self.skin.size(IMAGE_BOX) if self.style == "image" else CHIBI_SIZE
                return QRect((WIDTH - width) // 2, HEIGHT - 22 - height, width, height)
            if self.style != "pixel":
                size = CARTOON_SIZE
                return QRect((WIDTH - size) // 2, HEIGHT - 22 - size, size, size)
            width, height = 14 * SCALE, 8 * SCALE
            return QRect((WIDTH - width) // 2 + 14, HEIGHT - 24 - height, width, height)

        def layout_bubble(self, notice):
            title_font, text_font = self.fonts()
            inner = BUBBLE_WIDTH - 28
            title_h = QFontMetrics(title_font).height()
            text_rect = QFontMetrics(text_font).boundingRect(
                QRect(0, 0, inner, 1000), Qt.TextWordWrap, notice.text) if notice.text else QRect()
            lines = 6 if notice.kind == "ask" else 3  # a question is worth reading in full
            text_h = min(text_rect.height(), QFontMetrics(text_font).lineSpacing() * lines)
            footer = 14 if (len(self.inbox) > 1 or notice.agent) else 0
            height = 12 + title_h + (4 + text_h if notice.text else 0) + (4 + footer if footer else 0) + 10
            avatar = self.avatar_rect()
            bottom = avatar.top() - (22 if self.style == "pixel" else 10)
            return QRect((WIDTH - BUBBLE_WIDTH) // 2, bottom - height, BUBBLE_WIDTH, height), text_h, footer

        def fonts(self):
            title = QFont(self.font())
            title.setPointSizeF(max(9.0, title.pointSizeF()))
            title.setBold(True)
            text = QFont(self.font())
            text.setPointSizeF(max(8.5, title.pointSizeF() - 1))
            return title, text

        def update_mask(self, parts):
            region = QRegion()
            for part in parts:
                region = region.united(QRegion(part))
            key = tuple((r.x(), r.y(), r.width(), r.height()) for r in parts)
            if key != self.shape:
                self.shape = key
                self.setMask(region)

        # ----- painting -----
        def paintEvent(self, _event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            self.paint(painter)
            painter.end()

        def paint(self, painter):
            now = time.time()
            notice = self.inbox.current
            pose = mood(self.agents, now, self.tracker.last_work, self.awake())
            if self.demo and pose == "sleep" and self.agents:
                pose = "idle"
            agent = focus_agent(self.agents, notice)
            self.hits = {}
            parts = []
            avatar = self.avatar_rect()
            if self.style == "pixel":
                body = self.paint_avatar(painter, avatar, agent, pose)
            else:
                body = self.paint_cartoon(painter, avatar, agent, face_for(pose, notice),
                                          pose_keys(pose, notice, self.agents, now, time.localtime(now).tm_hour))
            parts.append(body)
            parts.append(self.paint_pips(painter, avatar))
            if notice:
                parts.append(self.paint_bubble(painter, notice))
            self.update_mask(parts)

        def paint_avatar(self, painter, avatar, agent, pose):
            species = agent["species"] if agent else "kucing"
            colors = palette(agent["color"] if agent else "#ff8700")
            state = {"work": "work", "sleep": "sleep", "alert": "idle", "idle": "idle"}[pose]
            step = self.tick // 2 if pose == "work" else self.tick // 3
            grid = pixels(species, state, step)
            lift = 0
            if pose == "alert" or self.hops:
                lift = int(abs(math.sin(self.tick * 0.45)) * 10)
            elif pose == "work":
                lift = (self.tick // 2) % 2 * 2
            elif pose == "idle":
                lift = 1 if (self.tick // 8) % 2 else 0
            # Soft shadow that shrinks as the buddy hops.
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 70 - lift * 3))
            spread = avatar.width() * (0.85 - lift * 0.02)
            painter.drawEllipse(QRectF(avatar.center().x() - spread / 2, avatar.bottom() - 3, spread, 9))
            top = avatar.top() - lift
            for y, row in enumerate(grid):
                for x, letter in enumerate(row):
                    if letter != ".":
                        painter.fillRect(avatar.left() + x * SCALE, top + y * SCALE, SCALE, SCALE, QColor(colors[letter]))
            box = QRect(avatar.left() - 44, avatar.top() - 30, avatar.width() + 64, avatar.height() + 34)
            if pose == "work":
                self.paint_computer(painter, avatar)
            elif pose == "alert":
                self.paint_badge(painter, QPointF(avatar.right() - 4, top - 6), "!", "#ef4444")
            elif pose == "sleep":
                painter.setPen(QColor("#cbd5e1"))
                font = QFont(self.font())
                for i in range(3):
                    phase = ((self.tick / 12.0) + i / 3.0) % 1.0
                    font.setPointSizeF(8 + i * 2)
                    font.setBold(True)
                    painter.setFont(font)
                    painter.drawText(QPointF(avatar.left() + 24 + i * 9 + phase * 6, top - 2 - phase * 26 - i * 4), "z")
            self.hits["avatar"] = box
            return box

        def paint_cartoon(self, painter, avatar, agent, face, keys=()):
            t = self.tick / 10.0
            lift = 0.0
            if face == "alert" or self.hops:
                lift = abs(math.sin(t * 4.5)) * 12
            elif face == "happy":
                lift = abs(math.sin(t * 3)) * 5
            area = QRectF(avatar).translated(0, -lift)
            scaled, picture = None, face
            if self.style == "image":
                picture = self.steady.choose(self.skin.pick(keys), time.time())
                scaled = self.skin.scaled(picture, avatar.size())
            # A picture made for this moment carries its own signs (!, zzz, sparkles).
            plain = self.style != "image" or (picture == "idle" and face != "idle")
            if scaled is not None:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(0, 0, 0, 55))
                painter.drawEllipse(QRectF(avatar.left() + avatar.width() * 0.2, avatar.bottom() - 6,
                                           avatar.width() * 0.6, 8))
                sx, sy, angle, rise, opacity = ((1.0, 1.0, 0.0, 0.0, 1.0) if self.skin.animated(picture)
                                                else still_motion(face, t, tilt=self.skin.options["tilt"]))
                painter.save()
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.translate(area.center().x(), area.bottom() - rise)
                painter.rotate(angle)
                painter.scale(sx, sy)
                painter.setOpacity(opacity if plain else 1.0)  # drawn-for-it art stays crisp
                painter.drawPixmap(int(-scaled.width() / 2), -scaled.height(), scaled)
                painter.restore()
                # Badges and z's hug the picture, not the empty space above it.
                area = QRectF(area.center().x() - scaled.width() / 2, area.bottom() - scaled.height(),
                              scaled.width(), scaled.height())
            else:
                look = buddy_chibi if self.style == "chibi" else buddy_cartoon
                look.draw(painter, area, agent["color"] if agent else "#3d6fb6", face, self.tick)
            if self.style == "image" and plain:
                self.paint_marks(painter, area, face)
            if plain and face == "alert":
                self.paint_badge(painter, QPointF(area.right() - 8, area.top() + 14), "!", "#ef4444")
            elif plain and face == "sleep":
                painter.setPen(QColor("#cbd5e1"))
                font = QFont(self.font())
                font.setBold(True)
                for i in range(3):
                    phase = ((self.tick / 14.0) + i / 3.0) % 1.0
                    font.setPointSizeF(9 + i * 2.5)
                    painter.setFont(font)
                    painter.drawText(QPointF(area.right() - 26 + i * 10 + phase * 6,
                                             area.top() + 22 - phase * 26 - i * 5), "z")
            box = avatar.adjusted(-4, -16, 4, 6)
            self.hits["avatar"] = box
            return box

        def paint_marks(self, painter, area, face):
            """A picture keeps one face, so small signs around it tell the mood."""
            t = self.tick / 10.0
            if face == "work":
                chip = QRectF(area.right() - 30, area.top() + 2, 34, 18)
                painter.setPen(QPen(QColor("#cbd5e1"), 1))
                painter.setBrush(QColor("#fffdf7"))
                painter.drawRoundedRect(chip, 9, 9)
                painter.setPen(Qt.NoPen)
                for i in range(3):
                    up = max(0.0, math.sin(t * 7 - i * 0.9)) * 3
                    painter.setBrush(QColor("#64748b"))
                    painter.drawEllipse(QPointF(chip.left() + 9 + i * 8, chip.center().y() - up), 2.4, 2.4)
            elif face in ("happy", "sad"):
                painter.save()
                painter.translate(area.left(), area.top())
                painter.scale(area.width() / 100.0, area.width() / 100.0)
                (buddy_chibi.draw_sparkles if face == "happy" else buddy_chibi.draw_cloud)(painter, t)
                painter.restore()

        def paint_computer(self, painter, avatar):
            colors = {"c": "#87afd7", "s": "#005f5f", "t": "#af875f", "b": "#875f00"}
            grid = SCENERY["computer"]
            scale = 4
            left = avatar.left() - len(grid[0]) * scale - 4
            top = avatar.bottom() - len(grid) * scale
            for y, row in enumerate(grid):
                for x, letter in enumerate(row):
                    if letter in colors:
                        painter.fillRect(left + x * scale, top + y * scale, scale, scale, QColor(colors[letter]))
            # Code scrolling on the screen.
            painter.setPen(Qt.NoPen)
            for line in range(3):
                width = (3 + (self.tick + line * 3) % 5) * 2
                painter.fillRect(left + 2 * scale, top + (1 + line) * scale + 1, min(width, 6 * scale), 1, QColor("#5fff87"))

        def paint_badge(self, painter, center, text, color):
            pulse = 1 + 0.12 * math.sin(self.tick * 0.6)
            radius = 10 * pulse
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(center, radius, radius)
            painter.setPen(QColor("white"))
            font = QFont(self.font())
            font.setBold(True)
            font.setPointSizeF(10)
            painter.setFont(font)
            painter.drawText(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2), Qt.AlignCenter, text)

        def paint_pips(self, painter, avatar):
            self.pip_hits = []
            shown = self.agents[:MAX_PIPS]
            gap = 16
            total = len(shown) * gap + (24 if len(self.agents) > MAX_PIPS else 0)
            left = avatar.center().x() - total // 2
            y = HEIGHT - 12
            for index, agent in enumerate(shown):
                center = QPointF(left + index * gap + gap / 2, y)
                color = QColor(PIP.get(agent["status"], "#94a3b8"))
                if agent["status"] == "wait" and (self.tick // 4) % 2:
                    color = color.lighter(140)
                painter.setPen(QPen(QColor(agent["color"]), 2))
                painter.setBrush(color)
                painter.drawEllipse(center, 5, 5)
                self.pip_hits.append((QRect(int(center.x()) - 8, y - 8, 16, 16), agent))
            if len(self.agents) > MAX_PIPS:
                painter.setPen(QColor("#e2e8f0"))
                painter.drawText(QPointF(left + len(shown) * gap + 2, y + 4), f"+{len(self.agents) - MAX_PIPS}")
            return QRect(int(left) - 8, y - 9, max(total, 1) + 16, 18)

        def paint_bubble(self, painter, notice):
            rect, text_h, footer = self.layout_bubble(notice)
            accent = QColor(ACCENT.get(notice.kind, "#3b82f6"))
            avatar = self.avatar_rect()
            path = QPainterPath()
            path.addRoundedRect(QRectF(rect), 12, 12)
            tip_x = avatar.left() + (30 if self.style == "pixel" else avatar.width() // 2 - 6)
            tail = QPolygonF([QPointF(tip_x - 9, rect.bottom() - 1), QPointF(tip_x + 9, rect.bottom() - 1),
                              QPointF(tip_x - 2, rect.bottom() + 14)])
            tail_path = QPainterPath()
            tail_path.addPolygon(tail)
            path = path.united(tail_path)
            painter.setPen(QPen(accent, 2))
            painter.setBrush(QColor("#fffdf7"))
            painter.drawPath(path)
            # Accent stripe on the left.
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(QRectF(rect.left() + 7, rect.top() + 9, 4, rect.height() - 18), 2, 2)
            title_font, text_font = self.fonts()
            inner = QRect(rect.left() + 18, rect.top() + 10, rect.width() - 28 - 14, rect.height() - 20)
            painter.setFont(title_font)
            painter.setPen(QColor("#1e293b"))
            title = QFontMetrics(title_font).elidedText(notice.title, Qt.ElideRight, inner.width())
            painter.drawText(inner, Qt.AlignLeft | Qt.AlignTop, title)
            y = inner.top() + QFontMetrics(title_font).height() + 4
            if notice.text:
                painter.setFont(text_font)
                painter.setPen(QColor("#475569"))
                painter.drawText(QRect(inner.left(), y, rect.width() - 28, text_h),
                                 Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, notice.text)
                y += text_h + 4
            if footer:
                small = QFont(text_font)
                small.setPointSizeF(text_font.pointSizeF() - 1)
                painter.setFont(small)
                painter.setPen(QColor("#94a3b8"))
                hint = "click to open its tab" if notice.agent and notice.agent in self.terminals else ""
                count = f"{1}/{len(self.inbox)}" if len(self.inbox) > 1 else ""
                painter.drawText(QRect(inner.left(), y, rect.width() - 28, footer), Qt.AlignLeft | Qt.AlignVCenter, hint)
                painter.drawText(QRect(inner.left(), y, rect.width() - 28, footer), Qt.AlignRight | Qt.AlignVCenter, count)
            close = QRect(rect.right() - 22, rect.top() + 8, 14, 14)
            painter.setPen(QPen(QColor("#94a3b8"), 1.6))
            painter.drawLine(close.topLeft() + QPoint(3, 3), close.bottomRight() - QPoint(3, 3))
            painter.drawLine(QPoint(close.right() - 3, close.top() + 3), QPoint(close.left() + 3, close.bottom() - 3))
            self.hits["close"] = close.adjusted(-4, -4, 4, 4)
            self.hits["bubble"] = rect
            return rect.adjusted(-2, -2, 2, 16)

        # ----- mouse -----
        def mousePressEvent(self, event):
            if event.button() == Qt.LeftButton:
                self.press = event.position().toPoint()
                self.dragging = False

        def mouseMoveEvent(self, event):
            point = event.position().toPoint()
            if self.press is not None and event.buttons() & Qt.LeftButton:
                if not self.dragging and (point - self.press).manhattanLength() > 4:
                    self.dragging = True
                    handle = self.windowHandle()
                    if handle and handle.startSystemMove():
                        self.press = None
                        return
                if self.dragging and self.press is not None:
                    self.move(self.pos() + point - self.press)
                return
            self.hover(point, event.globalPosition().toPoint())

        def hover(self, point, global_point):
            for rect, agent in self.pip_hits:
                if rect.contains(point):
                    context = agent.get("context") or {}
                    lines = [f"<b>{agent['name']}</b> — {STATUS_WORD.get(agent['status'], agent['status'])}"]
                    lines += [part for part in (context.get("project") and f"Project: {context['project']}",
                                                context.get("activity") and f"Activity: {context['activity']}",
                                                agent.get("model") and f"Model: {agent['model']}") if part]
                    lines.append("<i>click to open its tab</i>" if agent["id"] in self.terminals else "")
                    QToolTip.showText(global_point, "<br>".join(line for line in lines if line), self)
                    return
            if self.hits.get("avatar") and self.hits["avatar"].contains(point) and not self.inbox.current:
                QToolTip.showText(global_point, self.status_tooltip(), self)
                return
            QToolTip.hideText()

        def status_tooltip(self):
            lines = [f"<b>Agent Buddy</b> — {summary(self.agents).title}"]
            for limit in self.usage:
                if limit.get("stale"):
                    continue
                windows = ", ".join(f"{w['name']} {w['pct']:.0f}%" for w in limit.get("windows", [])
                                    if isinstance(w.get("pct"), (int, float)))
                if windows:
                    lines.append(f"{limit.get('label') or limit.get('provider')}: {windows}")
            if self.flag("dnd", False):
                lines.append("<i>Do not disturb is on</i>")
            lines.append("<i>drag to move · right-click for options</i>")
            return "<br>".join(lines)

        def mouseReleaseEvent(self, event):
            if event.button() != Qt.LeftButton:
                return
            was_drag, self.press, self.dragging = self.dragging, None, False
            if was_drag:
                self.save_position()
                return
            point = event.position().toPoint()
            notice = self.inbox.current
            if notice and self.hits.get("close", QRect()).contains(point):
                self.inbox.dismiss(notice.key)
            elif notice and self.hits.get("bubble", QRect()).contains(point):
                self.inbox.dismiss(notice.key)
                if notice.agent:
                    self.focus(notice.agent)
            else:
                for rect, agent in self.pip_hits:
                    if rect.contains(point):
                        self.focus(agent["id"])
                        break
                else:
                    if self.hits.get("avatar", QRect()).contains(point):
                        if notice and notice.agent:
                            self.focus(notice.agent)
                        else:
                            self.say(summary(self.agents))
            self.update()

        def contextMenuEvent(self, event):
            menu = QMenu(self)
            if self.agents:
                for agent in self.agents:
                    project = (agent.get("context") or {}).get("project")
                    label = f"{agent['name']}" + (f" — {project}" if project else "") + \
                        f"  ({STATUS_WORD.get(agent['status'], agent['status'])})"
                    action = menu.addAction(label)
                    action.setEnabled(agent["id"] in self.terminals)
                    action.triggered.connect(lambda _=False, key=agent["id"]: self.focus(key))
            else:
                menu.addAction("No agents running").setEnabled(False)
            menu.addSeparator()
            if len(self.inbox):
                menu.addAction(f"Clear {len(self.inbox)} message(s)", self.clear)
            for name, label, default in (("dnd", "Do not disturb", False), ("sound", "Sound", True),
                                         ("desktop", "Desktop notifications too", False),
                                         ("wake_on_input", "Doze unless I am at the keyboard", True)):
                action = QAction(label, menu, checkable=True)
                action.setChecked(self.flag(name, default))
                action.toggled.connect(lambda on, key=name: (self.set_flag(key, on), self.update()))
                menu.addAction(action)
            looks = menu.addMenu("Avatar")
            group = QActionGroup(looks)
            for style, label in (("chibi", "Chibi person"), ("cartoon", "Cartoon cat"), ("pixel", "Pixel art"),
                                 ("image", "My images…")):
                action = QAction(label, looks, checkable=True)
                action.setChecked(self.style == style)
                group.addAction(action)
                looks.addAction(action)
                if style == "image":
                    action.triggered.connect(self.choose_skin)
                else:
                    action.triggered.connect(lambda _=False, key=style: self.set_style(key))
            start = QAction("Start at login", menu, checkable=True)
            start.setChecked(autostart_path().exists())
            start.toggled.connect(self.set_autostart)
            menu.addAction(start)
            menu.addSeparator()
            menu.addAction("Quit", QApplication.quit)
            menu.exec(event.globalPos())

        def clear(self):
            self.inbox.items.clear()
            self.update()

        def set_autostart(self, on):
            path = autostart_path()
            if on:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(autostart_entry())
            else:
                path.unlink(missing_ok=True)

        def closeEvent(self, event):
            self.save_position()
            super().closeEvent(event)

    QGuiApplication.setDesktopFileName(APP_ID)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_ID)
    app.setQuitOnLastWindowClosed(True)
    settings = QSettings("agent-park", "buddy")

    if args.screenshot:
        return screenshot(Buddy, settings, args, QImage, QPainter, QColor)

    runtime = os.environ.get("XDG_RUNTIME_DIR") or str(Path.home())
    lock = QLockFile(os.path.join(runtime, f"{APP_ID}.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("Agent Buddy is already running.", file=sys.stderr)
        return 0

    if args.skin:
        settings.setValue("skin", str(Path(args.skin).expanduser().resolve()))
        settings.setValue("style", "image")
    elif args.style:
        settings.setValue("style", args.style)
    buddy = Buddy(settings, demo=args.demo)
    buddy.place()
    buddy.show()
    if QGuiApplication.platformName() == "xcb":
        QTimer.singleShot(300, lambda: x11_tidy(int(buddy.winId())))
    if QGuiApplication.platformName() == "wayland":
        print("agent-buddy: native Wayland — use a KWin 'Keep above' rule to keep it on top.", file=sys.stderr)
    Poller(buddy.bridge, demo=args.demo).start()
    code = app.exec()
    buddy.save_position()
    return code


def screenshot(Buddy, settings, args, QImage, QPainter, QColor):
    """Render one frame of a demo scene over a dark desktop colour."""
    from PySide6.QtCore import QSettings
    scratch = QSettings(QSettings.IniFormat, QSettings.UserScope, "agent-park", "buddy-screenshot")
    scratch.clear()  # defaults only: no DND or sound from the real settings
    if args.skin:
        scratch.setValue("skin", str(Path(args.skin).expanduser().resolve()))
        scratch.setValue("style", "image")
    else:
        scratch.setValue("style", args.style or "chibi")
    buddy = Buddy(scratch, demo=args.scene != "sleep")
    steps = list(demo_snapshots())
    index = SCENES[args.scene]
    start = 1000.0
    if index:
        buddy.on_snapshot({"agents": steps[index - 1], "usage": []}, now=start)
    buddy.on_snapshot({"agents": steps[index] if index is not None else [], "usage": []}, now=start + 1)
    wanted = {"work": None, "idle": None, "sleep": None}.get(args.scene, args.scene)
    buddy.inbox.items = [n for n in buddy.inbox.items if wanted and n.kind == wanted]
    for notice in buddy.inbox.items:
        notice.created = time.time()
    buddy.tick = 5
    image = QImage(buddy.size(), QImage.Format_ARGB32)
    image.fill(QColor("#2b2f3a"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    buddy.paint(painter)
    painter.end()
    return 0 if image.save(args.screenshot) else 1


if __name__ == "__main__":
    sys.exit(main())
