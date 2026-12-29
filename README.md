# PyDAVSFTP - WebDAV SFTP Bridge

A Python-based WebDAV server that bridges remote SFTP filesystems, allowing you to access and manage files on remote SSH servers through the WebDAV protocol. Perfect for integrating legacy systems with modern file management tools.

## Features

- **WebDAV Protocol Support**: Access remote files through any WebDAV-compatible client
- **SFTP Backend**: Connect to any SSH/SFTP server using standard SSH configuration
- **Connection Pooling**: Thread-safe connection management for optimal performance
- **GUI Application**: User-friendly interface built with Tkinter
- **Command-Line Interface**: Full CLI for scripting, headless servers, or scheduled/autostart deployments
- **Windows Explorer without admin rights**: Open the share by address, no drive mapping needed
- **Modification Times**: File and folder timestamps are shown and preserved like on a local filesystem
- **Permission Mask**: Choose which permissions new files and folders get on the remote server
- **Configuration Persistence**: Save and restore your settings
- **Autostart Support**: Launch the server automatically on application start
- **Real-time Logging**: Monitor server activity and troubleshoot issues
- **File Operations**: Full support for create, read, update, delete, move, and copy operations

## Requirements

- Python 3.12 or higher
- SSH key-based authentication configured
- Basic understanding of SSH configuration

## Installation

1. Clone or download this repository:
```bash
git clone <repository-url>
cd PyDAVSFTP
```

2. Install dependencies:
```bash
pip install .
```

3. Verify your SSH configuration:
```bash
# Ensure your SSH keys are in place
ls -la ~/.ssh/config
ls -la ~/.ssh/id_rsa  # or your key file
```

## Quick Start

### GUI Mode (Recommended)

1. Run the application:
```bash
python main.py
```

2. Configure your connection:
   - **SSH Config File**: Path to your SSH configuration (default: `~/.ssh/config`)
   - **Host**: Select a host from your SSH config
   - **Remote Path**: The directory to expose via WebDAV (default: `/tmp`)
   - **Pool Size**: Number of SFTP connections (default: 3)
   - **WebDAV Port**: Listen port (default: 8080)
   - **Permissions for new files/folders**: Optional, see [Permissions](#permissions-of-new-files-and-folders)

3. Click "Start" to launch the server

4. Access your files via WebDAV:
   - Windows File Explorer: `\\localhost@8080\DavWWWRoot` in the address bar
   - Any other WebDAV client: `http://localhost:8080`
   - Both addresses are shown in the log after starting

### Command-Line Mode

For scripting, headless servers, or scheduled/autostart deployments (no GUI needed), use `cli.py`:

```bash
python cli.py --host myserver
```

`--host` is the only required argument (a host name from your SSH config). All other options have sensible defaults:

```bash
python cli.py \
  --host myserver \
  --ssh-config ~/.ssh/config \
  --remote-path /home/user/files \
  --port 8080 \
  --pool-size 3 \
  --connection-timeout 10 \
  --file-mode 640 \
  --dir-mode 750 \
  --log-level INFO
```

Run `python cli.py --help` for the full list of options. Stop the server with `Ctrl+C` (or `SIGTERM`, e.g. from a service manager) - the connection pool is closed automatically.

## Configuration

### SSH Configuration Setup

Ensure your `~/.ssh/config` file includes your remote host:

```
Host myserver
    HostName example.com
    User myusername
    IdentityFile ~/.ssh/id_rsa
    Port 22
```

### Password-protected SSH Keys

If the key has a passphrase, there are two ways:

- **Enter it when starting**: the GUI opens a password dialog, the CLI prompts in the terminal. The passphrase is kept in memory only, never written to the configuration or the log. The GUI remembers it per key until you close the application, so several connections using the same key ask only once.
- **SSH agent**: if a running agent (OpenSSH agent or Pageant) already holds the key, you are not asked. The CLI needs this when it runs without a terminal, e.g. from the Windows Task Scheduler or systemd.

### Application Settings

**SSH Configuration**:
- Path to your SSH config file
- Host selection from available SSH hosts
- Remote path to expose

**WebDAV Server**:
- Custom port (1024-65535)

**Connection Pool**:
- Pool size (1-10 connections)
- Higher values support more concurrent operations

#### Permissions of new files and folders

By default the remote server decides (its `umask`). To set permissions explicitly, enter them in octal notation in the GUI ("Rechte für neue Dateien/Ordner auf dem Server", with a readable preview such as `rw-r-----`) or pass `--file-mode` / `--dir-mode`:

| Purpose | Files | Folders |
|---|---|---|
| Private | `600` | `700` |
| Group may read | `640` | `750` |
| Group may write | `660` | `770` |
| Everyone may read | `644` | `755` |

- Applies to newly created files and folders only. Overwriting an existing file keeps its permissions.
- The owner always needs at least `600` (files) or `700` (folders); other values are rejected.
- A setgid bit inherited from the parent folder (shared group folders) is kept.
- Copies made on the server (WebDAV `COPY`) use the configured permissions, or those of the source if none are configured.

**Autostart**:
- Enable automatic server startup
- Server and UI minimize on launch

## Usage

### From GUI

The GUI provides intuitive controls for all operations:
- Start/Stop the server with a single button
- Browse and select SSH hosts
- Monitor server status and logs in real-time
- Save configuration for future sessions

### From WebDAV Clients

Once the server is running, connect using any WebDAV client:

**Windows File Explorer**:

Enter this in the address bar (adjust the port):

```
\\localhost@8080\DavWWWRoot
```

No drive letter, `net use` or admin rights are needed, so this also works where group policies block drive mapping. To keep it handy, pin the folder to Quick Access or create a shortcut to it. The `http://` address opens a read-only listing in the web browser instead.

> **Known Windows limitation**: Explorer accesses WebDAV through the Windows `WebClient` service, which limits transfers to **50 MB per file** by default (`FileSizeLimitInBytes` under `HKLM\SYSTEM\CurrentControlSet\Services\WebClient\Parameters`). Changing it requires admin rights and a restart of the service. The limit is on the Windows side and does not affect other WebDAV clients.

**macOS Finder**:
1. Go → Connect to Server
2. Enter: `http://localhost:8080`

**Linux (Nautilus/Dolphin)**:
1. Enter location: `dav://localhost:8080`

**Third-party Applications**:
- Any application supporting WebDAV (OnlyOffice, LibreOffice, etc.)

## Architecture

### Connection Pool

The application maintains a pool of persistent SFTP connections:
- Pre-initialized connections reduce latency
- Thread-safe resource management
- Automatic connection recovery, also after the server was unreachable for a while
- Keepalive monitoring prevents timeout

### WebDAV Provider

Maps WebDAV operations to SFTP filesystem operations:
- `GET` → Read files
- `PUT` → Write files
- `PROPFIND` → List directories
- `DELETE` → Remove files/folders
- `MOVE` → Rename or move
- `COPY` → Duplicate files/folders
- `MKCOL` → Create directories

### Modification Times

- Files and folders report their remote modification time.
- Times sent by the client are applied on the server, so copied files keep their original date. Supported are the Windows Explorer (`Win32LastModifiedTime`), clients that set `getlastmodified`, and the `X-OC-Mtime` upload header.
- SFTP does not transfer a creation date. The modification time is reported instead.

### GUI Components

Built with Tkinter for cross-platform compatibility:
- Status monitoring
- SSH configuration management
- Real-time logging
- Configuration persistence

## Troubleshooting

### Connection Errors

**Error: "SSH Config could not be loaded"**
- Verify SSH config file exists: `~/.ssh/config`
- Check file permissions: `chmod 600 ~/.ssh/config`
- Ensure format is correct (no trailing spaces)

**Error: "Remote path not found"**
- Verify the path exists on the remote server: `ssh user@host "ls -la /path"`
- Ensure user has read/write permissions

**Error: "Pool timeout - all connections busy"**
- Increase pool size in settings
- Reduce concurrent WebDAV operations
- Check if remote server has connection limits

### Authentication Issues

**Error: "Permission denied (publickey)"**
- Verify SSH key permissions: `chmod 600 ~/.ssh/id_rsa`
- Test SSH connection: `ssh -i ~/.ssh/id_rsa user@host`
- Check SSH agent: `ssh-add ~/.ssh/id_rsa`

**Error: "Server ... steht nicht in ~/.ssh/known_hosts"**
- Connect once with `ssh myserver` and confirm the host key

### Performance Issues

**Slow file transfers**:
- Compression is enabled by default (helps with network latency)
- Reduce pool size if memory is limited
- Check remote server load and network connectivity

**Frequent connection timeouts**:
- Increase `connection_timeout` in `SFTPConfig`
- Verify network stability
- Check firewall rules

### Windows Explorer Issues

**`\\localhost@8080\DavWWWRoot` is not found**:
- Check that the server is running and the port matches: `http://localhost:8080` must show a listing in the browser
- The `WebClient` service must be available. Windows client editions include it and start it on demand; Windows Server editions need the "WebDAV Redirector" feature. The first access after login can take a few seconds.

**Files over 50 MB fail to copy**:
- This is the default limit of the Windows `WebClient` service, see [From WebDAV Clients](#from-webdav-clients)

**Folders or files cannot be created**:
- Check the log: "Permission denied" means that the SSH user has no write permission in that remote directory

## Configuration Files

- **Config Location**: 
  - Windows: `%LOCALAPPDATA%\ThaDAVSFTP\ThaDAVSFTP.config`
  - Linux/macOS: `~/.config/ThaDAVSFTP/ThaDAVSFTP.config`

- **Format**: JSON

Example configuration:
```json
{
    "connections": [
        {
            "ssh_config_file": "~/.ssh/config",
            "host": "myserver",
            "remote_path": "/home/user/files",
            "pool_size": 3,
            "webdav_port": 8080,
            "file_mode": "640",
            "dir_mode": "750",
            "autostart": false
        }
    ]
}
```

Leave `file_mode` / `dir_mode` empty (`""`) to use the server's default. A `drive_letter` entry from older versions is ignored.

## Security Considerations

- **No authentication**: By default, WebDAV access is unrestricted (local connections only)
- **SSH key-based auth**: Relies on SSH key authentication for remote access
- **Known hosts verification**: Validates remote server identity using `~/.ssh/known_hosts`. If that file does not exist, **any host key is accepted** (a warning is logged) - connect once with `ssh` to create it
- **Local binding**: Server binds to localhost only (not accessible from network)

For production use:
- Restrict network access via firewall
- Consider implementing WebDAV authentication
- Use VPN for remote access
- Keep SSH keys secure and backed up

## Dependencies

- **paramiko**: SSH protocol implementation (also used to parse `~/.ssh/config`)
- **WsgiDAV**: WebDAV server framework
- **cheroot**: WSGI HTTP server
- **tkinter**: GUI (usually included with Python)

See `pyproject.toml` for exact versions, or install the `dev` extra to additionally get `pytest`, `ruff`, and `mypy` for development.

## Advanced Usage

### Custom SFTP Configuration

For CLI/scripted usage, all connection settings are exposed as `cli.py` arguments (see [Command-Line Mode](#command-line-mode)) - no source editing required.

To embed the server in your own Python code instead, construct `SFTPConfig` directly:

```python
from webdav_server import create_server
from webdav_sftp import SFTPConfig, SFTPProvider

config = SFTPConfig(
    host="example.com",
    user="username",
    keyfile="/path/to/key",
    remote_path="/var/data",
    port=2222,
    pool_size=5,
    connection_timeout=15,
    file_mode=0o640,
    dir_mode=0o750,
)
with SFTPProvider(config) as provider:
    create_server(provider, port=8080).start()
```

### Logging

- **GUI**: Adjust the level in `main.py`'s `logging.basicConfig(level=logging.INFO, ...)` call.
- **CLI**: Use `--log-level DEBUG` (or `WARNING`/`ERROR`) - no source editing needed.

## Development

Install dev dependencies and run the test suite:

```bash
pip install -e ".[dev]"
pytest
ruff check .
mypy .
```

Git hooks (ruff + mypy on commit, pytest on push) einrichten:

```bash
pre-commit install --hook-type pre-commit --hook-type pre-push
```

## License

Copyright 2025-2026 vaultecki and contributors

PyDAVSFTP is licensed under the [Apache License 2.0](LICENSE).

The dependencies have their own licenses, mostly MIT, BSD and Apache-2.0. The exception is **paramiko**, which is licensed under the **LGPL**. Using the tool creates no obligations, but passing it on together with its dependencies does, for example as an `.exe`. The full list and what to observe: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## Contributing

Contributions are welcome! Please submit issues and pull requests.

## Support

For issues, questions, or suggestions, please open an issue on the project repository.

