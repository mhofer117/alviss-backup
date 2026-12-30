"""Kills or interrupts a backup right before each write operation. Nothing may be lost, the next run has to recover."""

import os
from datetime import date

import pytest
from harness import ARCHIVE, STATE, Snapshot, files, in_archive, is_unfinished, live, snapshot

# the operations are distributed to this many tests, so that they can run in parallel
SHARDS = 8


def prepare(sandbox):
    """Two targets, and a source with all kinds of changes since the last backup."""
    sandbox.populate()
    for name in (
        "swap1",
        "swap2",
        "moved",
        "dir/changed",
        "dir/deleted",
        "readonly/changed",
        "becomes_dir",
        "gone/file",
        "reverted",
    ):
        sandbox.write(name, f"content of {name}")
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    sandbox.unmount("disk1")
    for name in ("other/kept", "other/moved", "other/changed"):
        sandbox.write(name, f"content of {name}")
    sandbox.backup()
    sandbox.mount("disk1")
    assert sandbox.backed_up("disk2") == ["other/changed", "other/kept", "other/moved"]
    for day in range(1, 9):  # the oldest one has to be merged into a month
        archived = sandbox.targets["disk1"] / ARCHIVE / f"2025-01-0{day}" / "dir" / f"day{day}"
        archived.parent.mkdir(parents=True)
        archived.write_text(f"archived on day {day}")
    # restored from the archive, one of them where the version it replaces has to be archived
    for period, name in (("2025-01-01", "restored/file"), (f"{date.today()}", "reverted")):
        content = f"archived version of {name}"
        mtime = sandbox.write(name, content)
        archived = sandbox.targets["disk1"] / ARCHIVE / period / name
        archived.parent.mkdir(parents=True, exist_ok=True)
        archived.write_text(content)
        os.utime(archived, (mtime, mtime))

    sandbox.rename("swap1", "temporary")
    sandbox.rename("swap2", "swap1")
    sandbox.rename("temporary", "swap2")
    sandbox.rename("moved", "new/dir/moved")
    sandbox.rename("other/moved", "new/other")
    for name in ("dir/changed", "readonly/changed", "other/changed", "dir/added"):
        sandbox.write(name, f"new content of {name}")
    sandbox.delete("dir/deleted", "becomes_dir", "gone/file")
    (sandbox.source / "gone").rmdir()
    sandbox.write("becomes_dir/child", "child")
    (sandbox.source / "readonly").chmod(0o500)
    sandbox.save()


def contents(entries: Snapshot) -> set:
    return {entry.content for path, entry in files(entries).items() if path != STATE and not is_unfinished(path)}


@pytest.mark.slow
@pytest.mark.parametrize("shard", range(SHARDS))
@pytest.mark.parametrize("archive", [[], ["--archive"]], ids=["delete", "archive"])
@pytest.mark.parametrize("action", ["kill", "interrupt"])
def test_fail_at_each_write(sandbox, action, archive, shard):
    prepare(sandbox)
    source = snapshot(sandbox.source)
    before = {name: sandbox.on_target(name) for name in sandbox.targets}
    kept = contents(before["disk1"]) | contents(before["disk2"])
    if not archive:
        kept = {c for c in kept if c in contents(source) or c.startswith(b"archived")}
    writes = sandbox.writes("backup", sandbox.state_file, *archive)
    assert len(writes) > 50

    for number in range(shard + 1, len(writes) + 1, SHARDS):
        sandbox.restore()
        where = f"{action} before write {number}: {writes[number - 1]}"
        result = sandbox.run("backup", sandbox.state_file, *archive, failing=(action, number))
        assert result.code != 0, where
        if action == "interrupt":
            assert "Traceback" not in result.output, where
        assert snapshot(sandbox.source) == source, where

        after = {name: sandbox.on_target(name) for name in sandbox.targets}
        lost = kept - contents(after["disk1"]) - contents(after["disk2"])
        assert not lost, where
        for name, entries in after.items():
            for path, entry in live(entries).items():
                if is_unfinished(path) or os.path.basename(path).startswith(".alviss-move-"):
                    continue
                versions = [side[path].content for side in (source, before[name]) if path in side]
                assert entry.content in versions, f"{path} on {name} is incomplete or wrong, {where}"
            for path, entry in files(entries).items():
                if in_archive(path):
                    assert entry.content in contents(before[name]), f"{path} on {name} is incomplete, {where}"

        try:
            sandbox.backup(*archive, repeat=False)  # to save time
        except AssertionError as error:
            raise AssertionError(f"not recovered after {where}") from error
