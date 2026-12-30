"""Restores to the source or another directory, which never change the targets or the state."""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

import pytest
from harness import ARCHIVE, ID, STATE, files, snapshot

from alviss_backup.util import FileLock

needs_symlinks = pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs special privileges")


def restore(sandbox, *args, expect=0, state_file=None, failing=()):
    before = {name: sandbox.on_target(name) for name in sandbox.targets}
    state = sandbox.state_file.read_bytes()
    result = sandbox.run("restore", state_file or sandbox.state_file, *args, failing=failing)
    assert result.code == expect, result.output
    assert "Traceback" not in result.output, result.output
    assert {name: sandbox.on_target(name) for name in sandbox.targets} == before, "a target was modified"
    assert sandbox.state_file.read_bytes() == state, "the state was modified"
    return result


def lose_source(sandbox):
    sandbox.make_removable("source")
    shutil.rmtree(sandbox.source)
    sandbox.source.mkdir()


def new_destination(sandbox, name="restored"):
    path = sandbox.root / name
    path.mkdir()
    return path


def write_list(sandbox, *paths):
    listed = sandbox.root / "list.txt"
    listed.write_text("".join(f"{path}\n" for path in paths), encoding="utf-8")
    return listed


def assert_same(actual, expected):
    assert sorted(actual) == sorted(expected)
    for path, entry in expected.items():
        assert entry.same_as(actual[path]), f"{path}: {actual[path]} instead of {entry}"


def contents(root):
    return {path: entry.content for path, entry in files(snapshot(root)).items()}


def test_restore_everything(sandbox):
    sandbox.populate()
    sandbox.write("empty", "")
    sandbox.write("a/b/deep", "deep")
    sandbox.write("binary", bytes(range(256)) * 5000)
    sandbox.write("ünïcödé/日本語 🎉", "unicode")
    sandbox.write("[bold]markup[/bold]", "not to be interpreted")
    sandbox.write("readonly/file", "readonly")
    (sandbox.source / "readonly/file").chmod(0o400)
    (sandbox.source / "readonly").chmod(0o500)
    sandbox.init("disk")
    sandbox.backup()
    source = snapshot(sandbox.source)
    lose_source(sandbox)

    assert "16 files restored" in restore(sandbox).output
    assert_same(snapshot(sandbox.source), source)
    assert "16 files already existed" in restore(sandbox).output
    sandbox.backup()  # nothing counts as changed


@pytest.mark.skipif(sys.platform != "win32", reason="other systems do not inherit access rights")
def test_directories_inherit_access_rights(sandbox):
    sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    destination = new_destination(sandbox)
    restore(sandbox, "--root", destination)
    icacls = shutil.which("icacls")
    assert icacls
    for path in (sandbox.targets["disk"] / "dir", destination / "dir"):
        rights = subprocess.run([icacls, path], capture_output=True, check=True).stdout
        assert b"(I)" in rights, rights


@needs_symlinks
def test_symlinks(sandbox):
    sandbox.write("dir/file", "content")
    os.symlink("dir/file", sandbox.source / "link")
    os.symlink("dir", sandbox.source / "dirlink")
    os.symlink("missing", sandbox.source / "broken")
    sandbox.init("disk")
    sandbox.backup()
    source = snapshot(sandbox.source)
    lose_source(sandbox)
    restore(sandbox)
    assert_same(snapshot(sandbox.source), source)


def test_one_target_after_another(sandbox):
    sandbox.write("dir/first", "first")
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    sandbox.unmount("disk1")
    sandbox.write("dir/second", "second")
    sandbox.backup()
    source = snapshot(sandbox.source)
    lose_source(sandbox)

    result = restore(sandbox, expect=1)
    assert "are on disk1, which is offline" in result.output
    assert contents(sandbox.source) == {"dir/second": b"second"}
    sandbox.unmount("disk2")
    sandbox.mount("disk1")
    restore(sandbox)
    assert_same(snapshot(sandbox.source), source)


def test_existing_files(sandbox):
    sandbox.write("changed", "old")
    sandbox.write("lost", "lost")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("changed", "new content")
    sandbox.write("added", "added")
    sandbox.delete("lost")

    result = restore(sandbox, expect=1)
    assert "1 files not restored, because they exist with different content" in result.output
    assert contents(sandbox.source) == {"changed": b"new content", "added": b"added", "lost": b"lost"}
    restore(sandbox, "--overwrite")
    assert contents(sandbox.source) == {"changed": b"old", "added": b"added", "lost": b"lost"}


def test_directory_in_the_way(sandbox):
    sandbox.write("name", "file")
    sandbox.init("disk")
    sandbox.backup()
    destination = new_destination(sandbox)
    (destination / "name").mkdir()
    (destination / "name" / "precious").write_text("precious")
    restore(sandbox, "--root", destination, "--overwrite", expect=1)
    assert contents(destination) == {"name/precious": b"precious"}


@needs_symlinks
def test_links_do_not_lead_out_of_the_destination(sandbox):
    sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    destination, outside = new_destination(sandbox), new_destination(sandbox, "outside")
    os.symlink(outside, destination / "dir")
    assert "a directory is needed here" in restore(sandbox, "--root", destination, expect=1).output
    assert snapshot(outside) == {}


@pytest.mark.parametrize(
    "paths, expected",
    [
        (["docs"], ["docs/image.png", "docs/sub/report.txt", "docs/text.txt"]),
        (["/docs/*.txt"], ["docs/text.txt"]),
        (["./docs/s*/"], ["docs/sub/report.txt"]),
        (["Movie [2020]"], ["Movie [2020]/file"]),
        (["docs/image.png", "single"], ["docs/image.png", "single"]),
        (["**/*.txt"], ["docs/sub/report.txt", "docs/text.txt"]),
        (["docs/**/report.txt"], ["docs/sub/report.txt"]),
        (["**/docs/text.txt"], ["docs/text.txt"]),  # also stands for no directory
        (["**/sub"], ["docs/sub/report.txt"]),
        (["docs/**"], ["docs/image.png", "docs/sub/report.txt", "docs/text.txt"]),
    ],
)
def test_selected_paths(sandbox, paths, expected):
    for path in ("docs/image.png", "docs/sub/report.txt", "docs/text.txt", "docs2/file", "Movie [2020]/file", "single"):
        sandbox.write(path, path)
    sandbox.init("disk")
    sandbox.backup()
    destination = new_destination(sandbox)
    args = [arg for path in paths for arg in ("--path", path)]
    restore(sandbox, "--root", destination, *args)
    assert sorted(contents(destination)) == sorted(expected)
    assert "nothing to restore for" in restore(sandbox, "--root", destination, "--path", "missing", expect=1).output


def test_list_of_files(sandbox):
    for path in ("docs/image.png", "docs/text.txt", "Movie [2020]/日本語", "single"):
        sandbox.write(path, path)
    sandbox.init("disk")
    sandbox.backup()
    destination = new_destination(sandbox)
    listed = sandbox.root / "list.txt"
    listed.write_text(".\ndocs\n\n./docs/text.txt\nMovie [2020]/日本語\n", encoding="utf-8")
    restore(sandbox, "--root", destination, "--files-from", listed)
    # directories in the list do not select their content
    assert sorted(contents(destination)) == ["Movie [2020]/日本語", "docs/text.txt"]

    listed.write_text("single\nmissing\ns*\n", encoding="utf-8")
    result = restore(sandbox, "--root", destination, "--files-from", listed, expect=1)
    assert "nothing to restore for" in result.output and "missing s*" in result.output
    assert "single" in contents(destination)
    listed.write_text("", encoding="utf-8")
    assert "0 files restored" in restore(sandbox, "--root", destination, "--files-from", listed).output


def test_at_date(sandbox):
    sandbox.populate()
    sandbox.write("dir/changed", "old")
    sandbox.write("dir/deleted", "deleted")
    sandbox.init("disk")
    sandbox.backup()
    today = date.today()
    sandbox.write("dir/changed", "new content", mtime=time.time())
    sandbox.write("dir/added", "added", mtime=time.time())
    sandbox.delete("dir/deleted")
    sandbox.backup("--archive")

    latest = new_destination(sandbox, "latest")
    restore(sandbox, "--root", latest, "--path", "dir")
    assert contents(latest) == {"dir/changed": b"new content", "dir/added": b"added"}
    result = restore(sandbox, "--root", latest, "--path", "dir/deleted", expect=1)
    assert 'nothing to restore for (deleted files need "--at-date"' in result.output and "dir/deleted" in result.output

    old = new_destination(sandbox, "old")
    restore(sandbox, "--root", old, "--path", "dir", "--at-date", today)
    assert contents(old) == {"dir/changed": b"old", "dir/deleted": b"deleted"}

    single = new_destination(sandbox, "single")
    restore(sandbox, "--root", single, "--files-from", write_list(sandbox, "dir/changed"), "--at-date", today)
    assert contents(single) == {"dir/changed": b"old"}


def test_path_and_list_of_files_cannot_be_combined(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    lose_source(sandbox)
    result = restore(sandbox, "--path", "file", "--files-from", write_list(sandbox, "file"), expect=2)
    assert "cannot be combined with --path" in result.output
    assert contents(sandbox.source) == {}


def test_at_date_in_a_merged_archive(sandbox):
    sandbox.populate()
    sandbox.init("disk")
    add_archived(sandbox, "disk")
    sandbox.backup()

    before, after = new_destination(sandbox, "before"), new_destination(sandbox, "after")
    restore(sandbox, "--root", before, "--at-date", "2025-01-20")
    assert contents(before)["dir/file"] == b"archived"
    restore(sandbox, "--root", after, "--at-date", "2025-02-01")
    assert "dir/file" not in contents(after)
    assert len(contents(after)) == 10


def add_archived(sandbox, target):
    """The same file on each target."""
    archived = sandbox.targets[target] / ARCHIVE / "2025-01" / "dir" / "file"
    archived.parent.mkdir(parents=True)
    archived.write_text("archived")
    os.utime(archived, (1_600_000_000, 1_600_000_000))


def set_removed(sandbox, times):
    state = sandbox.state()
    for target in state["targets"]:
        node = target["_nodes"][f"{ARCHIVE}/2025-01/dir/file"]
        node["removed_at"] = datetime.fromisoformat(times[target["name"]]).timestamp()
    sandbox.state_file.write_text(json.dumps(state))


@pytest.mark.parametrize(
    "removed, at_date, is_restored",
    [
        ("2025-01-10T12:00:00", "2025-01-10T11:00:00", True),
        ("2025-01-10T12:00:00", "2025-01-10T13:00:00", False),
        ("2025-02-01T10:00:00", "2025-02-01", True),  # e.g. archived in another time zone
    ],
)
def test_at_date_uses_the_time_of_removal(sandbox, removed, at_date, is_restored):
    """Archived files were taken as removed at the end of the day, month or year of their archive."""
    sandbox.populate()
    sandbox.init("disk")
    add_archived(sandbox, "disk")
    sandbox.backup()
    set_removed(sandbox, {"disk": removed})
    destination = new_destination(sandbox)
    restore(sandbox, "--root", destination, "--at-date", at_date)
    assert ("dir/file" in contents(destination)) == is_restored


@pytest.mark.parametrize(
    "written, at_date, expected",
    [
        ("2025-01-10T12:00:00", "2025-01-10", b"archived"),
        ("2025-01-10T12:00:00", "2025-01-11", b"current"),  # the change was only noticed two hours later
        ("2020-09-13T12:26:40+00:00", "2025-01-10", b"archived"),  # same time as the archived one
    ],
)
def test_at_date_between_a_change_and_its_backup(sandbox, written, at_date, expected):
    """The old version counts as removed when the next backup noticed it, but the new one was already there."""
    sandbox.write("dir/file", "current", mtime=datetime.fromisoformat(written).timestamp())
    sandbox.init("disk")
    add_archived(sandbox, "disk")
    sandbox.backup()
    set_removed(sandbox, {"disk": "2025-01-11T02:00:00"})
    destination = new_destination(sandbox)
    restore(sandbox, "--root", destination, "--at-date", at_date)
    assert contents(destination) == {"dir/file": expected}


def test_at_date_with_copies_removed_at_different_times(sandbox):
    """Each target gets its own time, the copies still have to replace each other."""
    sandbox.write("other", "other")
    sandbox.init("disk1", "disk2")
    add_archived(sandbox, "disk1")
    add_archived(sandbox, "disk2")
    sandbox.backup()
    set_removed(sandbox, {"disk1": "2025-01-10T12:00:00", "disk2": "2025-01-10T12:00:01"})
    sandbox.unmount("disk1")
    destination = new_destination(sandbox)
    restore(sandbox, "--root", destination, "--path", "dir", "--at-date", "2025-01-10")
    assert contents(destination) == {"dir/file": b"archived"}


def test_removed_files_on_an_offline_target(sandbox):
    """They are still at their place on the target, but known to be deleted."""
    sandbox.write("kept", "kept")
    sandbox.write("deleted", "deleted")
    sandbox.init("disk")
    sandbox.backup()
    day = date.today()
    sandbox.unmount("disk")
    sandbox.delete("deleted")
    sandbox.backup()
    sandbox.mount("disk")
    lose_source(sandbox)
    restore(sandbox)
    assert contents(sandbox.source) == {"kept": b"kept"}
    restore(sandbox, "--at-date", day)
    assert contents(sandbox.source) == {"kept": b"kept", "deleted": b"deleted"}


def test_moved_file_on_an_offline_target(sandbox):
    sandbox.write("old/name", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.unmount("disk")
    sandbox.rename("old/name", "new/name")
    (sandbox.source / "old").rmdir()
    sandbox.backup()
    source = snapshot(sandbox.source)
    sandbox.mount("disk")
    lose_source(sandbox)
    restore(sandbox)
    assert_same(files(snapshot(sandbox.source)), files(source))  # the target does not know the new directory yet


def test_latest_version_is_not_backed_up(sandbox):
    sandbox.write("changed", "old")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.unmount("disk")
    sandbox.write("changed", "new content")
    sandbox.write("added", "added")
    # some time ago, the clock may be set back a bit during the test
    completed = datetime.now().astimezone() - timedelta(hours=1)
    state = sandbox.state()
    state["last_complete_backup"] = completed.isoformat()
    sandbox.state_file.write_text(json.dumps(state))
    sandbox.backup(expect=1)
    sandbox.mount("disk")
    # the old version never replaces the new one
    assert "The latest backup is incomplete" in restore(sandbox, "--overwrite").output
    assert contents(sandbox.source) == {"changed": b"new content", "added": b"added"}

    lose_source(sandbox)
    result = restore(sandbox)
    assert "The latest backup is incomplete" in result.output
    assert contents(sandbox.source) == {}
    at_date = completed.strftime("%Y-%m-%dT%H:%M:%S")
    assert f'run the same command again with "--at-date {at_date}"' in result.output
    result = restore(sandbox, "--at-date", at_date)
    assert "The latest backup is incomplete" not in result.output
    assert contents(sandbox.source) == {"changed": b"old"}


def test_existing_files_of_a_target_with_coarse_times(sandbox):
    """The originals have more exact times than their backup, they are neither conflicts nor replaced by it."""
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    copy = sandbox.targets["disk"] / "file"
    coarse = copy.stat().st_mtime // 2 * 2
    os.utime(copy, (coarse, coarse))
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    source = snapshot(sandbox.source)
    assert "1 files already existed" in restore(sandbox).output
    assert "1 files already existed" in restore(sandbox, "--overwrite").output
    assert_same(snapshot(sandbox.source), source)


def test_copy_which_differs_from_the_state(sandbox):
    """E.g. if the file was changed while it was backed up. What was restored is recognized by the next run."""
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    copy = sandbox.targets["disk"] / "file"
    copy.write_text("newer content")
    os.utime(copy, (1_700_000_000, 1_700_000_000))
    lose_source(sandbox)
    assert "is not in the state which was last seen" in restore(sandbox).output
    assert contents(sandbox.source) == {"file": b"newer content"}
    assert "1 files already existed" in restore(sandbox).output


def test_state_file_of_an_older_version(sandbox):
    """It also contains the nodes of the source, and not the time of the last complete backup."""
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    state = sandbox.state()
    state["tree"]["_nodes"] = {path: node for path, node in state["targets"][0]["_nodes"].items() if path in ("", "file")}
    del state["last_complete_backup"], state["is_complete"]
    sandbox.state_file.write_text(json.dumps(state))
    lose_source(sandbox)
    assert "no record of a complete backup" in restore(sandbox).output
    assert contents(sandbox.source) == {"file": b"content"}
    sandbox.backup()
    assert sandbox.state()["tree"]["_nodes"] == {}


def test_dry_run(sandbox):
    sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    lose_source(sandbox)
    before = snapshot(sandbox.root)
    assert "1 files would be restored" in restore(sandbox, "--dry-run").output
    assert snapshot(sandbox.root) == before


def test_state_file_of_a_target(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    destination = new_destination(sandbox)
    # restore() checks that no lock file is left on the target
    restore(sandbox, "--root", destination, state_file=sandbox.targets["disk"] / STATE)
    assert contents(destination) == {"file": b"content"}


@pytest.mark.parametrize("read_only", [False, True])
def test_targets_are_locked(sandbox, read_only):
    """A backup in the meantime would delete files on the targets which are not restored yet."""
    sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    lose_source(sandbox)
    target = sandbox.targets["disk"]
    if read_only:
        for path in (*target.rglob("*"), target):
            path.chmod(0o555 if path.is_dir() else 0o444)

    lock = FileLock(str(target / ID))
    lock.acquire()
    try:
        assert "target disk at" in restore(sandbox, expect=1).output
        assert snapshot(sandbox.source) == {}
    finally:
        lock.release()
    assert "could not lock" not in restore(sandbox).output
    assert contents(sandbox.source) == {"dir/file": b"content"}


def test_refused_destinations(sandbox):
    sandbox.write("mounted", "magic")
    sandbox.init("disk")
    sandbox.backup("--magic-file", "mounted")
    inside = sandbox.targets["disk"] / "inside"
    inside.mkdir()
    assert "overlaps with" in restore(sandbox, "--root", inside, expect=1).output
    inside.rmdir()

    lose_source(sandbox)
    assert "source is offline" in restore(sandbox, expect=1).output
    assert snapshot(sandbox.source) == {}
    restore(sandbox, "--root", sandbox.source)
    assert contents(sandbox.source) == {"mounted": b"magic"}
    sandbox.source.rename(sandbox.root / "elsewhere")
    assert "does not exist" in restore(sandbox, expect=1).output


@pytest.mark.parametrize("action, code", [("kill", 137), ("interrupt", 130)])
def test_continue_after_a_failure(sandbox, action, code):
    for name in ("a", "b", "c"):
        sandbox.write(f"dir/{name}", f"content of {name}")
    sandbox.init("disk")
    sandbox.backup()
    source = snapshot(sandbox.source)
    lose_source(sandbox)
    restore(sandbox, expect=code, failing=(action, "b"))
    for path, content in contents(sandbox.source).items():
        assert ".alviss-copy-" in path or content == source[path].content
    restore(sandbox)
    assert sorted(snapshot(sandbox.source)) == sorted(source)  # without temporary files
    assert_same(files(snapshot(sandbox.source)), files(source))
