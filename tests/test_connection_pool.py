import pytest
from fake_sftp import FakeSFTP
from wsgidav.dav_error import DAVError


def test_acquire_release_roundtrip(provider, fake_sftp):
    for _ in range(2):
        sftp = provider.pool.acquire()
        assert sftp is fake_sftp
        provider.pool.release(sftp)


def test_missing_file_does_not_trigger_reconnect(provider, environ, monkeypatch):
    """Früher baute jeder SFTP-Fehler - auch 'Datei nicht gefunden' - eine
    komplett neue SSH-Verbindung auf. Der Explorer fragt ständig nach nicht
    vorhandenen Dateien (desktop.ini usw.)."""
    def fail():
        raise AssertionError("unnötiger Reconnect")

    monkeypatch.setattr(provider.pool, "_create_connection", fail)
    assert provider.get_resource_inst("/desktop.ini", environ) is None


def test_dead_connection_is_replaced(provider, monkeypatch):
    fresh = FakeSFTP()
    monkeypatch.setattr(provider.pool, "_create_connection", lambda: fresh)
    sftp = provider.pool.acquire()
    provider.pool.release(sftp)
    sftp.close()
    assert provider.pool.acquire() is fresh


def test_pool_recovers_after_outage(make_provider, fake_sftp, monkeypatch):
    """Ein fehlgeschlagener Reconnect darf keinen Pool-Platz kosten."""
    provider = make_provider(pool_size=1)
    fake_sftp.close()

    def unreachable():
        raise OSError("Netzwerk weg")

    monkeypatch.setattr(provider.pool, "_create_connection", unreachable)
    for _ in range(3):
        with pytest.raises(DAVError) as e:
            provider.pool.acquire()
        assert e.value.value == 503

    fresh = FakeSFTP()
    monkeypatch.setattr(provider.pool, "_create_connection", lambda: fresh)
    assert provider.pool.acquire() is fresh


def test_close_also_closes_checked_out_connection(provider, fake_sftp):
    sftp = provider.pool.acquire()
    provider.pool.close()
    provider.pool.release(sftp)
    assert fake_sftp.channel.closed
    assert provider.pool.pool.empty()
