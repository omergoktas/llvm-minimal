# Copyright © 2026 Ömer Göktaş. All Rights Reserved.

"""Checks that a trimmed LLVM compiles, links and packs on its own host.

The script unpacks one archive that trim.py made into a temporary folder and
builds small programs with its files alone, on the system the archive is for:

- on Linux and macOS, a C++23 program with ThinLTO through LLD, a static
  library packed by llvm-ar, and a program with AddressSanitizer and UBSan,
  each of which must run and print what it should;
- on Windows, a program that needs no C runtime, compiled by clang-cl with
  ThinLTO and linked by lld-link, which must run and return 0, a static
  library packed by llvm-lib, a resource file compiled by llvm-rc, and the
  program's DLL list read by llvm-objdump. The program avoids the C runtime
  because MSVC's headers and libraries are not part of the archive.

A tools archive, llvm-minimal-tools-*, is checked on every system by running
clangd --check, clang-format and clang-tidy on small source files, with the
system's include folders left out so Clang's own headers must come from the
archive.

    python3 test.py dist/llvm-minimal-toolchain-23.1.5-linux-arm64.tar.xz
    python3 test.py dist/llvm-minimal-tools-23.1.5-linux-arm64.tar.xz
"""

import platform
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def run(*command, cwd):
    print("$", " ".join(str(part) for part in command), flush=True)
    result = subprocess.run([str(part) for part in command], cwd=cwd, capture_output=True, text=True, check=False)
    sys.stdout.write(result.stdout)
    sys.stdout.write(result.stderr)
    if result.returncode != 0:
        name = Path(command[0]).name
        # A failed Clang command runs once more with -v, which prints the GCC
        # installation Clang chose, the folders it searches and the linker's
        # command line, so the log shows why it failed.
        if name.startswith("clang") and not name.endswith(".exe"):
            verbose = [str(command[0]), "-v", *(str(part) for part in command[1:])]
            again = subprocess.run(verbose, cwd=cwd, capture_output=True, text=True, check=False)
            sys.stdout.write(again.stdout)
            sys.stdout.write(again.stderr)
        sys.exit(f"{name} ended with {result.returncode}.")
    return result.stdout


def expect(output, text, what):
    if text not in output:
        sys.exit(f"{what} printed no {text!r}.")


def test_linux(bin, work):
    run(bin / "clang", "--version", cwd=work)
    (work / "hello.cpp").write_text(
        "#include <cstdio>\n#include <string>\n"
        "int answer();\n"
        'int main() { std::string s = "hello " + std::to_string(answer()); std::puts(s.c_str()); }\n'
    )
    (work / "answer.cpp").write_text("int answer() { return 42; }\n")
    run(bin / "clang++", "-std=c++23", "-O2", "-flto=thin", "-c", "answer.cpp", cwd=work)
    run(bin / "llvm-ar", "rcs", "libanswer.a", "answer.o", cwd=work)
    run(bin / "clang++", "-std=c++23", "-O2", "-flto=thin", "-fuse-ld=lld", "hello.cpp", "-L.", "-lanswer", "-o", "hello", cwd=work)
    expect(run(work / "hello", cwd=work), "hello 42", "The ThinLTO program")

    (work / "checked.cpp").write_text(
        "#include <cstdio>\n#include <vector>\n"
        'int main() { std::vector<int> v(4, 1); int s = 0; for (int x : v) s += x; std::printf("sum %d\\n", s); }\n'
    )
    run(bin / "clang++", "-std=c++23", "-g", "-fsanitize=address,undefined", "-fuse-ld=lld", "checked.cpp", "-o", "checked", cwd=work)
    expect(run(work / "checked", cwd=work), "sum 4", "The sanitized program")


def test_macos(bin, work):
    sdk = run("xcrun", "--show-sdk-path", cwd=work).strip()
    sysroot = ["-isysroot", sdk]
    run(bin / "clang", "--version", cwd=work)
    (work / "hello.cpp").write_text(
        "#include <cstdio>\n#include <string>\n"
        "int answer();\n"
        'int main() { std::string s = "hello " + std::to_string(answer()); std::puts(s.c_str()); }\n'
    )
    (work / "answer.cpp").write_text("int answer() { return 42; }\n")
    run(bin / "clang++", *sysroot, "-std=c++23", "-O2", "-flto=thin", "-c", "answer.cpp", cwd=work)
    run(bin / "llvm-ar", "rcs", "libanswer.a", "answer.o", cwd=work)
    run(
        bin / "clang++",
        *sysroot,
        "-std=c++23",
        "-O2",
        "-flto=thin",
        "-fuse-ld=lld",
        "hello.cpp",
        "-L.",
        "-lanswer",
        "-o",
        "hello",
        cwd=work,
    )
    expect(run(work / "hello", cwd=work), "hello 42", "The ThinLTO program")

    (work / "checked.cpp").write_text(
        "#include <cstdio>\n#include <vector>\n"
        'int main() { std::vector<int> v(4, 1); int s = 0; for (int x : v) s += x; std::printf("sum %d\\n", s); }\n'
    )
    run(
        bin / "clang++",
        *sysroot,
        "-std=c++23",
        "-g",
        "-fsanitize=address,undefined",
        "-fuse-ld=lld",
        "checked.cpp",
        "-o",
        "checked",
        cwd=work,
    )
    expect(run(work / "checked", cwd=work), "sum 4", "The sanitized program")


def test_windows(bin, work):
    run(bin / "clang-cl.exe", "--version", cwd=work)
    (work / "start.c").write_text("int answer(void);\nint start(void) { return answer() - 42; }\n")
    (work / "answer.c").write_text("int answer(void) { return 42; }\n")
    run(bin / "clang-cl.exe", "/nologo", "/c", "/O2", "/GS-", "-flto=thin", "answer.c", cwd=work)
    run(bin / "llvm-lib.exe", "/nologo", "/out:answer.lib", "answer.obj", cwd=work)
    run(bin / "clang-cl.exe", "/nologo", "/c", "/O2", "/GS-", "-flto=thin", "start.c", cwd=work)
    (work / "strings.rc").write_text('STRINGTABLE\nBEGIN\n  1 "llvm-minimal"\nEND\n')
    run(bin / "llvm-rc.exe", "/fo", "strings.res", "strings.rc", cwd=work)
    run(
        bin / "lld-link.exe",
        "/nologo",
        "/nodefaultlib",
        "/entry:start",
        "/subsystem:console",
        "/out:start.exe",
        "start.obj",
        "answer.lib",
        "strings.res",
        cwd=work,
    )
    run(work / "start.exe", cwd=work)
    run(bin / "llvm-objdump.exe", "-p", "start.exe", cwd=work)


def test_tools(bin, work):
    """Checks clangd, clang-format and clang-tidy. Without the system's include
    folders (-nostdlibinc), stddef.h and stdint.h can only come from Clang's
    own folder in the archive."""
    ext = ".exe" if platform.system() == "Windows" else ""
    clangd = bin / f"clangd{ext}"
    clang_format = bin / f"clang-format{ext}"
    clang_tidy = bin / f"clang-tidy{ext}"

    run(clangd, "--version", cwd=work)
    (work / "check.c").write_text(
        "#include <stddef.h>\n#include <stdint.h>\nsize_t width(int32_t x) { return sizeof x; }\n"
    )
    (work / "compile_flags.txt").write_text("-nostdlibinc\n")
    result = subprocess.run(
        [str(clangd), f"--check={work / 'check.c'}"], cwd=work, capture_output=True, text=True, check=False
    )
    sys.stdout.write(result.stderr[-2000:])
    if result.returncode != 0:
        sys.exit(f"clangd --check ended with {result.returncode}.")
    expect(result.stderr, "All checks completed, 0 errors", "clangd --check")

    run(clang_format, "--version", cwd=work)
    (work / "fmt.c").write_text("int   main(void){return 0;}\n")
    formatted = run(clang_format, work / "fmt.c", cwd=work)
    expect(formatted, "int main(void) { return 0; }", "clang-format")

    run(clang_tidy, "--version", cwd=work)
    run(clang_tidy, "--checks=-*,clang-analyzer-*", work / "check.c", "--", "-nostdlibinc", cwd=work)


def main():
    archive = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        with tarfile.open(archive) as tar:
            tar.extractall(temp, filter="tar")
        (top,) = temp.iterdir()
        work = temp / "work"
        work.mkdir()
        if archive.name.startswith("llvm-minimal-tools-"):
            test_tools(top / "bin", work)
        elif platform.system() == "Windows":
            test_windows(top / "bin", work)
        elif platform.system() == "Darwin":
            test_macos(top / "bin", work)
        else:
            test_linux(top / "bin", work)
    print(f"{archive.name} passed.")


if __name__ == "__main__":
    main()
