# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Install a program that npm does not install, from a pinned release asset.

    python3 quality/install_tool.py lychee --dest "$RUNNER_TEMP/quality-tools"

The version, the asset URL for each platform and its SHA-256 are kept in quality/config/pins.json.
The asset is downloaded into memory (at most MAX_BYTES), and nothing is written unless its
SHA-256 matches. Only the one regular file whose name is the program's is taken from the archive,
and it is written under --dest with a name this module chooses, so no path inside the archive
decides where anything goes. The installed program must then report the pinned version, or it is
removed again.

Exit codes: 0 installed, 2 anything else (unknown tool or platform, download failure, checksum
mismatch, unexpected archive, wrong version).
"""
import argparse
import hashlib
import http.client
import io
import os
import platform
import re
import subprocess
import sys
import tarfile
import urllib.request

if __package__ in (None, ""):  # started as "python3 quality/install_tool.py"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quality import jsonc, tools  # noqa: E402

PINS = tools.CONFIG / "pins.json"
MAX_BYTES = 64 * 1024 * 1024
ATTEMPTS = 3
DIGEST = re.compile(r"^[0-9a-f]{64}$")
MACHINES = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}


class InstallError(Exception):
    """The program was not installed. The message says why."""


def platform_key(system=None, machine=None):
    """"linux-x86_64" or "darwin-arm64" style key for this machine, or None if it is not one we know."""
    system = (system or platform.system()).lower()
    machine = MACHINES.get((machine or platform.machine()).lower())
    if system not in ("linux", "darwin") or machine is None:
        return None
    return "%s-%s" % (system, machine)


def load_pins(path=PINS):
    """The pins file, checked: every asset has an https URL and a 64-character hex SHA-256."""
    try:
        pins = jsonc.load(str(path))
    except (OSError, ValueError) as error:
        raise InstallError("cannot read %s: %s" % (path, error))
    for name, pin in pins.items():
        for platform_name, asset in pin.get("assets", {}).items():
            if not str(asset.get("url", "")).startswith("https://"):
                raise InstallError("%s %s: the URL must start with https://" % (name, platform_name))
            if not DIGEST.match(str(asset.get("sha256", ""))):
                raise InstallError("%s %s: sha256 must be 64 lowercase hex characters" % (name, platform_name))
        if not pin.get("version") or not pin.get("member"):
            raise InstallError("%s: version and member are required" % name)
    return pins


def _read_all(response, url):
    chunks, total = [], 0
    while True:
        chunk = response.read(1024 * 1024)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > MAX_BYTES:
            raise InstallError("%s is larger than %d bytes" % (url, MAX_BYTES))
        chunks.append(chunk)


def download(url, opener, timeout=60):
    """The whole asset. A body shorter than its Content-Length is a cut connection: retried, then an error.

    http.client returns a short body from read(n) without complaint when the connection closes
    early, so the length is compared here rather than left to the checksum, which would then
    report a misleading mismatch.
    """
    problem = None
    for _ in range(ATTEMPTS):
        try:
            with opener(url, timeout=timeout) as response:
                headers = getattr(response, "headers", None)
                promised = headers.get("Content-Length") if headers is not None else None
                data = _read_all(response, url)
        except (OSError, http.client.HTTPException) as error:
            problem = "download failed: %s" % error
            continue
        if promised is not None and str(promised).isdigit() and len(data) != int(promised):
            problem = "download incomplete: %d of %s bytes arrived" % (len(data), promised)
            continue
        return data
    raise InstallError("%s (%s, %d attempts)" % (problem, url, ATTEMPTS))


def extract(data, member):
    """The bytes of the one regular file in a .tar.gz whose base name is member."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            candidates = [m for m in tar.getmembers() if os.path.basename(m.name.rstrip("/")) == member]
            if len(candidates) != 1:
                raise InstallError("the archive has %d entries named %s; expected exactly one" % (len(candidates), member))
            (entry,) = candidates
            parts = entry.name.replace("\\", "/").split("/")
            if entry.name.startswith(("/", "\\")) or ".." in parts:
                raise InstallError("the archive entry %r has an absolute or parent path" % entry.name)
            if not entry.isfile():
                raise InstallError("the archive entry %r is not a regular file" % entry.name)
            return tar.extractfile(entry).read()
    except (tarfile.TarError, EOFError, OSError) as error:
        raise InstallError("the download is not a readable .tar.gz: %s" % error)


def install(name, dest, platform=None, pins=None, opener=None):
    """Install one pinned program into dest. Returns its path. Raises InstallError."""
    pins = load_pins() if pins is None else pins
    if name not in pins:
        raise InstallError("no pin for %r; pinned: %s" % (name, ", ".join(sorted(pins))))
    pin = pins[name]
    key = platform or platform_key()
    if key not in pin["assets"]:
        raise InstallError("no pinned %s asset for %s; pinned platforms: %s. Install %s %s yourself and put it on PATH."
                           % (name, key or "this machine", ", ".join(sorted(pin["assets"])), name, pin["version"]))
    asset = pin["assets"][key]
    data = download(asset["url"], opener or urllib.request.urlopen)
    digest = hashlib.sha256(data).hexdigest()
    if digest != asset["sha256"]:
        raise InstallError("checksum mismatch for %s: expected %s, got %s. Nothing was installed."
                           % (asset["url"], asset["sha256"], digest))
    content = extract(data, pin["member"])
    os.makedirs(dest, exist_ok=True)
    path = os.path.join(dest, pin["member"])
    partial = path + ".partial"
    with open(partial, "wb") as handle:
        handle.write(content)
    os.chmod(partial, 0o755)
    os.replace(partial, path)
    try:
        done = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
        reported = done.stdout + done.stderr
    except (OSError, subprocess.SubprocessError) as error:
        reported = str(error)
    if pin["version"] not in reported:
        os.remove(path)
        raise InstallError("%s does not report version %s (it said %r); removed it" % (name, pin["version"], reported[:200]))
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 quality/install_tool.py", description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a program named in quality/config/pins.json")
    parser.add_argument("--dest", required=True, help="directory to install into; add it to PATH yourself")
    parser.add_argument("--platform", help="override the detected platform, for example linux-x86_64")
    parser.add_argument("--pins", default=str(PINS), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        pins = load_pins(args.pins)
        path = install(args.name, args.dest, platform=args.platform, pins=pins)
    except InstallError as error:
        print("ERROR: %s" % error, file=sys.stderr)
        return 2
    print("installed %s %s at %s (SHA-256 verified against %s)" % (args.name, pins[args.name]["version"], path,
                                                                   os.path.relpath(args.pins, str(tools.ROOT))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
