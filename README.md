<!-- Copyright © 2026 Ömer Göktaş. All Rights Reserved. -->

# llvm-minimal

LLVM's own release builds for Linux, macOS ARM64 and Windows (all five hosts upstream LLVM publishes), cut down to the files a C++ build or developer machine needs. LLVM's archives hold the whole project, about 1.1 GB to download and 12 GB once unpacked on Linux; these hold the toolchain or developer tools alone.

Every one of LLVM's files is byte for byte as LLVM built it: nothing is stripped, rebuilt or patched, so each one can be checked against LLVM's own archive of the same version. The Linux archives add one file of GCC's, the C++ runtime LLVM's programs run on ("Why the Linux Archives Carry a C++ Runtime" below).

## What Each Archive Holds

Each release has two archives a host, with the hosts `linux-amd64`, `linux-arm64`, `macos-arm64`, `windows-amd64` and `windows-arm64`, and a `SHA256SUMS` file: the toolchain archive, `llvm-minimal-toolchain-<version>-<host>.tar.xz`, with what a C++ build needs, and the tools archive, `llvm-minimal-tools-<version>-<host>.tar.xz`, with what a developer's machine adds ("The Tools Archives" below). Each archive has one top folder of its own name. A toolchain archive holds:

- **Linux:** `bin/clang` with its other names (`clang++`, `clang-cl`, `clang-cpp`), LLD as `lld` with `ld.lld` and `lld-link`, and `llvm-ar` with `llvm-ranlib` and `llvm-lib`; the other names are symbolic links, as in LLVM's archive. Also `lib/libstdc++.so.6`, GCC 12's C++ runtime, with its license as `LICENSE-libstdc++.TXT`.
- **macOS ARM64:** `bin/clang` (with `clang-<major>`, `clang++`, `clang-cl`, `clang-cpp`), LLD as `lld` with `ld64.lld`, `ld.lld` and `lld-link`, and `llvm-ar` with `llvm-ranlib` and `llvm-lib`.
- **Windows:** `clang-cl.exe`, `lld-link.exe`, `llvm-lib.exe`, `llvm-ar.exe`, `llvm-ranlib.exe`, `llvm-rc.exe` and `llvm-objdump.exe`.
- **All hosts:** Clang's resource folder, `lib/clang/<major>`, with its headers, its runtime libraries, which the sanitizers need, and the sanitizers' lists; and LLVM's license, `LICENSE.TXT`.

The list itself is `KEEP` in [`trim.py`](trim.py).

## The Tools Archives

`clangd` (language server), `clang-format` (formatter) and `clang-tidy` (linter) are developer tools that no build needs, so they have archives of their own, which a developer's machine installs beside the toolchain archive and CI never downloads. Each holds `bin/clangd`, `bin/clang-format` and `bin/clang-tidy` (with `.exe` on Windows), with Clang's headers, `lib/clang/<major>/include`, with which `clangd` and `clang-tidy` read code as the compiler does, and LLVM's license; the Linux ones also carry the same C++ runtime as the toolchain archives. The list is `KEEP_TOOLS` in [`trim.py`](trim.py), which packs them with `--kind tools`. LLVM publishes no build for macOS on AMD64, so `macos-arm64` is the sole macOS host.

## Why the Linux Archives Carry a C++ Runtime

LLVM builds its Linux programs on Ubuntu 22.04 against GCC 12's C++ runtime, so `clang` and `lld` need its `GLIBCXX_3.4.30`, which a system with an older GCC lacks: on Rocky Linux 9, whose runtime is GCC 11's, they do not start. So each Linux archive carries Ubuntu 22.04's own GCC 12 runtime, from the package `libstdc++6` at version `12.3.0-1ubuntu1~22.04.3`, checked by its SHA-256, as `lib/libstdc++.so.6`. LLVM's programs look for their libraries in `$ORIGIN/../lib` before the system's, so they find it there. It needs glibc 2.34 at most, which Rocky 9 has. It serves only to run LLVM's programs: the archive has no unversioned `libstdc++.so`, so a program that Clang links with `-lstdc++` still takes the build machine's own runtime.

## How a Release Is Made

The `Release` workflow, started by hand with LLVM's version, such as `23.1.5`:

1. downloads LLVM's archive of each host from [LLVM's GitHub release](https://github.com/llvm/llvm-project/releases) and checks its SHA-256 against the digest GitHub lists for it;
2. keeps only the files `trim.py` names, adds the C++ runtime on Linux, and packs them, once for each kind of archive;
3. tests each archive on its own host with [`test.py`](test.py): a toolchain archive by building and running small programs with it, on Linux and macOS with ThinLTO through LLD, a static library and the sanitizers, on Windows with clang-cl, lld-link, llvm-lib and llvm-rc; a tools archive by checking code with clangd, formatting with clang-format and linting with clang-tidy; and tests every Linux archive again in Rocky Linux 9, whose own C++ runtime is too old for LLVM's programs;
4. publishes the archives under the tag `v<version>`, with their checksums and GitHub's attestation of the run that built them, which `gh attestation verify <archive> --repo omergoktas/llvm-minimal` checks. A release that exists already gains only the archives it lacks, with their lines in its `SHA256SUMS`, so an archive it published never changes.

## License

The archives hold LLVM's work, under the Apache License 2.0 with LLVM Exceptions, whose text each archive carries as `LICENSE.TXT`. The Linux archives' `lib/libstdc++.so.6` is GCC's, under the GNU General Public License version 3 with the GCC Runtime Library Exception, whose text, Ubuntu's `copyright` file of the package `gcc-12-base`, they carry as `LICENSE-libstdc++.TXT`.
