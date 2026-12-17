import pytest

from req2test.providers import get_provider


def test_provider_registry():
    assert get_provider("fake").name == "fake"
    assert get_provider("claude").name == "claude"
    with pytest.raises(ValueError):
        get_provider("nope")
