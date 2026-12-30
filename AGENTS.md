# Agent instructions

alvíss-backup is a Python command line tool. It copies one large directory to more than one disk.
Read `README.md` for the usage, the limitations and the development commands.

## Language
* Use ASD-STE100 Simplified Technical English for answers, documentation, code comments, commit messages, issues and
  pull requests.
* Do not change existing text only to make it agree with ASD-STE100.

## New features
1. Before you start the implementation of a new feature, ask the user to create an issue at
   https://github.com/mhofer117/alviss-backup/issues.
2. Tell the user to discuss the feature with the maintainer in the issue.
3. Write the issue number in the pull request.

## Data safety
* An error in this tool can cause the loss of user data.
* Do not change files in the source directory during a backup.
* If you change code that deletes, moves or replaces files, tell the user about the risks.
* Use only temporary directories for tests. Do not use real source directories, targets or state files.

## Code
* Keep the code compatible with Linux, Windows and macOS.
* Use `Tree.absolute` to get the path of a node on the disk.
* Do not add a dependency if the standard library is sufficient.
* If you change the behavior, add a test and update `README.md`.
* Use the `sandbox` fixture for tests of the command line.

## Checks
Do these checks after each change:
````
uv run ruff check
uv run ruff format --diff
uv run mypy
````
If a change applies to only one system, also use `uv run mypy --platform win32`, `darwin` or `linux`.
The GitHub workflow does all tests on Linux, Mac and Windows. Tell the user which tests you did not do.
