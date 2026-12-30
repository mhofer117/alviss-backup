from datetime import date


def test_old_versions_are_archived(sandbox):
    sandbox.populate()
    sandbox.write("dir/changed", "old version")
    sandbox.write("dir/deleted", "deleted file")
    sandbox.init("disk")
    sandbox.backup()
    first_day = date.today()
    sandbox.write("dir/changed", "new version")
    sandbox.delete("dir/deleted")
    sandbox.backup("--archive")

    archived = sandbox.archived("disk")
    assert sorted(archived.values()) == [b"deleted file", b"old version"]
    for path in archived:
        day, _, name = path.partition("/")
        assert first_day <= date.fromisoformat(day) <= date.today()
        assert name in ("dir/changed", "dir/deleted")


def test_archive_is_kept_without_the_option(sandbox):
    sandbox.populate()
    sandbox.write("deleted", "deleted file")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("deleted")
    sandbox.backup("--archive")
    sandbox.backup()
    assert list(sandbox.archived("disk").values()) == [b"deleted file"]


def test_time_of_removal_is_kept(sandbox):
    """It was only stored by the run which archived the file, and reset by the next refresh or backup."""

    def removed_at() -> float | None:
        nodes = sandbox.state()["targets"][0]["_nodes"].values()
        (archived,) = [node for node in nodes if node["type"] == "FILE" and node["path"].endswith("/deleted")]
        return archived["removed_at"]

    sandbox.populate()
    sandbox.write("deleted", "deleted file")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("deleted")
    sandbox.backup("--archive", repeat=False)
    expected = removed_at()
    assert expected
    # the exclude also matches the archived file, which is ignored then
    for command in (["refresh"], ["backup"], ["backup", "--archive"], ["refresh", "--exclude", "deleted$"], ["refresh"]):
        name, *options = command
        result = sandbox.run(name, sandbox.state_file, *options)
        assert result.code == 0, result.output
        assert removed_at() == expected, command


def test_archive_exclude(sandbox):
    sandbox.populate()
    sandbox.write("deleted", "deleted file")
    sandbox.write("deleted.tmp", "temporary")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.delete("deleted", "deleted.tmp")
    sandbox.backup("--archive", "--archive-exclude", r"\.tmp$")
    assert list(sandbox.archived("disk").values()) == [b"deleted file"]


def test_newest_version_of_a_day_is_kept(sandbox):
    sandbox.populate()
    sandbox.write("file", "version 1")
    sandbox.init("disk")
    sandbox.backup()
    sandbox.write("file", "version 2")
    sandbox.backup("--archive")
    sandbox.write("file", "version 3")
    sandbox.backup("--archive")
    assert b"version 2" in sandbox.archived("disk").values()


def test_rotation(sandbox):
    """7 dailies are kept, older ones are merged into months. 6 months are kept, older ones are merged into years."""
    sandbox.populate()
    sandbox.init("disk")
    sandbox.backup()

    def add(archive: str, name: str, content: str):
        file = sandbox.targets["disk"] / ".alviss-archive" / archive / "dir" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    for day in range(1, 10):
        add(f"2025-01-0{day}", f"day{day}", f"{day}")
        add(f"2025-01-0{day}", "same", f"version of day {day}")
    for month in range(1, 8):
        add(f"2024-0{month}", f"month{month}", f"{month}")
    sandbox.backup("--archive")

    archived = sandbox.archived("disk")
    assert {path.partition("/")[0] for path in archived} == {
        "2024",
        "2024-03",
        "2024-04",
        "2024-05",
        "2024-06",
        "2024-07",
        "2025-01",
        *(f"2025-01-0{day}" for day in range(3, 10)),
    }
    assert {path for path in archived if path.startswith("2024/")} == {"2024/dir/month1", "2024/dir/month2"}
    # of the same file in merged dailies, the newest version is kept
    assert archived["2025-01/dir/same"] == b"version of day 2"
    assert {path for path in archived if path.startswith("2025-01/")} == {
        "2025-01/dir/day1",
        "2025-01/dir/day2",
        "2025-01/dir/same",
    }


def test_names_which_only_start_like_the_archive(sandbox):
    """They were taken for archived files, so that each run after the first one failed."""
    sandbox.populate()
    sandbox.write(".alviss-archive-notes/kept", "kept")
    sandbox.write(".alviss-archive-notes/deleted", "deleted file")
    sandbox.write(".alviss-archived", "a file")
    sandbox.init("disk")
    sandbox.backup()  # includes a second run
    sandbox.delete(".alviss-archive-notes/deleted")
    sandbox.backup("--archive")
    assert {".alviss-archive-notes/kept", ".alviss-archived"} <= set(sandbox.backed_up("disk"))
    assert list(sandbox.archived("disk").values()) == [b"deleted file"]
