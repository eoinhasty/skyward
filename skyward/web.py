"""JSON from the web (the GitHub release check, the Nexus mod-update check).

Python checks a site's certificate against the certificates Windows keeps, but unlike Edge it can't fetch a
missing intermediate one, so on some PCs every request fails with CERTIFICATE_VERIFY_FAILED. Then the same
request goes once through Windows' own curl.exe (Windows 10 and 11), which checks the certificate the way Edge
does; Windows keeps what it fetched, so Python manages by itself from then on."""

import json
import os
import ssl
import subprocess
import urllib.error
import urllib.request

CURL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")


def cert_problem(e):
    reason = getattr(e, "reason", e)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(e)


def get_json(url, headers=None, data=None, timeout=30):
    """The JSON at url (a POST when data is given) -> the parsed answer. Raises when it can't be had."""
    headers = dict(headers or {})
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.URLError as e:
        if not cert_problem(e) or not os.path.isfile(CURL):
            raise
    cmd = [CURL, "-sS", "--fail", "--max-time", str(timeout)]
    for k, v in headers.items():
        cmd += ["-H", "%s: %s" % (k, v)]
    if data is not None:
        cmd += ["--data-binary", "@-"]
    out = subprocess.run(
        cmd + [url], input=data, capture_output=True, timeout=timeout + 10, creationflags=subprocess.CREATE_NO_WINDOW
    )
    if out.returncode:
        raise OSError("curl.exe: " + out.stderr.decode(errors="replace").strip())
    return json.loads(out.stdout)
