"""web.get_json: a certificate Python can't check goes through Windows' curl.exe instead; nothing else does."""

import ssl
import subprocess
import urllib.error

import pytest

from skyward import web


class Ran:
    def __init__(self, code=0, out=b'{"ok": true}', err=b""):
        self.returncode, self.stdout, self.stderr = code, out, err


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(web.os.path, "isfile", lambda p: p == web.CURL)
    monkeypatch.setattr(web.subprocess, "run", lambda cmd, **kw: seen.append((cmd, kw)) or Ran())
    return seen


def fail_with(exc):
    def urlopen(*a, **kw):
        raise exc

    return urlopen


def test_certificate_problem_goes_through_curl(monkeypatch, calls):
    err = urllib.error.URLError(ssl.SSLCertVerificationError("unable to get issuer certificate"))
    monkeypatch.setattr(web.urllib.request, "urlopen", fail_with(err))
    assert web.get_json("https://example.com/x", headers={"User-Agent": "Skyward/1"}, data=b"{}") == {"ok": True}
    cmd, kw = calls[0]
    assert cmd[0] == web.CURL and cmd[-1] == "https://example.com/x"
    assert "User-Agent: Skyward/1" in cmd and "--data-binary" in cmd and kw["input"] == b"{}"
    assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW


def test_other_failures_are_raised(monkeypatch, calls):
    monkeypatch.setattr(web.urllib.request, "urlopen", fail_with(urllib.error.URLError("offline")))
    with pytest.raises(urllib.error.URLError):
        web.get_json("https://example.com/x")
    assert calls == []


def test_curl_failure_is_raised(monkeypatch):
    err = urllib.error.URLError(ssl.SSLCertVerificationError("x"))
    monkeypatch.setattr(web.urllib.request, "urlopen", fail_with(err))
    monkeypatch.setattr(web.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(web.subprocess, "run", lambda cmd, **kw: Ran(6, b"", b"could not resolve host"))
    with pytest.raises(OSError, match="could not resolve"):
        web.get_json("https://example.com/x")
