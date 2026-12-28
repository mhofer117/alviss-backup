"""Distribution to multiple targets which may be offline or replaced."""

import os

from harness import ID, STATE

KB100 = 100_000
FITS_TWO = 300_000  # two files of 100 KB, directories and the reserved space for the state


def big(index: int) -> bytes:
    return bytes([index]) * KB100


def test_next_target_is_used_when_one_is_full(sandbox):
    for index in range(4):
        sandbox.write(f"file{index}", big(index))
    sandbox.init("disk1", "disk2", size=FITS_TWO)
    sandbox.backup()
    assert len(sandbox.backed_up("disk1")) == 2
    assert sorted(sandbox.backed_up("disk1") + sandbox.backed_up("disk2")) == ["file0", "file1", "file2", "file3"]


def test_not_enough_space(sandbox):
    for index in range(3):
        sandbox.write(f"file{index}", big(index))
    sandbox.init("disk1", size=FITS_TWO)
    result = sandbox.backup(expect=1)
    assert "Not enough target disk space" in result.output
    assert len(sandbox.backed_up("disk1")) == 2

    sandbox.init("disk2")
    sandbox.backup()
    assert len(sandbox.backed_up("disk1")) == 2
    assert len(sandbox.backed_up("disk2")) == 1


def test_bundles_stay_together(sandbox):
    sandbox.write("single", big(0))
    sandbox.write("bundle/a", big(1))
    sandbox.write("bundle/sub/b", big(2))
    sandbox.init("disk1", "disk2", size=FITS_TWO)
    sandbox.backup("--bundle-depth", "0")
    bundle = ["bundle/a", "bundle/sub/b"]
    assert sorted([sandbox.backed_up("disk1"), sandbox.backed_up("disk2")]) == [bundle, ["single"]]


def test_offline_target(sandbox):
    sandbox.populate()
    sandbox.write("changed", "old")
    sandbox.write("deleted", "deleted")
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    sandbox.unmount("disk1")
    sandbox.write("changed", "new content")
    sandbox.write("added", "added")
    sandbox.delete("deleted")
    result = sandbox.backup()
    assert "disk1 (OFFLINE)" in result.output
    assert sandbox.backed_up("disk2") == ["added", "changed"]  # the others are still on disk1

    sandbox.mount("disk1")
    sandbox.backup("--archive")
    assert sandbox.backed_up("disk1") == [f"keep/{index}" for index in range(10)]
    assert sorted(sandbox.archived("disk1").values()) == [b"deleted", b"old"]


def test_all_targets_offline(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.unmount("disk")
    sandbox.backup(expect=1)
    sandbox.mount("disk")
    sandbox.backup()


def test_another_disk_at_the_path_of_a_target(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.unmount("disk")
    foreign = sandbox.targets["disk"]
    (foreign / STATE).write_text("{}")
    (foreign / ID).write_text("another id")
    (foreign / "foreign").write_text("foreign")
    before = sandbox.on_target("disk")
    sandbox.write("new", "new")
    result = sandbox.run("backup", sandbox.state_file, "--force")
    assert result.code == 1
    assert "has a different identity, treating as offline" in result.output
    assert sandbox.on_target("disk") == before


def test_target_at_another_path(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    inode = os.stat(sandbox.targets["disk"] / "file").st_ino
    moved = sandbox.root / "targets" / "moved"
    sandbox.targets["disk"].rename(moved)
    sandbox.targets["disk"] = moved
    sandbox.assistant("2", "1", "", moved, "", "4")
    sandbox.backup()
    assert os.stat(moved / "file").st_ino == inode


def test_target_on_a_new_disk(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    replacement = sandbox.new_directory("replacement")
    result = sandbox.assistant("2", "1", "", replacement, "", "4")
    assert "do not count as backed up anymore" in result.output
    sandbox.targets["disk"] = replacement
    sandbox.backup()
    assert sandbox.backed_up("disk") == ["file"]


def test_removed_target(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    assert sandbox.backed_up("disk1") == ["file"]
    sandbox.assistant("3", "1", "4")
    del sandbox.targets["disk1"]
    sandbox.backup()
    assert sandbox.backed_up("disk2") == ["file"]
