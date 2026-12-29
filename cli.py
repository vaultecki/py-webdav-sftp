#!/usr/bin/env python3
"""
Kommandozeilen-Version von PyDAVSFTP - startet den WebDAV-SFTP-Server ohne GUI.
Geeignet für Scripting, Server-Deployments oder Autostart (z.B. via
Windows-Aufgabenplanung oder systemd), wo keine Tkinter-Oberfläche gewünscht ist.
"""
import argparse
import getpass
import logging
import signal
import sys

from webdav_server import access_urls, create_server
from webdav_sftp import (
    PassphraseRequiredError,
    SFTPConfig,
    SFTPProvider,
    check_passphrase,
    parse_mode,
)

_logger = logging.getLogger(__name__)

PASSPHRASE_ATTEMPTS = 3


def _mode_arg(directory):
    def convert(text):
        try:
            return parse_mode(text, directory=directory)
        except ValueError as e:
            raise argparse.ArgumentTypeError(str(e)) from e

    return convert


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="pydavsftp",
        description="WebDAV-Server mit SFTP-Backend - verbindet einen entfernten "
                     "SSH/SFTP-Server per WebDAV (z.B. für den Windows-Explorer).",
    )
    parser.add_argument(
        "--host", required=True,
        help="Host-Name aus der SSH-Config (z.B. 'myserver' aus ~/.ssh/config)",
    )
    parser.add_argument(
        "--ssh-config", default="~/.ssh/config",
        help="Pfad zur SSH-Config-Datei (Default: ~/.ssh/config)",
    )
    parser.add_argument(
        "--remote-path", default="/tmp",
        help="Freizugebendes Verzeichnis auf dem Remote-Server (Default: /tmp)",
    )
    parser.add_argument(
        "--port", type=int, default=8080,
        help="WebDAV-Port, an localhost gebunden (Default: 8080)",
    )
    parser.add_argument(
        "--pool-size", type=int, default=3,
        help="Anzahl paralleler SFTP-Verbindungen im Pool (Default: 3)",
    )
    parser.add_argument(
        "--connection-timeout", type=int, default=10,
        help="SSH-Verbindungs-Timeout in Sekunden (Default: 10)",
    )
    parser.add_argument(
        "--file-mode", type=_mode_arg(directory=False), default=None, metavar="OCTAL",
        help="Rechte für neu angelegte Dateien, z.B. 644 "
             "(Default: umask des Servers)",
    )
    parser.add_argument(
        "--dir-mode", type=_mode_arg(directory=True), default=None, metavar="OCTAL",
        help="Rechte für neu angelegte Ordner, z.B. 755 "
             "(Default: umask des Servers)",
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log-Level (Default: INFO)",
    )
    return parser.parse_args(argv)


def ask_passphrase(keyfile):
    """Fragt verdeckt nach dem Passwort des SSH-Keys"""
    if not sys.stdin or not sys.stdin.isatty():
        raise RuntimeError(
            f"Der SSH-Key {keyfile} ist mit einem Passwort geschützt, und ohne "
            "Terminal ist keine Eingabe möglich. Bitte einen SSH-Agent verwenden."
        )
    for _ in range(PASSPHRASE_ATTEMPTS):
        passphrase = getpass.getpass(f"Passwort für SSH-Key {keyfile}: ")
        if check_passphrase(keyfile, passphrase):
            return passphrase
        print("Falsches Passwort.", file=sys.stderr)
    raise RuntimeError(f"Falsches Passwort für SSH-Key {keyfile}")


def open_provider(config):
    """Baut die SSH-Verbindungen auf, fragt nur bei Bedarf nach dem Passwort"""
    try:
        return SFTPProvider(config)
    except PassphraseRequiredError as e:
        config.passphrase = ask_passphrase(e.keyfile)
        return SFTPProvider(config)


def run(args):
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    try:
        config = SFTPConfig.from_ssh_config(
            host=args.host,
            ssh_config_path=args.ssh_config,
            remote_path=args.remote_path,
            pool_size=args.pool_size,
        )
        config.connection_timeout = args.connection_timeout
        config.file_mode = args.file_mode
        config.dir_mode = args.dir_mode
    except Exception as e:
        _logger.critical(f"Fehler beim Initialisieren: {e}")
        _logger.critical("Bitte SSH-Konfiguration überprüfen!")
        return 1

    try:
        provider = open_provider(config)
    except (KeyboardInterrupt, EOFError):
        _logger.info("Abgebrochen")
        return 1
    except Exception as e:
        _logger.critical(f"SSH-Verbindung fehlgeschlagen: {e}")
        return 1

    # Ab hier ist der Pool offen - garantiert schließen, egal wie der Server endet.
    with provider:
        server = create_server(provider, args.port)

        def handle_sigterm(signum, frame):
            raise KeyboardInterrupt()

        signal.signal(signal.SIGTERM, handle_sigterm)

        try:
            # prepare() bindet den Socket - erst danach ist der Server erreichbar
            server.prepare()

            _logger.info("=" * 60)
            _logger.info("WebDAV-SFTP Server gestartet")
            for url in access_urls(args.port):
                _logger.info(f"Adresse: {url}")
            _logger.info(f"Backend: {config.user}@{config.host}:{config.remote_path}")
            _logger.info(f"Connection Pool: {config.pool_size} Verbindungen")
            _logger.info("=" * 60)

            server.serve()
        except KeyboardInterrupt:
            _logger.info("Server wird gestoppt...")
        except OSError as e:
            _logger.critical(f"Server konnte nicht gestartet werden: {e}")
            return 1
        finally:
            server.stop()

    _logger.info("Auf Wiedersehen!")
    return 0


def main(argv=None):
    args = parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
