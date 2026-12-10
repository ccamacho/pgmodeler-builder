#!/usr/bin/env python3
"""Fail if a packaged build depends on a library it does not ship.

Usage: check_deps.py <build directory>

Run it on a machine that did not do the build.
"""
import os
import re
import struct
import subprocess
import sys

# Libraries that must come from the package even if the test machine has a copy.
LINUX_BUNDLED = re.compile(r"^lib(Qt6|pq|xml2|ssl|crypto|canvas|cli|connector|core|gui|parsers|utils)\b")
WINDOWS_BUNDLED = re.compile(r"^(lib|qt6|zlib)", re.I)


def files_in(root):
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                yield path


def magic(path):
    with open(path, "rb") as handle:
        return handle.read(4)


def pe_imports(path):
    with open(path, "rb") as handle:
        data = handle.read()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    sections_count, optional_size = struct.unpack_from("<H12xH", data, pe + 6)
    optional = pe + 24
    directories = optional + (112 if struct.unpack_from("<H", data, optional)[0] == 0x20B else 96)
    sections = [struct.unpack_from("<IIII", data, optional + optional_size + 40 * i + 8)
                for i in range(sections_count)]

    def offset(rva):
        for virtual_size, address, raw_size, raw in sections:
            if address <= rva < address + max(virtual_size, raw_size):
                return raw + rva - address
        raise ValueError(f"{path}: bad address {rva:#x}")

    table = struct.unpack_from("<I", data, directories + 8)[0]
    if not table:
        return
    entry = offset(table)
    while True:
        name_rva = struct.unpack_from("<I", data, entry + 12)[0]
        if not name_rva:
            return
        start = offset(name_rva)
        yield data[start:data.index(b"\0", start)].decode()
        entry += 20


def check_windows(root):
    shipped = {os.path.basename(p).lower() for p in files_in(root)}
    system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    checked, problems = 0, []
    for path in files_in(root):
        if not path.lower().endswith((".exe", ".dll")):
            continue
        checked += 1
        for dll in pe_imports(path):
            name = dll.lower()
            if name in shipped or name.startswith(("api-ms-", "ext-ms-")):
                continue
            if not WINDOWS_BUNDLED.match(name) and os.path.exists(os.path.join(system32, dll)):
                continue
            problems.append(f"{os.path.relpath(path, root)} needs {dll}, which is not shipped")
    return checked, problems


def check_linux(root):
    root = os.path.realpath(root)
    checked, problems = 0, []
    for path in files_in(root):
        if magic(path) != b"\x7fELF":
            continue
        result = subprocess.run(["ldd", path], capture_output=True, text=True)
        if result.returncode:
            continue
        checked += 1
        for line in result.stdout.splitlines():
            match = re.match(r"\s*(\S+) => (.+?)(?: \(0x[0-9a-f]+\))?$", line)
            if not match:
                continue
            name, target = match.groups()
            if target == "not found":
                problems.append(f"{os.path.relpath(path, root)} needs {name}: not found")
            elif LINUX_BUNDLED.match(name) and not os.path.realpath(target).startswith(root + os.sep):
                problems.append(f"{os.path.relpath(path, root)} takes {name} from the system: {target}")
    return checked, problems


def check_macos(root):
    frameworks = binaries = None
    for folder, names, _ in os.walk(root):
        if folder.endswith("Contents") and "Frameworks" in names:
            frameworks, binaries = os.path.join(folder, "Frameworks"), os.path.join(folder, "MacOS")
            break
    if not frameworks:
        return 0, ["no Contents/Frameworks directory found"]

    checked, problems = 0, []
    for path in files_in(root):
        if magic(path) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
            continue
        checked += 1
        output = subprocess.run(["otool", "-L", path], capture_output=True, text=True, check=True).stdout
        for line in output.splitlines()[1:]:
            name = line.strip().split(" (compatibility")[0]
            if not line.startswith("\t") or name.startswith(("/usr/lib/", "/System/")):
                continue
            target = (name.replace("@executable_path", binaries)
                          .replace("@loader_path", os.path.dirname(path))
                          .replace("@rpath", frameworks))
            inside = os.path.realpath(target).startswith(os.path.realpath(root) + os.sep)
            if not inside or not os.path.exists(target):
                problems.append(f"{os.path.relpath(path, root)} needs {name}, which is not shipped")
    return checked, problems


def main():
    root = os.path.abspath(sys.argv[1])
    check = {"win32": check_windows, "darwin": check_macos}.get(sys.platform, check_linux)
    checked, problems = check(root)
    for problem in sorted(set(problems)):
        print(f"FAIL {problem}")
    print(f"checked {checked} binaries, {len(set(problems))} problem(s)")
    sys.exit(1 if problems or not checked else 0)


if __name__ == "__main__":
    main()
