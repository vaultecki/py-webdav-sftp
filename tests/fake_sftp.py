"""In-memory Fake für paramiko.SFTPClient - genug Oberfläche für die Tests von
webdav_sftp.py"""
import errno
import io
import stat as stat_module
from dataclasses import dataclass

DEFAULT_MTIME = 1_000_000_000


@dataclass
class FakeAttr:
    st_mode: int
    st_size: int = 0
    st_mtime: int = DEFAULT_MTIME
    st_atime: int = DEFAULT_MTIME
    filename: str = ""


class FakeChannel:
    """Kanal und Transport in einem"""

    closed = False

    def get_transport(self):
        return self

    def is_active(self):
        return not self.closed

    def close(self):
        self.closed = True


class _FakeSFTPFile(io.BytesIO):
    """BytesIO, das beim close() den Inhalt zurück ins Fake-Dateisystem schreibt."""

    def __init__(self, fs, path, writing, initial=b""):
        super().__init__(initial)
        self._fs = fs
        self._path = path
        self._writing = writing

    def close(self):
        if self._writing and not self.closed:
            self._fs.files[self._path] = self.getvalue()
        super().close()


class FakeSFTP:
    """Simuliert genug von paramiko.SFTPClient, um SFTPProvider ohne echtes SSH
    zu testen."""

    def __init__(self, dirs=None, files=None):
        self.dirs = set(dirs or set())
        self.files = dict(files or {})
        self.links = {}  # Pfad -> Zielpfad (absolut)
        self.modes = {}  # nur abweichende Rechte
        self.mtimes = {}
        self.channel = FakeChannel()

    def get_channel(self):
        return self.channel

    def lstat(self, path):
        if path in self.links:
            return FakeAttr(st_mode=stat_module.S_IFLNK | 0o777)
        mtime = self.mtimes.get(path, DEFAULT_MTIME)
        if path in self.dirs or path == ".":
            mode = self.modes.get(path, 0o755)
            return FakeAttr(st_mode=stat_module.S_IFDIR | mode, st_mtime=mtime)
        if path in self.files:
            mode = self.modes.get(path, 0o644)
            return FakeAttr(
                st_mode=stat_module.S_IFREG | mode,
                st_size=len(self.files[path]),
                st_mtime=mtime,
            )
        raise FileNotFoundError(errno.ENOENT, path)

    def stat(self, path):
        return self.lstat(self.links.get(path, path))

    def listdir_attr(self, path):
        path = self.links.get(path, path)
        prefix = path.rstrip("/") + "/"
        result = []
        for p in sorted([*self.dirs, *self.files, *self.links]):
            name = p.removeprefix(prefix)
            if p.startswith(prefix) and name and "/" not in name:
                attr = self.lstat(p)
                attr.filename = name
                result.append(attr)
        return result

    def mkdir(self, path):
        if path in self.dirs or path in self.files:
            raise OSError(f"{path} existiert bereits")
        self.dirs.add(path)

    def rmdir(self, path):
        if path not in self.dirs:
            raise FileNotFoundError(errno.ENOENT, path)
        if self.listdir_attr(path):
            raise OSError(f"{path} ist nicht leer")
        self.dirs.discard(path)

    def remove(self, path):
        if path in self.links:
            del self.links[path]
        elif path in self.files:
            del self.files[path]
        else:
            raise FileNotFoundError(errno.ENOENT, path)

    def rename(self, src, dst):
        self.lstat(src)

        def moved(p):
            return dst + p[len(src):] if p == src or p.startswith(src + "/") else p

        self.dirs = {moved(p) for p in self.dirs}
        for name in ("files", "links", "modes", "mtimes"):
            old = getattr(self, name)
            setattr(self, name, {moved(p): v for p, v in old.items()})

    def chmod(self, path, mode):
        self.modes[path] = mode

    def utime(self, path, times):
        self.mtimes[path] = times[1]

    def symlink(self, source, dest):
        self.links[dest] = source

    def readlink(self, path):
        return self.links[path]

    def open(self, path, mode="r"):
        if "w" in mode:
            self.files.setdefault(path, b"")
            return _FakeSFTPFile(self, path, writing=True)
        if path not in self.files:
            raise FileNotFoundError(errno.ENOENT, path)
        return _FakeSFTPFile(self, path, writing=False, initial=self.files[path])

    def close(self):
        self.channel.close()
