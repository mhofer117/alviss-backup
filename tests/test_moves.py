"""Renamed files are moved on the targets instead of being copied again."""

import os

import pytest


def inode(sandbox, path, target="disk"):
    return os.stat(sandbox.targets[target] / path).st_ino


def test_rename(sandbox):
    sandbox.write("old/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    before = inode(sandbox, "old/file")
    sandbox.rename("old/file", "new/dir/renamed")
    sandbox.backup()
    assert sandbox.backed_up("disk") == ["new/dir/renamed"]
    assert inode(sandbox, "new/dir/renamed") == before


@pytest.mark.parametrize("archive", [[], ["--archive"]])
def test_swap_and_chain(sandbox, archive):
    for name in ("swap1", "swap2", "chain1", "chain2"):
        sandbox.write(name, f"content of {name}")
    sandbox.init("disk")
    sandbox.backup()
    before = {name: inode(sandbox, name) for name in ("swap1", "swap2", "chain1", "chain2")}

    sandbox.rename("swap1", "temporary")
    sandbox.rename("swap2", "swap1")
    sandbox.rename("temporary", "swap2")
    sandbox.rename("chain2", "chain3")
    sandbox.rename("chain1", "chain2")
    sandbox.backup(*archive)
    assert inode(sandbox, "swap1") == before["swap2"]
    assert inode(sandbox, "swap2") == before["swap1"]
    assert inode(sandbox, "chain2") == before["chain1"]
    assert inode(sandbox, "chain3") == before["chain2"]
    assert not sandbox.archived("disk")


def test_same_size_and_time_but_other_content(sandbox):
    sandbox.populate()
    mtime = sandbox.write("old", "AAAA")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("old")
    sandbox.write("new", "BBBB", mtime)
    sandbox.backup("--archive")
    assert sandbox.on_target("disk")["new"].content == b"BBBB"
    assert list(sandbox.archived("disk").values()) == [b"AAAA"]


def test_ambiguous_candidates(sandbox):
    sandbox.populate()
    mtime = sandbox.write("old1", "AAAA")
    sandbox.write("old2", "BBBB", mtime)
    sandbox.init("disk")
    sandbox.backup()
    sandbox.rename("old1", "new1")
    sandbox.rename("old2", "new2")
    sandbox.backup()
    copies = sandbox.on_target("disk")
    assert (copies["new1"].content, copies["new2"].content) == (b"AAAA", b"BBBB")


def test_rename_over_another_file(sandbox):
    sandbox.populate()
    sandbox.write("file", "content")
    sandbox.write("overwritten", "old version")
    sandbox.init("disk")
    sandbox.backup()
    before = inode(sandbox, "file")
    os.replace(sandbox.source / "file", sandbox.source / "overwritten")
    sandbox.backup("--archive")
    assert inode(sandbox, "overwritten") == before
    assert list(sandbox.archived("disk").values()) == [b"old version"]


def test_rename_while_the_target_is_offline(sandbox):
    sandbox.write("old", "content")
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    before = inode(sandbox, "old", "disk1")
    sandbox.unmount("disk1")
    sandbox.rename("old", "new")
    sandbox.backup()
    assert sandbox.backed_up("disk2") == []  # still counts as backed up
    sandbox.mount("disk1")
    sandbox.backup()
    assert sandbox.backed_up("disk1") == ["new"]
    assert inode(sandbox, "new", "disk1") == before
