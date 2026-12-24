"""Settings, room for a message, install and upgrade."""

import io
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import __version__, cli, layers, presets, safety, store
from cli_support import CliCase, FakeClient
from test_t9_upgrade import UpgradeCase

C, R = "companion", "reflection"
MINE = "My own words, written by hand.\n"


class HandwrittenTextTests(CliCase):
    """Any one text file, or the source record alone, counts as an existing copy."""

    def command(self, argv, text=""):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(argv, io.StringIO(text), out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def files(self, mode):
        folder = self.settings / mode
        return {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}

    def only(self, mode, name):
        """A settings folder that holds nothing but this one file."""
        folder = self.settings / mode
        folder.mkdir(parents=True, exist_ok=True)
        for path in folder.iterdir():
            path.unlink()
        (folder / name).write_text(MINE, encoding="utf-8")

    CASES = ((C, "character.md"), (C, "background.md"), (C, "source.toml"),
             (R, "style.md"), (R, "source.toml"))
    OTHER = {C: "keeper", R: "listen-first"}

    def test_init_keeps_it(self):
        for mode, name in self.CASES:
            with self.subTest(mode=mode, name=name):
                self.write_config()
                self.only(mode, name)
                code, out, err = self.command(["init"], "yes\nyes\n\n1\n\n\n1\nkeeper\nlisten-first\n")
                self.assertEqual(code, 0, err)
                self.assertEqual(self.files(mode), {name: MINE})
                self.assertIn(f"Kept your existing {mode} copy", out)

    def test_preset_command_refuses_without_replace(self):
        for mode, name in self.CASES:
            with self.subTest(mode=mode, name=name):
                self.write_config()
                self.only(mode, name)
                code, _, err = self.command(["preset", mode, self.OTHER[mode]])
                self.assertEqual(code, 1)
                self.assertIn("--replace", err)
                self.assertEqual(self.files(mode), {name: MINE})

    def test_replace_asks_first_and_then_replaces(self):
        self.write_config()
        self.only(C, "character.md")
        argv = ["preset", C, "keeper", "--replace"]
        code, out, _ = self.command(argv, "no\n")
        self.assertEqual(code, 1)
        self.assertIn("Your edits are lost", out)
        self.assertEqual(self.files(C), {"character.md": MINE})
        self.assertEqual(self.command(argv, "yes\n")[0], 0)
        shipped = presets.load_preset(C, "keeper")["files"]
        self.assertEqual({k: v for k, v in self.files(C).items() if k != "source.toml"}, shipped)

    def test_copy_function_refuses_too(self):
        for mode, name in self.CASES:
            with self.subTest(mode=mode, name=name):
                self.only(mode, name)
                with self.assertRaisesRegex(presets.PresetError, "Nothing was changed"):
                    presets.copy_preset(self.home, mode, self.OTHER[mode])
                self.assertEqual(self.files(mode), {name: MINE})

    def test_an_empty_folder_or_an_unrelated_file_is_not_a_copy(self):
        (self.settings / C).mkdir(parents=True)
        (self.settings / C / "todo.txt").write_text(MINE, encoding="utf-8")
        presets.copy_preset(self.home, C, "keeper")
        self.assertEqual(self.files(C)["todo.txt"], MINE)
        self.assertIn("source.toml", self.files(C))


class RoomForAMessageTests(CliCase):
    """A role text that leaves no room for a message is announced at start, not on the first send."""

    def role(self, mode, name, size):
        self.write_config()
        folder = self.settings / mode
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("x" * size, encoding="utf-8")

    def test_start_says_which_mode_has_no_room(self):
        for mode, name in ((C, "character.md"), (R, "style.md")):
            with self.subTest(mode=mode):
                self.role(mode, name, 12000)
                code, out, client, memory = self.run_cli(["/quit"])
                self.assertEqual(code, 0)
                lines = [line for line in out.splitlines() if "no room" in line]
                self.assertEqual(len(lines), 1, out)
                role = len(memory.db.role_text[mode])
                self.assertGreater(role, 12000)
                for part in (f"{mode} mode", str(role), "12000", "1024", f"settings/{mode}/", "/retire"):
                    self.assertIn(part, lines[0])
                self.assertLess(out.index(lines[0]), out.index("companion> "))
                self.assertEqual(client.calls, [])
                (self.settings / mode / name).unlink()

    def test_the_line_is_exactly_one_character(self):
        self.role(C, "character.md", 5000)
        _, _, _, memory = self.run_cli(["/quit"])
        fixed = len(memory.db.role_text[C]) - 5000 + len("Known facts\nAnswer from these facts when asked.")
        fits = 12000 - 1024 - fixed - 1
        for size, warned in ((fits, False), (fits + 1, True)):
            with self.subTest(size=size):
                self.role(C, "character.md", size)
                _, out, client, _ = self.run_cli(["a", "/quit"])
                self.assertEqual("no room" in out, warned, out)
                self.assertEqual(len(client.chats()), 0 if warned else 1)

    def test_facts_count_too(self):
        self.role(C, "character.md", 9000)
        _, out, _, _ = self.run_cli(["/note " + "f" * 2500, "/quit"])
        self.assertNotIn("no room", out)
        _, out, _, _ = self.run_cli(["/quit"])
        self.assertIn("no room", out)

    def test_a_pause_at_start_is_announced_instead(self):
        self.role(C, "character.md", 12000)
        for raises in (True, False):
            with self.subTest(raises=raises):
                def pause(memory):
                    def rewrite():
                        memory._failed = (lambda: None, None)
                        if raises:
                            memory.check_access()
                    memory.rewrite_stale = rewrite

                out = io.StringIO()
                code = cli.main([], io.StringIO("/quit\n"), out, memory_hook=pause,
                                client_factory=lambda _: FakeClient(out))
                self.assertEqual(code, 0)
                self.assertEqual(out.getvalue().count(cli.PAUSED), 1)
                self.assertNotIn("no room", out.getvalue())

    def test_silent_for_a_mode_that_is_not_installed(self):
        self.role(C, "character.md", 12000)
        self.write_config('adult = true\nmodes = ["reflection"]\n')
        _, out, _, _ = self.run_cli(["/quit"])
        self.assertNotIn("no room", out)

    def test_the_refusal_names_things_the_user_can_do(self):
        self.role(C, "character.md", 12000)
        _, out, client, _ = self.run_cli(["hello", "/quit"])
        refusal = next(line for line in out.splitlines() if "Mandatory content" in line)
        for part in ("settings/companion/", "/retire", "type less"):
            self.assertIn(part, refusal)
        self.assertNotIn("increase the budget", refusal)
        self.assertEqual(client.chats(), [])


class CommandNameTests(CliCase):
    """Every hint names a command that works: the launcher when installed, the module otherwise."""

    def program(self, installed):
        root = self.home.parent / f"app folder {installed}" / "v1"
        for name in ("presets", "modes"):
            shutil.copytree(layers.PROGRAM_ROOT / name, root / name)
        if installed:
            (root / layers.RELEASE_MARKER).write_text('version = "v1"\n', encoding="utf-8")
        return root

    def hints(self):
        """What the user sees at each of the five places."""
        def run(argv, text=""):
            out, err = io.StringIO(), io.StringIO()
            cli.main(argv, io.StringIO(text), out, stderr=err)
            return out.getvalue() + err.getvalue()

        shutil.rmtree(self.home, ignore_errors=True)
        seen = {"init": run(["init"], "yes\n" + "\n" * 7)}
        record = self.settings / C / "source.toml"
        record.write_text(re.sub(r"(?m)^version = .*$", "version = 0", record.read_text()))
        seen["notice"] = "\n".join(presets.notices(self.home, [C]))
        seen["preset"] = run(["preset", "nonsense"])
        seen["remove-mode"] = run(["remove-mode"])
        seen["help"] = run(["--help"])
        return seen

    def test_each_place_names_the_command_that_works_here(self):
        module = "python3 -m core.cli"
        for installed in (True, False):
            root = self.program(installed)
            launcher = shlex.quote(str(root.parent / "twoshelf"))
            self.assertTrue(launcher.startswith("'"))
            right, wrong = (launcher, module) if installed else (module, launcher)
            with patch.object(layers, "PROGRAM_ROOT", root):
                for place, text in self.hints().items():
                    with self.subTest(installed=installed, place=place):
                        self.assertIn(right, text)
                        self.assertNotIn(wrong, text)


class WizardTests(CliCase):
    """init: end of input, Ctrl-C and a bad address never save guesses or leave a dead end."""

    LOCAL = ["yes", "", "1", "", "", "1", "keeper", "listen-first"]
    REMOTE = ["yes", "", "2", "https://api.example.test/v1", "remote-model", "sk-test-SECRET",
              "yes", "1", "keeper", "listen-first"]

    def init(self, answers, *, then=None, end="\n"):
        """Answer the questions; after the last one input ends, or `then` is raised."""
        out, err = io.StringIO(), io.StringIO()
        stdin = io.StringIO("\n".join(answers) + (end if answers else ""))
        if then:
            read = stdin.readline

            def readline():
                line = read()
                if not line:
                    raise then
                return line

            stdin.readline = readline
        try:
            code = cli.main(["init"], stdin, out, stderr=err)
        except KeyboardInterrupt:
            self.fail("Ctrl-C was not handled")
        return code, out.getvalue(), err.getvalue()

    def test_stopping_at_any_question_writes_nothing(self):
        for then, expected, words in ((None, 1, "Input ended"), (KeyboardInterrupt, 130, "Stopped")):
            for answers in (self.LOCAL, self.REMOTE):
                for n in range(len(answers)):
                    with self.subTest(then=then, remote=answers is self.REMOTE, answered=n):
                        code, out, err = self.init(answers[:n], then=then)
                        self.assertEqual(code, expected, out + err)
                        self.assertIn(words, err)
                        self.assertIn("Nothing was written.", err)
                        self.assertFalse(self.home.exists())

    def test_stopping_while_replacing_keeps_the_old_settings(self):
        self.write_config('adult = true\nhelp_contact = "keep me"\n')
        path = self.settings / "config.toml"
        before = path.read_bytes()
        for then in (None, KeyboardInterrupt):
            for n in range(len(self.LOCAL) + 1):
                with self.subTest(then=then, answered=n):
                    code, _, err = self.init(["yes", *self.LOCAL][:n], then=then)
                    self.assertNotEqual(code, 0)
                    self.assertIn("Nothing was written.", err)
                    self.assertEqual(path.read_bytes(), before)

    def test_all_answers_are_enough_even_without_a_last_newline(self):
        code, _, err = self.init(self.LOCAL, then=AssertionError("asked too much"), end="")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.settings / "config.toml").exists())

    def test_stopped_while_saving_can_be_run_again(self):
        write = cli._write_private
        for step in (1, 2, 3):  # marker, secrets, config
            with self.subTest(step=step):
                shutil.rmtree(self.home, ignore_errors=True)
                left = [step]

                def stop(path, text):
                    left[0] -= 1
                    if not left[0]:
                        raise KeyboardInterrupt
                    write(path, text)

                with patch.object(cli, "_write_private", stop):
                    code, _, err = self.init(self.REMOTE)
                self.assertEqual(code, 130)
                self.assertIn("Run init again", err)
                self.assertNotIn("Nothing was written", err)
                code, _, err = self.init(self.REMOTE)
                self.assertEqual(code, 0, err)

    def test_a_malformed_remote_address_is_refused_before_the_remote_question(self):
        for url in ("https://[abc", "https://a]b/v1", "http://api.example.test/v1"):
            with self.subTest(url=url):
                code, out, err = self.init([*self.REMOTE[:3], url, *self.REMOTE[4:]])
                self.assertEqual(code, 1)
                self.assertIn("That endpoint is not valid", err)
                self.assertIn("Nothing was written.", err)
                self.assertNotIn("Allow remote?", out)
                self.assertNotIn("SECRET", out + err)
                self.assertFalse(self.home.exists())


REPO = Path(__file__).resolve().parent.parent
LAUNCHER = (REPO / "core" / "launcher.py").read_bytes()
# Kill the installer just before its n-th rename; every step it takes ends in one.
KILLED = """
import os, runpy, signal, sys
left = [int(sys.argv.pop(1))]
def hook(event, args):
    if event == "os.rename":
        left[0] -= 1
        if not left[0]:
            os.kill(os.getpid(), signal.SIGKILL)
sys.addaudithook(hook)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


@unittest.skipUnless(os.name == "posix", "POSIX launcher")
class InstallAgainTests(unittest.TestCase):
    """An install that was cut short is finished by running the installer again."""

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.prefix = self.base / "app"
        self.target = self.prefix / __version__
        self.current, self.launcher = self.prefix / "current", self.prefix / "twoshelf"

    def run_cmd(self, *args):
        env = dict(os.environ, HOME=str(self.base), TWOSHELF_HOME=str(self.base / "unused"))
        return subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=30)

    def install(self, kill=None):
        how = ["-c", KILLED, kill] if kill else []
        return self.run_cmd(sys.executable, "-B", *how, REPO / "tools" / "install.py",
                            "--prefix", self.prefix)

    def other_version(self):
        core = self.prefix / "older" / "core"
        core.mkdir(parents=True)
        (core / "cli.py").write_text("print('older runs')\n", encoding="utf-8")
        (core / "__init__.py").touch()

    def everything(self):
        return {p: p.read_bytes() for p in self.prefix.rglob("*") if p.is_file()}

    def check_works(self):
        done = self.run_cmd(self.launcher, "--help")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(str(self.launcher), done.stdout)

    def test_killed_at_any_step(self):
        for older in (False, True):
            for step in range(1, 9):
                with self.subTest(older=older, step=step):
                    shutil.rmtree(self.prefix, ignore_errors=True)
                    if older:
                        self.other_version()
                        self.current.write_text("older\n", encoding="utf-8")
                        self.launcher.write_bytes(b"# an older launcher\n")
                    first = self.install(kill=step)
                    if first.returncode == 0:
                        break
                    self.assertEqual(first.returncode, -signal.SIGKILL, first.stderr)
                    if self.target.exists():  # never a new version with an old launcher or none
                        self.assertEqual(self.launcher.read_bytes(), LAUNCHER)
                    again = self.install()
                    complete = older and "already exists" in again.stderr
                    self.assertTrue(again.returncode == 0 or complete, again.stderr)
                    self.assertEqual(self.launcher.read_bytes(), LAUNCHER)
                    if older:
                        self.assertEqual(self.current.read_text(), "older\n")
                        self.assertIn("older runs", self.run_cmd(self.launcher).stdout)
                    else:
                        self.check_works()
            self.assertGreater(step, 2)
            self.assertEqual(first.returncode, 0)

    def test_a_missing_file_is_added_and_named(self):
        for missing in ((self.launcher,), (self.current,), (self.launcher, self.current)):
            with self.subTest(missing=[p.name for p in missing]):
                shutil.rmtree(self.prefix, ignore_errors=True)
                self.assertEqual(self.install().returncode, 0)
                before = self.everything()
                for path in missing:
                    path.unlink()
                done = self.install()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.everything(), before)
                line = next(x for x in done.stdout.splitlines() if "Added" in x)
                for path in (self.launcher, self.current):
                    self.assertEqual(str(path) in line, path in missing, line)
                self.assertNotIn("Installed version", done.stdout)
                self.check_works()

    def test_which_version_to_run_is_not_guessed(self):
        self.assertEqual(self.install().returncode, 0)
        self.other_version()
        for gone in ((self.current,), (self.launcher,)):  # the second round lacks both
            for path in gone:
                path.unlink()
            before = self.everything()
            done = self.install()
            self.assertEqual(done.returncode, 1)
            self.assertEqual(self.everything(), before)
            for part in (str(self.current), "older", __version__, "Nothing was changed"):
                self.assertIn(part, done.stderr)
            self.assertEqual("run the installer again" in done.stderr, not self.launcher.exists())

    def test_an_existing_launcher_is_never_replaced_by_a_repeat(self):
        self.assertEqual(self.install().returncode, 0)
        self.launcher.write_bytes(b"# a newer launcher\n")
        for remove_current in (False, True):
            if remove_current:
                self.current.unlink()
            done = self.install()
            self.assertEqual(done.returncode, 0 if remove_current else 1, done.stderr)
            self.assertEqual(self.launcher.read_bytes(), b"# a newer launcher\n")

    def test_a_folder_that_is_not_an_installed_version_is_left_alone(self):
        self.target.mkdir(parents=True)
        (self.target / "mine.txt").write_text(MINE, encoding="utf-8")
        before = self.everything()
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("already exists", done.stderr)
        self.assertEqual(self.everything(), before)


@unittest.skipUnless(os.name == "posix", "POSIX launcher")
class UpgradeMessagesTests(UpgradeCase):
    """After an upgrade stops or finishes, the user is told what happened and what to do."""

    def setUp(self):
        super().setUp()
        self.record = self.home / ".upgrade.json"

    def kill(self, stage):
        done = self.inject(f"""
stage = u.stage
def kill(home, state, name):
    stage(home, state, name)
    if name == {stage!r}:
        os.kill(os.getpid(), signal.SIGKILL)
u.stage = kill
""")
        self.assertEqual(done.returncode, -signal.SIGKILL, done.stderr)
        self.backup, = self.base.glob("user.backup-*")

    def refused(self):
        """The launcher stops, and neither the user directory nor the current version changes."""
        before = self.contents(self.home), self.current.read_text()
        done = self.run_cmd(self.launch)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertNotIn("Errno", done.stderr)
        self.assertEqual((self.contents(self.home), self.current.read_text()), before)
        self.assertTrue(self.record.exists())
        return done.stderr

    def undone(self):
        done = self.run_cmd(self.launch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.check_old()
        return done.stdout

    def test_success_names_versions_command_and_backup(self):
        done = self.run_cmd(sys.executable, "-B", "-m", "core.upgrade")
        self.assertEqual(done.returncode, 0, done.stderr)
        backup, = self.base.glob("user.backup-*")
        last = done.stdout[done.stdout.index("Upgraded"):]
        for part in (f"from old to {__version__}", str(self.launch), str(backup), "delete"):
            self.assertIn(part, last)

    def test_undone_names_version_and_backup(self):
        self.kill("backup_done")
        out = self.undone()
        for part in ("undone", "version old", str(self.backup)):
            self.assertIn(part, out)
        self.assertNotIn("changed: ", out)
        self.assertNotIn("undone", self.run_cmd(self.launch).stdout)

    def test_stopped_before_the_backup_was_complete(self):
        self.kill("started")
        out = self.undone()
        for part in ("changed nothing", "version old", str(self.backup), "delete"):
            self.assertIn(part, out)

    def test_files_replaced_from_the_backup_are_listed(self):
        self.kill("conversion_done")
        (self.settings / "config.toml").write_text("adult = true\nhelp_contact = 'new'\n")
        (self.settings / "secrets.toml").unlink()
        self.live.chmod(0)  # unreadable counts as different and is still put back
        out = self.undone()
        for part in ("changed: settings/config.toml", "missing: settings/secrets.toml",
                     "changed: data.sqlite"):
            self.assertIn(part, out)
        self.assertNotIn("character.md", out)
        self.assertLess(out.index("changed: "), out.index("undone"))

    def test_missing_backup(self):
        self.kill("switched")
        away = self.base / "elsewhere"
        self.backup.rename(away)
        said = self.refused()
        for part in (str(self.backup), "Put it back", str(self.launch), "Nothing was changed"):
            self.assertIn(part, said)
        away.rename(self.backup)
        self.undone()

    def test_damaged_backup(self):
        self.kill("switched")
        config, key = self.backup / "settings/config.toml", self.backup / "settings/secrets.toml"
        saved = config.read_bytes(), key.read_bytes()
        config.write_text("changed")
        key.unlink()
        (self.backup / "stray.txt").touch()
        said = self.refused()
        for part in (str(self.backup), "changed: settings/config.toml",
                     "missing: settings/secrets.toml", "added: stray.txt", "Nothing was changed"):
            self.assertIn(part, said)
        self.assertNotIn("character.md", said)
        config.write_bytes(saved[0])
        key.write_bytes(saved[1])
        (self.backup / "stray.txt").unlink()
        self.undone()

    def test_added_files_are_named_and_the_list_is_cut_short(self):
        self.kill("conversion_done")
        for n in range(24):
            (self.home / f"note{n:02}.txt").touch()
        (self.home / "zz\x1b[2J.txt").touch()
        done = self.run_cmd(self.launch)
        self.assertEqual(done.returncode, 1)
        self.assertIn("added: note00.txt", done.stderr)
        self.assertIn("added: note19.txt", done.stderr)
        self.assertNotIn("note20.txt", done.stderr)
        for part in ("5 more", "Move", str(self.home), str(self.launch)):
            self.assertIn(part, done.stderr)
        for path in self.home.glob("note*.txt"):
            path.unlink()
        done = self.run_cmd(self.launch)
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("\x1b", done.stderr)
        self.assertIn("zz", done.stderr)
        next(self.home.glob("zz*")).unlink()
        self.undone()

    def test_a_link_is_named(self):
        (self.home / "link").symlink_to(self.base)
        done = self.run_cmd(sys.executable, "-B", "-m", "core.upgrade")
        self.assertEqual(done.returncode, 1)
        self.assertIn(str(self.home / "link"), done.stderr)
        (self.home / "link").unlink()
        self.check_old()

    def test_upgrade_that_fails_reports_both_the_reason_and_the_way_back(self):
        done = self.inject("""
def fail(path):
    raise RuntimeError('conversion fault')
u.convert = fail
""")
        self.assertIn("conversion fault", done.stderr)
        self.assertIn("undone", done.stdout)
        self.check_old()

    def test_upgrade_that_fails_and_cannot_be_undone_still_gives_the_reason(self):
        done = self.inject("""
def fail(path):
    (home / 'stray.txt').touch()
    raise RuntimeError('conversion fault')
u.convert = fail
""")
        said = done.stderr[done.stderr.rindex("RuntimeError: "):]  # the message, not the traceback
        self.assertLess(said.index("conversion fault"), said.index("added: stray.txt"))
        self.assertTrue(self.record.exists())
        self.assertIn(str(self.launch), self.run_cmd(
            sys.executable, "-B", "-m", "core.upgrade").stderr)
        (self.home / "stray.txt").unlink()
        self.undone()


if __name__ == "__main__":
    unittest.main()


class InstallPlaceTests(unittest.TestCase):
    def test_refuses_its_own_source_folder_without_git(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        source = base / "Twoshelf-main"  # like a downloaded archive: no .git anywhere
        for name in ("core", "modes", "presets", "tools"):
            shutil.copytree(REPO / name, source / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        before = sorted(source.rglob("*"))
        env = dict(os.environ, HOME=str(base), TWOSHELF_HOME=str(base / "unused"))

        def install(prefix):
            return subprocess.run([sys.executable, "-B", str(source / "tools" / "install.py"),
                                   "--prefix", str(prefix)],
                                  env=env, capture_output=True, text=True, timeout=30)

        for prefix in (source, source / "app", source / "tools" / "deep" / "app"):
            with self.subTest(prefix=prefix):
                done = install(prefix)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("source folder", done.stderr)
                self.assertIn("Nothing was installed.", done.stderr)
                self.assertEqual(sorted(source.rglob("*")), before)
        # A neighbour whose name merely starts the same is fine.
        done = install(base / "Twoshelf-main-app")
        self.assertEqual(done.returncode, 0, done.stderr)


class StartProblemTests(CliCase):
    """Every way a start can fail is one plain line, never a traceback."""

    def start(self, argv=()):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), io.StringIO(""), out, stderr=err,
                        client_factory=lambda config: FakeClient(out))
        return code, out.getvalue(), err.getvalue()

    def refused(self, argv=()):
        code, _, err = self.start(argv)
        self.assertEqual(code, 1, err)
        self.assertEqual(err.count("\n"), 1, err)
        return err

    def test_not_set_up_names_the_command(self):
        for argv in ((), ("preset", "diff", C), ("remove-mode", C)):
            with self.subTest(argv=argv):
                err = self.refused(argv)
                self.assertIn("not set up", err)
                self.assertIn(f"{layers.command()} init", err)
                self.assertNotIn("Errno", err)
                self.assertFalse(self.home.exists())
        # Settings that exist but cannot be read are a different problem.
        self.write_config("adult = tru")
        err = self.refused()
        self.assertIn("Cannot read", err)
        self.assertNotIn("not set up", err)

    def test_crisis_terms_need_more_than_punctuation(self):
        for value in ("...", " ! ", "", "  "):
            for key in ("add_crisis_terms", "add_stop_words"):
                with self.subTest(key=key, value=value):
                    self.write_config(f'adult = true\n{key} = ["fine", "{value}"]\n')
                    err = self.refused()
                    self.assertIn(key, err)
                    self.assertIn("punctuation", err)
        # A usable term is kept as written, punctuation included.
        self.write_config('adult = true\nadd_crisis_terms = [" Red-Flag! "]\n')
        self.assertEqual(store.checked_home(), self.home.resolve())
        settings = store._startup_full()[1]
        self.assertEqual(settings.extra_crisis_terms, ("red-flag!",))
        self.assertEqual(safety.matches("my RED-FLAG! moment", settings), safety.Hit.CRISIS)
        self.assertIsNone(safety.matches("my red flag moment", settings))

    def make_store(self):
        self.write_config()
        self.assertEqual(self.start()[0], 0)
        return self.home / "data.sqlite"

    def test_damaged_database_is_left_as_it_is(self):
        path = self.make_store()
        good = path.read_bytes()
        page = 4096
        for name, data in (("not a database", b"not a database at all\n" * 400),
                           ("cut short", good[:page + 100]),
                           ("page overwritten", good[:100] + b"\xff" * (page - 100) + good[page:])):
            with self.subTest(name):
                path.write_bytes(data)
                err = self.refused()
                self.assertIn(str(path.resolve()), err)
                self.assertIn("damaged", err)
                self.assertIn("did not change it", err)
                self.assertNotIn("delete", err.lower())
                self.assertEqual(path.read_bytes(), data)
        path.write_bytes(good)
        self.assertEqual(self.start()[0], 0)

    def test_database_held_by_another_program(self):
        path = self.make_store()
        before = path.read_bytes()
        connect = sqlite3.connect
        holder = connect(path, isolation_level=None)
        self.addCleanup(holder.close)
        holder.execute("BEGIN EXCLUSIVE")
        with patch.object(store.sqlite3, "connect",
                          lambda *args, **kw: connect(*args, **kw, timeout=0.05)):
            for argv, text in ((), ""), (("remove-mode", C), "yes\n"):
                with self.subTest(argv=argv):
                    out, err = io.StringIO(), io.StringIO()
                    code = cli.main(list(argv), io.StringIO(text), out, stderr=err)
                    self.assertEqual(code, 1)
                    self.assertIn("in use by another program", err.getvalue())
                    self.assertNotIn("damaged", err.getvalue())
                    self.assertEqual(err.getvalue().count("\n"), 1)
        holder.execute("ROLLBACK")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.start()[0], 0)

    def test_files_that_cannot_be_opened(self):
        path = self.make_store()
        for name in ("data.sqlite", ".writer.lock"):
            with self.subTest(name):
                target = self.home / name
                target.unlink()
                target.mkdir()
                err = self.refused()
                self.assertIn(str(target.resolve()), err)
                self.assertNotIn("damaged", err)
                target.rmdir()
        self.assertEqual(self.start()[0], 0)
        self.assertTrue(path.is_file())

    def test_ctrl_c_at_a_question_or_while_opening(self):
        self.write_config()
        cli.main(["preset", C, "keeper"], io.StringIO(), io.StringIO())
        files = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

        class Stop(io.StringIO):
            def readline(self, *args):
                raise KeyboardInterrupt

        def stop(*args, **kw):
            raise KeyboardInterrupt

        for argv in (["preset", C, "keeper", "--replace"], ["remove-mode", C], []):
            with self.subTest(argv=argv), patch.object(cli, "open_store", stop):
                out, err = io.StringIO(), io.StringIO()
                try:
                    code = cli.main(argv, Stop(), out, stderr=err)
                except KeyboardInterrupt:
                    self.fail("Ctrl-C was not handled")
                self.assertEqual(code, 130)
                self.assertTrue((out.getvalue() + err.getvalue()).endswith("\n"))
                self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()},
                                 files)


class OldPythonTests(unittest.TestCase):
    """Python 3.9 and 3.10 lack modules this program imports: say so instead of a traceback."""

    COMMANDS = (("-m", "core.cli"), ("-m", "core.upgrade"), ("tools/install.py",))

    def check(self, *python):
        home = self.enterContext(tempfile.TemporaryDirectory())
        env = dict(os.environ, HOME=home, TWOSHELF_HOME=os.path.join(home, "data"))
        for command in self.COMMANDS:
            with self.subTest(command=command):
                done = subprocess.run([*python, *command], cwd=REPO, env=env, capture_output=True,
                                      text=True, timeout=30)
                self.assertEqual(os.listdir(home), [])
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertRegex(done.stderr, r"\ATwoshelf needs Python 3\.11 or newer\. "
                                              r"This is Python 3\.(9|10)\b.*\n\Z")

    def test_reported_version(self):
        fake = ("import runpy, sys; sys.version_info = (3, 10, 4, 'final', 0); "
                "args = sys.argv[1:]; module = args[0] == '-m'; sys.argv = args[module:]; "
                "sys.path.insert(0, ''); "
                "(runpy.run_module if module else runpy.run_path)(args[module], run_name='__main__')")
        self.check(sys.executable, "-B", "-c", fake)

    def test_a_real_old_python(self):
        for path in ("/usr/bin/python3", shutil.which("python3.10"), shutil.which("python3.9")):
            if path and Path(path).exists():
                found = subprocess.run([path, "-c", "import sys; print(*sys.version_info[:2])"],
                                       capture_output=True, text=True).stdout.split()
                if found in (["3", "9"], ["3", "10"]):
                    self.check(path, "-B")
                    return
        self.skipTest("no Python 3.9 or 3.10 here")


class WordingTests(CliCase):
    def test_help_says_what_stops_and_what_is_never_sent(self):
        for word in sorted(safety.STOP_WORDS):
            self.assertIn(f'"{word}"', cli.HELP)
        self.assertIn("help card", cli.HELP)
        self.assertIn("not sent to the model", cli.HELP)

    def test_wizard_names_the_help_card_and_where_the_key_goes(self):
        out = io.StringIO()
        cli.main(["init"], io.StringIO("\n".join(WizardTests.REMOTE) + "\n"), out)
        self.assertIn("help card", out.getvalue())
        self.assertNotIn("crisis card", out.getvalue())
        self.assertNotIn("only in secrets.toml", out.getvalue())
        self.assertIn("backup", out.getvalue())

    def test_a_development_copy_is_not_called_a_checkout(self):
        self.write_config()
        (self.home / "instance.toml").write_text('kind = "production"\n', encoding="utf-8")
        with self.assertRaises(layers.LayerError) as caught:
            layers.check(self.home)
        self.assertIn("development copy", str(caught.exception))
        self.assertNotIn("Git", str(caught.exception))
