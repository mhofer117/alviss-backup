"""Situations in which a backup has to be refused, without changing anything."""
import os
import shutil

import pytest
from harness import ID
from test_backup import needs_permissions

from alviss_backup.util import FileLock


@pytest.fixture
def backed_up(sandbox):
    sandbox.populate()
    sandbox.init('disk')
    sandbox.backup()
    return sandbox


def test_many_missing_files(backed_up):
    backed_up.delete('keep/0', 'keep/1', 'keep/2')
    result = backed_up.refused()
    assert '3/10 files' in result.output
    backed_up.refused('--archive')
    backed_up.backup('--force')
    assert len(backed_up.backed_up('disk')) == 7


def test_a_large_missing_file(backed_up):
    backed_up.write('large', 'x' * 5000)
    backed_up.backup()
    backed_up.delete('large')
    assert '1/11 files' in backed_up.refused().output


def test_few_missing_files(backed_up):
    backed_up.delete('keep/0', 'keep/1')
    backed_up.backup()
    assert len(backed_up.backed_up('disk')) == 8


def test_changed_files_do_not_count_as_missing(backed_up):
    for index in range(10):
        backed_up.write(f'keep/{index}', f'changed {index}')
    backed_up.backup()


def test_empty_source(backed_up):
    shutil.rmtree(backed_up.source / 'keep')
    assert 'source is empty' in backed_up.refused().output


def test_magic_file(backed_up):
    backed_up.write('mounted', 'magic')
    backed_up.backup('--magic-file', 'mounted')
    backed_up.delete('mounted')
    # remembered, and not skippable
    assert 'source is offline' in backed_up.refused().output
    assert 'source is offline' in backed_up.refused('--force').output


def test_overlapping_source_and_target(backed_up):
    result = backed_up.refused('--force', '--root', backed_up.targets['disk'].parent, answers='y\n')
    assert 'overlaps with the source' in result.output


@needs_permissions
def test_unreadable_source_directory(backed_up):
    backed_up.write('secret/file', 'secret')
    backed_up.backup()
    (backed_up.source / 'secret').chmod(0)
    assert 'cannot read directory' in backed_up.refused().output
    backed_up.backup('--exclude', '^secret')
    assert 'secret/file' in backed_up.backed_up('disk')


@pytest.mark.parametrize('locked', ['state file', 'target'])
def test_concurrent_run(backed_up, locked):
    lock = FileLock(
        f'{backed_up.state_file}.lock' if locked == 'state file' else str(backed_up.targets['disk'] / ID)
    )
    lock.acquire()
    try:
        assert f'{locked} ' in backed_up.refused('--force').output
    finally:
        lock.release()
    backed_up.backup()


def test_missing_state_file(sandbox):
    result = sandbox.run('backup', sandbox.state_file)
    assert result.code == 1
    assert 'does not exist, use "init" to create it' in result.output
    assert os.listdir(sandbox.source) == []
