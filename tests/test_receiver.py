import http.client
import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import receiver

TOKEN = "s3cret-token-0123456789"
REPORT = {
    "schema_version": 1,
    "hostname": "PC1",
    "device_type": "windows",
    "collected_at": "2026-12-23T07:00:00+08:00",
    "updates": [{"name": "KB5050000", "source": "windows_update"}],
}


@pytest.fixture
def server(tmp_path):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), receiver.make_handler(tmp_path, TOKEN))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", tmp_path
    httpd.shutdown()


def post(url, body, token=TOKEN):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_saves_valid_report(server):
    url, folder = server
    assert post(url + "/reports/PC1", REPORT) == 204
    assert json.loads((folder / "PC1.json").read_text()) == REPORT
    # a second report replaces the first
    assert post(url + "/reports/PC1", dict(REPORT, updates=[])) == 204
    assert json.loads((folder / "PC1.json").read_text())["updates"] == []
    assert not [p for p in folder.iterdir() if p.name.startswith(".tmp-")]


def test_rejects_bad_token(server):
    url, folder = server
    assert post(url + "/reports/PC1", REPORT, token="wrong") == 401
    assert post(url + "/reports/PC1", REPORT, token=None) == 401
    assert not list(folder.iterdir())


@pytest.mark.parametrize("path", ["/reports/../etc", "/reports/.hidden", "/reports/a/b", "/other"])
def test_rejects_bad_names(server, path):
    url, folder = server
    assert post(url + path, REPORT) == 404
    assert not list(folder.iterdir())


def test_rejects_invalid_reports(server):
    url, _ = server
    assert post(url + "/reports/PC1", b"not json") == 400
    assert post(url + "/reports/PC1", {"hostname": "PC1"}) == 422
    assert post(url + "/reports/PC1", dict(REPORT, schema_version=2)) == 422


def test_accepts_utf8_bom(server):
    # Windows PowerShell 5.1 can prepend a byte order mark
    url, folder = server
    assert post(url + "/reports/PC1", b"\xef\xbb\xbf" + json.dumps(REPORT).encode()) == 204


def post_chunked(url, chunks):
    """Send a body the way OpenWrt's uclient-fetch does: chunked, without Content-Length."""
    conn = http.client.HTTPConnection(url.removeprefix("http://"), timeout=5)
    try:
        conn.request("POST", "/reports/router", body=iter(chunks), encode_chunked=True,
                     headers={"Authorization": "Bearer " + TOKEN, "Transfer-Encoding": "chunked"})
        return conn.getresponse().status
    finally:
        conn.close()


def test_accepts_chunked_body(server):
    url, folder = server
    data = json.dumps(REPORT).encode()
    assert post_chunked(url, [data[:20], data[20:]]) == 204
    assert json.loads((folder / "router.json").read_text()) == REPORT


def test_chunked_body_limits():
    assert receiver.read_chunked(io.BytesIO(b"3\r\nabc\r\n0\r\n\r\n"), 3) == b"abc"
    assert receiver.read_chunked(io.BytesIO(b"4\r\nabcd\r\n0\r\n\r\n"), 3) is None
    for bad in (b"", b"-1\r\n", b"zz\r\n", b"5\r\nabc", b"3\r\nabcdef\r\n"):
        with pytest.raises(ValueError):
            receiver.read_chunked(io.BytesIO(bad), 100)


def test_healthz(server):
    url, _ = server
    with urllib.request.urlopen(url + "/healthz", timeout=5) as resp:
        assert resp.read() == b"ok\n"
