"""Baut den WebDAV-HTTP-Server für einen SFTPProvider - gemeinsam genutzt von
GUI (main.py) und Kommandozeile (cli.py)."""
from cheroot import wsgi
from wsgidav.wsgidav_app import WsgiDAVApp

from webdav_sftp import SFTPProvider


def create_app(provider: SFTPProvider) -> WsgiDAVApp:
    return WsgiDAVApp({
        "provider_mapping": {"/": provider},
        # Keine WebDAV-Auth - der Server ist nur über localhost erreichbar
        "http_authenticator": {"domain_controller": None},
        "simple_dc": {"user_mapping": {"*": True}},
        # Änderungszeiten vom Client übernehmen:
        # - Windows-Explorer schickt Win32LastModifiedTime per PROPPATCH
        "hotfixes": {"emulate_win32_lastmod": True},
        # - andere Clients setzen getlastmodified per PROPPATCH ...
        "mutable_live_props": ["{DAV:}getlastmodified"],
        # - ... oder schicken beim Upload den Header X-OC-Mtime
        "honor_mtime_header": True,
        "verbose": 1,
        "logging": {"enable": True, "enable_loggers": []},
    })


def create_server(provider: SFTPProvider, port: int) -> wsgi.Server:
    """Server ist an localhost gebunden, aber noch nicht gestartet."""
    return wsgi.Server(
        bind_addr=("localhost", port),
        wsgi_app=create_app(provider),
        numthreads=10,
    )


def access_urls(port: int) -> list[str]:
    """Adressen zum Öffnen: allgemein und als UNC-Pfad für den Windows-Explorer"""
    return [f"http://localhost:{port}/", rf"\\localhost@{port}\DavWWWRoot"]
