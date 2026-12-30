"""Situations in which a backup has to be refused, without changing anything."""

import os
import shutil

import pytest
from harness import ID, snapshot
from test_backup import needs_permissions

from alviss_backup.util import DirectoryLock, FileLock


@pytest.fixture
def backed_up(sandbox):
    sandbox.populate()
    sandbox.init("disk")
    sandbox.backup()
    return sandbox


def test_many_missing_files(backed_up):
    backed_up.delete(*(f"keep/{index}" for index in range(6)))
    result = backed_up.refused()
    assert "6/10 files" in result.output
    backed_up.refused("--archive")
    backed_up.backup("--force")
    assert len(backed_up.backed_up("disk")) == 4


def test_a_large_missing_file(backed_up):
    backed_up.write("large", "x" * 15000)
    backed_up.backup()
    backed_up.delete("large")
    assert "1/11 files" in backed_up.refused().output


def test_few_missing_files(backed_up):
    backed_up.delete(*(f"keep/{index}" for index in range(5)))
    backed_up.backup()
    assert len(backed_up.backed_up("disk")) == 5


def test_changed_files_do_not_count_as_missing(backed_up):
    for index in range(10):
        backed_up.write(f"keep/{index}", f"changed {index}")
    backed_up.backup()


def test_empty_source(backed_up):
    shutil.rmtree(backed_up.source / "keep")
    assert "source is empty" in backed_up.refused().output


@pytest.mark.parametrize("missing, message", [(6, "6/10 files"), (10, "source is empty")])
def test_refresh_with_missing_files(backed_up, missing, message):
    """They would count as removed, so that prune could delete the backup."""
    backed_up.delete(*(f"keep/{index}" for index in range(missing)))
    before = snapshot(backed_up.root)
    result = backed_up.run("refresh", backed_up.state_file)
    assert result.code == 1, result.output
    assert message in result.output
    assert snapshot(backed_up.root) == before
    result = backed_up.run("refresh", backed_up.state_file, "--force")
    assert result.code == 0, result.output
    assert f"{missing} obsolete" in result.output


def test_magic_file(backed_up):
    backed_up.write("mounted", "magic")
    backed_up.backup("--magic-file", "mounted")
    backed_up.delete("mounted")
    # remembered, and not skippable
    assert "source is offline" in backed_up.refused().output
    assert "source is offline" in backed_up.refused("--force").output
    # otherwise all files on the targets would count as removed
    before = backed_up.state_file.read_bytes()
    result = backed_up.run("refresh", backed_up.state_file)
    assert result.code == 1, result.output
    assert "source is offline" in result.output
    assert backed_up.state_file.read_bytes() == before


def test_overlapping_source_and_target(backed_up):
    result = backed_up.refused("--force", "--root", backed_up.targets["disk"].parent, answers="y\n")
    assert "overlaps with the source" in result.output


@needs_permissions
def test_unreadable_source_directory(backed_up):
    backed_up.write("secret/file", "secret")
    backed_up.backup()
    (backed_up.source / "secret").chmod(0)
    assert "cannot read directory" in backed_up.refused().output
    backed_up.backup("--exclude", "^secret")
    assert "secret/file" in backed_up.backed_up("disk")


@pytest.mark.parametrize("locked", ["state file", "target"])
def test_concurrent_run(backed_up, locked):
    lock = FileLock(f"{backed_up.state_file}.lock" if locked == "state file" else str(backed_up.targets["disk"] / ID))
    lock.acquire()
    try:
        assert f"{locked} " in backed_up.refused("--force").output
    finally:
        lock.release()
    backed_up.backup()


def test_restore_to_the_source_is_running(backed_up):
    """Even a backup with another state file and other targets must not take the missing files as deleted."""
    other_state, other_target = backed_up.state_file.with_name("other.json"), backed_up.new_directory("other")
    answers = f"other\n{other_target}\n\n4\n"
    assert backed_up.run("init", other_state, "--root", backed_up.source, answers=answers).code == 0
    lock = DirectoryLock(str(backed_up.source))
    lock.acquire()
    try:
        for command in ("backup", "refresh"):
            for state_file in (backed_up.state_file, other_state):
                result = backed_up.run(command, state_file)
                assert result.code == 1, result.output
                assert f"source {backed_up.source} is in use" in result.output
    finally:
        lock.release()
    assert backed_up.run("backup", other_state).code == 0


def test_source_is_read_by_another_backup(backed_up):
    lock = DirectoryLock(str(backed_up.source), is_shared=True)
    lock.acquire()
    try:
        assert backed_up.run("backup", backed_up.state_file).code == 0
        result = backed_up.run("restore", backed_up.state_file)
        assert result.code == 1
        assert f"destination {backed_up.source} is in use" in result.output
    finally:
        lock.release()
    assert backed_up.run("restore", backed_up.state_file).code == 0


def test_missing_state_file(sandbox):
    result = sandbox.run("backup", sandbox.state_file)
    assert result.code == 1
    assert 'does not exist, use "init" to create it' in result.output
    assert os.listdir(sandbox.source) == []
