"""The desktop buddy speaks up for the right changes and nothing else."""
import json
import os
import tempfile
import time
import unittest

from buddy_events import (Inbox, Notice, Tracker, face_for, focus_agent, mood, still_motion, summary,
                          SLEEP_AFTER, KINDS)
import buddy


def agent(key, status, name=None, project="proj", event=None, last=""):
    return {"id": key, "name": name or f"Agent {key}", "status": status, "color": "#ff8700",
            "species": "kucing", "model": "opus",
            "context": {"project": project, "last_action": last},
            "status_info": {"source": "hook", "event": event}}


def snap(*agents, usage=()):
    return {"agents": list(agents), "usage": list(usage)}


class TrackerTests(unittest.TestCase):
    def test_startup_is_quiet_except_for_a_pending_permission(self):
        tracker = Tracker()
        notices = tracker.update(snap(agent("1", "work"), agent("2", "idle"), agent("3", "wait")), 0)
        self.assertEqual([(n.kind, n.agent) for n in notices], [("wait", "3")])

    def test_status_changes_become_notices(self):
        tracker = Tracker()
        tracker.update(snap(agent("1", "work"), agent("2", "work")), 0)
        notices = tracker.update(snap(agent("1", "wait"), agent("2", "idle", last="Editing a file")), 1)
        kinds = {n.agent: n for n in notices}
        self.assertEqual(kinds["1"].kind, "wait")
        self.assertIn("needs you", kinds["1"].title)
        self.assertEqual(kinds["2"].kind, "done")
        self.assertIn("last: Editing a file", kinds["2"].text)
        self.assertEqual(tracker.update(snap(agent("1", "wait"), agent("2", "idle")), 2), [])

    def test_failed_stop_is_not_reported_as_finished(self):
        tracker = Tracker()
        tracker.update(snap(agent("1", "work")), 0)
        notices = tracker.update(snap(agent("1", "idle", event="StopFailure")), 1)
        self.assertEqual([n.kind for n in notices], ["fail"])

    def test_idle_to_work_says_nothing(self):
        tracker = Tracker()
        tracker.update(snap(agent("1", "idle")), 0)
        self.assertEqual(tracker.update(snap(agent("1", "work")), 1), [])

    def test_arrivals_and_departures_after_startup(self):
        tracker = Tracker()
        tracker.update(snap(agent("1", "idle")), 0)
        notices = tracker.update(snap(agent("2", "idle", name="Codex")), 1)
        self.assertEqual(sorted((n.kind, n.agent) for n in notices), [("join", "2"), ("leave", "1")])

    def test_quota_announced_once_per_level_and_again_after_reset(self):
        tracker = Tracker()

        def usage(pct, stale=False):
            return [{"label": "claude", "stale": stale, "windows": [{"name": "5h", "pct": pct}]}]
        self.assertEqual(tracker.update(snap(usage=usage(85)), 0), [])  # known at startup: silent
        self.assertEqual(tracker.update(snap(usage=usage(90)), 1), [])
        self.assertEqual([n.title for n in tracker.update(snap(usage=usage(96)), 2)], ["claude 5h quota at 96%"])
        self.assertEqual(tracker.update(snap(usage=usage(97)), 3), [])
        self.assertEqual(tracker.update(snap(usage=usage(99, stale=True)), 4), [])
        tracker.update(snap(usage=usage(5)), 5)
        self.assertEqual([n.kind for n in tracker.update(snap(usage=usage(81)), 6)], ["quota"])


class MoodTests(unittest.TestCase):
    def test_priorities_and_sleep(self):
        self.assertEqual(mood([agent("1", "work"), agent("2", "wait")], 0, 0), "alert")
        self.assertEqual(mood([agent("1", "work"), agent("2", "idle")], 0, 0), "work")
        self.assertEqual(mood([agent("1", "idle")], 10, 0), "idle")
        self.assertEqual(mood([agent("1", "idle")], SLEEP_AFTER, 0), "sleep")
        self.assertEqual(mood([], 0, 0), "sleep")

    def test_focus_prefers_the_speaker_then_the_busiest(self):
        agents = [agent("1", "idle"), agent("2", "work"), agent("3", "wait")]
        self.assertEqual(focus_agent(agents)["id"], "3")
        self.assertEqual(focus_agent(agents, Notice("done", "x", agent="1"))["id"], "1")
        self.assertIsNone(focus_agent([]))

    def test_face_follows_the_news_then_the_mood(self):
        self.assertEqual(face_for("work", Notice("done", "x")), "happy")
        self.assertEqual(face_for("alert", Notice("fail", "x")), "sad")
        self.assertEqual(face_for("alert", Notice("wait", "x")), "alert")
        self.assertEqual(face_for("sleep"), "sleep")
        self.assertEqual(face_for("idle", Notice("join", "x")), "idle")

    def test_still_pictures_move_differently_per_face(self):
        for face in ("idle", "work", "alert", "happy", "sad", "sleep"):
            frames = {still_motion(face, tick / 10) for tick in range(40)}
            sx, sy, angle, rise, opacity = next(iter(frames))
            self.assertTrue(0.9 < sx < 1.1 and 0.9 < sy < 1.1 and abs(angle) <= 10 and 0 < opacity <= 1)
            if face != "sad":
                self.assertGreater(len(frames), 1, face)  # it actually animates
        self.assertLess(still_motion("sad", 0)[4], still_motion("idle", 0)[4])
        for face in ("idle", "alert", "sleep", "sad"):
            self.assertEqual({still_motion(face, tick / 10, tilt=False)[2] for tick in range(40)}, {0.0})
        self.assertGreater(len({still_motion("alert", tick / 10, tilt=False) for tick in range(40)}), 1)

    def test_skin_options(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(buddy.skin_options(folder), {"tilt": True})
            with open(os.path.join(folder, "skin.json"), "w") as file:
                file.write('{"tilt": false}')
            self.assertEqual(buddy.skin_options(folder), {"tilt": False})
            with open(os.path.join(folder, "skin.json"), "w") as file:
                file.write('not json')
            self.assertEqual(buddy.skin_options(folder), {"tilt": True})

    def test_summary(self):
        self.assertEqual(summary([]).title, "No agents running")
        line = summary([agent("1", "idle"), agent("2", "work"), agent("3", "work")])
        self.assertEqual((line.title, line.text), ("3 agents running", "2 working, 1 idle"))


class InboxTests(unittest.TestCase):
    def test_orders_by_priority_and_replaces_per_agent(self):
        inbox = Inbox()
        inbox.push(Notice("done", "a done", agent="1", created=1))
        inbox.push(Notice("wait", "b waits", agent="2", created=2))
        inbox.push(Notice("join", "c joined", agent="3", created=3))
        self.assertEqual([n.agent for n in inbox.items], ["2", "1", "3"])
        inbox.push(Notice("done", "b done", agent="2", created=4))
        self.assertEqual([n.title for n in inbox.items], ["b done", "a done", "c joined"])

    def test_prune_answered_prompts_and_expired_notices(self):
        inbox = Inbox()
        inbox.push(Notice("wait", "waits", agent="1", created=0))
        inbox.push(Notice("done", "done", agent="2", created=0))
        inbox.prune([agent("1", "wait"), agent("2", "idle")], 100)
        self.assertEqual([n.kind for n in inbox.items], ["wait"])  # permission prompts never expire
        inbox.prune([agent("1", "work")], 101)
        self.assertEqual(len(inbox), 0)

    def test_size_limit_and_dismiss(self):
        inbox = Inbox(size=2)
        for i in range(4):
            inbox.push(Notice("info", f"n{i}", created=i))
        self.assertEqual([n.title for n in inbox.items], ["n3", "n2"])
        inbox.dismiss(inbox.current.key)
        self.assertEqual(inbox.current.title, "n2")


class BuddyHelpersTests(unittest.TestCase):
    def test_palette_and_autostart(self):
        self.assertEqual(buddy.shade("#ff8000", 0.5), "#7f4000")
        self.assertEqual(buddy.palette("#ff8700")["F"], "#ff8700")
        entry = buddy.autostart_entry("/usr/bin/python3", "/opt/park/buddy.py")
        self.assertIn('Exec="/usr/bin/python3" "/opt/park/buddy.py"', entry)

    def test_demo_cycle_produces_every_notice_kind(self):
        tracker, kinds = Tracker(), set()
        for index, agents in enumerate(list(buddy.demo_snapshots()) * 2):
            kinds |= {n.kind for n in tracker.update({"agents": agents}, index)}
        self.assertTrue({"wait", "done", "fail"} <= kinds)

    def test_skin_files_prefer_animation_and_skip_missing_faces(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("idle.png", "idle.gif", "work.webp"):
                open(os.path.join(folder, name), "wb").close()
            self.assertTrue(str(buddy.skin_file(folder, "idle")).endswith("idle.gif"))
            self.assertTrue(str(buddy.skin_file(folder, "work")).endswith("work.webp"))
            self.assertIsNone(buddy.skin_file(folder, "sad"))

    def test_live_state_keeps_the_hook_event(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "42.json"), "w") as file:
                json.dump({"kind": "claude", "state": "idle", "event": "StopFailure", "time": time.time()}, file)
            state = buddy.make_state(state_dir=folder)
            self.assertEqual(state.agents.hook_status(42, "claude", False), "idle")
            self.assertEqual(state.agents.status_meta[42]["event"], "StopFailure")


if __name__ == "__main__":
    unittest.main()


class PictureTests(unittest.TestCase):
    def working(self, activity):
        return [dict(agent("1", "work"), context={"activity": activity})]

    def test_each_kind_of_work_has_its_picture(self):
        from buddy_events import pose_keys
        cases = {"Editing buddy.py": "code", "Running tests": "test", "Building project": "test",
                 "Checking changes": "review", "Git operation": "ship", "Delegating work": "ai",
                 "Using a tool": "ai", "Thinking": "think", "Reading a file": "ask",
                 "Searching files": "ask", "Working on request": "ask", "Running a command": "work",
                 "Tool failed": "sad", "": "work"}
        for activity, key in cases.items():
            keys = pose_keys("work", None, self.working(activity), 0, 15)
            self.assertEqual(keys[0], key, activity)
            self.assertEqual(keys[-1], "idle")
        self.assertEqual(pose_keys("work", None, self.working("Running a command"), 0, 23)[:2], ["night", "work"])
        self.assertEqual(pose_keys("work", None, self.working("Editing x"), 0, 23)[0], "code")

    def test_news_beats_activity(self):
        from buddy_events import pose_keys
        agents = self.working("Editing x")
        self.assertEqual(pose_keys("work", Notice("done", "x"), agents, 0, 15)[0], "happy")
        self.assertEqual(pose_keys("idle", Notice("done", "x"), [agent("1", "idle")], 0, 15)[:2], ["celebrate", "happy"])
        self.assertEqual(pose_keys("alert", Notice("wait", "x"), agents, 0, 15)[0], "alert")
        self.assertEqual(pose_keys("work", Notice("fail", "x"), agents, 0, 15)[0], "sad")
        self.assertEqual(pose_keys("work", Notice("quota", "x"), agents, 0, 15)[0], "notify")
        self.assertEqual(pose_keys("idle", Notice("join", "x"), [], 0, 15)[0], "hello")
        self.assertEqual(pose_keys("sleep", None, [], 0, 15), ["sleep", "idle"])

    def test_idle_pictures_take_turns_and_meals(self):
        from buddy_events import pose_keys, IDLE_TURN
        idle = [agent("1", "idle")]
        seen = {pose_keys("idle", None, idle, i * IDLE_TURN, 15)[0] for i in range(4)}
        self.assertEqual(seen, {"idle", "coffee", "relax"})
        self.assertEqual(pose_keys("idle", None, idle, 0, 12)[0], "eat")

    def test_steady_holds_calm_pictures_but_not_urgent_ones(self):
        from buddy_events import Steady
        steady = Steady(hold=3)
        self.assertEqual(steady.choose("code", 0), "code")
        self.assertEqual(steady.choose("think", 1), "code")  # flicker ignored
        self.assertEqual(steady.choose("alert", 1.5), "alert")  # urgent shows at once
        self.assertEqual(steady.choose("think", 2), "alert")
        self.assertEqual(steady.choose("think", 5), "think")

    def test_skin_loads_extra_pictures(self):
        self.assertIn("code", buddy.SKIN_KEYS)
        self.assertIn("celebrate", buddy.SKIN_KEYS)


class QuestionTests(unittest.TestCase):
    def asking(self, key, status, text, updated=None):
        one = agent(key, status)
        one["context"]["question"] = text
        if updated is not None:
            one["context"]["updated_at"] = updated
        return one

    def test_a_question_shows_up_and_goes_once_answered(self):
        tracker, inbox = Tracker(), Inbox()
        tracker.update(snap(agent("1", "work")), 0)
        ask = self.asking("1", "idle", "Deploy to prod now?")
        notices = tracker.update(snap(ask), 1)
        self.assertEqual([(n.kind, n.text) for n in notices], [("ask", "Deploy to prod now?")])
        self.assertIn("asks", notices[0].title)
        inbox.push(notices[0])
        inbox.prune([ask], 2)
        self.assertEqual(len(inbox), 1)  # stays until answered
        tracker.update(snap(agent("1", "work")), 3)
        inbox.prune([agent("1", "work")], 3)
        self.assertEqual(len(inbox), 0)

    def test_question_tool_replaces_the_permission_notice(self):
        tracker = Tracker()
        tracker.update(snap(agent("1", "work")), 0)
        self.assertEqual(tracker.update(snap(agent("1", "wait")), 1)[0].kind, "wait")
        notices = tracker.update(snap(self.asking("1", "wait", "Which DB? (Postgres / SQLite)")), 2)
        self.assertEqual([n.kind for n in notices], ["ask"])
        self.assertEqual(face_for("idle", notices[0]), "alert")

    def test_old_questions_stay_quiet_at_startup(self):
        notices = Tracker().update(snap(self.asking("1", "idle", "Old?", updated=0)), 10_000)
        self.assertEqual(notices, [])
        notices = Tracker().update(snap(self.asking("1", "idle", "New?", updated=9_990)), 10_000)
        self.assertEqual([n.kind for n in notices], ["ask"])


class AwakeTests(unittest.TestCase):
    def test_idle_buddy_sleeps_unless_you_are_at_the_keyboard(self):
        idle = [agent("1", "idle")]
        self.assertEqual(mood(idle, 10, 0, awake=False), "sleep")
        self.assertEqual(mood(idle, 10, 0, awake=True), "idle")
        self.assertEqual(mood([agent("1", "work")], 10, 0, awake=False), "work")
        self.assertEqual(mood([agent("1", "wait")], 10, 0, awake=False), "alert")
        self.assertEqual(mood(idle, 10, 0), "idle")  # not watched: as before
