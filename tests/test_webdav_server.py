import threading
import time
import urllib.request

from webdav_server import access_urls, create_server


def test_access_urls():
    assert access_urls(8081) == [
        "http://localhost:8081/",
        r"\\localhost@8081\DavWWWRoot",
    ]


def test_server_serves_and_leaves_no_thread_behind(provider, fake_sftp):
    """cheroot 11.0.0 ließ unter Python < 3.13 nach stop() einen Thread hängen,
    wodurch sich der Prozess nie beendete."""
    before = set(threading.enumerate())
    server = create_server(provider, 0)  # Port 0: freier Port
    server.prepare()
    thread = threading.Thread(target=server.serve, daemon=True)
    thread.start()

    port = server.bind_addr[1]
    with urllib.request.urlopen(f"http://localhost:{port}/", timeout=5) as response:
        assert response.status == 200

    server.stop()
    deadline = time.monotonic() + 5
    while set(threading.enumerate()) - before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert set(threading.enumerate()) - before == set()
