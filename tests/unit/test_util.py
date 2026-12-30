import pytest

from alviss_backup.util import PathPattern, format_size, mtimes_equal, paths_overlap


@pytest.mark.parametrize(
    "copy, original, equal",
    [
        (1_600_000_001.123456, 1_600_000_001.123456, True),
        (1_600_000_001.123456, 1_600_000_001.123556, False),
        (1_600_000_002.0, 1_600_000_001.123456, True),  # FAT, multiples of 2 seconds
        (1_600_000_002.0, 1_600_000_004.5, False),
        (1_600_000_001.0, 1_600_000_001.9, True),  # e.g. HFS+, full seconds
        (1_600_000_001.0, 1_600_000_002.1, False),
        (1_600_000_001.12, 1_600_000_001.123456, True),  # exFAT, 10 ms
        (1_600_000_001.12, 1_600_000_001.14, False),
        (1_600_000_001.123456, 1_600_000_002.0, False),  # only the copy may be rounded
    ],
)
def test_mtimes_equal(copy, original, equal):
    assert mtimes_equal(copy, original) == equal


def test_paths_overlap(tmp_path):
    def overlap(first, second):
        assert paths_overlap(str(tmp_path / first), str(tmp_path / second)) == paths_overlap(
            str(tmp_path / second), str(tmp_path / first)
        )
        return paths_overlap(str(tmp_path / first), str(tmp_path / second))

    assert overlap("a", "a")
    assert overlap("a", "a/b/c")
    assert not overlap("a", "b")
    assert not overlap("a", "ab")


@pytest.mark.parametrize(
    "size, text",
    [
        (0, "0B"),
        (1023, "1023B"),
        (1024, "1.00KB"),
        (1536, "1.50KB"),
        (1024**2, "1.00MB"),
        (1024**3, "1.00GB"),
        (1024**4, "1.00TB"),
        (1024**5, "1.00PB"),
        (-2048, "-2.00KB"),
    ],
)
def test_format_size(size, text):
    assert format_size(size) == text


@pytest.mark.parametrize(
    "pattern, path, selected",
    [
        ("a", "a", True),
        ("a", "a/b", True),  # directories select their content
        ("a", "ab", False),
        ("a/b", "a", False),
        ("a/*", "a/b/c", True),
        ("*/c", "a/b/c", False),
        ("[2020]", "[2020]", True),  # literally
        ("[2020]/*.txt", "[2020]/a.txt", True),
        ("**", "a/b", True),
        ("**/c", "c", True),
        ("**/c", "a/b/c", True),
        ("**/c", "a/b/cd", False),
        ("a/**/c", "a/c", True),
        ("a/**/c", "a/b/b/c", True),
        ("a/**/c", "b/a/c", False),
        ("**/a/**/c", "b/a/a/b/c", True),
        ("a/**/**/c", "a/c", True),
        ("a**c", "a/c", False),  # only stands for directories if it is the whole part
    ],
)
def test_path_pattern(pattern, path, selected):
    assert PathPattern(pattern).matches_path_or_parent(path) == selected
