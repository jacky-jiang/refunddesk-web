"""Run on Ubuntu as rdweb, with the web root as working directory."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path.cwd()
RELEASES = ROOT / "releases"
CURRENT = ROOT / "current"
ASSETS = ROOT / "assets"
INCOMING = ROOT / "incoming"
VERSION = re.compile(r"[0-9]{8}-[0-9]{6}Z-[a-f0-9]{7,40}")
PREFIX = "/refunddesk/"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(archive, dest, expected):
    require(not archive.is_symlink() and digest(archive) == expected, "Checksum mismatch")
    with tarfile.open(archive, "r:gz") as bundle:
        total = 0
        for count, member in enumerate(bundle):
            name = Path(member.name)
            require(not name.is_absolute() and ".." not in name.parts, "Unsafe path")
            require(member.isdir() or member.isreg(), "Unexpected link or special file")
            total += member.size
            require(count < 10000 and total <= 200 * 1024**2, "Archive too large")
            if name == Path(".") and member.isdir():
                continue
            require(name == Path("index.html") or name.parts[0] == "assets", "Unexpected file")
            require(all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", p) for p in name.parts),
                    "Unsupported filename")
            target = dest / name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)


def validate(folder):
    html = (folder / "index.html").read_text()
    refs = re.findall(r'(?:src|href)="([^"]+)"', html)
    for ext in (".js", ".css"):
        require(any(ref.endswith(ext) for ref in refs), "Missing " + ext)
    for ref in refs:
        require(re.fullmatch(r"/refunddesk/assets/[a-zA-Z0-9_.-]+", ref), "Unexpected URL")
        require((folder / ref.removeprefix(PREFIX)).is_file(), "Missing " + ref)
    return refs


def sync_assets(folder, temp):
    for path in (folder / "assets").rglob("*"):
        require(not path.is_symlink(), "Unexpected symlink")
        if path.is_dir():
            continue
        target = ASSETS / path.relative_to(folder / "assets")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            require(digest(target) == digest(path), "Asset name collision")
        else:
            shutil.copyfile(path, temp / "asset")
            os.replace(temp / "asset", target)


def activate(folder):
    link = ROOT / f".next-{os.getpid()}"
    try:
        link.symlink_to(folder.relative_to(ROOT))
        os.replace(link, CURRENT)
    finally:
        link.unlink(missing_ok=True)


def verify(folder, refs, url):
    # Query the local HTTPS vhost with its real certificate and server name.
    for relative in [""] + [r.removeprefix(PREFIX) for r in refs]:
        expected = (folder / (relative or "index.html")).read_bytes()
        for attempt in range(3):
            result = subprocess.run([
                "curl", "--silent", "--show-error", "--fail", "--max-time", "8",
                "--noproxy", "*", "--resolve", "jiangyimy.com:443:127.0.0.1",
                url + relative + "?release=" + folder.name,
            ], stdout=subprocess.PIPE)
            if result.returncode == 0 and result.stdout == expected:
                break
            time.sleep(1)
        else:
            raise RuntimeError("HTTPS validation failed: " + (relative or "index.html"))


def versions():
    return sorted((p for p in RELEASES.iterdir() if VERSION.fullmatch(p.name)
                   and p.is_dir() and not p.is_symlink()), reverse=True)


def interrupted(*_):
    raise InterruptedError("Release interrupted")


def run(action, version, checksum, keep, url):
    old = CURRENT.resolve(strict=True)
    require(CURRENT.is_symlink() and old in versions(), "Unexpected current link")
    print("Current:", old.name, flush=True)
    if action == "rollback" and version == "list":
        for p in versions():
            print(p.name, "*" if p == old else "")
        return
    require(action in ("deploy", "rollback") and VERSION.fullmatch(version), "Invalid version")
    require(2 <= keep <= 99 and url == "https://jiangyimy.com/refunddesk/", "Invalid settings")
    new = RELEASES / version
    require(not new.is_symlink(), "Unexpected release symlink")
    archive = INCOMING / (version + ".tar.gz")
    with tempfile.TemporaryDirectory(dir=INCOMING) as stage:
        temp = Path(stage)
        if action == "deploy":
            require(not new.exists(), "Version already exists")
            candidate = temp / "site"
            candidate.mkdir()
            try:
                unpack(archive, candidate, checksum)
            finally:
                archive.unlink(missing_ok=True)
        else:
            require(new in versions(), "Unknown rollback version")
            candidate = new
        refs = validate(candidate)
        sync_assets(candidate, temp)
        if action == "deploy":
            candidate.rename(new)
        try:
            activate(new)
            verify(new, refs, url)
        except BaseException:
            activate(old)
            print("Restored link:", old.name, flush=True)
            if action == "deploy":
                new.rename(temp / "failed")
            verify(old, validate(old), url)
            raise
    print("Verified:", new.name, flush=True)
    if action == "deploy":
        retained = {old, new}
        for p in versions():
            if p in retained:
                continue
            if len(retained) < keep:
                retained.add(p)
            else:
                try:
                    shutil.rmtree(p)
                except OSError:
                    print("Cleanup skipped:", p.name)


if __name__ == "__main__":
    os.umask(0o022)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupted)
    with (INCOMING / ".release.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(*sys.argv[1:4], int(sys.argv[4]), sys.argv[5])
