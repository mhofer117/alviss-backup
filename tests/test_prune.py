"""Deletes files which were removed from the source long ago, but never anything else."""

import json
import os
import shutil
import sys
from datetime import datetime, timedelta

import pytest
from harness import ARCHIVE, ID, STATE, live, snapshot


def add_archived(sandbox, target, archive, name="dir/file"):
    """The content is the path. Found by the next backup, without the time of removal."""
    path = sandbox.targets[target] / ARCHIVE / archive / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{archive}/{name}")
    os.utime(path, (1_600_000_000, 1_600_000_000))
    return path


def edit_state(sandbox, path, **values):
    edit_nodes(sandbox, f"{ARCHIVE}/{path}", **values)


def edit_nodes(sandbox, path, **values):
    state = sandbox.state()
    for target in state["targets"]:
        target["_nodes"][path].update(values)
    sandbox.state_file.write_text(json.dumps(state))


def prune(sandbox, *args, expect=0):
    """Everything except for the archives has to stay as it is."""
    source = snapshot(sandbox.source)
    backups = {name: live(sandbox.on_target(name)) for name in sandbox.targets}
    result = sandbox.run("prune", sandbox.state_file, *args)
    assert result.code == expect, result.output
    assert "Traceback" not in result.output, result.output
    assert snapshot(sandbox.source) == source, "the source was modified"
    assert {name: live(sandbox.on_target(name)) for name in sandbox.targets} == backups, "a backup was modified"
    return result


@pytest.fixture
def archives(sandbox):
    """A daily, a monthly and a yearly archive on one target."""
    sandbox.populate()
    sandbox.init("disk")
    for archive in ("2023", "2024-05", "2025-01-10"):
        add_archived(sandbox, "disk", archive)
    sandbox.backup()
    return sandbox


@pytest.mark.parametrize(
    "before, kept",
    [
        ("2023-12-31", {"2023", "2024-05", "2025-01-10"}),  # may have been removed at the end of the year
        ("2024-01-01", {"2024-05", "2025-01-10"}),
        ("2024-05-31T23:59:59", {"2024-05", "2025-01-10"}),
        ("2024-06-01", {"2025-01-10"}),
        ("2025-01-10", {"2025-01-10"}),
        ("2025-01-11", set()),
    ],
)
def test_before(archives, before, kept):
    prune(archives, "--before", before)
    assert set(archives.archived("disk")) == {f"{archive}/dir/file" for archive in kept}
    # the directories are removed with their last file, but not the others
    remaining = {path for path in archives.on_target("disk") if path.startswith(ARCHIVE)}
    expected = {f"{ARCHIVE}/{archive}{path}" for archive in kept for path in ("", "/dir", "/dir/file")}
    assert remaining == (expected | {ARCHIVE} if kept else set())
    archives.backup("--archive")  # the state matches the target, otherwise it would fail


def test_keep_days(sandbox):
    sandbox.populate()
    sandbox.init("disk")
    now = datetime.now()
    old, recent = f"{now - timedelta(days=40):%Y-%m-%d}", f"{now - timedelta(days=20):%Y-%m-%d}"
    add_archived(sandbox, "disk", old)
    add_archived(sandbox, "disk", recent)
    sandbox.backup()
    prune(sandbox, "--keep-days", 50)
    assert len(sandbox.archived("disk")) == 2
    prune(sandbox, "--keep-days", 30)
    assert set(sandbox.archived("disk")) == {f"{recent}/dir/file"}
    prune(sandbox, "--keep-days", 0)
    assert sandbox.archived("disk") == {}


def test_time_of_removal(archives):
    """The one which is stored in the state is more exact than the archive."""
    edit_state(archives, "2023/dir/file", removed_at=datetime(2023, 3, 1, 12).timestamp())
    prune(archives, "--before", "2023-03-01T11:59:59")
    assert "2023/dir/file" in archives.archived("disk")
    prune(archives, "--before", "2023-03-01T12:00:00")
    assert set(archives.archived("disk")) == {"2024-05/dir/file", "2025-01-10/dir/file"}


def test_dry_run(archives):
    before = snapshot(archives.root)
    result = prune(archives, "--before", "2024-06-01", "--dry-run")
    assert "2 old files would be deleted in disk" in result.output
    assert snapshot(archives.root) == before


def test_foreign_files_in_the_archive_are_kept(archives):
    """Their age is not known."""
    add_archived(archives, "disk", "notes")
    archives.backup()
    prune(archives, "--keep-days", 0)
    assert set(archives.archived("disk")) == {"notes/dir/file"}


def test_ignored_files_are_kept(archives):
    archives.write("excluded", "excluded")
    archives.backup()
    archives.delete("excluded")
    before = archives.archived("disk")
    assert archives.run("refresh", archives.state_file, "--exclude", "dir/file$", "--exclude", "^excluded$").code == 0
    prune(archives, "--keep-days", 0)
    assert archives.archived("disk") == before
    assert "excluded" in archives.backed_up("disk")


def test_obsolete_files(sandbox):
    """They are not archived yet, but were removed from the source as well."""
    sandbox.populate()
    for path in ("old/sub/file", "recent", "unknown"):
        sandbox.write(path, path)
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("old/sub/file", "recent", "unknown")
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    edit_nodes(sandbox, "old/sub/file", removed_at=datetime(2025, 1, 1).timestamp())
    edit_nodes(sandbox, "unknown", removed_at=None)
    before = sandbox.backed_up("disk")
    assert "1 old files would be deleted" in prune(sandbox, "--before", "2025-01-01", "--dry-run").output
    result = sandbox.run("prune", sandbox.state_file, "--before", "2025-01-01")
    assert result.code == 0, result.output
    assert set(before) - set(sandbox.backed_up("disk")) == {"old/sub/file"}
    assert "old" not in sandbox.on_target("disk")  # empty directories are removed
    assert {STATE, ID} <= set(sandbox.on_target("disk"))
    sandbox.backup("--archive")
    assert sorted(sandbox.archived("disk").values()) == [b"recent", b"unknown"]


def test_restored_file_is_kept(sandbox):
    """It counts as backed up, although its only copy is still in the archive until the next backup."""
    sandbox.populate()
    mtime = sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("dir/file")
    sandbox.backup("--archive")
    sandbox.write("dir/file", "content", mtime=mtime)
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    prune(sandbox, "--keep-days", 0)
    assert list(sandbox.archived("disk").values()) == [b"content"]
    sandbox.backup()
    assert sandbox.archived("disk") == {}
    assert "dir/file" in sandbox.backed_up("disk")


def test_offline_target(sandbox):
    sandbox.populate()
    sandbox.init("disk1", "disk2")
    add_archived(sandbox, "disk1", "2023")
    add_archived(sandbox, "disk2", "2023")
    sandbox.backup()
    sandbox.unmount("disk2")
    result = prune(sandbox, "--before", "2024-01-01")
    assert "target disk2 is offline, not pruning 1 files" in result.output
    assert sandbox.archived("disk1") == {}
    sandbox.mount("disk2")
    assert set(sandbox.archived("disk2")) == {"2023/dir/file"}
    prune(sandbox, "--before", "2024-01-01")
    assert sandbox.archived("disk2") == {}


def test_outdated_state(archives):
    """A backup which was killed may have moved files in the archive without saving the state."""
    (archives.targets["disk"] / ARCHIVE / "2023/dir/file").write_text("a newer version")
    (archives.targets["disk"] / ARCHIVE / "2024-05/dir/file").unlink()
    (archives.targets["disk"] / ARCHIVE / "2024-05/dir").rmdir()
    add_archived(archives, "disk", "2025-01-10", "dir/unknown")
    result = prune(archives, "--keep-days", 0)
    assert 'keeping it. Run "refresh" first' in result.output
    assert "keeping directory" in result.output  # not empty
    assert archives.archived("disk") == {
        "2023/dir/file": b"a newer version",
        "2025-01-10/dir/unknown": b"2025-01-10/dir/unknown",
    }
    assert archives.run("refresh", archives.state_file).code == 0
    prune(archives, "--keep-days", 0)
    assert archives.archived("disk") == {}


def test_killed_backup_replaced_an_archived_file(archives):
    """The next scan must not take the time of removal from the version which was there before."""
    edit_state(archives, "2024-05/dir/file", removed_at=datetime(2024, 5, 3).timestamp())
    (archives.targets["disk"] / ARCHIVE / "2024-05/dir/file").write_text("removed later in this month")
    assert archives.run("refresh", archives.state_file).code == 0
    prune(archives, "--before", "2024-05-10")
    assert archives.archived("disk")["2024-05/dir/file"] == b"removed later in this month"
    prune(archives, "--before", "2024-06-01")
    assert set(archives.archived("disk")) == {"2025-01-10/dir/file"}


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs special privileges")
@pytest.mark.parametrize("replaced", ["2023", "2023/dir"])
def test_links_do_not_lead_out_of_the_target(archives, replaced):
    """A killed backup may have replaced a directory by an archived link without saving the state."""
    directory = archives.targets["disk"] / ARCHIVE / replaced
    outside = archives.root / "outside"
    shutil.move(directory, outside)
    outside.chmod(0o500)
    os.symlink(outside, directory)
    before = snapshot(archives.root)["outside"], snapshot(outside)
    result = prune(archives, "--before", "2024-01-01")
    assert 'keeping it. Run "refresh" first' in result.output
    assert (snapshot(archives.root)["outside"], snapshot(outside)) == before
    assert directory.is_symlink()


def test_removed_again_after_a_restore(sandbox):
    """The file counts as removed when it was deleted for the last time."""
    sandbox.populate()
    mtime = sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("file")
    sandbox.backup("--archive")
    (path,) = sandbox.archived("disk")
    edit_state(sandbox, path, removed_at=datetime(2025, 1, 1).timestamp())
    sandbox.write("file", "content", mtime=mtime)
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    sandbox.delete("file")
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    prune(sandbox, "--keep-days", 1)
    assert list(sandbox.archived("disk").values()) == [b"content"]
    prune(sandbox, "--keep-days", 0)
    assert sandbox.archived("disk") == {}


@pytest.mark.skipif(sys.platform == "win32", reason="windows has no permissions for directories")
def test_read_only_directories(archives):
    file = add_archived(archives, "disk", "2023", "dir/sub/other")
    kept = add_archived(archives, "disk", "2025-01-10", "dir/kept")
    archives.backup()
    edit_state(archives, "2025-01-10/dir/kept", removed_at=datetime(2025, 1, 10, 12).timestamp())
    edit_state(archives, "2025-01-10/dir/file", removed_at=datetime(2025, 1, 10, 10).timestamp())
    os.utime(kept.parent, (1_600_000_000, 1_600_000_000))
    for directory in (file.parent, file.parent.parent, kept.parent):
        directory.chmod(0o500)
    assert archives.run("refresh", archives.state_file).code == 0
    prune(archives, "--before", "2025-01-10T11:00:00")
    assert set(archives.archived("disk")) == {"2025-01-10/dir/kept"}
    # permissions and time of the remaining directory are not changed
    entry = archives.on_target("disk")[f"{ARCHIVE}/2025-01-10/dir"]
    assert (entry.mode, entry.mtime) == (0o500, 1_600_000_000)


def test_restore_after_the_time_is_not_affected(archives):
    def restored(name, at_date):
        destination = archives.root / name
        destination.mkdir()
        result = archives.run("restore", archives.state_file, "--root", destination, "--at-date", at_date)
        assert result.code == 0, result.output
        return snapshot(destination)

    expected = restored("expected", "2024-06-01")
    assert expected["dir/file"].content == b"2025-01-10/dir/file"
    prune(archives, "--before", "2024-06-01")
    assert restored("actual", "2024-06-01") == expected


def test_time_of_the_last_complete_backup(archives):
    """It is recommended for --at-date, so nothing may be missing which existed at that time."""
    edit_state(archives, "2023/dir/file", removed_at=(datetime.now() + timedelta(seconds=5)).timestamp())
    archives.write("new", "new")
    assert archives.run("refresh", archives.state_file).code == 0
    last_complete = archives.state()["last_complete_backup"]
    assert last_complete and not archives.state()["is_complete"]
    prune(archives, "--before", "2025-01-11")
    assert archives.state()["last_complete_backup"] == last_complete
    prune(archives, "--before", (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"))
    assert archives.archived("disk") == {}
    assert archives.state()["last_complete_backup"] is None


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "either --keep-days or --before is required"),
        (["--keep-days", 1, "--before", "2024-01-01"], "cannot be combined with --keep-days"),
        (["--keep-days", -1], "Invalid value"),
        (["--before", "yesterday"], "Invalid value"),
    ],
)
def test_options(archives, args, message):
    before = snapshot(archives.root)
    assert message in prune(archives, *args, expect=2).output
    assert snapshot(archives.root) == before
