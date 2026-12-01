#!/usr/bin/env python3
"""Set up and diagnose Agent Park integrations without replacing user settings."""
import argparse
import copy
import json
import os
from pathlib import Path, PureWindowsPath
import shlex
import shutil
import sys
import tempfile
import subprocess

from platform_support import data_dir, describe, is_windows

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
EVENTS = {
    "claude": (HOME / ".claude/settings.json", "UserPromptSubmit PreToolUse PostToolUse PostToolUseFailure SubagentStart SubagentStop PermissionRequest Notification Stop StopFailure SessionStart SessionEnd".split()),
    "codex": (HOME / ".codex/hooks.json", "UserPromptSubmit PreToolUse PostToolUse SubagentStart SubagentStop PermissionRequest Stop Interrupt SessionStart SessionEnd".split()),
    "mcode": (HOME / ".minimax/hooks.json", "SessionStart SessionEnd UserPromptSubmit PreToolUse PermissionRequest PostToolUse SubagentStart SubagentStop Stop".split()),
}
def opencode_plugin_path():
    """Where OpenCode loads global plugins from. On Windows it uses ~/.config/opencode when that
    exists and %APPDATA%\\opencode otherwise, so never create the first next to an existing second:
    OpenCode would switch to it and lose sight of the user's real configuration."""
    xdg = HOME / ".config/opencode"
    if is_windows() and not xdg.exists():
        appdata = Path(os.environ.get("APPDATA") or HOME / "AppData/Roaming") / "opencode"
        if appdata.exists():
            return appdata / "plugins/agent-park.js"
    return xdg / "plugins/agent-park.js"


LINKS = {"opencode": (opencode_plugin_path(), ROOT / "opencode_plugin.js"),
         "pi": (HOME / ".pi/agent/extensions/agent-park.ts", ROOT / "pi_extension.ts")}
COMMANDS = {"claude": "claude", "codex": "codex", "mcode": "mcode", "opencode": "opencode", "pi": "pi", "kiro": "kiro-cli", "kimi": "kimi"}
BIN_DIRS = {"opencode": HOME / ".opencode/bin", "mcode": HOME / ".minimax-code/bin", "kimi": HOME / ".kimi-code/bin"}


def find_agent(kind, binary):
    found = shutil.which(binary)
    if found:
        return found
    # Windows installs ship .exe or .cmd files; shutil.which knows, a bare directory lookup does not.
    suffixes = ("", ".exe", ".cmd") if is_windows() else ("",)
    for directory in (HOME / ".local/bin", BIN_DIRS.get(kind, HOME / ".local/bin")):
        for suffix in suffixes:
            path = directory / (binary + suffix)
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return None


def quote(text):
    return f'"{text}"' if is_windows() else shlex.quote(text)


def windows_interpreter():
    """The interpreter as a hook command should name it. Claude Code runs hooks through Git Bash,
    or PowerShell without it; Codex through cmd or PowerShell. PowerShell reads a command that
    starts with a quoted path as an expression and refuses it, so use a bare name (when it is
    this very Python) or a path without spaces, and quote only the script, which all three accept."""
    python = PureWindowsPath(sys.executable).as_posix()
    found = shutil.which("python")
    if found and PureWindowsPath(found).as_posix().lower() == python.lower():
        return "python"
    return python if " " not in python else f'"{python}"'


def command(kind):
    """The hook command line. Windows: see windows_interpreter, and a double-quoted script with
    forward slashes, which shlex.split below parses back unharmed."""
    if is_windows():
        return f"{windows_interpreter()} {quote(PureWindowsPath(ROOT / 'agent_hook.py').as_posix())} {kind}"
    return f"{quote(sys.executable)} {quote(str(ROOT / 'agent_hook.py'))} {kind}"


def split_command(text):
    """A hook command's words. Windows quoting keeps its backslashes, which shlex would eat."""
    if not is_windows():
        return shlex.split(text)
    return [word[1:-1] if len(word) > 1 and word[0] == word[-1] == '"' else word
            for word in shlex.split(text, posix=False)]


def wrapper(target):
    """Stands in for a symlink where those are not allowed: loads the real plugin from where it
    lives, so the plugin still finds agent_hook.py next to itself."""
    url = target.resolve().as_uri()
    return f'// Agent Park: loads the real plugin from where it lives.\nexport * from "{url}"\nexport {{ default }} from "{url}"\n'


def link_state(path, target):
    """"linked" (a symlink to the plugin), "wrapped" (our stand-in for one) or "" (neither)."""
    if path.is_symlink():
        return "linked" if path.exists() and path.resolve().name == target.name else ""
    try:
        return "wrapped" if path.is_file() and path.read_text() == wrapper(target) else ""
    except (OSError, UnicodeDecodeError):
        return ""


def equivalent_hook(hook, kind):
    if not isinstance(hook, dict) or not isinstance(hook.get("command"), str):
        return False
    try:
        args = split_command(hook["command"])
        return (len(args) == 3 and Path(args[0]).name.startswith("python")
                and Path(args[1]).resolve() == ROOT / "agent_hook.py" and args[2] == kind)
    except ValueError:
        return False


def park_hook(hook, kind):
    """Recognize an existing live Agent Park checkout or installed integration."""
    if not isinstance(hook, dict) or not isinstance(hook.get("command"), str):
        return False
    try:
        args = split_command(hook["command"])
        path = Path(args[1]).expanduser() if len(args) == 3 else None
        return bool(path and Path(args[0]).name.startswith("python") and
                    path.name == "agent_hook.py" and path.is_file() and args[2] == kind)
    except (ValueError, OSError):
        return False


def integration_status():
    """Describe installed agents without changing configuration or state files."""
    result = []
    for kind, binary in COMMANDS.items():
        if not find_agent(kind, binary):
            continue
        if kind in EVENTS:
            path, events = EVENTS[kind]
            try:
                data = load(path)
                hooks = data.get("hooks", {})
                if not isinstance(hooks, dict):
                    raise ValueError("hooks must be an object")
                count = sum(any(park_hook(h, kind) for group in hooks.get(event, [])
                                if isinstance(group, dict) and isinstance(group.get("hooks"), list)
                                for h in group["hooks"]) for event in events)
                configured = count == len(events) and not (kind == "mcode" and data.get("enabled") is False)
                result.append({"kind": kind, "configured": configured, "automatic": True,
                               "detail": f"{count}/{len(events)} events configured"})
            except (OSError, ValueError, TypeError) as error:
                result.append({"kind": kind, "configured": False, "automatic": False, "detail": str(error)})
        elif kind in LINKS:
            path, target = LINKS[kind]
            configured = bool(link_state(path, target))
            conflict = (path.exists() or path.is_symlink()) and not configured
            result.append({"kind": kind, "configured": configured, "automatic": not conflict,
                           "detail": "configured" if configured else ("plugin path already exists" if conflict else "not configured")})
        else:
            result.append({"kind": kind, "configured": False, "automatic": False,
                           "detail": "manual setup; see README"})
    return result


def load(path):
    if not path.exists():
        return {}
    with path.open() as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".agent-park-", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def configure(kind, remove=False):
    if kind in LINKS:
        path, target = LINKS[kind]
        state = link_state(path, target)
        if state == "wrapped" or (state == "linked" and path.resolve() == target.resolve()):
            if remove:
                path.unlink()
            return "removed" if remove else "already installed"
        if remove:
            return "not installed by this checkout"
        if path.exists() or path.is_symlink():
            raise ValueError(f"{path} already exists; left unchanged")
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            # Windows only allows symlinks with Developer Mode or elevation.
            path.write_text(wrapper(target))
            return "installed (as a small file that loads the plugin, as links are not allowed here)"
        return "installed"
    path, events = EVENTS[kind]
    if path.is_symlink():
        raise ValueError(f"{path} is a symlink; configure it manually to preserve the link")
    if remove and not path.exists():
        return "not installed"
    data = load(path)
    original = copy.deepcopy(data)
    if remove and "hooks" not in data:
        return "not installed"
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"{path}: hooks must be an object")
    for event in events:
        groups = hooks.get(event, [])
        if not isinstance(groups, list) or any(not isinstance(g, dict) or not isinstance(g.get("hooks"), list) for g in groups):
            raise ValueError(f"{path}: unexpected {event} hook format; left unchanged")
        if remove:
            retained = []
            for group in groups:
                before = group["hooks"]
                after = [h for h in before if not isinstance(h, dict) or h.get("command") != command(kind)]
                if after or len(after) == len(before):
                    group["hooks"] = after
                    retained.append(group)
            if event in hooks:
                if retained:
                    hooks[event] = retained
                else:
                    del hooks[event]
        elif not any(park_hook(h, kind) for g in groups for h in g["hooks"]):
            groups.append({"hooks": [{"type": "command", "timeout": 5, "command": command(kind)}]})
            hooks[event] = groups
    if kind == "mcode" and not remove:
        data.setdefault("enabled", True)
    if data != original:
        save(path, data)
    if kind == "mcode" and not remove and data.get("enabled") is False:
        return "installed, but hooks are disabled in the existing configuration"
    return "removed" if remove else "installed"


def doctor():
    print(f"Agent Park: {ROOT}\nPython: {sys.executable}")
    print(f"Process detection: {describe()}")
    for kind, binary in COMMANDS.items():
        installed = find_agent(kind, binary)
        if kind in EVENTS:
            try:
                data = load(EVENTS[kind][0])
                hooks = data.get("hooks", {})
                count = sum(any(park_hook(h, kind)
                                for g in hooks.get(event, []) if isinstance(g, dict)
                                for h in g.get("hooks", []) if isinstance(g.get("hooks"), list)) for event in EVENTS[kind][1])
                integration = f"{count}/{len(EVENTS[kind][1])} events configured"
                if kind == "mcode" and data.get("enabled") is False:
                    integration += "; hooks disabled"
            except (OSError, ValueError, TypeError) as error:
                integration = f"cannot read configuration: {error}"
        elif kind in LINKS:
            path, target = LINKS[kind]
            integration = "configured" if link_state(path, target) else "not configured"
        else:
            integration = "manual setup: see README"
        print(f"{kind}: {'found at ' + installed if installed else 'not found on PATH'}; {integration}")
    print("Codex hooks must also be approved in /hooks. Restart OpenCode or Pi after setup.")
    import importlib.util
    pyside = importlib.util.find_spec("PySide6") is not None
    print(f"Agent Buddy: {'PySide6 found' if pyside else 'needs PySide6 (pacman -S pyside6 or pip install PySide6)'}")


def prompt_setup(input_fn=input, output=print):
    agents = integration_status()
    pending = [a for a in agents if a["automatic"] and not a["configured"]]
    if not pending:
        return
    output("Agent Park found agents that have not been configured: " + ", ".join(a["kind"] for a in pending))
    output("Setup adds hooks or plugin links to your user configuration; existing settings are kept.")
    try:
        answer = input_fn("Set them up now? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        output("Setup skipped.")
        return
    if answer not in ("y", "yes"):
        return
    for agent in pending:
        try:
            output(f"{agent['kind']}: {configure(agent['kind'])}")
        except (OSError, ValueError, TypeError) as error:
            output(f"{agent['kind']}: {error}")
    output("Approve Codex hooks in /hooks; restart OpenCode and Pi after setup.")
    try:
        input_fn("Press Enter to open the park... ")
    except (EOFError, KeyboardInterrupt):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="check dependencies and integration configuration")
    sub.add_parser("buddy", help="floating pixel assistant that announces agent events (see buddy.py --help)",
                   add_help=False)
    sub.add_parser("onboarding-status", help=argparse.SUPPRESS)
    gui = sub.add_parser("onboarding-setup", help=argparse.SUPPRESS)
    gui.add_argument("agents", nargs="+", choices=sorted((*EVENTS, *LINKS)))
    for action in ("setup", "uninstall"):
        p = sub.add_parser(action, help=f"{action} selected integrations")
        p.add_argument("agents", nargs="+", choices=sorted((*EVENTS, *LINKS)), help="agents to configure")
    args, extra = parser.parse_known_args()
    if args.action == "buddy":
        import buddy
        return buddy.main(extra)
    if extra:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.action == "doctor":
        doctor()
        return 0
    if args.action == "onboarding-status":
        print(json.dumps(integration_status()))
        return 0
    if args.action == "onboarding-setup":
        # A packaged AppImage is extracted to a temporary directory. Integrations
        # must point at persistent files after the desktop app has exited.
        root = Path(data_dir()) / "integration"
        root.mkdir(parents=True, exist_ok=True)
        for name in ("agent_park.py", "agent_hook.py", "platform_support.py", "opencode_plugin.js", "pi_extension.ts"):
            source, destination = ROOT / name, root / name
            if source.resolve() != destination.resolve():
                fd, temporary = tempfile.mkstemp(prefix=".agent-park-", dir=root)
                os.close(fd)
                try:
                    shutil.copy2(source, temporary)
                    os.replace(temporary, destination)
                finally:
                    Path(temporary).unlink(missing_ok=True)
        return subprocess.call([sys.executable, str(root / "agent_park.py"), "setup", *args.agents])
    failed = False
    for kind in dict.fromkeys(args.agents):
        try:
            print(f"{kind}: {configure(kind, args.action == 'uninstall')}")
        except (OSError, ValueError, TypeError) as error:
            print(f"{kind}: {error}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
