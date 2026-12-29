"""Spielt echte WebDAV-Requests durch die WsgiDAV-App. Anders als Tests direkt am
Provider fällt so auf, wenn WsgiDAV eine Methode an einer anderen Stelle erwartet
(so blieb z.B. unbemerkt, dass MKCOL immer mit 403 scheiterte)."""
import io
import stat
from wsgiref.util import setup_testing_defaults

import pytest
from conftest import REMOTE_ROOT as ROOT

from webdav_server import create_app

MTIME = 1705053600
MTIME_HTTP = "Fri, 12 Jan 2024 10:00:00 GMT"


@pytest.fixture
def dav(make_provider):
    """request(method, path, body, **header) gegen einen Server mit nur EINER
    Pool-Verbindung - deckt auch Deadlocks durch doppelte Entnahme auf."""
    provider = make_provider(pool_size=1)
    app = create_app(provider)

    def request(method, path, body=b"", **headers):
        environ = {
            "REQUEST_METHOD": method,
            "SCRIPT_NAME": "",
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
            "HTTP_HOST": "localhost",
        }
        environ.update({f"HTTP_{k.upper()}": v for k, v in headers.items()})
        setup_testing_defaults(environ)
        result = {}

        def start_response(status, response_headers, exc_info=None):
            result["status"] = int(status.split()[0])
            result["headers"] = dict(response_headers)

        response = app(environ, start_response)
        result["body"] = b"".join(response).decode()
        if hasattr(response, "close"):
            response.close()
        assert provider.pool.pool.qsize() == 1, "Pool-Verbindung verloren"
        return result

    request.provider = provider
    yield request
    provider.pool.close()


def proppatch(prop, namespace):
    return (
        f'<?xml version="1.0"?><D:propertyupdate xmlns:D="DAV:" xmlns:Z="{namespace}">'
        f"<D:set><D:prop>{prop}</D:prop></D:set></D:propertyupdate>"
    ).encode()


def test_mkcol_creates_directory(dav, fake_sftp):
    assert dav("MKCOL", "/Neuer Ordner")["status"] == 201
    assert f"{ROOT}/Neuer Ordner" in fake_sftp.dirs


def test_mkcol_nested_and_errors(dav, fake_sftp):
    assert dav("MKCOL", "/a/")["status"] == 201
    assert dav("MKCOL", "/a/b/")["status"] == 201
    assert f"{ROOT}/a/b" in fake_sftp.dirs
    assert dav("MKCOL", "/a")["status"] == 405  # existiert
    assert dav("MKCOL", "/fehlt/b")["status"] == 409


def test_put_get_and_etag(dav, fake_sftp):
    put = dav("PUT", "/x.txt", b"0123456789")
    assert put["status"] == 201
    get = dav("GET", "/x.txt")
    assert get["body"] == "0123456789"
    # ETag nach dem PUT muss den neuen Stand beschreiben, nicht die leere Datei
    assert put["headers"]["ETag"] == get["headers"]["ETag"]

    part = dav("GET", "/x.txt", range="bytes=2-4")
    assert (part["status"], part["body"]) == (206, "234")


def test_delete_file_and_tree(dav, fake_sftp):
    fake_sftp.dirs |= {f"{ROOT}/d", f"{ROOT}/d/e"}
    fake_sftp.files |= {f"{ROOT}/d/e/f": b"", f"{ROOT}/g": b""}
    assert dav("DELETE", "/g")["status"] == 204
    assert dav("DELETE", "/d")["status"] == 204
    assert fake_sftp.dirs == {ROOT}
    assert fake_sftp.files == {}


def test_delete_root_is_refused(dav, fake_sftp):
    fake_sftp.files[f"{ROOT}/x"] = b""
    dav("DELETE", "/")
    assert f"{ROOT}/x" in fake_sftp.files


def test_delete_symlink_keeps_target(dav, fake_sftp):
    fake_sftp.dirs.add("/anderswo")
    fake_sftp.files["/anderswo/wichtig"] = b"x"
    fake_sftp.links[f"{ROOT}/link"] = "/anderswo"
    assert dav("DELETE", "/link")["status"] == 204
    assert fake_sftp.links == {}
    assert "/anderswo/wichtig" in fake_sftp.files


def test_move_file_overwrite_rules(dav, fake_sftp):
    fake_sftp.files |= {f"{ROOT}/a": b"neu", f"{ROOT}/b": b"alt"}
    dest = "http://localhost/b"
    assert dav("MOVE", "/a", destination=dest, overwrite="F")["status"] == 412
    assert dav("MOVE", "/a", destination=dest)["status"] == 204
    assert fake_sftp.files == {f"{ROOT}/b": b"neu"}


def test_rename_directory(dav, fake_sftp):
    fake_sftp.dirs.add(f"{ROOT}/Neuer Ordner")
    fake_sftp.files[f"{ROOT}/Neuer Ordner/x"] = b"1"
    moved = dav("MOVE", "/Neuer Ordner", destination="http://localhost/Projekt")
    assert moved["status"] == 201
    assert fake_sftp.files == {f"{ROOT}/Projekt/x": b"1"}


def test_copy_tree_keeps_mode_and_mtime(dav, fake_sftp):
    fake_sftp.dirs.add(f"{ROOT}/d")
    fake_sftp.files[f"{ROOT}/d/x"] = b"1"
    fake_sftp.modes |= {f"{ROOT}/d": 0o700, f"{ROOT}/d/x": 0o600}
    fake_sftp.mtimes[f"{ROOT}/d/x"] = MTIME
    assert dav("COPY", "/d", destination="http://localhost/e")["status"] == 201
    assert fake_sftp.files[f"{ROOT}/e/x"] == b"1"
    assert fake_sftp.modes[f"{ROOT}/e"] == 0o700
    assert fake_sftp.modes[f"{ROOT}/e/x"] == 0o600
    assert fake_sftp.mtimes[f"{ROOT}/e/x"] == MTIME


def test_copy_tree_does_not_follow_directory_link(dav, fake_sftp):
    fake_sftp.dirs.add(f"{ROOT}/d")
    fake_sftp.links[f"{ROOT}/d/schleife"] = f"{ROOT}/d"
    assert dav("COPY", "/d", destination="http://localhost/e")["status"] == 201
    assert fake_sftp.links[f"{ROOT}/e/schleife"] == f"{ROOT}/d"


def test_propfind_reports_mtime_and_skips_broken_links(dav, fake_sftp):
    fake_sftp.dirs.add(f"{ROOT}/d")
    fake_sftp.files[f"{ROOT}/x"] = b"1"
    fake_sftp.links[f"{ROOT}/kaputt"] = "/gibt/es/nicht"
    fake_sftp.mtimes |= {f"{ROOT}/d": MTIME, f"{ROOT}/x": MTIME}

    listing = dav("PROPFIND", "/", depth="1")
    assert listing["status"] == 207
    assert "kaputt" not in listing["body"]
    assert listing["body"].count(MTIME_HTTP) == 2  # Datei und Ordner


@pytest.mark.parametrize("path", ["/x", "/d"])
@pytest.mark.parametrize("prop,namespace", [
    ("<Z:Win32LastModifiedTime>{}</Z:Win32LastModifiedTime>",
     "urn:schemas-microsoft-com:"),
    ("<D:getlastmodified>{}</D:getlastmodified>", "unused:"),
])
def test_proppatch_sets_mtime(dav, fake_sftp, path, prop, namespace):
    fake_sftp.dirs.add(f"{ROOT}/d")
    fake_sftp.files[f"{ROOT}/x"] = b"1"
    result = dav("PROPPATCH", path, proppatch(prop.format(MTIME_HTTP), namespace))
    assert result["status"] == 207
    assert "200 OK" in result["body"]
    assert fake_sftp.mtimes[ROOT + path] == MTIME


def test_proppatch_rejects_invalid_time(dav, fake_sftp):
    fake_sftp.files[f"{ROOT}/x"] = b"1"
    prop = "<Z:Win32LastModifiedTime>gestern</Z:Win32LastModifiedTime>"
    result = dav("PROPPATCH", "/x", proppatch(prop, "urn:schemas-microsoft-com:"))
    assert "200 OK" not in result["body"]
    assert fake_sftp.mtimes == {}


def test_put_honors_mtime_header(dav, fake_sftp):
    dav("PUT", "/x", b"1", x_oc_mtime=str(MTIME))
    assert fake_sftp.mtimes[f"{ROOT}/x"] == MTIME


def test_configured_modes_apply_to_new_entries_only(dav, fake_sftp):
    fake_sftp.files[f"{ROOT}/alt"] = b"1"
    dav.provider.config.file_mode = 0o640
    dav.provider.config.dir_mode = 0o770
    dav("PUT", "/neu", b"1")
    dav("PUT", "/alt", b"2")
    dav("MKCOL", "/d")
    assert fake_sftp.modes == {f"{ROOT}/neu": 0o640, f"{ROOT}/d": 0o770}


def test_no_chmod_without_configured_mode(dav, fake_sftp):
    dav("PUT", "/neu", b"1")
    dav("MKCOL", "/d")
    assert fake_sftp.modes == {}


def test_inherited_setgid_is_kept(dav, fake_sftp, monkeypatch):
    dav.provider.config.dir_mode = 0o770
    monkeypatch.setattr(
        fake_sftp, "mkdir",
        lambda p: (fake_sftp.dirs.add(p), fake_sftp.modes.update({p: 0o2755})),
    )
    dav("MKCOL", "/d")
    assert fake_sftp.modes[f"{ROOT}/d"] == stat.S_ISGID | 0o770


def test_failing_chmod_does_not_fail_request(dav, fake_sftp, monkeypatch):
    def chmod(path, mode):
        raise OSError("Operation unsupported")

    monkeypatch.setattr(fake_sftp, "chmod", chmod)
    dav.provider.config.dir_mode = 0o770
    assert dav("MKCOL", "/d")["status"] == 201
