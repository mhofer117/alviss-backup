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
````
See `alviss --help` and `alviss COMMAND --help` for all commands and options.

* target directories are managed by alviss: files which are not in the source are deleted,
  or moved to `.alviss-archive` with `--archive`
* options like `--archive` or `--exclude` are not remembered, pass them on every run
* `--exclude` and `--archive-exclude` are matched against paths relative to the source, written with `/` on all systems
* `backup` exits with 1 if it was aborted or if not everything could be backed up
* ext4 disks usually contain an unreadable `lost+found` directory, exclude it with `--exclude '^lost\+found'`
* Windows junctions in the source are followed like directories, unless this would lead into a loop or into a target.
  Junctions on targets are never followed, `backup` aborts if one is in the way
* `init`, `backup` and `refresh` lock the state file and all online targets, so that only one of them runs at a time.
  An empty `STATE_FILE.lock` is left next to the state file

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
* [ ] ~~do not store source tree in state?~~ required for restore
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
* [ ] dependabot
* [ ] re-enable macos builds in CI when github runners are available again
* [ ] search/list targets
* [ ] restore, partial restore
    * [ ] allow providing a list of files to restore from a textfile (use-case mergerfs, would need a seperate script during backups to create the list for individual disks - not part of alviss but may provide a hint and example in the readme)
* [ ] archive pruning
* [ ] robust duplicate detection using hashes in addition to size and mtime?
* [ ] try to keep directories on one target (independent of depth)
