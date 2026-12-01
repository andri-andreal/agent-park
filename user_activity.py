"""Is the person at the computer right now? Keyboard or mouse input, no keys read.

The buddy dozes while no agent works and wakes while you type or move the
mouse. Only "input happened" is known, never what was typed:

- Wayland: the compositor's ext_idle_notifier_v1 (KWin, Sway, Hyprland...)
  says when input stops for ACTIVE_FOR seconds and when it resumes. Spoken
  to through libwayland-client with ctypes, so nothing to install.
- X11: the MIT-SCREEN-SAVER extension's idle time, polled.

InputWatcher.active is True/False, or None when neither works.
"""

import ctypes
import ctypes.util
import os
import threading
import time

ACTIVE_FOR = 8.0  # seconds after the last key or mouse move that you count as here
X11_POLL = 1.0


class _Message(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("signature", ctypes.c_char_p),
                ("types", ctypes.POINTER(ctypes.c_void_p))]


class _Interface(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("version", ctypes.c_int),
                ("method_count", ctypes.c_int), ("methods", ctypes.POINTER(_Message)),
                ("event_count", ctypes.c_int), ("events", ctypes.POINTER(_Message))]


def _messages(*items):
    array = (_Message * max(1, len(items)))()
    for index, (name, signature, types) in enumerate(items):
        array[index] = _Message(name, signature, types)
    return array


class WaylandIdle:
    """ext_idle_notifier_v1 on its own Wayland connection, events on a thread."""

    def __init__(self, timeout_ms, on_change):
        self.on_change = on_change
        lib = ctypes.util.find_library("wayland-client")
        if not lib or not os.environ.get("WAYLAND_DISPLAY"):
            raise OSError("no Wayland session")
        wl = self.wl = ctypes.CDLL(lib)
        wl.wl_display_connect.restype = ctypes.c_void_p
        wl.wl_display_connect.argtypes = [ctypes.c_char_p]
        wl.wl_display_roundtrip.argtypes = [ctypes.c_void_p]
        wl.wl_display_dispatch.argtypes = [ctypes.c_void_p]
        wl.wl_proxy_marshal_flags.restype = ctypes.c_void_p
        wl.wl_proxy_add_listener.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        self.display = wl.wl_display_connect(None)
        if not self.display:
            raise OSError("cannot connect to the Wayland display")

        none = (ctypes.c_void_p * 3)()
        # ext_idle_notification_v1: request destroy; events idled, resumed.
        self.notification_iface = _Interface(
            b"ext_idle_notification_v1", 1, 1, _messages((b"destroy", b"", none)),
            2, _messages((b"idled", b"", none), (b"resumed", b"", none)))
        seat_iface = ctypes.c_void_p.in_dll(wl, "wl_seat_interface")
        types = (ctypes.c_void_p * 3)(ctypes.addressof(self.notification_iface), None,
                                      ctypes.addressof(seat_iface))
        self.types = types
        # ext_idle_notifier_v1: destroy, get_idle_notification(new_id, uint timeout, seat),
        # and from version 2 get_input_idle_notification, which ignores idle inhibitors.
        self.notifier_iface = _Interface(
            b"ext_idle_notifier_v1", 2, 3,
            _messages((b"destroy", b"", none), (b"get_idle_notification", b"nuo", types),
                      (b"get_input_idle_notification", b"2nuo", types)), 0, None)

        self.globals = {}
        GLOBAL = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                  ctypes.c_char_p, ctypes.c_uint32)
        REMOVE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
        self.registry_listener = (ctypes.c_void_p * 2)(
            ctypes.cast(GLOBAL(self._global), ctypes.c_void_p),
            ctypes.cast(REMOVE(lambda *_: None), ctypes.c_void_p))
        self._keep = [GLOBAL, REMOVE, self.registry_listener]
        self._keep_callbacks = []

        registry_iface = ctypes.c_void_p.in_dll(wl, "wl_registry_interface")
        # wl_display.get_registry is request 1.
        self.registry = self._marshal(self.display, 1, ctypes.addressof(registry_iface), 1,
                                      ctypes.c_void_p(None))
        self._listen(self.registry, self.registry_listener)
        wl.wl_display_roundtrip(self.display)
        if b"ext_idle_notifier_v1" not in self.globals or b"wl_seat" not in self.globals:
            raise OSError("compositor has no ext_idle_notifier_v1")

        name, version = self.globals[b"wl_seat"]
        seat = self._bind(name, ctypes.addressof(seat_iface), b"wl_seat", min(version, 1))
        name, version = self.globals[b"ext_idle_notifier_v1"]
        version = min(version, 2)
        notifier = self._bind(name, ctypes.addressof(self.notifier_iface), b"ext_idle_notifier_v1", version)
        request = 2 if version >= 2 else 1
        notification = self._marshal(notifier, request, ctypes.addressof(self.notification_iface), version,
                                     ctypes.c_void_p(None), ctypes.c_uint32(timeout_ms), ctypes.c_void_p(seat))
        EVENT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
        self.notification_listener = (ctypes.c_void_p * 2)(
            ctypes.cast(EVENT(lambda *_: self.on_change(False)), ctypes.c_void_p),
            ctypes.cast(EVENT(lambda *_: self.on_change(True)), ctypes.c_void_p))
        self._keep += [EVENT, self.notification_listener]
        self._listen(notification, self.notification_listener)
        wl.wl_display_roundtrip(self.display)

    def _marshal(self, proxy, opcode, interface, version, *args):
        return self.wl.wl_proxy_marshal_flags(ctypes.c_void_p(proxy), ctypes.c_uint32(opcode),
                                              ctypes.c_void_p(interface), ctypes.c_uint32(version),
                                              ctypes.c_uint32(0), *args)

    def _listen(self, proxy, listener):
        callbacks = [ctypes.cast(listener[i], ctypes.c_void_p) for i in range(len(listener))]
        self._keep_callbacks.append(callbacks)
        self.wl.wl_proxy_add_listener(proxy, ctypes.addressof(listener), None)

    def _bind(self, name, interface, interface_name, version):
        # wl_registry.bind(uint name, new_id with interface name and version) is request 0.
        return self._marshal(self.registry, 0, interface, version, ctypes.c_uint32(name),
                             ctypes.c_char_p(interface_name), ctypes.c_uint32(version), ctypes.c_void_p(None))

    def _global(self, _data, _registry, name, interface, version):
        self.globals[interface] = (name, version)

    def run(self):
        while self.wl.wl_display_dispatch(self.display) >= 0:
            pass


class X11Idle:
    def __init__(self):
        x11 = ctypes.util.find_library("X11")
        xss = ctypes.util.find_library("Xss")
        if not x11 or not xss or not os.environ.get("DISPLAY"):
            raise OSError("no X11 screen saver extension")

        class Info(ctypes.Structure):
            _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                        ("til_or_since", ctypes.c_ulong), ("idle", ctypes.c_ulong),
                        ("eventMask", ctypes.c_ulong)]
        self.x11, self.xss = ctypes.CDLL(x11), ctypes.CDLL(xss)
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.xss.XScreenSaverQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                                        ctypes.POINTER(ctypes.c_int)]
        self.xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(Info)
        self.xss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Info)]
        self.display = self.x11.XOpenDisplay(None)
        event, error = ctypes.c_int(), ctypes.c_int()
        if not self.display or not self.xss.XScreenSaverQueryExtension(self.display, event, error):
            raise OSError("no X11 screen saver extension")
        self.root = self.x11.XDefaultRootWindow(self.display)
        self.info = self.xss.XScreenSaverAllocInfo()

    def idle_seconds(self):
        self.xss.XScreenSaverQueryInfo(self.display, self.root, self.info)
        return self.info.contents.idle / 1000.0


class InputWatcher:
    def __init__(self, active_for=ACTIVE_FOR):
        self.active = None
        self.source = None
        self.changed_at = time.time()
        try:
            self.backend = WaylandIdle(int(active_for * 1000), self._set)
            self.source = "wayland"
            self.active = True  # until the first idled event says otherwise
            threading.Thread(target=self.backend.run, daemon=True).start()
            return
        except Exception:
            pass
        try:
            self.backend = X11Idle()
            self.source = "x11"
            self.active_for = active_for
            threading.Thread(target=self._poll, daemon=True).start()
        except Exception:
            self.backend = None

    def _set(self, active):
        if active != self.active:
            self.active, self.changed_at = active, time.time()

    def _poll(self):
        while True:
            try:
                self._set(self.backend.idle_seconds() < self.active_for)
            except Exception:
                self.active = None
                return
            time.sleep(X11_POLL)


if __name__ == "__main__":
    watcher = InputWatcher()
    print(f"source: {watcher.source}; type or stop typing to see changes (Ctrl+C quits)")
    last = object()
    while True:
        if watcher.active != last:
            last = watcher.active
            print(time.strftime("%H:%M:%S"), "active" if last else "away" if last is False else "unknown", flush=True)
        time.sleep(0.2)
