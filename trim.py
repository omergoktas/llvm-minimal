# Copyright © 2026 Ömer Göktaş. All Rights Reserved.

"""Cuts one host's LLVM release down to the files a C++ build needs.

The script downloads LLVM's own archive for one host from LLVM's GitHub
release and checks its SHA-256 against the digest GitHub lists for that file.
It then unpacks only the files that KEEP names, adds LLVM's license, and packs
them as llvm-minimal-toolchain-<version>-<host>.tar.xz in the output folder,
under one top folder of the same name. Every kept file stays byte for byte as
LLVM built it: nothing is stripped, rebuilt or patched.

With --kind tools it packs the files that KEEP_TOOLS names instead, for a
developer's machine rather than a build: clangd, clang-format, clang-tidy and
Clang's headers, as llvm-minimal-tools-<version>-<host>.tar.xz.

On Linux it adds one file of GCC's beside them, the C++ runtime that LLVM's
programs need, as lib/libstdc++.so.6, with its license (CXX_RUNTIME below).

    python3 trim.py --version 23.1.5 --host linux-arm64 --out dist
    python3 trim.py --kind tools --version 23.1.5 --host linux-arm64 --out dist

It needs the zstd, tar and xz programs, as an Ubuntu runner of GitHub has
them. GH_TOKEN, when set, is sent to GitHub's API, which then allows more
requests an hour.
"""

import argparse
import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

RELEASE_API = "https://api.github.com/repos/llvm/llvm-project/releases/tags/llvmorg-{version}"
LICENSE_URL = "https://raw.githubusercontent.com/llvm/llvm-project/llvmorg-{version}/llvm/LICENSE.TXT"

# LLVM's archive for each host, as its release names it.
ARCHIVES = {
    "linux-amd64": "LLVM-{version}-Linux-X64.tar.zst",
    "linux-arm64": "LLVM-{version}-Linux-ARM64.tar.zst",
    "macos-arm64": "LLVM-{version}-macOS-ARM64.tar.zst",
    "windows-amd64": "clang+llvm-{version}-x86_64-pc-windows-msvc.tar.zst",
    "windows-arm64": "clang+llvm-{version}-aarch64-pc-windows-msvc.tar.zst",
}

# Clang's resource folder, lib/clang/<major>: its headers, which every
# compile reads, its runtime libraries, which sanitizers and some built-in
# functions link, and the lists the sanitizers read. Its Fortran headers
# (finclude) and its bin folder are left out.
RESOURCES = ["lib/clang/*/include/*", "lib/clang/*/lib/*", "lib/clang/*/share/*"]

# The files kept for each system, as patterns relative to the archive's top
# folder, where * also matches a slash. A pattern in OPTIONAL may match
# nothing; every other one must match a file, or the script stops, so a
# change in LLVM's layout cannot pass unseen.
KEEP = {
    # On Linux LLVM's programs are single files with symbolic links for their
    # other names, which cost nothing to keep. clang drives every compile, LLD
    # links (ld.lld; LTO needs it, since GNU ld cannot read Clang's LTO
    # objects), and llvm-ar packs static libraries, LTO's included.
    "linux": [
        "bin/clang",
        "bin/clang-[0-9]*",
        "bin/clang++",
        "bin/clang-cl",
        "bin/clang-cpp",
        "bin/lld",
        "bin/ld.lld",
        "bin/lld-link",
        "bin/llvm-ar",
        "bin/llvm-ranlib",
        "bin/llvm-lib",
        *RESOURCES,
    ],
    # On macOS LLVM's programs are single files with symbolic links for their
    # other names, including ld64.lld for Mach-O linking.
    "macos": [
        "bin/clang",
        "bin/clang-[0-9]*",
        "bin/clang++",
        "bin/clang-cl",
        "bin/clang-cpp",
        "bin/lld",
        "bin/ld64.lld",
        "bin/ld.lld",
        "bin/lld-link",
        "bin/llvm-ar",
        "bin/llvm-ranlib",
        "bin/llvm-lib",
        *RESOURCES,
    ],
    # On Windows every name is a copy of its program, so only the names an
    # MSVC-style build calls are kept: clang-cl compiles, lld-link links,
    # llvm-lib packs static libraries, llvm-ar and llvm-ranlib are the same
    # program under the names CMake also looks for, llvm-rc compiles resource
    # files where a build chooses it over the SDK's rc, and llvm-objdump lists
    # a binary's DLLs where MSVC's dumpbin is not at hand.
    "windows": [
        "bin/clang-cl.exe",
        "bin/lld-link.exe",
        "bin/llvm-lib.exe",
        "bin/llvm-ar.exe",
        "bin/llvm-ranlib.exe",
        "bin/llvm-rc.exe",
        "bin/llvm-objdump.exe",
        *RESOURCES,
    ],
}
# LLVM's Linux archives have no clang-<major> and its Windows archives no
# share folder, whose lists only the Linux sanitizers read.
OPTIONAL = {"bin/clang-[0-9]*", "lib/clang/*/share/*"}

# The files of the tools archive, which a developer's machine needs and a
# build does not: clangd (language server), clang-format (code formatter),
# clang-tidy (linter), and Clang's headers, with which clangd and clang-tidy
# read code as the compiler does. They find them in lib/clang/<major> beside
# their bin folder, as clang does.
KEEP_TOOLS = {
    "linux": ["bin/clangd", "bin/clang-format", "bin/clang-tidy", "lib/clang/*/include/*"],
    "macos": ["bin/clangd", "bin/clang-format", "bin/clang-tidy", "lib/clang/*/include/*"],
    "windows": ["bin/clangd.exe", "bin/clang-format.exe", "bin/clang-tidy.exe", "lib/clang/*/include/*"],
}

# The C++ runtime that LLVM's Linux programs run on. LLVM builds them on Ubuntu
# 22.04 against GCC 12's libstdc++, so clang and lld need its GLIBCXX_3.4.30,
# which a system with an older GCC lacks: on Rocky Linux 9, whose libstdc++ is
# GCC 11's, they did not start. Ubuntu 22.04's own GCC 12 library needs glibc
# 2.34 at most, Rocky 9's, and LLVM's programs look for their libraries in
# $ORIGIN/../lib before the system's, so lib/libstdc++.so.6 serves them on any
# system. It only runs LLVM's programs: the archive has no unversioned
# libstdc++.so, so a link with -lstdc++ still takes the build machine's own
# library. Each file is Ubuntu's package at Launchpad's permanent address, with
# the SHA-256 that the jammy-updates index lists for it, whose own SHA-256 the
# index's signed InRelease names; the license is that of the package
# gcc-12-base, to which the runtime package's documentation folder points.
CXX_RUNTIME = {
    "linux-amd64": {
        "library": (
            "https://launchpadlibrarian.net/843559197/libstdc++6_12.3.0-1ubuntu1~22.04.3_amd64.deb",
            "29ef3d289b272704b75141906c8f683db0f2bdb0942061366691333bfb289bdc",
            "usr/lib/x86_64-linux-gnu/libstdc++.so.6.0.30",
        ),
        "license": (
            "https://launchpadlibrarian.net/843559020/gcc-12-base_12.3.0-1ubuntu1~22.04.3_amd64.deb",
            "7f9253b7e0976f0526fc21346c73ee006e185a7b2f2f865048ea78a2af55bc8d",
            "usr/share/doc/gcc-12-base/copyright",
        ),
    },
    "linux-arm64": {
        "library": (
            "https://launchpadlibrarian.net/843500961/libstdc++6_12.3.0-1ubuntu1~22.04.3_arm64.deb",
            "59d244119e6129c7e9c0897491c0e210e925d15881b2dedcf8965ceb4fbf1aa3",
            "usr/lib/aarch64-linux-gnu/libstdc++.so.6.0.30",
        ),
        "license": (
            "https://launchpadlibrarian.net/843500887/gcc-12-base_12.3.0-1ubuntu1~22.04.3_arm64.deb",
            "b2bc566681989941dd059d6391b01c41854857f26d83c53358287d620dfb0fd4",
            "usr/share/doc/gcc-12-base/copyright",
        ),
    },
}
# Where the runtime and its license go in the archive.
CXX_RUNTIME_TARGETS = {"library": "lib/libstdc++.so.6", "license": "LICENSE-libstdc++.TXT"}


def request(url):
    headers = {"User-Agent": "llvm-minimal"}
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)


def release_asset(version, name):
    """Returns the download address of a file of LLVM's release and the
    SHA-256 GitHub lists for it."""
    with request(RELEASE_API.format(version=version)) as answer:
        release = json.load(answer)
    for asset in release["assets"]:
        if asset["name"] == name:
            digest = asset.get("digest") or ""
            if not digest.startswith("sha256:"):
                sys.exit(f"GitHub lists no SHA-256 for {name}.")
            return asset["browser_download_url"], digest.removeprefix("sha256:")
    sys.exit(f"LLVM's {version} release has no file named {name}.")


def download(url, path, sha256):
    """Downloads a file and stops when its SHA-256 differs from the one given."""
    digest = hashlib.sha256()
    with request(url) as answer, open(path, "wb") as f:
        while piece := answer.read(1 << 20):
            digest.update(piece)
            f.write(piece)
    if digest.hexdigest() != sha256:
        sys.exit(f"{url} has the SHA-256 {digest.hexdigest()}, but {sha256} is expected.")


def deb_member(deb, member, target):
    """Writes one file of a Debian package to target. A package is an ar
    archive whose data.tar member, compressed with zstd, xz or gzip, holds the
    files; zstd decompresses the first, and tarfile the others."""
    data = deb.read_bytes()
    if not data.startswith(b"!<arch>\n"):
        sys.exit(f"{deb.name} is no Debian package.")
    offset = 8
    while offset + 60 <= len(data):
        header = data[offset : offset + 60]
        name = header[:16].decode().strip().rstrip("/")
        size = int(header[48:58].decode().strip())
        body = data[offset + 60 : offset + 60 + size]
        offset += 60 + size + (size & 1)
        if not name.startswith("data.tar"):
            continue
        if name.endswith(".zst"):
            body = subprocess.run(["zstd", "-dc"], input=body, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(body)) as tar:
            for entry in tar:
                if entry.isfile() and entry.name.removeprefix("./") == member:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(entry).read())
                    target.chmod(entry.mode & 0o755)
                    return
        sys.exit(f"{deb.name} has no {member}.")
    sys.exit(f"{deb.name} has no data.tar member.")


def add_cxx_runtime(host, folder, temp):
    """Adds GCC's C++ runtime and its license to a Linux archive's files."""
    for part, (url, sha256, member) in CXX_RUNTIME[host].items():
        deb = temp / url.rsplit("/", 1)[1]
        print(f"Downloading {deb.name}", flush=True)
        download(url, deb, sha256)
        deb_member(deb, member, folder / CXX_RUNTIME_TARGETS[part])
        deb.unlink()
        print(f"  {CXX_RUNTIME_TARGETS[part]} from {deb.name}, {sha256}", flush=True)


def unpack_kept(archive, patterns, folder):
    """Unpacks from LLVM's archive only the members the patterns match,
    without its top folder, and returns how many members each pattern
    matched. zstd decompresses the archive into tarfile as one stream, so
    the whole archive is read once and only the kept files are written.
    LLVM compresses its archives with zstd's long mode, whose window is
    larger than zstd allows by default, so --long=31 lets zstd use up to
    2 GB for it."""
    matched = dict.fromkeys(patterns, 0)
    zstd = subprocess.Popen(["zstd", "-dc", "--long=31", str(archive)], stdout=subprocess.PIPE)
    with tarfile.open(fileobj=zstd.stdout, mode="r|") as tar:
        for member in tar:
            parts = member.name.split("/", 1)
            if len(parts) < 2 or member.isdir():
                continue
            hits = [pattern for pattern in patterns if fnmatch.fnmatchcase(parts[1], pattern)]
            if not hits:
                continue
            for pattern in hits:
                matched[pattern] += 1
            member.name = parts[1]
            if member.islnk():
                # A hard link names its target with the top folder too
                member.linkname = member.linkname.split("/", 1)[1]
            tar.extract(member, folder, filter="tar")
    if zstd.wait() != 0:
        sys.exit(f"zstd could not decompress {archive.name}.")
    return matched


def check_links(folder):
    """Stops when a kept symbolic link points at a file that was not kept."""
    for path in folder.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(folder.resolve()):
            sys.exit(f"{path.relative_to(folder)} points outside the kept files.")
        if path.is_symlink() and not path.exists():
            sys.exit(f"{path.relative_to(folder)} points at {os.readlink(path)}, which was not kept.")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True, help="LLVM's version, such as 23.1.5")
    parser.add_argument("--host", required=True, choices=sorted(ARCHIVES), help="the system the toolchain runs on")
    parser.add_argument("--out", required=True, type=Path, help="the folder the archive goes into")
    parser.add_argument(
        "--kind",
        choices=["toolchain", "tools"],
        default="toolchain",
        help="toolchain packs what a C++ build needs, tools packs clangd, clang-format and clang-tidy",
    )
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        sys.exit(f"{args.version} is not an LLVM version such as 23.1.5.")

    system = args.host.split("-")[0]
    if args.kind == "tools":
        name = f"llvm-minimal-tools-{args.version}-{args.host}"
        patterns = KEEP_TOOLS[system]
    else:
        name = f"llvm-minimal-toolchain-{args.version}-{args.host}"
        patterns = KEEP[system]
    args.out.mkdir(parents=True, exist_ok=True)
    # Packing runs in the temporary folder, so the result needs a full path
    args.out = args.out.resolve()
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        source = ARCHIVES[args.host].format(version=args.version)
        url, sha256 = release_asset(args.version, source)
        print(f"Downloading {source}", flush=True)
        download(url, temp / source, sha256)
        print(f"{source} matches the SHA-256 that GitHub lists, {sha256}", flush=True)

        folder = temp / name
        matched = unpack_kept(temp / source, patterns, folder)
        missing = [pattern for pattern, count in matched.items() if not count and pattern not in OPTIONAL]
        if missing:
            sys.exit(f"{source} has no file for {', '.join(missing)}.")
        check_links(folder)
        with request(LICENSE_URL.format(version=args.version)) as answer:
            (folder / "LICENSE.TXT").write_bytes(answer.read())
        (temp / source).unlink()
        if args.host in CXX_RUNTIME:
            add_cxx_runtime(args.host, folder, temp)

        # The same files give the same archive: sorted names, no owner, and
        # LLVM's own file times.
        result = args.out / f"{name}.tar.xz"
        packed = subprocess.run(
            f'tar --sort=name --owner=0 --group=0 --numeric-owner -cf - "{name}" | xz -T0 -9e > "{result}"',
            shell=True,
            cwd=temp,
            check=False,
        )
        if packed.returncode != 0:
            sys.exit(f"tar or xz could not pack {name}.")
        size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file() and not path.is_symlink())
        shutil.rmtree(folder)
    for pattern, count in matched.items():
        print(f"  {count:5} {pattern}")
    print(f"{result.name}: {result.stat().st_size / 1e6:.0f} MB, {size / 1e6:.0f} MB unpacked")


if __name__ == "__main__":
    main()
