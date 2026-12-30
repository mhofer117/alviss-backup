# alvíss-backup

Backup one big directory to multiple disks that can be unmounted when full.

## installation
requires Python 3.11 or newer, with [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/)
````
uv tool install alviss-backup
pipx install alviss-backup
````

## usage
````
alviss init STATE_FILE --root SOURCE_DIR    # assistant to add, modify and remove targets
alviss backup STATE_FILE [--archive]
alviss restore STATE_FILE [--root OTHER_DIR]
alviss ls STATE_FILE [PATH]                 # files on the targets, also works while they are offline
alviss prune STATE_FILE --keep-days 365     # deletes old files from the archive
````
See `alviss --help` and `alviss COMMAND --help` for all commands and options.

* target directories are managed by alviss: files which are not in the source are deleted,
  or moved to `.alviss-archive` with `--archive`
* archived files which are back in the source at the same path, e.g. after `restore`, are moved out of the archive instead
  of being copied again
* options like `--archive` or `--exclude` are not remembered, pass them on every run
* `--exclude` and `--archive-exclude` are matched against paths relative to the source, written with `/` on all systems
* `backup` and `refresh` refuse to run if the source is empty or more than 50% of the files or bytes on the targets are
  missing in it, e.g. because it is not mounted. Use `--force` if they were really deleted
* `backup` exits with 1 if it was aborted or if not everything could be backed up
* ext4 disks usually contain an unreadable `lost+found` directory, exclude it with `--exclude '^lost\+found'`
* Windows junctions in the source are followed like directories, unless this would lead into a loop or into a target.
  Junctions on targets are never followed, `backup` aborts if one is in the way
* `init`, `backup`, `refresh` and `prune` lock the state file and all online targets, so that only one of them runs at a time.
  An empty `STATE_FILE.lock` is left next to the state file
* `restore` locks the online targets, even if they are read-only, and the directory it restores to. `backup` and `refresh`
  of this directory are refused in the meantime, also with another state file. This does not include directories above or
  below it. On Windows, it only applies to the same user, and an empty `alviss-*.lock` is left in the temporary directory

### list files
````
alviss ls STATE_FILE 'photos/*.jpg'                     # quote wildcards, or the shell replaces them
alviss ls STATE_FILE '**/*.jpg' --include-archived      # at any depth, including all archived versions
alviss ls STATE_FILE '**/*.jpg' --at-date 2026-12-24    # what "restore --at-date" would restore
````
* `**` does not search the archive without `--include-archived`
* `--at-date` lists archived files at their original paths, with the same limitations as for `restore`

### prune the archive
````
alviss prune STATE_FILE --keep-days 365 --dry-run    # only show what would be deleted
alviss prune STATE_FILE --before 2026-01-01
````
* deletes archived files which were removed or replaced in the source at or before that time, `--at-date` still works for
  that time and later ones. The current backup is never affected
* also deletes obsolete files, which are not archived yet because their target was offline or only `refresh` was used
* files which were matched by `--exclude` in the last backup are kept, also in the archive
* files count as removed at the same time as for `--at-date`, see below
* only online targets are pruned, run it again when the others are mounted

### restore
````
alviss restore STATE_FILE --root /mnt/new --dry-run   # only show what would be restored to another directory
alviss restore STATE_FILE                             # everything which is missing in the source
alviss restore STATE_FILE --path 'photos/20*/*.jpg'   # files or directories, can be used multiple times
alviss restore STATE_FILE --path '**/*.jpg'           # ** stands for any number of directories, including none
alviss restore STATE_FILE --at-date 2026-12-24        # including files which were deleted or changed since
````
* files are restored from all online targets. If some are on other targets, mount those and run the same command again,
  files which are already restored are skipped
* `--path` and `--files-from` cannot be combined, but each of them with `--at-date`
* existing files are never replaced without `--overwrite`, which also replaces newer ones. Files which are not in the
  backup are left alone. To compare them first, restore to another directory with `--root`
* the targets and the state file are not changed, so targets can be mounted read-only
* `restore` exits with 1 if not everything which is backed up could be restored. If the latest backup was incomplete, it
  prints a warning, but may still exit with 0: it does not know which files are missing in the backup
* times, permissions and owners are restored as they are stored on the target. Some file systems like exFAT only support
  coarse times and no permissions
* do not run `backup` or `refresh` before restoring lost files. They would count as deleted, and `backup` without
  `--archive` also deletes them on the targets. As long as they are still there, `--at-date` with an earlier time finds them
* if the state file is lost, use `.alviss-state-target.json` of the target which was online in the most recent backup.
  If the targets are mounted at other paths now, copy it to another place first and change the paths with `init`
* `--at-date` restores the last version of each file which was written before that time, unless it was removed until then.
  A file which was replaced by one with an older modification time later on, e.g. with `cp -p`, may be restored in the
  version of the replacement.
  It depends on `--archive` being used for each backup and on the modification times of the files. Files count as removed
  when a `backup` or `refresh` noticed it, or at the end of the day, month or year of their archive if that time is not in
  the state.
  Older dates are less exact, because only the newest version of a file is kept when archives are merged into months and years
* files which are on a target, but were matched by `--exclude` in the last backup, are only restored if they are selected
  with `--path` or `--files-from`

`--files-from` restores the files listed in a text file, one path relative to the source per line. This is useful if the
source is a pool of several disks, e.g. with [mergerfs](https://github.com/trapexit/mergerfs), and only one of them is lost.
alviss does not know which disk a file is on, so create a list for each disk before every backup:
````
for disk in /mnt/disk1 /mnt/disk2; do
    # keeps the last list if the disk is not mounted
    mountpoint -q "$disk" && find "$disk" ! -type d -printf '%P\n' > "/var/lib/alviss/$(basename "$disk").txt"
done
alviss backup STATE_FILE
````
After replacing `disk1`, restore its files directly to the new disk:
````
alviss restore STATE_FILE --files-from /var/lib/alviss/disk1.txt --root /mnt/disk1
````

## known issues and limitations
* old versions of changed files are deleted (archived with `--archive`) before the new version is copied.
  If that copy fails or does not fit, there is no current backup of the file until a later run succeeds
* with `--bundle-depth`, a bundle which does not fit on any target is not backed up, even if its files would fit
  individually
* files which seem to have been moved are recognized by size and modification time, their content is only compared once
  the target is online. Until then, a new file which happens to match a deleted file on an offline target counts as
  backed up, although there is no copy of it
* names which only differ in upper and lower case cannot be stored together on a target which ignores the case
  (usually exFAT, NTFS and APFS). `backup` reports all but one of them as failed
* empty directories are not backed up
* power-loss safety relies on the disk carrying out flush requests. Some disks and USB adapters don't, and Windows has
  a per-disk option to turn flushing off

## development
requires [uv](https://docs.astral.sh/uv/)
````
uv sync
uv run alviss --help                  # runs the command line from the sources
uv run pytest -n auto                 # all tests
uv run pytest -n auto -m 'not slow'   # without the ones that kill or interrupt a backup at each single step
uv run ruff check --fix               # linting
uv run ruff format                    # formats the code
uv run mypy                           # type checks, for another system with --platform win32, darwin or linux

# coverage, including the command line which is run by the tests
uv run coverage run -m pytest -n auto -m 'not slow'
uv run coverage combine
uv run coverage report                # or "coverage html"
````
The tests in `tests/` run the real command line on temporary directories. `Sandbox.backup()` in `tests/harness.py` checks after
each run that the source is untouched, that all copies are correct and that another run has nothing to do.

To release a version, set it with `uv version`, merge that to `main` and create a GitHub release with the version as its tag.
`.github/workflows/publish.yml` then publishes it to [PyPI](https://pypi.org/project/alviss-backup/).

# Roadmap
* [x] show copy progress
* [x] allow specifying state file (to allow source to be mounted ro)
* [x] mark files in offline targets as to_be_archived with timestamp?
* [x] archive directory permissions
* [x] archive check when overriding previously archived files, replace nodes / do not create duplicate node entries!
* [x] do not store source tree in state
* [x] truncate file copy progress
* [x] prevent duplicate runs.
* [x] add -v (--verbose) and -q (--quiet) options to configure log levels (DEBUG,WARN) set INFO by default
* [x] allow modification / re-calculation of target size.
* [x] make sure some space is available for the state file
* [x] prevent out of space with many small files due to disk block size
* [x] detect moves if possible, verify before moving
* [x] ls targets
* [x] tests
* [x] linting, coverage, code scanning and quality
* [x] publish (pipeline) to pypi
* [x] dependabot
* [x] restore, partial restore
    * [x] allow providing a list of files to restore from a textfile (use-case mergerfs, would need a seperate script during backups to create the list for individual disks - not part of alviss but may provide a hint and example in the readme)
* [x] ls support ** for any depth search, also for restore
* [x] ls support for at-date files
* [x] archive pruning
* [ ] ~~robust duplicate detection using hashes in addition to size and mtime?~~
* [x] minimal agent instructions
* [ ] example script for mergerfs use-case
* [ ] readme cleanup and improvements
* [ ] re-enable "macos-latest" as pipeline os when the runners are working again
