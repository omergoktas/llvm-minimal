<!-- Copyright © 2026 Ömer Göktaş. All Rights Reserved. -->

# llvm-minimal

Trimmed releases of upstream [LLVM](https://github.com/llvm/llvm-project/releases) for the platforms it ships official binaries for: `linux-amd64`, `linux-arm64`, `macos-arm64`, `windows-amd64` and `windows-arm64`. A release leaves out a platform that the LLVM release has no archive for; its notes list the ones it holds.

Every LLVM file is copied byte-for-byte from LLVM's official release archives after SHA-256 verification — nothing is stripped, patched, or rebuilt.

## Archives

Each `v<version>` release publishes two `.tar.xz` archives per platform plus `SHA256SUMS`, with GitHub build-provenance attestations recorded for every archive in the repository's Attestations API:

| Archive | Purpose | Contents |
| --- | --- | --- |
| `llvm-minimal-toolchain-<ver>-<host>.tar.xz` | C/C++ builds | **Linux:** `clang` (`clang++`, `clang-cl`, `clang-cpp`), `lld` (`ld.lld`, `lld-link`), `llvm-ar` (`llvm-ranlib`, `llvm-lib`), Clang resource dir (`lib/clang/<major>`), GCC 12 `libstdc++.so.6`<br>**macOS ARM64:** `clang` (`clang-<major>`, `clang++`, `clang-cl`, `clang-cpp`), `lld` (`ld64.lld`, `ld.lld`, `lld-link`), `llvm-ar` (`llvm-ranlib`, `llvm-lib`), Clang resource dir<br>**Windows:** `clang-cl.exe`, `lld-link.exe`, `llvm-lib.exe`, `llvm-ar.exe`, `llvm-ranlib.exe`, `llvm-rc.exe`, `llvm-objdump.exe`, Clang resource dir |
| `llvm-minimal-tools-<ver>-<host>.tar.xz` | Editor & lint tools | `clangd`, `clang-format`, `clang-tidy`, Clang builtin headers (`lib/clang/<major>/include`), and (on Linux) GCC 12 `libstdc++.so.6` |

See `KEEP` and `KEEP_TOOLS` in [trim.py](trim.py) for the exact file patterns.

## Linux `libstdc++.so.6`

Upstream LLVM Linux binaries are built on Ubuntu 22.04 and require `GLIBCXX_3.4.30` (GCC 12), so they fail to start on older distros such as Rocky Linux 9 (GCC 11).

Both Linux archives bundle Ubuntu 22.04's `libstdc++.so.6` (`12.3.0-1ubuntu1~22.04.3`, SHA-256 verified) under `lib/libstdc++.so.6`, which LLVM's binaries load via `$ORIGIN/../lib`. No unversioned `libstdc++.so` symlink is included, so compiled programs still link against the host's own C++ library.

## Release Workflow

Triggered manually via GitHub Actions (`Release`) with an LLVM version (e.g. `23.1.5`) and the platforms to release, all five by default. Take out one that the LLVM release lacks, such as `macos-arm64` since 23.1.6; a later run with it adds its archives to the same release:

```bash
gh workflow run release.yml -f version=23.1.7 -f hosts='["linux-amd64", "linux-arm64", "windows-amd64", "windows-arm64"]'
```

1. **Trim:** Downloads each upstream `.tar.zst`, verifies GitHub's SHA-256 digest, extracts kept files with [trim.py](trim.py), and packs `.tar.xz` archives.
2. **Test:** Smoke-tests every archive natively on its own OS/arch with [test.py](test.py) (plus Rocky Linux 9.0 containers for Linux).
3. **Publish:** Uploads archives and `SHA256SUMS` under `v<version>`, and records GitHub build-provenance attestations for each archive.

## License

- LLVM files: Apache License 2.0 with LLVM Exceptions (`LICENSE.TXT`).
- Linux `lib/libstdc++.so.6`: GPL-3.0 with GCC Runtime Library Exception (`LICENSE-libstdc++.TXT`).
