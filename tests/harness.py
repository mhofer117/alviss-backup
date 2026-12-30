"""Runs the real command line on temporary directories and checks after each backup that no data is at risk."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

STATE = ".alviss-state-target.json"
ID = ".alviss-target-id"
ARCHIVE = ".alviss-archive"

_FAILING_CLI = Path(__file__).with_name("failing_cli.py")


@dataclass(frozen=True)
class Entry:
    """What is stored on disk at a path."""

    kind: str  # file, dir, link or other
    content: bytes | None  # link target for links, None if not readable
    mode: int
    mtime: float

    def same_as(self, other: Optional["Entry"]) -> bool:
        if other is None or (self.kind, self.content) != (other.kind, other.content):
            return False
        if self.kind == "link":
            return True  # not all systems can set times and permissions of links
        return abs(self.mtime - other.mtime) < 1e-5 and (os.name != "posix" or self.mode == other.mode)


Snapshot = dict[str, Entry]


def snapshot(root: Path) -> Snapshot:
    """Everything below root by relative path with /, the root itself is not included."""
    entries: Snapshot = {}

    def add(directory: str, prefix: str):
        with os.scandir(directory) as scan:
            for item in scan:
                info = os.lstat(item.path)  # the one of the item may be outdated on windows
                path = prefix + item.name
                kind, content = "other", None
                try:
                    if item.is_symlink():
                        kind, content = "link", os.fsencode(os.readlink(item.path))
                    elif item.is_dir(follow_symlinks=False):
                        kind = "dir"
                        add(item.path, path + "/")
                    elif item.is_file(follow_symlinks=False):
                        kind, content = "file", Path(item.path).read_bytes()
                except PermissionError:
                    pass  # some tests take the permissions away, the rest of the entry is still compared
                entries[path] = Entry(kind, content, stat.S_IMODE(info.st_mode), info.st_mtime)

    add(str(root), "")
    return entries


def files(entries: Snapshot) -> Snapshot:
    return {path: entry for path, entry in entries.items() if entry.kind in ("file", "link")}


def in_archive(path: str) -> bool:
    return path == ARCHIVE or path.startswith(ARCHIVE + "/")


def is_unfinished(path: str) -> bool:
    """Whether a file was still being written when alviss was killed, its content is worthless."""
    return path.rpartition("/")[2].startswith(".alviss-copy-") or path == f"{STATE}.alviss-tmp"


def live(entries: Snapshot) -> Snapshot:
    """The files of a target without the archive and the files alviss needs itself."""
    return {path: entry for path, entry in files(entries).items() if path not in (STATE, ID) and not in_archive(path)}


@dataclass
class Result:
    code: int
    output: str  # whitespace is normalized, because long lines are wrapped


class Sandbox:
    def __init__(self, root: Path):
        self.root = root
        self.source = root / "source"
        self.source.mkdir()
        (root / "state").mkdir()
        self.state_file = root / "state" / "state.json"
        self.targets: dict[str, Path] = {}
        self._parked = root / "parked"
        self._parked.mkdir()
        self._saved = root / "saved"
        self._clock = 0

    # --- source

    def write(self, path: str, content: str | bytes, mtime: float | None = None) -> float:
        """Writes a source file. Each one gets another time, not a full second as on file systems with coarse times."""
        self._clock += 10
        mtime = 1_600_000_000.123456 + self._clock if mtime is None else mtime
        file = self.source / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content.encode() if isinstance(content, str) else content)
        os.utime(file, (mtime, mtime))
        return mtime

    def populate(self, count: int = 10):
        """Unrelated files, so that a test may remove some others without triggering the removal guard."""
        for index in range(count):
            self.write(f"keep/{index}", f"{index}" * 1000)

    def rename(self, old: str, new: str):
        (self.source / new).parent.mkdir(parents=True, exist_ok=True)
        os.rename(self.source / old, self.source / new)

    def delete(self, *paths: str):
        for path in paths:
            (self.source / path).unlink()

    # --- targets

    def new_directory(self, name: str) -> Path:
        path = self.root / "targets" / name
        path.mkdir(parents=True)
        return path

    def init(self, *names: str, size: str | int = ""):
        """Answers the assistant to add empty targets, by default with all of the available space."""
        for name in names:
            path = self.new_directory(name)
            menu = ["1"] if self.targets else []
            self.assistant(*menu, name, path, size, "4")
            self.targets[name] = path

    def assistant(self, *answers) -> Result:
        text = "".join(f"{answer}\n" for answer in answers)
        result = self.run("init", self.state_file, "--root", self.source, answers=text)
        assert result.code == 0, result.output
        return result

    def unmount(self, name: str):
        """Leaves an empty mount point behind."""
        os.rename(self.targets[name], self._parked / name)
        self.targets[name].mkdir()

    def mount(self, name: str):
        self.targets[name].rmdir()  # fails if something was written to the mount point
        os.rename(self._parked / name, self.targets[name])

    def is_online(self, name: str) -> bool:
        return (self.targets[name] / STATE).exists()

    def on_target(self, name: str) -> Snapshot:
        return snapshot(self.targets[name])

    def backed_up(self, name: str) -> list[str]:
        return sorted(live(self.on_target(name)))

    def archived(self, name: str) -> dict[str, bytes | None]:
        """Content of the archive, by path below .alviss-archive."""
        return {
            path[len(ARCHIVE) + 1 :]: entry.content
            for path, entry in files(self.on_target(name)).items()
            if in_archive(path)
        }

    # --- commands

    def run(self, *args, answers: str = "", failing: tuple = ()) -> Result:
        """failing are the first arguments of failing_cli.py."""
        command = [_FAILING_CLI, *failing, self.root] if failing else ["-m", "alviss_backup"]
        process = subprocess.run(
            [sys.executable, *map(str, [*command, *args])],
            input=answers,
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1", "COLUMNS": "1000", "TERM": "dumb", "NO_COLOR": "1"},
            timeout=60,
            check=False,
        )
        return Result(process.returncode, " ".join((process.stdout + process.stderr).split()))

    def writes(self, *args) -> list[str]:
        """Runs a command and returns its write operations, in the order counted by failing_cli.py."""
        record = self.root / "writes"
        result = self.run(*args, failing=("record", record))
        assert result.code == 0, result.output
        writes = record.read_text(encoding="utf-8").splitlines()
        record.unlink()
        return writes

    def backup(self, *args, expect: int = 0, repeat: bool = True) -> Result:
        """Runs a backup which is not refused, and all safety checks. Exit code 1 means some files could not be stored."""
        source = snapshot(self.source)
        before = {name: self.on_target(name) for name in self.targets}
        result = self.run("backup", self.state_file, *args)
        assert result.code == expect, result.output
        after = {name: self.on_target(name) for name in self.targets}

        assert snapshot(self.source) == source, "the source was modified"
        for name in self.targets:
            if not self.is_online(name):
                assert after[name] == before[name], f"written to {name}, which is offline"
        self._check_leftovers(after)
        excludes = [re.compile(args[index + 1]) for index, arg in enumerate(args) if arg == "--exclude"]
        self._check_backed_up(source, after, excludes, is_complete=expect == 0)
        if "--archive" in args and "--archive-exclude" not in args:
            for name in self.targets:
                old = {entry.content for path, entry in live(before[name]).items() if not is_unfinished(path)}
                lost = old - {entry.content for entry in files(after[name]).values()}
                assert not lost, f"neither kept nor archived on {name}"
        if expect == 0 and repeat:
            self._check_repeatable(after, args)
        return result

    def refused(self, *args, answers: str = "") -> Result:
        """Runs a backup which must abort without any change."""
        before = self._everything()
        result = self.run("backup", self.state_file, *args, answers=answers)
        assert result.code == 1, result.output
        assert "Traceback" not in result.output, result.output
        assert self._everything() == before
        return result

    def dry_run(self, *args) -> Result:
        before = self._everything()
        result = self.run("-v", "backup", self.state_file, "--dry-run", *args)
        assert "Traceback" not in result.output, result.output
        assert self._everything() == before
        return result

    def state(self) -> dict:
        return json.loads(self.state_file.read_text())

    # --- safety checks

    def _check_backed_up(
        self, source: Snapshot, targets: dict[str, Snapshot], excludes: list[re.Pattern], is_complete: bool
    ):
        """The state must not claim copies which do not exist, and a successful backup must have copied everything."""
        state = self.state()
        claimed = set()
        for target in state["targets"]:
            name = target["name"]
            nodes = [node for node in target["_nodes"].values() if node["type"] == "FILE"]
            if not self.is_online(name):
                claimed |= {node["path"] for node in nodes if node["state"] == "BACKED_UP"}
                claimed |= {node["moved_to"] for node in nodes if node["state"] == "MOVED"}
                continue
            for path in (node["path"] for node in nodes if node["state"] == "BACKED_UP"):
                self._check_copy(path, source, targets[name], name)
                claimed.add(path)
            if is_complete:
                foreign = [p for p in live(targets[name]) if p not in source and not any(e.search(p) for e in excludes)]
                assert not foreign, f"files on {name} which are not in the source"
        assert state["is_complete"] == is_complete, "the state has to tell whether the last backup was complete"
        if is_complete:
            missing = [p for p in files(source) if p not in claimed and not any(e.search(p) for e in excludes)]
            assert not missing, "reported as success, but not backed up"

    @staticmethod
    def _check_copy(path: str, source: Snapshot, target: Snapshot, name: str):
        assert path in source, f"{path} counts as backed up on {name}, but is not in the source"
        assert source[path].same_as(target.get(path)), f"{path} on {name}: {target.get(path)} instead of {source[path]}"
        while path := path.rpartition("/")[0]:
            assert source[path].same_as(target.get(path)), (
                f"directory {path} on {name}: {target.get(path)} instead of {source[path]}"
            )

    def _check_leftovers(self, targets: dict[str, Snapshot]):
        beside_state = {path.name for path in self.state_file.parent.iterdir()}
        assert beside_state <= {self.state_file.name, f"{self.state_file.name}.lock"}
        for name, entries in targets.items():
            # everything alviss creates starts like this, tests must not use such names in the source root
            own = {path for path in entries if path.startswith(".alviss-") and not in_archive(path)}
            own -= {path for path in own if os.path.lexists(self.source / path)}
            assert own <= {STATE, ID}, f"temporary files left behind on {name}"
            temporary = [
                path
                for path in entries
                if "/.alviss-" in path and not os.path.lexists(self.source / path) and not in_archive(path)
            ]
            assert not temporary, f"temporary files left behind on {name}"

    def _check_repeatable(self, after: dict[str, Snapshot], args):
        """Without changes in the source, another run has nothing to do."""
        result = self.run("backup", self.state_file, *args)
        assert result.code == 0, result.output
        for name, entries in after.items():
            repeated = self.on_target(name)
            for own_file in (STATE, ID):
                entries.pop(own_file, None)
                repeated.pop(own_file, None)
            assert repeated == entries, f"another run without changes modified {name}"

    # --- copies of the whole sandbox

    def save(self):
        """Remembers source, state and targets for restore()."""
        for name in ("source", "state", "targets"):
            self._copy(self.root / name, self._saved / name)

    def restore(self):
        self.make_removable("source", "state", "targets")
        for name in ("source", "state", "targets"):
            shutil.rmtree(self.root / name)
            self._copy(self._saved / name, self.root / name)

    @staticmethod
    def _copy(source: Path, destination: Path):
        # copytree passes directory entries to copy2 itself, and their times are outdated on windows
        def copy_file(source_file: str, destination_file: str):
            shutil.copy2(source_file, destination_file)

        shutil.copytree(source, destination, symlinks=True, copy_function=copy_file)

    def _everything(self) -> Snapshot:
        return snapshot(self.root)

    def make_removable(self, *names: str):
        for start in names or ("",):
            for directory, directories, file_names in os.walk(self.root / start):
                # directories have to be writable to remove their content, and on windows also the files themselves
                for child in directories + file_names:
                    path = os.path.join(directory, child)
                    if not os.path.islink(path):
                        os.chmod(path, 0o700)
