"""The assistant and the commands which only read."""

import time
from datetime import date, timedelta

from harness import snapshot


def test_init_rejects_overlapping_paths(sandbox):
    first = sandbox.new_directory("first")
    second = sandbox.new_directory("second")
    (sandbox.source / "inside").mkdir()
    (first / "inside").mkdir()
    result = sandbox.assistant(
        "first",
        sandbox.source / "inside",
        "",
        sandbox.root,
        "",
        first,
        "",
        "1",
        "second",
        first / "inside",
        "",
        second,
        "",
        "4",
    )
    assert result.output.count("Source and target path overlap") == 2
    assert result.output.count("Existing target path overlap") == 1
    assert [(target["name"], target["root"]) for target in sandbox.state()["targets"]] == [
        ("first", str(first)),
        ("second", str(second)),
    ]


def test_init_rejects_duplicate_names(sandbox):
    sandbox.init("disk")
    other = sandbox.new_directory("other")
    result = sandbox.assistant("1", "disk", "other", other, "", "4")
    assert "Name is already used" in result.output
    assert [target["name"] for target in sandbox.state()["targets"]] == ["disk", "other"]


def test_init_asks_before_using_a_directory_with_files(sandbox):
    used, empty = sandbox.new_directory("used"), sandbox.new_directory("empty")
    (used / "precious").write_text("precious")
    before = snapshot(used)
    result = sandbox.assistant("disk", used, "n", "", empty, "", "4")
    assert "target already contains 1 files" in result.output
    assert snapshot(used) == before
    assert sandbox.state()["targets"][0]["root"] == str(empty)


def test_init_counts_names_which_only_start_like_the_archive(sandbox):
    used, empty = sandbox.new_directory("used"), sandbox.new_directory("empty")
    (used / ".alviss-archive-notes").write_text("precious")
    result = sandbox.assistant("disk", used, "n", "", empty, "", "4")
    assert "target already contains 1 files" in result.output


def test_init_limits_the_size(sandbox):
    path = sandbox.new_directory("disk")
    result = sandbox.assistant("disk", path, 10**18, 123_456, "4")
    assert "exceeds calculated available space" in result.output
    assert sandbox.state()["targets"][0]["size"] == 123_456


def test_refresh_only_updates_the_state(sandbox):
    sandbox.write("old", "old")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("new", "new")
    result = sandbox.run("refresh", sandbox.state_file)
    assert result.code == 0, result.output
    assert "Total backed up: 1/2" in result.output
    assert sandbox.backed_up("disk") == ["old"]


def test_time_of_the_last_complete_backup(sandbox):
    def last_complete():
        completed = sandbox.state()["last_complete_backup"]
        assert f"Last complete backup: {completed or 'unknown'}" in sandbox.run("status", sandbox.state_file).output
        return completed

    sandbox.write("file", "content")
    sandbox.init("disk1", "disk2")
    assert sandbox.state()["last_complete_backup"] is None
    sandbox.backup()
    first = last_complete()
    assert first
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    second = last_complete()
    assert second != first  # still complete
    sandbox.write("new", "new")
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    assert last_complete() == second
    assert not sandbox.state()["is_complete"]
    sandbox.backup()
    third = last_complete()
    assert third != second
    sandbox.assistant("3", "2", "4")  # removes disk2, which is empty
    assert last_complete() == third
    sandbox.unmount("disk1")
    sandbox.rename("file", "renamed")
    sandbox.rename("new", "renamed2")
    assert sandbox.run("refresh", sandbox.state_file).code == 0
    assert last_complete() != third  # moved files are still backed up
    sandbox.assistant("3", "1", "4")  # removes disk1 with its copies
    assert last_complete() is None
    assert not sandbox.state()["is_complete"]


def test_status_of_offline_targets(sandbox):
    sandbox.write("file", "content")
    sandbox.init("disk")
    sandbox.backup()
    assert "disk (AVAILABLE)" in sandbox.run("status", sandbox.state_file).output
    sandbox.unmount("disk")
    result = sandbox.run("status", sandbox.state_file)
    assert "disk (OFFLINE)" in result.output
    assert "1 backed up" in result.output


def test_ls(sandbox):
    sandbox.populate()
    sandbox.write("dir/report.txt", "report")
    sandbox.write("dir/image.png", "image")
    sandbox.write("dir/deleted.txt", "deleted")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("dir/deleted.txt")
    sandbox.backup("--archive")

    def ls(*args):
        result = sandbox.run("ls", sandbox.state_file, *args)
        assert result.code == 0, result.output
        return result.output

    root = ls()
    assert "dir" in root and "keep" in root
    texts = ls("dir/*.txt")
    assert "report.txt" in texts
    assert "image.png" not in texts and "deleted.txt" not in texts
    assert "deleted.txt" in ls("dir/*.txt", "--include-archived")
    assert "nothing" not in ls("nothing")
    # does not need the target
    sandbox.unmount("disk")
    assert "report.txt" in ls("dir")


def test_ls_at_any_depth(sandbox):
    sandbox.populate()
    sandbox.write("top.txt", "top")
    sandbox.write("dir/sub/deep.txt", "deep")
    sandbox.write("dir/sub/image.png", "image")
    sandbox.write("dir/deleted.txt", "deleted")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("dir/deleted.txt")
    sandbox.backup("--archive")

    def ls(*args):
        result = sandbox.run("ls", sandbox.state_file, *args)
        assert result.code == 0, result.output
        return result.output

    texts = ls("**/*.txt")
    assert "top.txt" in texts and "dir/sub (disk)" in texts and "deep.txt" in texts
    assert "image.png" not in texts
    assert "deleted.txt" not in texts  # the archive is not searched
    assert "deleted.txt" not in ls("*/**/*.txt")
    assert "deleted.txt" in ls("**/*.txt", "--include-archived")
    assert "deleted.txt" in ls(".alviss-archive/**/*.txt")
    assert "deep.txt" in ls("**/sub")
    # each directory once with all of its content, the files are not listed again
    everything = ls("dir/**")
    assert "dir (disk)" in everything and "dir/sub (disk)" in everything
    assert everything.count("deep.txt") == everything.count("image.png") == 1


def test_ls_at_date(sandbox):
    sandbox.populate()
    sandbox.write("dir/changed.txt", "old")
    sandbox.write("dir/sub/deleted.txt", "deleted")
    sandbox.init("disk")
    sandbox.backup()
    today, tomorrow = date.today(), date.today() + timedelta(days=1)
    sandbox.write("dir/changed.txt", "new content", mtime=time.time())
    sandbox.write("dir/added.txt", "added", mtime=time.time())
    sandbox.delete("dir/sub/deleted.txt")
    sandbox.backup("--archive")

    def ls(*args):
        result = sandbox.run("ls", sandbox.state_file, *args)
        assert result.code == 0, result.output
        return result.output

    root = ls("--at-date", today)
    assert "dir" in root and "keep" in root and ".alviss" not in root
    old = ls("dir/**", "--at-date", today)
    assert "dir (disk)" in old and "dir/sub (disk)" in old  # not the paths in the archive
    assert "changed.txt" in old and "deleted.txt" in old
    assert "added.txt" not in old
    assert "deleted.txt" in ls("**/deleted.txt", "--at-date", today)
    new = ls("dir/**", "--at-date", tomorrow)
    assert "changed.txt" in new and "added.txt" in new
    assert "deleted.txt" not in new
    # does not need the target
    sandbox.unmount("disk")
    assert "deleted.txt" in ls("dir/sub", "--at-date", today)


def test_ls_at_date_of_a_moved_file(sandbox):
    """It is still at its old path on the offline target, which does not have the new directory."""
    sandbox.populate()
    sandbox.write("old/file.txt", "content")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.unmount("disk")
    sandbox.rename("old/file.txt", "new/sub/renamed.txt")
    sandbox.backup(repeat=False)
    result = sandbox.run("ls", sandbox.state_file, "**/renamed.txt", "--at-date", date.today())
    assert result.code == 0, result.output
    assert "new/sub (disk)" in result.output and "renamed.txt" in result.output


def test_ls_options_which_cannot_be_combined(sandbox):
    result = sandbox.run("ls", sandbox.state_file, "--at-date", "2025-01-01", "--include-archived")
    assert result.code == 2
    assert "cannot be combined with --include-archived" in result.output
