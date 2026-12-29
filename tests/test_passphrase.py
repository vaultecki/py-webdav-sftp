import getpass
import sys

import paramiko
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

import cli
import webdav_sftp as wds

PASSPHRASE = "geheim äöü"

KEYS = {
    "ed25519": ed25519.Ed25519PrivateKey.generate,
    "ecdsa": lambda: ec.generate_private_key(ec.SECP256R1()),
    "rsa": lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048),
}


def write_key(path, kind="ed25519", passphrase=PASSPHRASE, *, pem=False):
    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode())
        if passphrase else serialization.NoEncryption()
    )
    fmt = serialization.PrivateFormat
    path.write_bytes(KEYS[kind]().private_bytes(
        serialization.Encoding.PEM,
        fmt.TraditionalOpenSSL if pem else fmt.OpenSSH,
        encryption,
    ))
    return str(path)


@pytest.mark.parametrize(("kind", "pem"), [
    ("ed25519", False), ("ecdsa", False), ("rsa", False), ("rsa", True),
])
def test_encrypted_key(tmp_path, kind, pem):
    key = write_key(tmp_path / "key", kind, pem=pem)
    assert wds.find_encrypted_key(key) == key
    assert wds.check_passphrase(key, PASSPHRASE)
    assert not wds.check_passphrase(key, "falsch")
    assert not wds.check_passphrase(key, "")


@pytest.mark.parametrize("kind", KEYS)
def test_plain_key_needs_no_passphrase(tmp_path, kind):
    assert wds.find_encrypted_key(write_key(tmp_path / "key", kind, None)) is None


def test_default_keys_are_searched_without_identityfile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert wds.find_encrypted_key(None) is None
    (tmp_path / ".ssh").mkdir()
    key = write_key(tmp_path / ".ssh" / "id_ed25519")
    assert wds.find_encrypted_key(None) == key


def test_passphrase_is_not_in_repr():
    config = wds.SFTPConfig(host="h", remote_path="/", passphrase=PASSPHRASE)
    assert PASSPHRASE not in repr(config)


class FakeTransport:
    host_key = object()

    def is_authenticated(self):
        return False


def failing_client(monkeypatch, error, transport):
    monkeypatch.setattr(paramiko.SSHClient, "load_host_keys", lambda *_: None)
    monkeypatch.setattr(paramiko.SSHClient, "get_transport", lambda _: transport)

    def connect(*args, **kwargs):
        raise error

    monkeypatch.setattr(paramiko.SSHClient, "connect", connect)


def test_failed_login_with_encrypted_key_asks_for_passphrase(tmp_path, monkeypatch):
    key = write_key(tmp_path / "key")
    failing_client(monkeypatch, paramiko.SSHException("irgendwas"), FakeTransport())
    config = wds.SFTPConfig(host="h", remote_path="/", keyfile=key)
    with pytest.raises(wds.PassphraseRequiredError) as e:
        wds.SFTPConnectionPool(config)
    assert e.value.keyfile == key


def test_connection_error_does_not_ask_for_passphrase(tmp_path, monkeypatch):
    failing_client(monkeypatch, paramiko.SSHException("kein SSH-Server"), None)
    config = wds.SFTPConfig(
        host="h", remote_path="/", keyfile=write_key(tmp_path / "key")
    )
    with pytest.raises(paramiko.SSHException, match="kein SSH-Server"):
        wds.SFTPConnectionPool(config)


class FakeStdin:
    def __init__(self, tty):
        self.tty = tty

    def isatty(self):
        return self.tty


def test_cli_retries_wrong_passphrase(tmp_path, monkeypatch):
    key = write_key(tmp_path / "key")
    answers = iter(["falsch", PASSPHRASE])
    monkeypatch.setattr(sys, "stdin", FakeStdin(tty=True))
    monkeypatch.setattr(getpass, "getpass", lambda _: next(answers))
    assert cli.ask_passphrase(key) == PASSPHRASE


def test_cli_gives_up_after_three_attempts(tmp_path, monkeypatch):
    key = write_key(tmp_path / "key")
    monkeypatch.setattr(sys, "stdin", FakeStdin(tty=True))
    monkeypatch.setattr(getpass, "getpass", lambda _: "falsch")
    with pytest.raises(RuntimeError, match="Falsches Passwort"):
        cli.ask_passphrase(key)


def test_cli_without_terminal_does_not_block(monkeypatch):
    monkeypatch.setattr(sys, "stdin", FakeStdin(tty=False))
    with pytest.raises(RuntimeError, match="SSH-Agent"):
        cli.ask_passphrase("/key")
