# Third-Party Licenses

PyDAVSFTP itself is licensed under the [Apache License 2.0](LICENSE). It uses the
packages below. This repository does not contain their code: `pip` downloads them
from PyPI during installation, each under its own license.

As of December 2026, taken from the package metadata and the license files shipped
with the packages. Newer versions may change their license.

## Summary

- All dependencies can be used together with this Apache-2.0 project, privately and
  commercially.
- **paramiko is the only runtime dependency with a copyleft license (LGPL).** It is
  used unmodified as a separate library, so the LGPL does not extend to the
  PyDAVSFTP source code.
- Using the tool, also within a company, creates no obligations. Obligations arise
  when you **pass on** a copy that includes the dependencies, see
  [Redistribution](#redistribution).

This is a technical overview, not legal advice.

## Runtime dependencies

| Package | License | Needed by |
|---|---|---|
| [paramiko](https://github.com/paramiko/paramiko) | **LGPL-2.1-or-later** | direct |
| [WsgiDAV](https://github.com/mar10/wsgidav) | MIT | direct |
| [cheroot](https://github.com/cherrypy/cheroot) | BSD-3-Clause | direct |
| [bcrypt](https://github.com/pyca/bcrypt) | Apache-2.0 | paramiko |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 OR BSD-3-Clause | paramiko |
| [invoke](https://github.com/pyinvoke/invoke) | BSD-2-Clause | paramiko |
| [PyNaCl](https://github.com/pyca/pynacl) | Apache-2.0 | paramiko |
| [cffi](https://github.com/python-cffi/cffi) | MIT-0 | cryptography, PyNaCl |
| [pycparser](https://github.com/eliben/pycparser) | BSD-3-Clause | cffi |
| [defusedxml](https://github.com/tiran/defusedxml) | PSF-2.0 | WsgiDAV |
| [Jinja2](https://github.com/pallets/jinja) | BSD-3-Clause | WsgiDAV |
| [json5](https://github.com/dpranke/pyjson5) | Apache-2.0 | WsgiDAV |
| [passlib](https://passlib.readthedocs.io) | BSD-3-Clause | WsgiDAV |
| [PyYAML](https://github.com/yaml/pyyaml) | MIT | WsgiDAV |
| [MarkupSafe](https://github.com/pallets/markupsafe) | BSD-3-Clause | Jinja2 |
| [jaraco.functools](https://github.com/jaraco/jaraco.functools) | MIT | cheroot |
| [more-itertools](https://github.com/more-itertools/more-itertools) | MIT | cheroot |

Some of the binary packages on PyPI also contain compiled libraries: OpenSSL
(Apache-2.0) in cryptography, libsodium (ISC) in PyNaCl, LibYAML (MIT) in PyYAML.
The compiled Rust parts of cryptography and bcrypt include further Rust libraries
that are not listed here.

passlib and invoke include some source code from other projects. passlib lists its parts
under permissive terms (e.g. BSD, ISC, Beerware, Creative Commons) in its license file;
invoke includes, among others, a copy of PyYAML (MIT).

Python itself (PSF-2.0) and Tcl/Tk for the GUI (BSD-style) are not installed by this
project; they come with the Python installation.

## Development tools

Only installed with `pip install -e ".[dev]"` or by the pre-commit hooks. They are not
needed to run the tool and are not part of it.

| License | Packages |
|---|---|
| MIT | pytest, ruff, mypy, pre-commit, ast-serialize, cfgv, filelock, identify, iniconfig, librt, mypy_extensions, platformdirs, pluggy, python-discovery, virtualenv |
| BSD | colorama (Windows only), nodeenv, Pygments |
| Apache-2.0 | types-paramiko |
| Apache-2.0 OR BSD-2-Clause | packaging |
| PSF-2.0 | distlib, typing_extensions |
| MPL-2.0 | pathspec |

## Redistribution

**Source code only** (e.g. a fork): keep the [LICENSE](LICENSE) file and existing
copyright notices, and mark files you changed. The third-party packages are not
affected, because they are not included.

**Bundled with the dependencies** (e.g. a PyInstaller `.exe`, an installer, a container
image or a copied `venv`): additionally

1. include the license texts and copyright notices of all bundled packages. They are in
   the `*.dist-info` folders under `site-packages`. A bundled Python and Tcl/Tk have
   their own license texts, too.
2. for paramiko (LGPL-2.1, section 6):
   - state clearly that paramiko is included and is licensed under the LGPL, and
     include the LGPL text
   - provide or offer the source code of the paramiko version used, including any
     changes made to it
   - make it possible to replace paramiko with a modified version, and do not forbid
     reverse engineering for that purpose

   A single-file `.exe` makes replacing paramiko harder. A folder build with paramiko
   as separate files, or simply installing with `pip`, is easier to get right.
