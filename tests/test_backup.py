"""Backups of a single target which is always online."""

import os
import sys

import pytest
from harness import STATE, live

needs_permissions = pytest.mark.skipif(
    os.name != "posix" or os.geteuid() == 0, reason="permissions are not enforced for this user"
)


def test_first_backup_copies_everything(sandbox):
    sandbox.write("file", "content")
    sandbox.write("empty", "")
    sandbox.write("a/b/c/deep", "deep")
    sandbox.write("binary", bytes(range(256)) * 5000)
    sandbox.write("ünïcödé/日本語 🎉", "unicode")
    sandbox.write("[bold]markup[/bold]", "not to be interpreted")
    sandbox.init("disk")
    result = sandbox.backup()
    assert sandbox.backed_up("disk") == sorted(
        ["file", "empty", "a/b/c/deep", "binary", "ünïcödé/日本語 🎉", "[bold]markup[/bold]"]
    )
    assert "Total backed up: 6/6" in result.output


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs special privileges")
def test_symlinks_are_copied_as_links(sandbox):
    sandbox.write("dir/file", "content")
    os.symlink("dir/file", sandbox.source / "link")
    os.symlink("dir", sandbox.source / "dirlink")
    os.symlink("missing", sandbox.source / "broken")
    sandbox.init("disk")
    sandbox.backup()
    copies = sandbox.on_target("disk")
    assert {path: copies[path].kind for path in ("link", "dirlink", "broken")} == {
        "link": "link",
        "dirlink": "link",
        "broken": "link",
    }
    assert "dirlink/file" not in copies

    (sandbox.source / "link").unlink()
    os.symlink("dir", sandbox.source / "link")
    sandbox.backup()
    assert sandbox.on_target("disk")["link"].content == b"dir"


def test_changed_and_deleted_files(sandbox):
    sandbox.populate()
    sandbox.write("dir/changed", "old")
    sandbox.write("dir/gone", "gone")
    sandbox.write("obsolete/dir/gone", "gone too")
    sandbox.init("disk")
    sandbox.backup()

    sandbox.write("dir/changed", "new content")
    sandbox.delete("dir/gone", "obsolete/dir/gone")
    (sandbox.source / "obsolete/dir").rmdir()
    (sandbox.source / "obsolete").rmdir()
    sandbox.backup()
    copies = sandbox.on_target("disk")
    assert copies["dir/changed"].content == b"new content"
    assert "dir/gone" not in copies
    assert "obsolete" not in copies


def test_changed_time_with_same_size(sandbox):
    sandbox.write("file", "one")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("file", "two")
    sandbox.backup()
    assert sandbox.on_target("disk")["file"].content == b"two"


@pytest.mark.parametrize("archive", [[], ["--archive"]])
def test_file_and_directory_replace_each_other(sandbox, archive):
    sandbox.populate()
    sandbox.write("becomes_dir", "file")
    sandbox.write("becomes_file/child", "child")
    sandbox.init("disk")
    sandbox.backup()

    sandbox.delete("becomes_dir", "becomes_file/child")
    (sandbox.source / "becomes_file").rmdir()
    sandbox.write("becomes_dir/child", "new child")
    sandbox.write("becomes_file", "new file")
    sandbox.backup(*archive)
    copies = sandbox.on_target("disk")
    assert copies["becomes_dir/child"].content == b"new child"
    assert copies["becomes_file"].content == b"new file"


def test_empty_directories_are_not_backed_up(sandbox):
    sandbox.write("file", "content")
    (sandbox.source / "empty").mkdir()
    sandbox.init("disk")
    sandbox.backup()
    assert "empty" not in sandbox.on_target("disk")


@pytest.mark.skipif(os.name != "posix", reason="windows has no such permissions")
def test_permissions_are_updated_without_copying(sandbox):
    sandbox.write("dir/file", "content")
    sandbox.init("disk")
    sandbox.backup()
    copy = sandbox.targets["disk"] / "dir/file"
    inode = copy.stat().st_ino

    (sandbox.source / "dir/file").chmod(0o640)
    (sandbox.source / "dir").chmod(0o710)
    sandbox.backup()  # checks the permissions
    assert copy.stat().st_ino == inode


@needs_permissions
def test_read_only_directories(sandbox):
    sandbox.populate()
    sandbox.write("dir/first", "first")
    sandbox.write("dir/second", "second")
    (sandbox.source / "dir").chmod(0o500)
    sandbox.init("disk")
    sandbox.backup()

    (sandbox.source / "dir").chmod(0o700)
    sandbox.delete("dir/first")
    sandbox.write("dir/third", "third")
    (sandbox.source / "dir").chmod(0o500)
    sandbox.backup("--archive")
    assert sandbox.on_target("disk")["dir"].mode == 0o500
    assert {"dir/second", "dir/third"} <= set(sandbox.backed_up("disk"))


def test_change_through_another_hard_link(sandbox):
    sandbox.write("file", "content")
    other = sandbox.root / "other"
    os.link(sandbox.source / "file", other)
    sandbox.init("disk")
    sandbox.backup()

    other.write_text("new content")
    # not with sandbox.backup(), it reads the source before, which updates outdated directory listings on windows
    result = sandbox.run("backup", sandbox.state_file)
    assert result.code == 0, result.output
    assert sandbox.on_target("disk")["file"].content == b"new content"


def test_change_of_a_file_which_is_still_open(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()

    with open(sandbox.source / "file", "a", encoding="utf-8") as file:
        file.write(" and more")
        file.flush()
        result = sandbox.run("backup", sandbox.state_file)  # see above
    assert result.code == 0, result.output
    assert sandbox.on_target("disk")["file"].content == b"content and more"


def test_empty_read_only_directory_on_target(sandbox):
    # remains if a run is interrupted while it replaces the only file of the directory
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    leftover = sandbox.targets["disk"] / "readonly"
    leftover.mkdir()
    leftover.chmod(0o500)
    sandbox.backup()
    assert "readonly" not in sandbox.on_target("disk")


def test_excluded_files_are_neither_copied_nor_removed(sandbox):
    sandbox.write("file", "content")
    sandbox.write("cache/first", "first")
    sandbox.write("other/ignored.tmp", "temporary")
    sandbox.init("disk")
    sandbox.backup("--exclude", r"\.tmp$")
    assert sandbox.backed_up("disk") == ["cache/first", "file"]

    # existing copies are left alone, even if the source file is gone
    sandbox.delete("cache/first")
    sandbox.write("cache/second", "second")
    sandbox.backup("--exclude", r"\.tmp$", "--exclude", "^cache/")
    assert sandbox.backed_up("disk") == ["cache/first", "file"]


@needs_permissions
def test_unreadable_file_is_reported(sandbox):
    sandbox.write("file", "content")
    sandbox.write("secret", "secret")
    (sandbox.source / "secret").chmod(0)
    sandbox.init("disk")
    result = sandbox.backup(expect=1)
    assert "1 files could not be backed up" in result.output
    assert "secret (disk)" in result.output
    assert sandbox.backed_up("disk") == ["file"]

    (sandbox.source / "secret").chmod(0o600)
    sandbox.backup()
    assert sandbox.backed_up("disk") == ["file", "secret"]


def test_dry_run_changes_nothing(sandbox):
    sandbox.populate()
    sandbox.write("changed", "old")
    sandbox.write("deleted", "deleted")
    sandbox.write("moved", "moved file")
    sandbox.init("disk")
    sandbox.dry_run()
    sandbox.backup()

    sandbox.write("changed", "new content")
    sandbox.delete("deleted")
    sandbox.rename("moved", "elsewhere/moved")
    for args in ([], ["--archive"]):
        result = sandbox.dry_run(*args)
        assert 'moving file from "moved" to "elsewhere/moved"' in result.output
        assert "backing up changed to disk" in result.output
    # the plan does not change what is done afterwards
    sandbox.backup()


def test_incomplete_copies_are_removed(sandbox):
    sandbox.populate()
    sandbox.init("disk")
    sandbox.backup()
    (sandbox.targets["disk"] / "keep/.alviss-copy-12345678").write_text("incomplete")
    sandbox.backup("--archive")
    assert not sandbox.archived("disk")


@pytest.mark.parametrize("killed_while_saving", ["state.json", STATE])
@pytest.mark.parametrize("archive", [[], ["--archive"]])
def test_killed_while_saving_the_state(sandbox, killed_while_saving, archive):
    """The unfinished state file was left behind forever or got archived, and could trigger the removal guard."""
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("new", "new")
    result = sandbox.run("backup", sandbox.state_file, *archive, failing=("kill", killed_while_saving))
    assert result.code == 137, result.output

    sandbox.backup(*archive)  # checks for leftovers
    assert sandbox.backed_up("disk") == ["file", "new"]
    assert not sandbox.archived("disk")


def test_foreign_files_on_the_target_are_removed(sandbox):
    sandbox.populate()
    sandbox.init("disk")
    sandbox.backup()
    (sandbox.targets["disk"] / "foreign").write_text("foreign")
    sandbox.backup()
    assert "foreign" not in live(sandbox.on_target("disk"))


def test_damaged_copy_is_replaced(sandbox):
    sandbox.populate()
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    (sandbox.targets["disk"] / "file").write_text("truncat")
    (sandbox.targets["disk"] / "keep/1").unlink()
    sandbox.backup()  # checks the copies
