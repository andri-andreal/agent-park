"""What the desktop buddy says, decided without any GUI.

The buddy (buddy.py) feeds each park_state snapshot to a Tracker, which turns
status changes into Notices: an agent asking you a question or for permission, finishing,
failing, arriving, leaving, or a quota crossing a threshold. An Inbox orders
the notices for the speech bubble, and mood() picks the avatar's pose.
Standard library only, so it is tested without Qt.
"""

from dataclasses import dataclass, field

# Notice kind -> (priority, seconds on screen; None stays until resolved).
KINDS = {
    "ask": (3, None),
    "wait": (3, None),
    "fail": (2, 12.0),
    "done": (1, 8.0),
    "quota": (1, 10.0),
    "join": (0, 4.0),
    "leave": (0, 4.0),
    "info": (0, 5.0),
}
QUOTA_LEVELS = (80, 95)  # percent of a usage window worth a word
SLEEP_AFTER = 600.0  # seconds of nobody working before the buddy dozes off
INBOX_SIZE = 6
FRESH_QUESTION = 1800.0  # at startup, a question older than this is old news
FAIL_EVENTS = ("StopFailure",)  # a tool failing mid-turn is not the end of it


@dataclass
class Notice:
    kind: str
    title: str
    text: str = ""
    agent: str = ""  # agent id the notice is about, for click-to-focus
    created: float = 0.0
    key: str = field(default="")

    def __post_init__(self):
        if not self.key:
            self.key = f"{self.kind}:{self.agent or self.title}"

    @property
    def priority(self):
        return KINDS[self.kind][0]

    @property
    def lifetime(self):
        return KINDS[self.kind][1]


def where(agent):
    """'nimbus' or '' — the project an agent works in, from its hook context."""
    return (agent.get("context") or {}).get("project") or ""


def question(agent):
    return (agent.get("context") or {}).get("question") or ""


def ask_notice(agent, now):
    title = f"{agent['name']} asks" + (f" \u00b7 {where(agent)}" if where(agent) else "")
    return Notice("ask", title, question(agent), agent["id"], now)


def joined(*parts):
    return " · ".join(part for part in parts if part)


class Tracker:
    """Remembers the previous snapshot and reports what changed."""

    def __init__(self, quota_levels=QUOTA_LEVELS):
        self.agents = {}
        self.quota_levels = quota_levels
        self.quota = {}  # "claude 5h" -> highest level already announced
        self.first = True
        self.last_work = None  # last time any agent was working

    def update(self, snapshot, now):
        current = {agent["id"]: agent for agent in snapshot.get("agents", [])}
        notices = []
        for key, agent in current.items():
            before = self.agents.get(key)
            notices.extend(self.change(before, agent, now))
        if not self.first:
            for key, agent in self.agents.items():
                if key not in current:
                    notices.append(Notice("leave", f"{agent['name']} left", where(agent), key, now))
        notices.extend(self.quotas(snapshot.get("usage") or [], now))
        if any(agent["status"] == "work" for agent in current.values()) or self.last_work is None:
            self.last_work = now
        self.agents = current
        self.first = False
        return notices

    def change(self, before, agent, now):
        name, status, key = agent["name"], agent["status"], agent["id"]
        project = where(agent)
        asked = question(agent)
        if asked and status in ("wait", "idle") and (before is None or asked != question(before)
                                                     or status != before["status"]):
            updated = (agent.get("context") or {}).get("updated_at")
            fresh = not isinstance(updated, (int, float)) or abs(now - updated) < FRESH_QUESTION
            if before is not None or status == "wait" or (not self.first) or fresh:
                return [ask_notice(agent, now)]
        if before is None:
            # Starting up: only a pending permission prompt is news.
            if status == "wait":
                return [Notice("wait", f"{name} needs you", joined("Permission requested", project), key, now)]
            if self.first:
                return []
            return [Notice("join", f"{name} arrived", joined(agent.get("model"), project), key, now)]
        was = before["status"]
        if status == was:
            return []
        if status == "wait":
            return [Notice("wait", f"{name} needs you", joined("Permission requested", project), key, now)]
        if status == "idle" and was in ("work", "wait"):
            event = (agent.get("status_info") or {}).get("event")
            if event in FAIL_EVENTS:
                return [Notice("fail", f"{name} stopped with an error", project, key, now)]
            last = (agent.get("context") or {}).get("last_action")
            return [Notice("done", f"{name} finished", joined(project, last and f"last: {last}"), key, now)]
        return []

    def quotas(self, usage, now):
        notices = []
        for limit in usage:
            if limit.get("stale"):
                continue
            for window in limit.get("windows", []):
                name = f"{limit.get('label') or limit.get('provider')} {window.get('name')}"
                pct = window.get("pct")
                if not isinstance(pct, (int, float)):
                    continue
                level = max((lvl for lvl in self.quota_levels if pct >= lvl), default=0)
                seen = self.quota.get(name, 0)
                if level > seen and not self.first:
                    notices.append(Notice("quota", f"{name} quota at {pct:.0f}%",
                                          "Usage is getting high", "", now, key=f"quota:{name}"))
                # Remember the level even at startup, and forget it once usage resets.
                self.quota[name] = level if level >= seen or pct < self.quota_levels[0] else seen
        return notices


def mood(agents, now, last_work, awake=None):
    """The avatar's pose: alert beats work beats idle; idle long enough is sleep.

    awake (True/False) is whether you are at the keyboard or mouse right now:
    with it, a buddy with nothing to do sleeps unless you are there.
    """
    statuses = {agent["status"] for agent in agents}
    if "wait" in statuses:
        return "alert"
    if "work" in statuses:
        return "work"
    if awake is not None:
        return "idle" if awake else "sleep"
    if not agents or (last_work is not None and now - last_work >= SLEEP_AFTER):
        return "sleep"
    return "idle"


def focus_agent(agents, notice=None):
    """The agent the avatar should look like: the one talking, else the busiest."""
    by_id = {agent["id"]: agent for agent in agents}
    if notice and notice.agent in by_id:
        return by_id[notice.agent]
    for status in ("wait", "work", "idle"):
        for agent in agents:
            if agent["status"] == status:
                return agent
    return None


def summary(agents):
    """One line about everybody, for when the avatar is clicked with nothing to say."""
    if not agents:
        return Notice("info", "No agents running", "Start one and I will keep watch.")
    counts = {}
    for agent in agents:
        counts[agent["status"]] = counts.get(agent["status"], 0) + 1
    words = {"wait": "waiting", "work": "working", "idle": "idle"}
    text = ", ".join(f"{counts[s]} {words[s]}" for s in ("wait", "work", "idle") if s in counts)
    plural = "s" if len(agents) > 1 else ""
    return Notice("info", f"{len(agents)} agent{plural} running", text, key="info:summary")


class Inbox:
    """Notices waiting for the bubble, most important and then newest first."""

    def __init__(self, size=INBOX_SIZE):
        self.items = []
        self.size = size

    def push(self, notice):
        # A newer word about the same agent replaces the older one: "finished"
        # makes an earlier "needs you" moot, and vice versa.
        if notice.agent:
            self.items = [item for item in self.items
                          if item.agent != notice.agent or item.kind in ("quota", "info")]
        self.items = [item for item in self.items if item.key != notice.key]
        self.items.append(notice)
        self.items.sort(key=lambda item: (-item.priority, -item.created))
        del self.items[self.size:]

    def prune(self, agents, now):
        """Drop expired notices and permission prompts that were answered."""
        waiting = {agent["id"] for agent in agents if agent["status"] == "wait"}
        asking = {agent["id"]: question(agent) for agent in agents if agent["status"] in ("wait", "idle")}
        alive = {agent["id"] for agent in agents}
        keep = []
        for item in self.items:
            if item.kind == "wait" and item.agent not in waiting:
                continue
            if item.kind == "ask" and item.agent and asking.get(item.agent) != item.text:
                continue  # answered: the agent works again or asks something else
            if item.lifetime is not None and now - item.created >= item.lifetime:
                continue
            if item.kind in ("done", "fail") and item.agent and item.agent not in alive:
                continue
            keep.append(item)
        self.items = keep

    def dismiss(self, key):
        self.items = [item for item in self.items if item.key != key]

    @property
    def current(self):
        return self.items[0] if self.items else None

    def __len__(self):
        return len(self.items)


def face_for(pose, notice=None):
    """The avatar's expression: the bubble's news first, then everyone's mood."""
    if notice is not None and notice.kind == "done":
        return "happy"
    if notice is not None and notice.kind == "fail":
        return "sad"
    if notice is not None and notice.kind == "ask":
        return "alert"
    return {"alert": "alert", "work": "work", "sleep": "sleep"}.get(pose, "idle")


def still_motion(face, t, tilt=True):
    """(scale x, scale y, degrees, lift px, opacity) that bring one still picture to life.

    Applied around the picture's feet, so it breathes, sways, types, wiggles
    while asking, squashes as it lands a cheer, slumps when sad and leans
    asleep. Animated skins (GIF/WebP) bring their own motion instead. With
    tilt=False (a figure on a stand) it never rotates: it squashes, bobs and
    fades instead, and the buddy's hop does the rest.
    """
    if not tilt:
        sx, sy, _, rise, opacity = still_motion(face, t)
        if face == "alert":  # the hop says it; a quick stretch adds urgency
            import math
            sy = 1 + 0.03 * abs(math.sin(t * 9))
        return sx, sy, 0.0, rise, opacity
    import math
    if face == "work":
        return 1.0, 1 + 0.015 * math.sin(t * 16), 2.5 + math.sin(t * 1.3), abs(math.sin(t * 8)) * 1.5, 1.0
    if face == "alert":
        return 1.0, 1.0, math.sin(t * 9) * 7, 0.0, 1.0
    if face == "happy":
        ground = 1 - abs(math.sin(t * 3))  # 1 when touching down
        return 1 + 0.05 * ground, 1 - 0.07 * ground, math.sin(t * 3) * 4, 0.0, 1.0
    if face == "sad":
        return 1.02, 0.95, 5.0, 0.0, 0.8
    if face == "sleep":
        breath = math.sin(t * 1.4)
        return 1 + 0.01 * breath, 1 + 0.03 * breath, 9.0, 0.0, 0.9
    breath = math.sin(t * 2.4)
    return 1 - 0.01 * breath, 1 + 0.02 * breath, math.sin(t * 0.9) * 2, 0.0, 1.0


# What an agent is doing (its hook "activity", see agent_hook.tool_activity)
# -> the picture that shows it, for skins that have one. First prefix wins.
ACTIVITY_KEYS = (
    ("Editing", "code"),
    ("Running tests", "test"),
    ("Building", "test"),
    ("Checking changes", "review"),
    ("Git operation", "ship"),
    ("Delegating", "ai"),
    ("Using a tool", "ai"),
    ("Thinking", "think"),
    ("Reading", "ask"),
    ("Searching", "ask"),
    ("Working on request", "ask"),
    ("Tool failed", "sad"),
)
# Pictures a skin may have beyond the six faces, in the order README lists them.
EXTRA_KEYS = ("code", "test", "review", "ship", "ai", "think", "ask", "night",
              "celebrate", "notify", "hello", "coffee", "relax", "eat")
URGENT_KEYS = ("alert", "sad", "celebrate", "happy", "notify", "hello")
NIGHT_HOURS = (22, 5)  # from 22:00 until 05:00
MEAL_HOURS = ((12, 13), (19, 20))  # [start, end) hours when an idle buddy eats
IDLE_CYCLE = ("idle", "coffee", "idle", "relax")
IDLE_TURN = 90.0  # seconds per idle picture


def activity_key(activity):
    for prefix, key in ACTIVITY_KEYS:
        if (activity or "").startswith(prefix):
            return key
    return "work"


def idle_key(now, hour):
    if any(start <= hour < end for start, end in MEAL_HOURS):
        return "eat"
    return IDLE_CYCLE[int(now // IDLE_TURN) % len(IDLE_CYCLE)]


def pose_keys(pose, notice, agents, now, hour):
    """Pictures to try, most specific first; the last ones always exist (face, idle)."""
    keys = []
    if notice is not None:
        busy = any(agent["status"] in ("work", "wait") for agent in agents)
        keys = {"ask": ["notify", "alert"], "wait": ["alert"], "fail": ["sad"], "quota": ["notify"], "join": ["hello"],
                "leave": ["hello"], "done": ["happy"] if busy else ["celebrate", "happy"]}.get(notice.kind, [])
    if not keys:
        if pose == "alert":
            keys = ["alert"]
        elif pose == "sleep":
            keys = ["sleep"]
        elif pose == "work":
            worker = next((agent for agent in agents if agent["status"] == "work"), None)
            key = activity_key((worker or {}).get("context", {}).get("activity"))
            night = hour >= NIGHT_HOURS[0] or hour < NIGHT_HOURS[1]
            keys = ["night", "work"] if key == "work" and night else [key, "work"]
        else:
            keys = [idle_key(now, hour), "idle"]
    face = face_for(pose, notice)
    return [*dict.fromkeys(keys + [face, "idle"])]


class Steady:
    """Keeps a picture up for a moment, so a flickering activity does not strobe."""

    def __init__(self, hold=3.0):
        self.hold = hold
        self.key, self.since = None, None

    def choose(self, key, now):
        if (self.key is None or key == self.key or key in URGENT_KEYS
                or now - self.since >= self.hold):
            if key != self.key:
                self.key, self.since = key, now
        return self.key
