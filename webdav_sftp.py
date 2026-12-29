import getpass
import logging
import posixpath
import shutil
import socket
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Queue

import paramiko
from wsgidav import util
from wsgidav.dav_error import (
    HTTP_BAD_REQUEST,
    HTTP_FORBIDDEN,
    HTTP_NOT_FOUND,
    DAVError,
)
from wsgidav.dav_provider import DAVCollection, DAVNonCollection, DAVProvider

import ssh_helper

_logger = logging.getLogger(__name__)

HTTP_SERVICE_UNAVAILABLE = 503

# Wie lange ein Request auf eine freie Pool-Verbindung wartet
POOL_TIMEOUT = 30
# Erst nach so vielen Sekunden Leerlauf wird eine Verbindung vor der Nutzung
# per Roundtrip geprüft (z.B. nach Standby oder VPN-Abbruch)
IDLE_CHECK_AFTER = 10
COPY_BUFFER_SIZE = 256 * 1024


# ============================================================================
# KONFIGURATION
# ============================================================================

def parse_mode(text: str | None, *, directory: bool = False) -> int | None:
    """Wandelt eine oktale Rechte-Angabe ('644', '0755', '2775') in einen int.

    Leer/None bedeutet "nicht setzen": es gilt die umask des Servers. Rechte,
    mit denen sich der Eigentümer selbst aussperren würde, werden abgelehnt -
    neue Dateien/Ordner wären sonst sofort nach dem Anlegen unbenutzbar.
    """
    text = (text or "").strip()
    if not text:
        return None

    if len(text) not in (3, 4) or any(c not in "01234567" for c in text):
        raise ValueError(
            f"Ungültige Rechte {text!r}: erwartet werden 3-4 Oktalziffern, z.B. 644"
        )

    mode = int(text, 8)
    required = 0o700 if directory else 0o600
    if mode & required != required:
        kind = "Ordner" if directory else "Dateien"
        raise ValueError(
            f"Ungültige Rechte {text!r} für {kind}: der Eigentümer braucht "
            f"mindestens {required:o}"
        )
    return mode


@dataclass
class SFTPConfig:
    """Konfiguration für SFTP-Verbindung"""
    host: str
    remote_path: str
    port: int = 22
    user: str | None = None
    keyfile: str | None = None
    pool_size: int = 3
    connection_timeout: int = 10
    # Rechte für neu angelegte Dateien/Ordner, None = umask des Servers
    file_mode: int | None = None
    dir_mode: int | None = None
    # Passwort des SSH-Keys. Nur im Arbeitsspeicher, nie in Logs/Konfiguration.
    passphrase: str | None = field(default=None, repr=False)

    @classmethod
    def from_ssh_config(cls, host: str, ssh_config_path: str = "~/.ssh/config",
                        remote_path: str = "/tmp", pool_size: int = 3, logger=None):
        """Lädt Config aus SSH-Konfigurationsdatei"""
        log = logger or _logger
        try:
            data = ssh_helper.get_data_for_host(
                ssh_conf_file=ssh_config_path, host=host
            )
            identityfile = data.get("identityfile")
            return cls(
                host=data.get("hostname", host),
                port=int(data.get("port", "22")),
                keyfile=str(Path(identityfile).expanduser()) if identityfile else None,
                user=data.get("user") or getpass.getuser(),
                remote_path=remote_path,
                pool_size=pool_size
            )
        except Exception as e:
            log.error(f"Fehler beim Lesen der SSH-Konfiguration: {e}")
            raise


# ============================================================================
# PASSWORTGESCHÜTZTE SSH-KEYS
# ============================================================================

_KEY_CLASSES = (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey)


class PassphraseRequiredError(Exception):
    """Login gescheitert, und der SSH-Key ist mit einem Passwort geschützt"""

    def __init__(self, keyfile: str):
        super().__init__(f"SSH-Key ist mit einem Passwort geschützt: {keyfile}")
        self.keyfile = keyfile


class _UnknownHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    """Lehnt unbekannte Server ab, unterscheidbar von einem Login-Fehler"""

    def missing_host_key(self, client, hostname, key):
        raise ConnectionError(
            f"Server {hostname} steht nicht in ~/.ssh/known_hosts. "
            "Bitte einmal mit ssh verbinden."
        )


def _is_encrypted(keyfile: str) -> bool:
    for key_class in _KEY_CLASSES:
        try:
            key_class.from_private_key_file(keyfile)
        except paramiko.PasswordRequiredException:
            return True
        except Exception as e:
            _logger.debug(f"{keyfile} ist kein {key_class.__name__}: {e}")
        else:
            return False
    return False


def find_encrypted_key(keyfile: str | None) -> str | None:
    """Liefert den passwortgeschützten Key, der für den Login in Frage kommt.
    Ohne IdentityFile sind das wie bei ssh die Standard-Keys in ~/.ssh."""
    if keyfile:
        candidates = [Path(keyfile)]
    else:
        ssh_dir = Path("~/.ssh").expanduser()
        candidates = [ssh_dir / f"id_{name}" for name in ("ed25519", "ecdsa", "rsa")]

    for path in candidates:
        if path.is_file() and _is_encrypted(str(path)):
            return str(path)
    return None


def check_passphrase(keyfile: str, passphrase: str) -> bool:
    """Prüft lokal, ob das Passwort den Key entsperrt"""
    for key_class in _KEY_CLASSES:
        try:
            key_class.from_private_key_file(keyfile, password=passphrase)
        except Exception as e:
            _logger.debug(f"{keyfile} nicht als {key_class.__name__} lesbar: {e}")
        else:
            return True
    return False


# ============================================================================
# CONNECTION POOL
# ============================================================================

class SFTPConnectionPool:
    """Thread-sicherer Connection Pool für SFTP-Verbindungen.

    Die Queue enthält immer genau pool_size Plätze (abzüglich der gerade
    entnommenen). Ein Platz ist entweder (sftp, Zeitpunkt der letzten Nutzung)
    oder None - dann wird die Verbindung bei der nächsten Entnahme neu aufgebaut.
    So schrumpft der Pool nicht, wenn der Server zeitweise nicht erreichbar ist.
    """

    def __init__(self, config: SFTPConfig, logger=None):
        self.config = config
        self.pool: Queue = Queue(maxsize=config.pool_size)
        self._closed = False
        self._logger = logger or _logger

        self._logger.info(
            f"Initialisiere SFTP Connection Pool (Size: {config.pool_size})"
        )

        # Initialisiere Pool mit Verbindungen
        for i in range(config.pool_size):
            try:
                self.release(self._create_connection())
                self._logger.debug(f"Connection {i + 1}/{config.pool_size} erstellt")
            except PassphraseRequiredError:
                # Kein Fehler: GUI/CLI fragen nach dem Passwort und starten neu
                self.close()
                raise
            except Exception as e:
                self._logger.error(f"Fehler beim Erstellen von Connection {i + 1}: {e}")
                self.close()
                raise

    def _create_connection(self):
        """Erstellt eine neue SFTP-Verbindung"""
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(_UnknownHostKeyPolicy())

        # Lade bekannte Host-Keys (sicherer als AutoAddPolicy!)
        try:
            ssh.load_host_keys(str(Path("~/.ssh/known_hosts").expanduser()))
        except FileNotFoundError:
            self._logger.warning(
                "~/.ssh/known_hosts nicht gefunden. Verwende AutoAddPolicy (UNSICHER!)"
            )
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        try:
            ssh.connect(
                self.config.host,
                port=self.config.port,
                username=self.config.user,
                key_filename=self.config.keyfile,
                passphrase=self.config.passphrase,
                compress=True,
                timeout=self.config.connection_timeout
            )

            sftp = ssh.open_sftp()

            transport = ssh.get_transport()
            if transport:
                transport.set_keepalive(30)
                # Ohne NODELAY bremsen Nagle + Delayed ACK jeden Datenblock aus
                # (gemessen: Schreiben ca. 1 statt über 20 MB/s)
                transport.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            # Validiere Remote-Path
            try:
                sftp.stat(self.config.remote_path)
            except FileNotFoundError as e:
                raise ValueError(
                    f"Remote path nicht gefunden: {self.config.remote_path}"
                ) from e
        except paramiko.SSHException as e:
            transport = ssh.get_transport()
            # Der Host-Key ist erst nach dem Verbindungsaufbau bekannt: ab da
            # kann es nur noch am Login liegen (oder am falschen Host-Key).
            login_failed = (
                transport is not None
                and transport.host_key is not None
                and not transport.is_authenticated()
                and not isinstance(e, paramiko.BadHostKeyException)
            )
            ssh.close()
            if login_failed and self.config.passphrase is None:
                keyfile = find_encrypted_key(self.config.keyfile)
                if keyfile:
                    raise PassphraseRequiredError(keyfile) from e
            raise
        except Exception:
            ssh.close()
            raise

        return sftp

    @staticmethod
    def _is_connected(sftp):
        """Prüft ohne Netzwerk-Roundtrip, ob die Verbindung noch offen ist"""
        channel = sftp.get_channel()
        return not channel.closed and channel.get_transport().is_active()

    @staticmethod
    def _disconnect(sftp):
        """Schließt SFTP-Kanal und die SSH-Verbindung darunter.
        sftp.close() allein ließe die SSH-Verbindung offen."""
        try:
            transport = sftp.get_channel().get_transport()
            sftp.close()
            transport.close()
        except Exception as e:
            _logger.debug(f"Fehler beim Trennen ignoriert: {e}")

    def _is_usable(self, sftp, last_used):
        if not self._is_connected(sftp):
            return False
        if time.monotonic() - last_used < IDLE_CHECK_AFTER:
            return True
        try:
            sftp.stat('.')
            return True
        except Exception:
            return False

    def acquire(self):
        """Entnimmt eine geprüfte Verbindung aus dem Pool. Muss mit release()
        zurückgegeben werden."""
        if self._closed:
            raise RuntimeError("Connection Pool wurde bereits geschlossen")

        try:
            slot = self.pool.get(timeout=POOL_TIMEOUT)
        except Empty as e:
            self._logger.error("Pool timeout - alle Verbindungen belegt")
            raise DAVError(HTTP_SERVICE_UNAVAILABLE, "Server überlastet") from e

        if slot is not None:
            sftp, last_used = slot
            if self._is_usable(sftp, last_used):
                return sftp
            self._logger.warning("Verbindung tot, erstelle neue...")
            self._disconnect(sftp)

        try:
            return self._create_connection()
        except Exception as e:
            self._logger.error(f"Reconnect fehlgeschlagen: {e}")
            self.pool.put(None)  # Platz behalten, nächster Request versucht es erneut
            raise DAVError(
                HTTP_SERVICE_UNAVAILABLE, "SSH-Server nicht erreichbar"
            ) from e

    def release(self, sftp):
        """Gibt eine mit acquire() entnommene Verbindung zurück in den Pool"""
        if self._closed:
            self._disconnect(sftp)
        else:
            self.pool.put((sftp, time.monotonic()))

    @contextmanager
    def get_connection(self):
        """Context Manager für sichere Verbindungs-Nutzung.

        Fehler wie "Datei nicht gefunden" sind normale SFTP-Antworten und lassen
        die Verbindung intakt. Ob sie abgerissen ist, prüft acquire()."""
        sftp = self.acquire()
        try:
            yield sftp
        finally:
            self.release(sftp)

    def close(self):
        """Schließt alle Verbindungen im Pool. Gerade entnommene Verbindungen
        werden bei ihrer Rückgabe geschlossen."""
        self._logger.info("Schließe Connection Pool...")
        self._closed = True

        while True:
            try:
                slot = self.pool.get_nowait()
            except Empty:
                break
            if slot is not None:
                self._disconnect(slot[0])


# ============================================================================
# SCHREIB-/LESE-STREAMS
# ============================================================================

class _SFTPWriteFile:
    """
    Wrappt einen SFTP-Filehandle, der zum Schreiben geöffnet wurde.
    Gibt die Pool-Verbindung bei close() zurück (idempotent, da WsgiDAV
    close() sowohl selbst als auch über end_write() aufrufen kann).
    """

    def __init__(self, pool, sftp, remote_file):
        self._pool = pool
        self._sftp = sftp
        self._remote_file = remote_file
        self._closed = False

    def write(self, data):
        return self._remote_file.write(data)

    def writelines(self, lines):
        return self._remote_file.writelines(lines)

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._remote_file.close()
        finally:
            self._pool.release(self._sftp)


class _SFTPReadFile:
    """
    Wrappt einen SFTP-Filehandle, der zum Lesen geöffnet wurde.
    Streamt direkt vom SFTP-Server statt die komplette Datei vorher in
    den Speicher zu laden. Gibt die Pool-Verbindung bei close() zurück.
    """

    def __init__(self, pool, sftp, remote_file, name):
        self._pool = pool
        self._sftp = sftp
        self._remote_file = remote_file
        self._closed = False
        self.name = name

    def read(self, size=-1):
        return self._remote_file.read(size)

    def seek(self, offset, whence=0):
        return self._remote_file.seek(offset, whence)

    def tell(self):
        return self._remote_file.tell()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._remote_file.close()
        finally:
            self._pool.release(self._sftp)


# ============================================================================
# DAV RESOURCES
# ============================================================================

class _SFTPResourceMixin:
    """Gemeinsame Teile von Datei- und Verzeichnis-Ressource.

    WsgiDAV ruft für MKCOL, DELETE, MOVE, COPY und PROPPATCH Methoden der
    *Ressource* auf, nicht des Providers. Die SFTP-Arbeit selbst macht der
    Provider.
    """

    path: str
    provider: "SFTPProvider"
    attr: paramiko.SFTPAttributes

    def get_last_modified(self):
        return self.attr.st_mtime

    def get_creation_date(self):
        # SFTP (v3) überträgt kein Erstelldatum - die Änderungszeit ist die beste
        # verfügbare Näherung.
        return self.attr.st_mtime

    def set_last_modified(self, dest_path, time_stamp, *, dry_run):
        """Setzt die Änderungszeit (Epoch-Sekunden oder HTTP-Datum)"""
        seconds = (
            time_stamp
            if isinstance(time_stamp, int)
            else util.parse_time_string(time_stamp)
        )
        if seconds is None:
            raise DAVError(HTTP_BAD_REQUEST, f"Invalid time stamp: {time_stamp!r}")
        if not dry_run:
            self.provider.set_mtime(self.path, seconds)
        return True

    def delete(self):
        self.provider.delete(self.path)
        self.remove_all_locks(recursive=True)

    def support_recursive_move(self, dest_path):
        return True

    def move_recursive(self, dest_path):
        self.provider.move(self.path, dest_path)
        self.remove_all_locks(recursive=True)
        return []


class SFTPNonCollection(_SFTPResourceMixin, DAVNonCollection):
    """Datei-Ressource für WebDAV"""

    def __init__(self, path, environ, sftp_provider, file_attr):
        super().__init__(path, environ)
        self.provider = sftp_provider
        self.attr = file_attr
        self._write_file = None

    def begin_write(self, *, content_type=None):
        """Öffnet einen SFTP-Filehandle zum Schreiben (über den Connection Pool)"""
        self._write_file = self.provider.begin_write(self.path)
        return self._write_file

    def end_write(self, *, with_errors):
        """Wird von WsgiDAV nach begin_write aufgerufen (auch bei Fehlern,
        dann ggf. ohne close())"""
        if self._write_file is not None:
            self._write_file.close()
            self._write_file = None
        if not with_errors:
            # Größe/Zeit haben sich geändert - WsgiDAV schickt gleich den ETag
            self.attr = self.provider.get_attr(self.path)

    def get_content_length(self):
        return self.attr.st_size

    def get_etag(self):
        return f'{self.attr.st_size}-{int(self.attr.st_mtime)}'

    def support_etag(self):
        return True

    def support_ranges(self):
        return True

    def get_content(self):
        return self.provider.get_content_stream(self.path)

    def copy_move_single(self, dest_path, *, is_move):
        self.provider.copy_file(self.path, dest_path)


class SFTPCollection(_SFTPResourceMixin, DAVCollection):
    """Verzeichnis-Ressource für WebDAV"""

    def __init__(self, path, environ, sftp_provider, dir_attr, is_symlink=False):
        super().__init__(path, environ)
        self.provider = sftp_provider
        self.attr = dir_attr
        self._is_symlink = is_symlink

    def is_link(self):
        return self._is_symlink

    def get_member_names(self):
        return [member.name for member in self.get_member_list()]

    def get_member_list(self):
        return self.provider.list_members(self.path, self.environ)

    def get_descendants(self, *, depth="infinity", add_self=False, **kwargs):
        # Verlinkten Verzeichnissen nicht rekursiv folgen (Endlosschleifen);
        # copy_move_single() kopiert sie als Link.
        if self._is_symlink and depth == "infinity":
            return [self] if add_self else []
        return super().get_descendants(depth=depth, add_self=add_self, **kwargs)

    def create_empty_resource(self, name):
        """Erstellt eine leere Datei (für PUT/LOCK auf einen unbekannten Pfad)"""
        child_path = util.join_uri(self.path, name)
        self.provider.create_file(child_path)
        return self.provider.get_resource_inst(child_path, self.environ)

    def create_collection(self, name):
        """Erstellt ein Unterverzeichnis (MKCOL)"""
        self.provider.create_collection(util.join_uri(self.path, name))

    def support_recursive_delete(self):
        return True

    def delete(self):
        super().delete()
        return []

    def copy_move_single(self, dest_path, *, is_move):
        """Kopiert nur das Verzeichnis selbst, den Inhalt übernimmt WsgiDAV"""
        if self._is_symlink:
            self.provider.copy_symlink(self.path, dest_path)
        elif not self.provider.exists(dest_path, self.environ):
            # Rechte der Quelle übernehmen, falls keine konfiguriert sind
            self.provider.create_collection(
                dest_path, default_mode=self.attr.st_mode & 0o777
            )


# ============================================================================
# SFTP PROVIDER
# ============================================================================

class SFTPProvider(DAVProvider):
    """WebDAV Provider mit SFTP-Backend und Connection Pooling"""

    def __init__(self, config: SFTPConfig, logger=None):
        super().__init__()
        self.config = config
        self._logger = logger or _logger
        self.pool = SFTPConnectionPool(config, logger=self._logger)
        self._remote_root = posixpath.normpath(config.remote_path)
        self._logger.info(
            f"SFTPProvider initialisiert: {config.user}@{config.host}:{config.port}"
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.pool.close()

    def _to_remote_path(self, dav_path):
        """
        Konvertiert DAV-Pfad zu Remote-SFTP-Pfad.
        Lehnt Pfade ab, die '..' aus dem Remote-Root herausführen würden.
        """
        remote_path = posixpath.normpath(
            posixpath.join(self.config.remote_path, dav_path.lstrip('/'))
        )

        root_prefix = self._remote_root.rstrip('/') + '/'
        if remote_path != self._remote_root and not remote_path.startswith(root_prefix):
            self._logger.warning(
                f"Pfad-Traversal-Versuch abgewiesen: {dav_path!r} -> {remote_path!r}"
            )
            raise DAVError(HTTP_FORBIDDEN, "Access outside root is not allowed")

        return remote_path

    @contextmanager
    def _dav_errors(self, action, path):
        """Übersetzt SFTP-Fehler in passende WebDAV-Fehler"""
        try:
            yield
        except FileNotFoundError as e:
            self._logger.debug(f"{action}: nicht gefunden: {path}")
            raise DAVError(HTTP_NOT_FOUND, f"Path not found: {path}") from e
        except OSError as e:
            self._logger.error(f"{action} fehlgeschlagen für {path}: {e}")
            raise DAVError(HTTP_FORBIDDEN, str(e)) from e

    @contextmanager
    def _sftp(self, action, path):
        """Pool-Verbindung mit Fehlerübersetzung"""
        self._logger.debug(f"{action}: {path}")
        with self._dav_errors(action, path), self.pool.get_connection() as sftp:
            yield sftp

    # ------------------------------------------------------------------------
    # Lesen
    # ------------------------------------------------------------------------

    def get_resource_inst(self, path: str, environ: dict):
        """Gibt Ressourcen-Instanz für einen Pfad zurück (None: nicht vorhanden)"""
        self._logger.debug(f"get_resource_inst({path})")
        remote_path = self._to_remote_path(path)

        try:
            with self.pool.get_connection() as sftp:
                attr = sftp.lstat(remote_path)
                is_symlink = stat.S_ISLNK(attr.st_mode)
                if is_symlink:
                    attr = sftp.stat(remote_path)
        except FileNotFoundError:
            return None
        except OSError as e:
            self._logger.error(f"Zugriff auf {remote_path} fehlgeschlagen: {e}")
            raise DAVError(HTTP_FORBIDDEN, str(e)) from e

        return self._make_resource(path, environ, attr, is_symlink)

    def _make_resource(self, path, environ, attr, is_symlink):
        if stat.S_ISDIR(attr.st_mode):
            return SFTPCollection(path, environ, self, attr, is_symlink)
        if stat.S_ISREG(attr.st_mode):
            return SFTPNonCollection(path, environ, self, attr)
        # Sockets, FIFOs, Geräte: über WebDAV nicht darstellbar, Lesen kann hängen
        return None

    def list_members(self, path, environ):
        """Listet ein Verzeichnis. Die Attribute kommen direkt mit der Liste,
        so ist kein zusätzlicher Roundtrip pro Datei nötig."""
        remote_path = self._to_remote_path(path)
        members = []

        with self._sftp("Verzeichnis lesen", remote_path) as sftp:
            for attr in sftp.listdir_attr(remote_path):
                name = attr.filename
                if name in (".", ".."):
                    continue
                is_symlink = stat.S_ISLNK(attr.st_mode)
                if is_symlink:
                    try:
                        attr = sftp.stat(posixpath.join(remote_path, name))
                    except OSError as e:
                        self._logger.debug(f"Überspringe defekten Link {name}: {e}")
                        continue
                member = self._make_resource(
                    util.join_uri(path, name), environ, attr, is_symlink
                )
                if member is not None:
                    members.append(member)

        return members

    def get_attr(self, path):
        """Liest die aktuellen Attribute (folgt Symlinks)"""
        remote_path = self._to_remote_path(path)
        with self._sftp("Attribute lesen", remote_path) as sftp:
            return sftp.stat(remote_path)

    def get_content_stream(self, path):
        """
        Öffnet einen SFTP-Filehandle zum direkten Lesen (Streaming statt
        die komplette Datei vorher in den Speicher zu laden).
        Die Pool-Verbindung wird bis close() gehalten und danach zurückgegeben.
        """
        sftp, remote_file = self._open_stream(path, "rb")
        return _SFTPReadFile(self.pool, sftp, remote_file, name=path)

    # ------------------------------------------------------------------------
    # Schreiben
    # ------------------------------------------------------------------------

    def begin_write(self, path):
        """
        Öffnet einen SFTP-Filehandle zum direkten Schreiben.
        Die Pool-Verbindung wird bis close() gehalten und danach zurückgegeben.
        """
        sftp, remote_file = self._open_stream(path, "wb")
        return _SFTPWriteFile(self.pool, sftp, remote_file)

    def _open_stream(self, path, mode):
        remote_path = self._to_remote_path(path)
        self._logger.debug(f"Öffne {remote_path} ({mode})")

        sftp = self.pool.acquire()
        try:
            with self._dav_errors("Öffnen", remote_path):
                return sftp, sftp.open(remote_path, mode)
        except BaseException:
            self.pool.release(sftp)
            raise

    def create_file(self, path):
        """Erstellt eine leere Datei mit den konfigurierten Rechten"""
        remote_path = self._to_remote_path(path)
        with self._sftp("Datei anlegen", remote_path) as sftp:
            with sftp.open(remote_path, "wb"):
                pass
            self._apply_mode(sftp, remote_path, self.config.file_mode)

    def create_collection(self, path, default_mode=None):
        """Erstellt ein Verzeichnis mit den konfigurierten Rechten (sonst
        default_mode, sonst umask des Servers)"""
        mode = self.config.dir_mode
        if mode is None:
            mode = default_mode
        remote_path = self._to_remote_path(path)
        with self._sftp("Ordner anlegen", remote_path) as sftp:
            sftp.mkdir(remote_path)
            self._apply_mode(sftp, remote_path, mode)

    def _apply_mode(self, sftp, remote_path, mode):
        """Setzt Rechte explizit per chmod, da beim Anlegen die umask des
        Servers dazwischenfunkt."""
        if mode is None:
            return
        try:
            # Ein vom Elternordner geerbtes setgid-Bit (gemeinsame
            # Gruppenordner) darf durch das chmod nicht verloren gehen.
            inherited = sftp.stat(remote_path).st_mode & 0o7000
            sftp.chmod(remote_path, mode | inherited)
        except OSError as e:
            # Manche Dateisysteme kennen kein chmod - die Datei ist trotzdem da
            self._logger.warning(
                f"Rechte {mode:o} für {remote_path} nicht gesetzt: {e}"
            )

    def set_mtime(self, path, seconds):
        """Setzt die Änderungszeit, die Zugriffszeit bleibt unverändert"""
        remote_path = self._to_remote_path(path)
        with self._sftp("Änderungszeit setzen", remote_path) as sftp:
            atime = sftp.stat(remote_path).st_atime
            sftp.utime(remote_path, (atime, seconds))

    def delete(self, path):
        """Löscht Datei oder Verzeichnis (rekursiv)"""
        remote_path = self._to_remote_path(path)
        if remote_path == self._remote_root:
            raise DAVError(HTTP_FORBIDDEN, "Root must not be deleted")

        with self._sftp("Löschen", remote_path) as sftp:
            # lstat: bei einem Link nur den Link löschen, nie das Ziel
            if stat.S_ISDIR(sftp.lstat(remote_path).st_mode):
                self._delete_recursive(sftp, remote_path)
            else:
                sftp.remove(remote_path)

    def _delete_recursive(self, sftp, remote_dir):
        for attr in sftp.listdir_attr(remote_dir):
            if attr.filename in ('.', '..'):
                continue
            item_path = posixpath.join(remote_dir, attr.filename)
            if stat.S_ISDIR(attr.st_mode):
                self._delete_recursive(sftp, item_path)
            else:
                sftp.remove(item_path)
        sftp.rmdir(remote_dir)

    def move(self, src_path, dest_path):
        """Verschiebt/Benennt um. Ein vorhandenes Ziel hat WsgiDAV vorher
        gelöscht (oder den Request abgelehnt)."""
        remote_src = self._to_remote_path(src_path)
        remote_dest = self._to_remote_path(dest_path)
        with self._sftp("Verschieben", remote_src) as sftp:
            sftp.rename(remote_src, remote_dest)

    def copy_file(self, src_path, dest_path):
        """Kopiert eine einzelne Datei samt Änderungszeit"""
        remote_src = self._to_remote_path(src_path)
        remote_dest = self._to_remote_path(dest_path)
        with self._sftp("Kopieren", remote_src) as sftp:
            attr = sftp.stat(remote_src)
            mode = self.config.file_mode
            if mode is None:
                mode = attr.st_mode & 0o777
            with (
                sftp.open(remote_src, 'rb') as f_src,
                sftp.open(remote_dest, 'wb') as f_dest,
            ):
                # Rechte vor dem Inhalt setzen, damit private Dateien nicht
                # zwischenzeitlich lesbar sind
                self._apply_mode(sftp, remote_dest, mode)
                shutil.copyfileobj(f_src, f_dest, COPY_BUFFER_SIZE)
            sftp.utime(remote_dest, (attr.st_atime, attr.st_mtime))

    def copy_symlink(self, src_path, dest_path):
        """Kopiert einen Symlink als Symlink"""
        remote_src = self._to_remote_path(src_path)
        remote_dest = self._to_remote_path(dest_path)
        with self._sftp("Link kopieren", remote_src) as sftp:
            sftp.symlink(sftp.readlink(remote_src), remote_dest)
