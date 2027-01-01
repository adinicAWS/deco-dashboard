import os
from unittest.mock import patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from deco_dashboard.config import ConfigError, load_settings

REQUIRED = ["DECO_HOST", "DECO_USERNAME", "DECO_PASSWORD"]
VALID = {"DECO_HOST": "192.168.0.1", "DECO_USERNAME": "admin", "DECO_PASSWORD": "s3cret-pw"}


def test_defaults():
    with patch.dict(os.environ, VALID, clear=True):
        s = load_settings()
    assert s.poll_interval_seconds == 5
    assert s.bind_host == "0.0.0.0"
    assert s.port == 8088


def test_overrides():
    env = {**VALID, "POLL_INTERVAL_SECONDS": "2", "BIND_HOST": "127.0.0.1", "PORT": "9000"}
    with patch.dict(os.environ, env, clear=True):
        s = load_settings()
    assert (s.poll_interval_seconds, s.bind_host, s.port) == (2, "127.0.0.1", 9000)


def test_secrets_not_in_repr():
    with patch.dict(os.environ, VALID, clear=True):
        s = load_settings()
    assert "s3cret-pw" not in repr(s)
    assert s.deco_password.get_secret_value() == "s3cret-pw"


def test_invalid_value_named_without_value():
    with patch.dict(os.environ, {**VALID, "PORT": "not-a-port"}, clear=True):
        with pytest.raises(ConfigError) as ei:
            load_settings()
    assert "PORT" in str(ei.value)
    assert "not-a-port" not in str(ei.value)


# Feature: deco-dashboard, Property 6: Missing configuration is named
@settings(max_examples=100)
@given(
    missing=st.lists(st.sampled_from(REQUIRED), min_size=1, unique=True),
    empty=st.booleans(),
)
def test_missing_configuration_is_named(missing, empty):
    env = {k: v for k, v in VALID.items() if k not in missing or empty}
    if empty:
        env.update({k: "" for k in missing})
    with patch.dict(os.environ, env, clear=True):
        with pytest.raises(ConfigError) as ei:
            load_settings()
    msg = str(ei.value)
    for name in missing:
        assert name in msg
    for value in VALID.values():
        assert value not in msg
