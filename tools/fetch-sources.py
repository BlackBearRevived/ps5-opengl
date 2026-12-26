#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fetch immutable public sources; never reset an existing working tree."""
import argparse
import hashlib
from http.client import IncompleteRead
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PINS = json.loads((ROOT / "dependencies.json").read_text())


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def transient(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (408, 429, 500, 502, 503, 504)
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return (isinstance(error, (TimeoutError, ConnectionError, IncompleteRead))
            or isinstance(error, socket.gaierror) and error.errno == socket.EAI_AGAIN)


def download_mesa(pin, archive):
    # Stage on the target filesystem. A retry always starts from byte zero.
    with tempfile.TemporaryDirectory(dir=archive.parent, prefix=".mesa-") as temp:
        partial = Path(temp) / archive.name
        for attempt, delay in enumerate((2, 5, 0), 1):
            try:
                with urllib.request.urlopen(pin["url"], timeout=45) as source, partial.open("wb") as out:
                    shutil.copyfileobj(source, out)
                    size = source.headers.get("Content-Length")
                    if size is not None and out.tell() != int(size):
                        raise IncompleteRead(b"", int(size) - out.tell())
                break
            except (OSError, IncompleteRead) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                if not delay or not transient(exc):
                    raise
                print(f"Mesa download attempt {attempt} interrupted. Retrying in {delay}s.", flush=True)
                time.sleep(delay)
        if digest(partial) != pin["sha256"]:
            raise ValueError("Mesa download checksum mismatch. Archive left unchanged.")
        partial.replace(archive)


def verify_psbc():
    path = ROOT / "third_party/opengnm-psbc"
    pin = PINS["psbc_patch"]
    if digest(ROOT / pin["path"]) != pin["sha256"]:
        raise ValueError("compiler patch hash mismatch")
    if git(path, "write-tree") != pin["patched_tree"]:
        raise ValueError("compiler source tree mismatch; run make source-fetch")
    git(path, "diff", "--exit-code", "--quiet")
    print("PSBC: exact pinned source tree verified", flush=True)


RELEASE = "VK-GL-CTS-4.6.8.1"


def fetch_repo(name, pin, path=None):
    path = path or ROOT / "third_party" / name
    if not path.exists():
        path.mkdir()
        git(path, "init", "--quiet")
        git(path, "remote", "add", "origin", pin["url"])
        git(path, "fetch", "--depth=1", "origin", pin["revision"])
        git(path, "checkout", "--quiet", "--detach", "FETCH_HEAD")
    revision = git(path, "rev-parse", "HEAD")
    allowed = {pin["revision"]}
    if name == "opengnm-psbc":
        allowed.add(PINS["psbc_patch"]["research_commit"])
    if revision not in allowed:
        raise ValueError(f"{name}: unexpected checkout; refusing to replace it")
    if name == RELEASE and (git(path, "status", "--porcelain", "--untracked-files=no") or
                            (path / "targets/ps5").exists()):
        # A repeat fetch accepts only the reviewed release overlay. Never reset edits.
        subprocess.run(["bash", str(ROOT / "conformance/vk-gl-cts/verify-source.sh"),
                        str(path)], check=True)
        print(f"{name}: verified prepared revision {revision}", flush=True)
        return
    git(path, "diff", "--exit-code", "--quiet")
    if name == "opengnm-psbc":
        patch = PINS["psbc_patch"]
        if git(path, "write-tree") != patch["patched_tree"]:
            git(path, "diff", "--cached", "--exit-code", "--quiet")
            if digest(ROOT / patch["path"]) != patch["sha256"]:
                raise ValueError("compiler patch checksum mismatch")
            git(path, "apply", "--index", str(ROOT / patch["path"]))
        verify_psbc()
    else:
        git(path, "diff", "--cached", "--exit-code", "--quiet")
    print(f"{name}: pinned {revision}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cts", action="store_true", help="also fetch the optional CTS source")
    parser.add_argument("--sokol-samples", action="store_true", help="also fetch the optional upstream cube sample")
    parser.add_argument("--verify-psbc", action="store_true", help="offline compiler-source check only")
    release = parser.add_mutually_exclusive_group()
    release.add_argument("--cts-release", type=Path, metavar="DIR", help="only fetch the release CTS")
    release.add_argument("--verify-cts-release", type=Path, metavar="DIR", help="offline release audit")
    args = parser.parse_args()
    path = args.cts_release or args.verify_cts_release
    if path:
        path = path.resolve()
        if path.exists() and not (path / ".git").exists():
            parser.error("the release directory exists but is not a checkout")
        if args.verify_cts_release and not path.is_dir():
            parser.error("missing release checkout")
        if args.cts_release:
            path.parent.mkdir(parents=True, exist_ok=True)
        fetch_repo(RELEASE, PINS["repositories"][RELEASE], path)
        return
    if args.verify_psbc:
        verify_psbc()
        return
    sources = ROOT / "third_party"
    sources.mkdir(exist_ok=True)
    for name, pin in PINS["repositories"].items():
        if not pin.get("optional") or (name == "VK-GL-CTS" and args.cts) or (name == "sokol-samples" and args.sokol_samples):
            fetch_repo(name, pin)
    mesa = PINS["mesa"]
    archive = sources / f"mesa-{mesa['version']}.tar.xz"
    if not archive.exists():
        download_mesa(mesa, archive)
    if digest(archive) != mesa["sha256"]:
        raise ValueError("existing Mesa archive checksum mismatch; file preserved")
    directory = sources / f"mesa-{mesa['version']}"
    if not directory.exists():
        with tarfile.open(archive) as stream:
            stream.extractall(sources, filter="data")
    if (directory / "VERSION").read_text().strip() != mesa["version"]:
        raise ValueError("unexpected Mesa source version")
    print("Mesa: archive verified; sources ready for the recorded platform patch")


if __name__ == "__main__":
    main()
