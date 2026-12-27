"""Does the app still work: it starts, builds, saves, loads and runs a routine, and plays through the real audio code.

Written 2026-12-26 (ecosystem-core docs/proposals/2026-12-26_update_every_project.md, step 3), so that a change carried
into this project by ecosystem-core's updater cannot break it unseen.

Nothing is heard and no window is seen: SDL plays into its "dummy" driver, and the windows are real but stay hidden.
No network and no Cast device: pychromecast and gTTS are stand-ins. Settings, routines and signal files are temporary.
Plain unittest, so it also runs in the app's own venv: python -m unittest discover -s tests
"""

import contextlib
import importlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.request
import wave
from pathlib import Path
from unittest import mock

os.environ["SDL_AUDIODRIVER"] = "dummy"                     # before audio_engine starts the mixer
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import customtkinter as ctk  # noqa: E402

import audio_engine  # noqa: E402
import editors  # noqa: E402
import Orchestrator_main_gui as gui  # noqa: E402

CONNECT = socket.socket.connect


def only_this_computer(sock, address):
    if isinstance(address, tuple) and address[0] != "127.0.0.1":
        raise OSError("a test tried to use the network")
    return CONNECT(sock, address)


class Clock:
    """Stands in for the time module: sleeping only moves the clock. at: {second: what happens then}."""

    def __init__(self):
        self.now, self.at = 1000.0, {}

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        for when in [w for w in self.at if self.now - 1000 >= w]:
            self.at.pop(when)()


class Speaker:
    """Stands in for audio_engine in the window's code: a file 'plays' for 3 seconds. log: what was asked of it."""

    def __init__(self, clock, there=()):
        self.clock, self.there, self.log, self.until = clock, there, [], 0

    def discover_cast_devices(self, force_refresh=False):
        return []

    def get_output_devices(self, saved=None):
        return list(self.there)

    def get_current_device(self):
        return "before"

    def is_device_reachable(self, name):
        return name in self.there

    def get_next_filename(self, item):
        return item["path"], os.path.basename(item["path"])

    def play_audio(self, path, device=None):
        self.log.append(("play", path, device))
        self.until = self.clock.now + 3

    def play_audio_cast(self, path, name, volume_percent=0):
        self.log.append(("cast", path, name, volume_percent))
        self.until = self.clock.now + 3
        return True

    def is_playing(self):
        return self.clock.now < self.until

    is_cast_playing = is_playing

    def stop_audio(self):
        self.until = 0

    stop_cast = stop_audio

    def speak(self, text, device=None, volume=0):
        self.log.append(("say", text, device, volume))

    def switch_output_device(self, name):
        self.log.append(("device", name))

    def reset_to_default_device(self):
        pass

    def run_external_script(self, path):
        self.log.append(("script", path))
        return True


class Quiet(unittest.TestCase):
    """A temporary folder, no network, printed text kept."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.replace(socket.socket, "connect", only_this_computer)
        self.printed = io.StringIO()
        quiet = contextlib.redirect_stdout(self.printed)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def replace(self, where, name, value):
        patch = mock.patch.object(where, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def sound(self, name="a.wav", folder=None):
        path = (folder or self.folder) / name
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(b"\0\0" * 800)
        return str(path)


# ---------------------------------------------------------------- the window

class WindowTests(Quiet):
    """One real, hidden window for all of them; each test starts with an empty routine and its own folder."""

    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, folder, True)
        with mock.patch.object(gui, "__file__", str(folder / "x.py")), mock.patch.object(sys, "argv", ["x.py"]), \
                mock.patch.object(gui, "audio_engine", Speaker(Clock())):
            cls.app = gui.RoutineApp()
            cls.app.withdraw()
        assert (folder / "Routines").is_dir()
        cls.addClassCleanup(cls.app.destroy)

    def setUp(self):
        super().setUp()
        app, self.clock = self.app, Clock()
        self.speaker = Speaker(self.clock, there=("Kitchen", "[Cast] Bedroom"))
        self.replace(gui, "audio_engine", self.speaker)
        self.replace(editors, "audio_engine", self.speaker)
        self.replace(gui, "time", self.clock)
        self.asked = []                                    # every dialog that opened
        self.answers = {}                                  # {dialog: its answer}
        for where in (gui.messagebox, gui.filedialog):
            for name in ("askyesnocancel", "askyesno", "showinfo", "showerror", "showwarning", "askopenfilename", "asksaveasfilename"):
                if hasattr(where, name):
                    self.replace(where, name, lambda *_, _name=name, **__: self.asked.append(_name) or self.answers.get(_name))
        self.replace(ctk, "CTkInputDialog", lambda **_: types.SimpleNamespace(get_input=lambda: self.answers.get("input")))
        app.base_dir, app.routines_dir = str(self.folder), str(self.folder)
        app.settings_file = str(self.folder / "settings.json")
        app.pid_file, app.stop_signal_file = str(self.folder / "orchestrator.pid"), str(self.folder / "orchestrator.stop")
        app.load_settings()
        app.actions, app.has_unsaved_changes, app.current_routine_path = [], False, None
        app.auto_close = app.is_running = app.is_paused = False
        app._audio_editor = None
        app.selected_index.set(-1)
        app.update_display()
        self.said = []
        self.replace(app, "safe_status_update", self.said.append)

    def routine(self, *actions, name="Try.json"):
        path = self.folder / name
        path.write_text(json.dumps([{"type": kind, "data": data, "wait": True} for kind, data in actions]), encoding="utf-8")
        return str(path)

    def run_actions(self, *actions):
        self.app.actions = [gui.Action(kind, data) for kind, data in actions]
        self.app.run_routine()
        self.app.update()
        return [entry for entry in self.speaker.log if entry[0] != "device"]

    def shown(self):
        """Every text in the list of actions."""
        texts, waiting = [], [self.app.list_frame]
        while waiting:
            widget = waiting.pop(0)
            waiting += widget.winfo_children()
            if isinstance(widget, (ctk.CTkLabel, ctk.CTkRadioButton)):
                texts.append(widget.cget("text"))
        return " | ".join(texts)

    def test_every_kind_of_action_is_added_shown_saved_and_loaded(self):
        sound, script, other = self.sound(), str(self.folder / "s.py"), self.routine(name="Other.json")
        self.replace(editors, "AudioSequenceEditor", lambda parent, action: action.data.append({"path": sound, "mode": "Single", "repeat": 2}))
        self.replace(editors, "AnnouncementEditor", lambda parent, action: None)
        self.app.add_action("Audio")
        self.app.add_action("Wait")
        self.answers["input"] = "Good morning"
        self.app.add_action("Announcement")
        self.answers["askopenfilename"] = script
        self.app.add_action("Script")
        self.answers["askopenfilename"] = other
        self.app.add_action("Routine")
        self.assertTrue(self.app.has_unsaved_changes)
        self.app.update_display()
        for text in ("1. PLAY AUDIO FILES", "a.wav (Single) x2", "2. WAIT: 5 Seconds", "3. ANNOUNCE: Good morning", "4. SCRIPT: s.py", "5. ROUTINE: Other"):
            self.assertIn(text, self.shown())

        made = [(a.type, a.data) for a in self.app.actions]
        self.answers["asksaveasfilename"] = str(self.folder / "Mine.json")
        self.app.save_routine()
        self.assertFalse(self.app.has_unsaved_changes)
        self.app.clear_routine()
        self.assertEqual(self.app.actions, [])
        self.answers["askopenfilename"] = str(self.folder / "Mine.json")
        self.app.load_routine()
        self.assertEqual([(a.type, a.data) for a in self.app.actions], made)
        self.assertEqual(self.app.title(), "Routine Orchestrator - Mine")
        self.assertNotIn("showerror", self.asked)

    def test_an_unticked_wait_from_an_older_routine_is_kept_and_not_shown(self):
        path = self.folder / "Old.json"
        path.write_text(json.dumps([{"type": "Wait", "data": 1, "wait": True}, {"type": "Wait", "data": 2, "wait": False}]))
        self.app.load_specific_routine(str(path))

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)
        self.assertEqual([w for w in widgets(self.app.list_frame) if isinstance(w, ctk.CTkCheckBox)], [])
        self.app.save_routine()
        self.assertEqual([item["wait"] for item in json.loads(path.read_text())], [True, False])
        self.assertEqual(self.asked, [])

    def test_a_canceled_dialog_adds_nothing(self):
        for kind in ("Announcement", "Script", "Routine"):
            self.app.add_action(kind)
        self.assertEqual(self.app.actions, [])

    def test_unsaved_work_is_asked_about(self):
        self.app.add_action("Wait")
        self.app.clear_routine()                                        # Cancel
        self.assertEqual((self.asked, len(self.app.actions)), (["askyesnocancel"], 1))
        self.answers["askyesnocancel"] = False                          # No
        self.app.clear_routine()
        self.assertEqual(self.app.actions, [])

    def test_actions_are_moved_and_deleted(self):
        for seconds in (1, 2, 3):
            self.app.add_action("Wait")
            self.app.actions[-1].data = seconds
        self.app.selected_index.set(0)
        self.app.move_action(1)
        self.assertEqual([a.data for a in self.app.actions], [2, 1, 3])
        self.app.remove_action()
        self.assertEqual([a.data for a in self.app.actions], [2, 3])
        self.app.selected_index.set(0)
        self.app.move_action(-1)                                        # already the first
        self.assertEqual([a.data for a in self.app.actions], [2, 3])

    def test_the_recent_list_and_the_settings_are_kept(self):
        for number in range(6):
            self.app.load_specific_routine(self.routine(("Wait", number), name=f"R{number}.json"))
        self.app.load_specific_routine(str(self.folder / "R4.json"))
        self.app.saved_speakers = ["[Cast] Bedroom"]
        self.app.save_settings()
        self.assertEqual(len(json.loads(Path(self.app.settings_file).read_text())["recent_files"]), 5)
        self.app.recent_files = self.app.saved_speakers = None
        self.app.load_settings()
        self.assertEqual([Path(p).stem for p in self.app.recent_files], ["R4", "R5", "R3", "R2", "R1"])
        self.assertEqual(self.app.saved_speakers, ["[Cast] Bedroom"])
        Path(self.app.settings_file).write_text("not json", encoding="utf-8")
        self.app.load_settings()
        self.assertEqual((self.app.recent_files, self.app.last_audio_dir), ([], str(self.folder)))

    def test_a_routine_that_cannot_be_read_is_said_and_changes_nothing(self):
        self.app.add_action("Wait")
        (self.folder / "bad.json").write_text("{", encoding="utf-8")
        self.app.load_specific_routine(str(self.folder / "bad.json"))
        self.app.load_specific_routine(str(self.folder / "gone.json"))
        self.assertEqual((self.asked, len(self.app.actions)), (["showerror", "showwarning"], 1))

    def test_a_routine_made_on_the_other_computer_finds_its_files(self):
        data = [{"type": "Audio", "data": [{"path": "C:/Users/Other/My Drive/a/b.mp3"}]}, {"type": "Script", "data": "C:\\Users\\Other\\My Drive\\s.py"},
                {"type": "Wait", "data": 5}]
        self.app._reanchor_routine_data(data)
        here = os.path.join(os.path.expanduser("~"), "My Drive")
        self.assertEqual((data[0]["data"][0]["path"], data[1]["data"]), (os.path.join(here, "a", "b.mp3"), os.path.join(here, "s.py")))

    def test_a_routine_inside_a_routine_is_found_on_the_other_computer(self):
        data = [{"type": "Routine", "data": "C:/Users/Other/My Drive/Routines/x.json"}]
        self.app._reanchor_routine_data(data)
        self.assertEqual(data[0]["data"], os.path.join(os.path.expanduser("~"), "My Drive", "Routines", "x.json"))

    def test_an_edited_wait_time_is_used(self):
        self.app.actions = [gui.Action("Wait", 5)]
        self.app.selected_index.set(0)
        self.answers["input"] = "12"
        self.app.edit_action()
        self.assertEqual(self.app.actions[0].data, 12)

    def test_an_edited_action_counts_as_unsaved(self):
        for kind, old, new in (("Wait", 5, 12), ("Script", "/a/s.py", "/b/t.py"), ("Routine", "/a/x.json", "/b/y.json")):
            with self.subTest(kind):
                self.app.actions, self.app.has_unsaved_changes = [gui.Action(kind, old)], False
                self.app.selected_index.set(0)
                self.answers = {}
                self.app.edit_action()
                self.assertFalse(self.app.has_unsaved_changes, "a canceled dialog changes nothing")
                self.answers = {"input": str(new), "askopenfilename": new}
                self.app.edit_action()
                self.assertEqual((self.app.actions[0].data, self.app.has_unsaved_changes), (new, True))

    # ------------------------------------------------------------ running

    def test_a_routine_runs_every_action_in_order(self):
        inner = self.routine(("Announcement", {"text": "inside", "device": None, "volume": 0}), name="Inner.json")
        log = self.run_actions(("Audio", [{"path": "a.mp3", "mode": "Single", "repeat": 2, "device": "Kitchen", "gap": 4},
                                          {"path": "b.mp3", "mode": "Single", "repeat": 1, "device": "[Cast] Bedroom", "volume": 30}]),
                               ("Wait", 5), ("Announcement", "old style"), ("Script", "s.py"), ("Routine", inner))
        self.assertEqual(log, [("play", "a.mp3", "Kitchen"), ("play", "a.mp3", "Kitchen"), ("cast", "b.mp3", "Bedroom", 30),
                               ("say", "old style", None, 0), ("script", "s.py"), ("say", "inside", None, 0)])
        self.assertGreaterEqual(self.clock.now - 1000, 3 + 4 + 3 + 4 + 3 + 5)
        self.assertEqual(self.speaker.log[-1], ("device", "before"), "the speaker used before the routine is set again")
        self.assertEqual((self.app.is_running, self.said[-1]), (False, "Ready"))
        self.assertEqual(list(self.folder.glob("orchestrator.*")), [])
        self.assertEqual((self.app.play_btn.cget("state"), self.app.stop_btn.cget("state")), ("normal", "disabled"))

    def test_a_file_plays_no_longer_than_its_limit(self):
        self.speaker.play_audio = lambda path, device=None: setattr(self.speaker, "until", self.clock.now + 600)
        self.run_actions(("Audio", [{"path": "long.mp3", "mode": "Single", "repeat": 1, "duration": 10}]))
        self.assertAlmostEqual(self.clock.now - 1000, 10, delta=1)

    def test_a_speaker_that_is_not_there_is_said_and_replaced(self):
        log = self.run_actions(("Audio", [{"path": "a.mp3", "mode": "Single", "repeat": 1, "device": "Garage"}]))
        self.assertEqual(log, [("say", "Garage is not in range. Defaulting to system speaker.", None, 0), ("play", "a.mp3", None)])

    def test_a_running_routine_can_be_found_by_the_stop_command(self):
        found = []
        self.clock.at = {2: lambda: found.append(Path(self.app.pid_file).read_text())}
        self.run_actions(("Wait", 5))
        self.assertEqual(found, [str(os.getpid())])

    def test_stop_and_the_stop_file_end_the_routine(self):
        for stop in (self.app.stop_routine, lambda: Path(self.app.stop_signal_file).write_text("stop")):
            self.speaker.log.clear()
            self.clock.now, self.clock.at = 1000.0, {2: stop}
            self.assertEqual(self.run_actions(("Wait", 60), ("Announcement", "never")), [])
            self.assertLess(self.clock.now - 1000, 5)
            self.assertEqual(list(self.folder.glob("orchestrator.*")), [])

    def test_skip_goes_on_to_the_next_action(self):
        self.speaker.play_audio = lambda path, device=None: setattr(self.speaker, "until", self.clock.now + 600)
        self.clock.at = {2: self.app.skip_item}
        self.assertEqual(self.run_actions(("Audio", [{"path": "long.mp3", "mode": "Single", "repeat": 1}]), ("Announcement", "next")), [("say", "next", None, 0)])
        self.assertLess(self.clock.now - 1000, 5)

    def test_a_stop_file_left_from_last_time_does_not_stop_this_one(self):
        Path(self.app.stop_signal_file).write_text("stop")
        self.assertEqual(self.run_actions(("Announcement", "hello")), [("say", "hello", None, 0)])

    def test_a_routine_that_contains_itself_ends(self):
        path = str(self.folder / "Loop.json")
        self.routine(("Announcement", "again"), ("Routine", path), name="Loop.json")
        self.assertEqual(len(self.run_actions(("Routine", path))), 10)
        self.assertEqual(self.run_actions(("Routine", str(self.folder / "gone.json")))[10:], [])
        self.assertIn("ERROR: Routine 'gone' not found", self.said)

    # ------------------------------------------------------------ the two editors

    def audio_editor(self, *items):
        action = gui.Action("Audio", list(items))
        self.app.actions = [action]
        editor = editors.AudioSequenceEditor(self.app, action)
        editor.withdraw()
        self.addCleanup(lambda: editor.winfo_exists() and editor.destroy())
        return editor, action

    def test_the_audio_editor_changes_only_when_saved(self):
        editor, action = self.audio_editor({"path": self.sound(), "mode": "Single", "repeat": 1}, {"path": str(self.folder), "mode": "Random", "repeat": 1})
        for entry, value in ((editor.repeat_entries, "3"), (editor.duration_entries, "x"), (editor.volume_entries, "40"), (editor.gap_entries, "7")):
            entry[0].delete(0, "end")
            entry[0].insert(0, value)
        editor.device_vars[0].set("[Cast] Bedroom")
        self.assertEqual((action.data[0]["repeat"], editor.save_btn.cget("state")), (1, "normal"))
        editor.save_changes()
        self.assertEqual({key: action.data[0][key] for key in ("repeat", "duration", "device", "volume", "gap")},
                         {"repeat": 3, "duration": 0, "device": "[Cast] Bedroom", "volume": 40, "gap": 7})
        self.assertIsNone(action.data[1]["device"])
        self.assertEqual((self.app.saved_speakers, self.app.has_unsaved_changes), (["[Cast] Bedroom"], True))
        editor.toggle_mode(1)
        self.assertEqual(action.data[1]["mode"], "Sequential")
        editor.remove_item(0)
        self.assertEqual([item["path"] for item in action.data], [str(self.folder)])

    def test_the_audio_editor_adds_a_file_and_a_folder(self):
        editor, action = self.audio_editor()
        self.answers["askopenfilename"] = self.sound().replace("\\", "/")
        editor.add_file()
        editor.add_folder()
        self.assertEqual([(os.path.basename(item["path"]), item["mode"]) for item in action.data], [("a.wav", "Single"), (self.folder.name, "Random")])

    def test_an_audio_action_left_empty_is_dropped(self):
        editor, _ = self.audio_editor()
        editor.exit_no_save()
        self.assertEqual((self.app.actions, self.app._audio_editor), ([], None))

    def test_the_announcement_editor(self):
        action = gui.Action("Announcement", "old style")
        editor = editors.AnnouncementEditor(self.app, action)
        editor.withdraw()
        editor.text_entry.insert("end", "!")
        editor.volume_entry.insert(0, "x")
        editor.on_closing()
        self.assertEqual(action.data, {"text": "old style!", "device": None, "volume": 0})

    # ------------------------------------------------------------ closing

    def test_closing_asks_first_and_then_cleans_up(self):
        self.app.add_action("Wait")
        with mock.patch.object(self.app, "destroy") as destroy, mock.patch.object(gui.pygame.mixer, "quit"):
            self.app.on_closing()                                       # Cancel
            destroy.assert_not_called()
            self.answers["askyesnocancel"] = False
            Path(self.app.pid_file).write_text("1")
            with self.assertRaises(SystemExit):
                self.app.on_closing()
            destroy.assert_called_once()
        self.assertFalse(Path(self.app.pid_file).exists())


# ---------------------------------------------------------------- the real audio code

class AudioTests(Quiet):

    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.replace(audio_engine, "time", self.clock)
        self.replace(audio_engine, "__file__", str(self.folder / "x.py"))
        self.addCleanup(audio_engine.reset_to_default_device)
        self.addCleanup(audio_engine.stop_audio)                        # lets go of the file, or Windows cannot remove it

    def test_a_folder_plays_in_order_and_remembers_its_place(self):
        for name in ("b.wav", "a.wav", "C.WAV"):
            self.sound(name)
        (self.folder / "notes.txt").write_text("x")
        folder = {"path": str(self.folder), "mode": "Sequential"}
        names = sorted(["b.wav", "a.wav", "C.WAV"])
        self.assertEqual([audio_engine.get_next_filename(folder)[1] for _ in range(4)], names + names[:1])
        self.assertIn(audio_engine.get_next_filename({"path": str(self.folder), "mode": "Random"})[1], names)
        self.assertEqual(audio_engine.get_next_filename({"path": str(self.folder / "b.wav")}), (str(self.folder / "b.wav"), "b.wav"))
        self.assertEqual(audio_engine.get_next_filename(folder)[1], names[(names.index("b.wav") + 1) % 3])

    def test_nothing_to_play_is_said(self):
        self.assertEqual(audio_engine.get_next_filename({"path": str(self.folder)}), (None, "No Files Found"))
        self.assertEqual(audio_engine.get_next_filename({"path": str(self.folder / "gone")}), (None, "Path Not Found"))

    def test_a_sound_plays_and_stops(self):
        audio_engine.play_audio(self.sound())
        self.assertTrue(audio_engine.is_playing(), self.printed.getvalue())
        audio_engine.stop_audio()
        self.assertFalse(audio_engine.is_playing())
        audio_engine.play_audio(str(self.folder / "gone.wav"))
        self.assertIn("Playback Error", self.printed.getvalue())

    def test_an_unknown_speaker_falls_back_to_the_systems(self):
        self.replace(audio_engine.pygame.mixer, "init", self.no_such_device(audio_engine.pygame.mixer.init))
        self.assertFalse(audio_engine.switch_output_device("Garage"))
        self.assertIsNone(audio_engine.get_current_device())
        audio_engine.play_audio(self.sound())
        self.assertTrue(audio_engine.is_playing())

    @staticmethod
    def no_such_device(init):
        def run(**options):
            if options.get("devicename"):
                raise audio_engine.pygame.error("no such device")
            return init(**options)
        return run

    def test_an_announcement_is_made_played_and_removed(self):
        played = []
        sound = self.sound()

        class Voice:
            def __init__(self, text, lang):
                self.text = text

            def save(self, path):
                if self.text == "fails":
                    raise OSError("no network")
                shutil.copy(sound, path)
        self.replace(audio_engine, "gTTS", Voice)
        self.replace(audio_engine, "play_audio", lambda path, device=None: played.append((os.path.basename(path), Path(path).exists(), device)))
        audio_engine.speak("hello", device="Kitchen")
        audio_engine.speak("")
        self.assertEqual(played, [("temp_announcement.mp3", True, "Kitchen")])
        self.assertFalse((self.folder / "temp_announcement.mp3").exists())
        audio_engine.speak("fails")
        self.assertIn("Speech Error: no network", self.printed.getvalue())

    def test_a_script_runs_in_its_own_folder_and_a_failure_is_known(self):
        (self.folder / "good.py").write_text("open('made.txt', 'w').close()")
        (self.folder / "bad.py").write_text("raise SystemExit(3)")
        self.assertTrue(audio_engine.run_external_script(str(self.folder / "good.py")))
        self.assertTrue((self.folder / "made.txt").exists())
        self.assertFalse(audio_engine.run_external_script(str(self.folder / "bad.py")))

    def cast(self, *names):
        """A stand-in pychromecast with these devices. Returns what the devices were asked."""
        asked = []

        def device(name):
            media = types.SimpleNamespace(play_media=lambda url, kind: asked.append((url, kind)), block_until_active=lambda timeout: None,
                                          update_status=lambda: None, stop=lambda: asked.append("stop"), status=types.SimpleNamespace(player_state="PLAYING"))
            return types.SimpleNamespace(friendly_name=name, wait=lambda: None, set_volume=lambda level: asked.append(level), media_controller=media,
                                         disconnect=lambda timeout=None: None)
        module = types.ModuleType("pychromecast")
        devices = [device(name) for name in names]
        module.discovery = types.SimpleNamespace(discover_chromecasts=lambda timeout: (devices, None), stop_discovery=lambda browser: None)
        module.get_listed_chromecasts = lambda friendly_names: ([d for d in devices if d.friendly_name in friendly_names], None)
        patch = mock.patch.dict(sys.modules, {"pychromecast": module})
        patch.start()
        self.addCleanup(patch.stop)
        self.replace(audio_engine, "_cast_cache", None)
        self.replace(audio_engine, "_get_local_ip", lambda: "127.0.0.1")
        real = audio_engine.http.server.HTTPServer                       # this computer only: no question from the firewall
        self.replace(audio_engine.http.server, "HTTPServer", lambda address, handler: real(("127.0.0.1", address[1]), handler))
        self.replace(audio_engine.http.server.SimpleHTTPRequestHandler, "log_message", lambda *_: None)
        return asked

    def test_a_cast_speaker_gets_the_file(self):
        asked = self.cast("Bedroom")
        sound = self.sound("my song.wav")
        self.assertEqual(audio_engine.discover_cast_devices(), ["Bedroom"])
        self.assertIn("[Cast] Bedroom", audio_engine.get_output_devices(["[Cast] Bedroom"]))
        self.assertTrue(audio_engine.is_device_reachable("[Cast] Bedroom"))
        self.assertFalse(audio_engine.is_device_reachable("[Cast] Garage"))
        self.addCleanup(audio_engine.stop_cast)
        self.assertTrue(audio_engine.play_audio_cast(sound, "Bedroom", volume_percent=30), self.printed.getvalue())
        level, (url, kind) = asked
        self.assertEqual((level, kind), (0.3, "audio/wav"))
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=10) as answer:
            self.assertEqual(answer.read(), Path(sound).read_bytes())
        self.assertTrue(audio_engine.is_cast_playing())
        audio_engine.stop_cast()
        self.assertEqual((asked[-1], audio_engine.is_cast_playing()), ("stop", False))
        self.assertFalse(audio_engine.play_audio_cast(sound, "Garage"))


# ---------------------------------------------------------------- the program itself, as its own process

class ProgramTests(Quiet):
    """A copy of the program in a temporary folder, started as a voice command starts it."""

    def setUp(self):
        super().setUp()
        for name in ("Orchestrator_main_gui.py", "audio_engine.py", "editors.py"):
            shutil.copy(ROOT / name, self.folder)
        shutil.copytree(ROOT / "src", self.folder / "src", ignore=shutil.ignore_patterns("__pycache__"))
        (self.folder / "pychromecast.py").write_text("raise ImportError('no Cast devices in a test')")
        (self.folder / "hidden.py").write_text(
            "import runpy, sys, customtkinter\n"
            "customtkinter.CTk.deiconify = lambda self: None\n"
            "sys.argv = sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")

    def start(self, *arguments):
        done = subprocess.run([sys.executable, "hidden.py", "Orchestrator_main_gui.py", *arguments], cwd=self.folder, capture_output=True,
                              text=True, timeout=90, env={**os.environ, "SDL_AUDIODRIVER": "dummy", "PYTHONIOENCODING": "utf-8"})
        return done.returncode, done.stdout + done.stderr

    def test_a_routine_started_by_name_runs_and_the_program_closes(self):
        (self.folder / "Routines").mkdir()
        (self.folder / "s.py").write_text("open('ran.txt', 'w').close()")
        self.sound("a.wav")
        (self.folder / "Routines" / "Morning.json").write_text(json.dumps([
            {"type": "Audio", "data": [{"path": str(self.folder / "a.wav"), "mode": "Single", "repeat": 1}]},
            {"type": "Script", "data": str(self.folder / "s.py")}]))
        code, said = self.start("Morning")
        self.assertEqual(code, 0, said)
        self.assertIn("Auto-closing", said)
        self.assertNotIn("Error", said.replace("Cast discovery error", ""))
        self.assertTrue((self.folder / "ran.txt").exists(), said)
        self.assertEqual((self.folder / ".last_played.txt").read_text(), "a.wav")
        self.assertEqual(list(self.folder.glob("orchestrator.*")), [])

    def test_a_voice_command_that_cannot_run_says_why_and_closes(self):
        (self.folder / "Routines").mkdir()
        (self.folder / "Routines" / "Broken.json").write_text("{")
        (self.folder / "Routines" / "Empty.json").write_text("[]")
        (self.folder / "orchestrator.pid").write_text("1")          # another window is running one
        for name, why in (("Nowhere", "not found"), ("Broken", "could not be read"), ("Empty", "is empty")):
            with self.subTest(name):
                code, said = self.start(name)
                self.assertEqual(code, 1, said)
                self.assertIn(why, said)
                self.assertTrue((self.folder / "orchestrator.pid").exists())

    def test_stop_leaves_the_signal_only_when_one_is_running(self):
        self.assertEqual(self.start("--stop")[0], 0)
        self.assertFalse((self.folder / "orchestrator.stop").exists())
        (self.folder / "orchestrator.pid").write_text("1")
        self.assertIn("Stop signal sent", self.start("--stop")[1])
        self.assertTrue((self.folder / "orchestrator.stop").exists())


class ToolTests(Quiet):

    def test_the_tracker_tool_explains_itself(self):
        tool = importlib.import_module("tools.tracker_sync")
        with mock.patch.object(sys, "argv", ["tracker_sync.py", "--help"]), self.assertRaises(SystemExit) as stopped:
            tool.main()
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn("log-commit", self.printed.getvalue())


if __name__ == "__main__":
    unittest.main()
