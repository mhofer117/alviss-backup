from pathlib import Path

import pytest

pytest.register_assert_rewrite('harness')

from harness import Sandbox  # ruff: ignore[E402]


@pytest.fixture
def sandbox(tmp_path: Path):  # tmp_path is provided by pytest automatically for every test
    """A source and a state file, targets are added with sandbox.init()."""
    sandbox = Sandbox(tmp_path.resolve())
    yield sandbox
    sandbox.make_removable()
