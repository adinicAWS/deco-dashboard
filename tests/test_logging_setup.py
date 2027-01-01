import logging

from deco_dashboard.logging_setup import REDACTED, RedactingFilter


def _record(msg, args=None, exc_info=None):
    return logging.LogRecord("t", logging.INFO, __file__, 1, msg, args, exc_info)


def test_redacts_message_and_args():
    f = RedactingFilter(["hunter2"])
    r = _record("login with %s", ("hunter2",))
    f.filter(r)
    assert "hunter2" not in r.getMessage()
    assert REDACTED in r.getMessage()


def test_redacts_exception_text():
    f = RedactingFilter(["hunter2"])
    try:
        raise ValueError("bad hunter2")
    except ValueError:
        import sys
        r = _record("failed", exc_info=sys.exc_info())
    f.filter(r)
    assert "hunter2" not in r.exc_text


def test_empty_secret_ignored():
    f = RedactingFilter([""])
    r = _record("hello")
    f.filter(r)
    assert r.getMessage() == "hello"
