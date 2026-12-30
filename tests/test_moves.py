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


def test_time_of_removal_is_kept_without_a_move(sandbox):
    """It was reset by each refresh which took the file for a moved one, and again when its content did not match."""

    def old_file() -> dict:
        nodes = sandbox.state()["targets"][0]["_nodes"].values()
        (node,) = [node for node in nodes if node["type"] == "FILE" and node["path"].rpartition("/")[2] == "old"]
        return node

    def refresh() -> dict:
        result = sandbox.run("refresh", sandbox.state_file)
        assert result.code == 0, result.output
        return old_file()

    sandbox.populate()
    mtime = sandbox.write("old", "AAAA")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("old")
    expected = refresh()["removed_at"]
    assert expected
    sandbox.write("new", "BBBB", mtime)
    assert refresh()["state"] == "MOVED"
    sandbox.delete("new")
    node = refresh()
    assert (node["state"], node["removed_at"]) == ("OBSOLETE", expected)
    sandbox.write("new", "BBBB", mtime)
    sandbox.backup("--archive")
    node = old_file()
    assert (node["state"], node["removed_at"]) == ("ARCHIVED", expected)


def test_time_of_removal_is_reset_by_a_move(sandbox):
    sandbox.populate()
    sandbox.write("old", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.rename("old", "new")
    sandbox.backup(repeat=False)  # the refresh of another run would reset it as well
    node = sandbox.state()["targets"][0]["_nodes"]["new"]
    assert (node["state"], node["removed_at"]) == ("BACKED_UP", None)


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


def archived_inode(sandbox, name, target="disk"):
    (path,) = [path for path in sandbox.archived(target) if path.partition("/")[2] == name]
    return inode(sandbox, f".alviss-archive/{path}", target)


@pytest.mark.parametrize("archive", [[], ["--archive"]])
def test_restored_from_the_archive(sandbox, archive):
    """It is moved out of the archive instead of being copied again."""
    sandbox.populate()
    sandbox.write("dir/sub/deleted", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("dir/sub/deleted")
    (sandbox.source / "dir/sub").rmdir()
    sandbox.backup("--archive")
    before = archived_inode(sandbox, "dir/sub/deleted")

    result = sandbox.run("restore", sandbox.state_file, "--path", "dir", "--at-date", "2020-12-31")
    assert result.code == 0, result.output
    assert (sandbox.source / "dir/sub/deleted").read_text() == "content"
    sandbox.dry_run(*archive)
    sandbox.backup(*archive)
    assert inode(sandbox, "dir/sub/deleted") == before
    assert not sandbox.archived("disk")
    node = sandbox.state()["targets"][0]["_nodes"]["dir/sub/deleted"]
    assert (node["state"], node["removed_at"], node["moved_to"]) == ("BACKED_UP", None, None)


def test_restored_over_a_newer_version(sandbox):
    """Both versions swap their places, even if they need the same one in the archive because of the same day."""
    sandbox.populate()
    mtime = sandbox.write("file", "old version")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("file", "new version")
    sandbox.backup("--archive")
    old, new = archived_inode(sandbox, "file"), inode(sandbox, "file")
    sandbox.write("file", "old version", mtime)
    sandbox.backup("--archive")
    assert inode(sandbox, "file") == old
    assert archived_inode(sandbox, "file") == new
    assert list(sandbox.archived("disk").values()) == [b"new version"]


@pytest.mark.parametrize("archive", [[], ["--archive"]])
def test_archived_file_with_other_content(sandbox, archive):
    """It must stay in the archive, unlike other files which turn out not to be moved."""
    sandbox.populate()
    mtime = sandbox.write("file", "AAAA")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("file")
    sandbox.backup("--archive")
    archived = sandbox.archived("disk")
    sandbox.write("file", "BBBB", mtime)
    sandbox.backup(*archive)
    assert sandbox.on_target("disk")["file"].content == b"BBBB"
    assert sandbox.archived("disk") == archived


def test_restored_while_in_several_archives(sandbox):
    """Only one copy is needed, and the one of a target which is online is preferred."""
    sandbox.populate()
    sandbox.init("disk1", "disk2")
    sandbox.backup()
    mtime = sandbox.write("dir/file", "content")
    for name in sandbox.targets:
        for period in ("2024", "2025-01", "2025-01-20", "other"):
            archived = sandbox.targets[name] / ".alviss-archive" / period / "dir" / "file"
            archived.parent.mkdir(parents=True)
            archived.write_text("content")
            os.utime(archived, (mtime, mtime))
    sandbox.delete("dir/file")
    sandbox.backup()
    sandbox.unmount("disk1")
    sandbox.write("dir/file", "content", mtime)
    sandbox.backup()
    assert "dir/file" in sandbox.backed_up("disk2")
    assert len(sandbox.archived("disk2")) == 3
    assert "other/dir/file" in sandbox.archived("disk2")
    sandbox.mount("disk1")
    sandbox.backup()
    assert "dir/file" not in sandbox.backed_up("disk1")
    assert len(sandbox.archived("disk1")) == 4
