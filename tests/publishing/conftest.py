import pytest

from .helpers import Lab


@pytest.fixture(scope="session")
def lab_template(tmp_path_factory):
    """Building the repositories takes a second, so each test gets a copy."""
    with pytest.MonkeyPatch.context() as patch:
        return Lab(tmp_path_factory.mktemp("lab"), patch)


@pytest.fixture
def lab(tmp_path, monkeypatch, lab_template):
    return Lab(tmp_path, monkeypatch, lab_template)
