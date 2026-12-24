"""T11: development code, an installed copy and the user data directory stay apart."""

from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import cli, layers

REPO = Path(__file__).resolve().parent.parent
INSTALLER = REPO / "tools" / "install.py"
NESTED = "TWOSHELF_NESTED_SUITE"
ANSWERS = "yes\n\n1\n\n\n1\nkeeper\nlisten-first\n"  # 18+, no contact, local model, both modes


def snapshot(root, skip=()):
    """Every directory, file, mode and content hash under root (minus skipped names)."""
    root = Path(root)
    result = {}
    for path in sorted(root.rglob("*")):
        if any(part in skip for part in path.relative_to(root).parts):
            continue
        key = str(path.relative_to(root))
        if path.is_dir():
            result[key] = "dir"
        else:
            result[key] = (path.stat().st_mode, sha256(path.read_bytes()).hexdigest())
    return result


def make_dir(home, kind, *, marker=True):
    home = Path(home)
    (home / "settings").mkdir(parents=True)
    (home / "settings" / "config.toml").write_text("adult = true\n", encoding="utf-8")
    if marker:
        (home / "instance.toml").write_text(f'kind = "{kind}"\n', encoding="utf-8")
    return home


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def install(self, prefix=None):
        prefix = prefix or self.tmp / "app"
        result = subprocess.run(
            [sys.executable, "-B", str(INSTALLER), "--prefix", str(prefix)],
            env=dict(os.environ, HOME=str(self.tmp), TWOSHELF_HOME=str(self.tmp / "unused")),
            capture_output=True, text=True)
        return result, prefix

    def installed_root(self):
        result, prefix = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        return prefix / (prefix / "current").read_text().strip()

    def run_program(self, root, home, args=(), stdin=""):
        return subprocess.run(
            [sys.executable, "-B", "-m", "core.cli", *args], cwd=root, input=stdin,
            env=dict(os.environ, HOME=str(self.tmp), TWOSHELF_HOME=str(home)),
            capture_output=True, text=True)


class StartupCheckTests(Base):
    def test_development_copy_refuses_a_production_directory_and_changes_nothing(self):
        home = make_dir(self.tmp / "prod", "production")
        before = snapshot(home)
        for how in ("process", "in-process"):
            with self.subTest(how=how):
                if how == "process":
                    result = self.run_program(REPO, home, stdin="hello\n")
                    code, text = result.returncode, result.stderr
                else:
                    out = io.StringIO()
                    with patch.dict(os.environ, TWOSHELF_HOME=str(home)):
                        code = cli.main([], io.StringIO("hello\n"), out)
                    text = out.getvalue()
                self.assertNotEqual(code, 0)
                self.assertIn("development copy", text)
                self.assertIn("production directory", text)
                self.assertEqual(snapshot(home), before)  # no database, no lock file

    def test_init_by_a_development_copy_refuses_a_production_directory(self):
        home = make_dir(self.tmp / "prod", "production")
        before = snapshot(home)
        result = self.run_program(REPO, home, ["init"], ANSWERS)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production", result.stderr)
        self.assertEqual(snapshot(home), before)

    def test_unmarked_directory_with_content_is_refused_by_both(self):
        home = make_dir(self.tmp / "old", "test", marker=False)
        before = snapshot(home)
        for root in (REPO, self.installed_root()):
            for args, stdin in (([], "hello\n"), (["init"], ANSWERS)):
                with self.subTest(root=root.name, args=args):
                    result = self.run_program(root, home, args, stdin)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("no instance.toml", result.stderr)
                    self.assertEqual(snapshot(home), before)

    def test_marker_must_be_exactly_a_known_kind(self):
        for text in ('kind = "prod"\n', 'kind = "test"\nextra = 1\n', "", "kind =", "kind = 1\n"):
            with self.subTest(text=text):
                home = make_dir(self.tmp / f"d{abs(hash(text))}", "test", marker=False)
                (home / "instance.toml").write_text(text, encoding="utf-8")
                before = snapshot(home)
                result = self.run_program(REPO, home, stdin="")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("instance.toml", result.stderr)
                self.assertEqual(snapshot(home), before)

    def test_installed_copy_opens_a_production_directory(self):
        root = self.installed_root()
        home = make_dir(self.tmp / "prod", "production")
        result = self.run_program(root, home, stdin="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("You are talking to an AI", result.stdout)

    def test_launcher_runs_the_current_version(self):
        result, prefix = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        home = make_dir(self.tmp / "prod", "production")
        run = subprocess.run([str(prefix / "twoshelf")], input="", capture_output=True, text=True,
                             env=dict(os.environ, HOME=str(self.tmp), TWOSHELF_HOME=str(home)))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("You are talking to an AI", run.stdout)

    def test_installed_copy_refuses_a_test_directory(self):
        root = self.installed_root()
        home = make_dir(self.tmp / "test", "test")
        before = snapshot(home)
        result = self.run_program(root, home, stdin="hello\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installed copy", result.stderr)
        self.assertIn("test directory", result.stderr)
        self.assertEqual(snapshot(home), before)

    def test_development_copy_opens_a_test_directory(self):
        home = make_dir(self.tmp / "test", "test")
        result = self.run_program(REPO, home, stdin="")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_full_matrix(self):
        installed = self.installed_root()
        directories = {
            "production": make_dir(self.tmp / "p", "production"),
            "test": make_dir(self.tmp / "t", "test"),
            "unmarked": make_dir(self.tmp / "u", "test", marker=False),
            "new": self.tmp / "n",
        }
        expect = {
            ("installed", "production"): True, ("installed", "test"): False,
            ("installed", "unmarked"): False, ("installed", "new"): True,
            ("development", "production"): False, ("development", "test"): True,
            ("development", "unmarked"): False, ("development", "new"): True,
        }
        for (program, state), starts in expect.items():
            with self.subTest(program=program, state=state):
                root = installed if program == "installed" else REPO
                self.assertEqual(layers.program_kind(root), program)
                try:
                    layers.check(directories[state], root=root)
                    result = True
                except layers.LayerError:
                    result = False
                self.assertEqual(result, starts)
        self.assertFalse(directories["new"].exists())


class ReleaseMarkerTests(Base):
    def test_a_release_marker_inside_a_git_work_tree_does_not_make_an_installed_copy(self):
        root = self.installed_root()
        moved = self.tmp / "checkout" / "app"
        shutil.copytree(root, moved)
        (self.tmp / "checkout" / ".git").mkdir()
        self.assertEqual(layers.program_kind(root), "installed")
        self.assertEqual(layers.program_kind(moved), "development")
        prod = make_dir(self.tmp / "prod", "production")
        before = snapshot(prod)
        result = self.run_program(moved, prod, stdin="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("development copy", result.stderr)
        self.assertEqual(snapshot(prod), before)

    def test_a_git_file_counts_as_a_work_tree_too(self):
        root = self.installed_root()
        (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self.assertEqual(layers.program_kind(root), "development")

    def test_the_repository_is_a_development_copy_and_has_no_marker(self):
        self.assertEqual(layers.program_kind(REPO), "development")
        self.assertFalse((REPO / layers.RELEASE_MARKER).exists())
        self.assertIn("/release.toml", (REPO / ".gitignore").read_text().split())

    def test_unreadable_or_incomplete_marker_is_development(self):
        root = self.installed_root()
        for text in ("", "version =", "version = 1\n", 'other = "x"\n'):
            with self.subTest(text=text):
                (root / layers.RELEASE_MARKER).write_text(text, encoding="utf-8")
                self.assertEqual(layers.program_kind(root), "development")


class InitMarkerTests(Base):
    def test_development_init_writes_test_and_says_so(self):
        home = self.tmp / "dev"
        result = self.run_program(REPO, home, ["init"], ANSWERS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((home / "instance.toml").read_text(), 'kind = "test"\n')
        lines = [l for l in result.stdout.splitlines() if "test directory" in l]
        self.assertEqual(len(lines), 1)
        self.assertIn("development copy", lines[0])
        self.assertIn("installed copy will refuse", lines[0])

    def test_installed_init_writes_production(self):
        root = self.installed_root()
        home = self.tmp / "real"
        result = self.run_program(root, home, ["init"], ANSWERS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((home / "instance.toml").read_text(), 'kind = "production"\n')
        self.assertNotIn("test directory", result.stdout)
        self.assertEqual(self.run_program(root, home, stdin="").returncode, 0)

    def test_a_directory_made_by_a_development_init_is_refused_by_an_installed_copy(self):
        home = self.tmp / "dev"
        self.assertEqual(self.run_program(REPO, home, ["init"], ANSWERS).returncode, 0)
        before = snapshot(home)
        result = self.run_program(self.installed_root(), home, stdin="hello\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(snapshot(home), before)


class InstallerTests(Base):
    def test_refuses_a_prefix_inside_a_git_work_tree(self):
        (self.tmp / "checkout").mkdir()
        (self.tmp / "checkout" / ".git").mkdir()
        for prefix in (self.tmp / "checkout", self.tmp / "checkout" / "deep" / "app"):
            with self.subTest(prefix=prefix):
                result, _ = self.install(prefix)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Git work tree", result.stderr)
                self.assertFalse((prefix / "current").exists())
        self.assertFalse((self.tmp / "checkout" / "deep").exists())

    def test_refuses_a_prefix_inside_the_repository_itself(self):
        result, _ = self.install(REPO / "tools" / "unwanted-prefix")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((REPO / "tools" / "unwanted-prefix").exists())

    def test_refuses_a_prefix_inside_the_user_data_directory(self):
        data = self.tmp / "data"
        data.mkdir()
        for prefix in (data, data / "app"):
            with self.subTest(prefix=prefix):
                result = subprocess.run(
                    [sys.executable, "-B", str(INSTALLER), "--prefix", str(prefix)],
                    env=dict(os.environ, HOME=str(self.tmp), TWOSHELF_HOME=str(data)),
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("separate", result.stderr)
        self.assertEqual(list(data.iterdir()), [])

    def test_default_prefix_is_outside_the_repo_and_the_user_directory(self):
        sys.path.insert(0, str(REPO / "tools"))
        self.addCleanup(sys.path.remove, str(REPO / "tools"))
        import install
        default = Path(install.DEFAULT_PREFIX).expanduser()
        self.assertFalse(default.is_relative_to(REPO))
        self.assertIsNone(install.check_prefix(self.tmp / "ok"))
        with patch.dict(os.environ, TWOSHELF_HOME="~/.local/share/Twoshelf"):
            self.assertIsNone(install.check_prefix(default.resolve()))

    def test_copies_runtime_files_only_and_writes_marker_and_launcher(self):
        result, prefix = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        version = (prefix / "current").read_text().strip()
        target = prefix / version
        self.assertEqual(sorted(p.name for p in target.iterdir()),
                         ["core", "modes", "presets", "release.toml"])
        self.assertTrue((prefix / "twoshelf").stat().st_mode & 0o100)
        names = {p.name for p in target.rglob("*")}
        self.assertNotIn("tests", names)
        self.assertNotIn(".git", names)
        self.assertNotIn("__pycache__", names)

    def test_does_not_overwrite_an_installed_version(self):
        _, prefix = self.install()
        marker = prefix / (prefix / "current").read_text().strip() / layers.RELEASE_MARKER
        marker.write_text('version = "kept"\n', encoding="utf-8")
        result, _ = self.install(prefix)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), 'version = "kept"\n')


class WholeSuiteLeavesRealDataAlone(Base):
    @unittest.skipIf(os.environ.get(NESTED), "already inside the nested run")
    def test_full_suite_with_a_production_directory_at_the_default_location(self):
        fake_home = self.tmp / "fakehome"
        production = make_dir(fake_home / ".local" / "share" / "Twoshelf", "production")
        (production / "data.sqlite").write_bytes(b"not a real database")
        nested_tmp = self.tmp / "nested_tmp"
        nested_tmp.mkdir()
        before_home = snapshot(fake_home)
        before_repo = snapshot(REPO, skip=(".git", "__pycache__"))
        env = {k: v for k, v in os.environ.items()
               if k not in ("TWOSHELF_HOME", "TWOSHELF_LIVE")}
        env.update(HOME=str(fake_home), TMPDIR=str(nested_tmp), PYTHONDONTWRITEBYTECODE="1",
                   **{NESTED: "1"})
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
            cwd=REPO, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertEqual(snapshot(fake_home), before_home)
        self.assertEqual(snapshot(REPO, skip=(".git", "__pycache__")), before_repo)
        self.assertEqual(list(nested_tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
