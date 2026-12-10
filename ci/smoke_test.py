#!/usr/bin/env python3
"""End-to-end test of a packaged pgModeler build.

Covers the command line tool on every sample model, an export to a throwaway
PostgreSQL server, and the startup of the graphical applications. Database
import and diff are not covered: pgModeler keeps them for its paid edition.
On Linux run it under xvfb-run.
"""
import argparse
import glob
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = not WINDOWS and not MACOS
EXE = ".exe" if WINDOWS else ""
# pgModeler prints exceptions as "[ErrorCodeName] message".
ERROR_TEXT = re.compile(r"\[[A-Z][A-Za-z0-9]{8,}\]|pgModeler crashed|Could not (?:access|find the Qt)")
PASSWORD = "pgmodeler"

failures = []


def report(name, problem=""):
    print(f"{'FAIL' if problem else 'ok  '} {name}", flush=True)
    if problem:
        print("     " + problem.strip().replace("\n", "\n     "), flush=True)
        failures.append(name)
    return not problem


def run(command, env, timeout=300):
    try:
        done = subprocess.run(command, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        return -1, f"timed out after {timeout}s"
    except OSError as error:
        return -1, str(error)
    return done.returncode, done.stdout.decode(errors="replace")


def check_output(path, kind):
    if not os.path.isfile(path) or not os.path.getsize(path):
        return f"{path} was not created"
    with open(path, "rb") as handle:
        data = handle.read()
    expected = {"sql": b"CREATE ", "png": b"\x89PNG", "svg": b"<svg", "html": b"<html", "pdf": b"%PDF", "dbm": b"<dbmodel"}[kind]
    return "" if expected in data else f"{path} does not look like a {kind} file"


def cli_step(name, cli, args, env, output=None, kind=None):
    code, log = run([cli, *args], env)
    if code:
        return report(name, f"exit code {code}\n{log[-3000:]}")
    return report(name, check_output(output, kind) if output else "")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def postgres_bin():
    candidates = [os.environ.get("PGBIN", "")]
    candidates += sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True)
    candidates += sorted(glob.glob("/opt/homebrew/opt/postgresql@*/bin"), reverse=True)
    for folder in candidates:
        if folder and os.path.isfile(os.path.join(folder, "initdb" + EXE)):
            return folder
    sys.exit("PostgreSQL server binaries not found; set PGBIN")


def database_export(cli, sample, work, env):
    pgbin, data, port = postgres_bin(), os.path.join(work, "pgdata"), str(free_port())
    pwfile = os.path.join(work, "pwfile")
    with open(pwfile, "w") as handle:
        handle.write(PASSWORD)

    def tool(name):
        return os.path.join(pgbin, name + EXE)

    code, log = run([tool("initdb"), "-D", data, "-U", "postgres", "--pwfile", pwfile,
                     "-A", "md5", "-E", "UTF8"], env)
    if not report("postgres: initdb", log if code else ""):
        return
    options = f"-p {port} -c listen_addresses=127.0.0.1"
    if not WINDOWS:
        options += f" -k {work}"
    # No pipes here: the server would inherit them and keep the call open.
    started = subprocess.run([tool("pg_ctl"), "-D", data, "-l", os.path.join(work, "postgres.log"),
                              "-o", options, "-w", "start"], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not report("postgres: start", "pg_ctl failed" if started.returncode else ""):
        return

    try:
        server = ["--host", "127.0.0.1", "--port", port, "--user", "postgres", "--passwd", PASSWORD]
        if not cli_step("export model to the database", cli,
                        ["--export-to-dbms", "--input", sample, *server, "--initial-db", "postgres"], env):
            return

        psql_env = dict(env, PGPASSWORD=PASSWORD)
        query = "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'"

        def psql(database, sql):
            return run([tool("psql"), "-h", "127.0.0.1", "-p", port, "-U", "postgres",
                        "-d", database, "-Atc", sql], psql_env)

        code, log = psql("postgres", query)
        databases = log.split()
        if not report("database was created", "" if not code and databases else log or "no database"):
            return
        name = databases[0]
        code, log = psql(name, "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN "
                               "('pg_catalog', 'information_schema')")
        report("tables were created", "" if not code and int(log.strip() or 0) > 0 else f"got: {log}")
    finally:
        subprocess.run([tool("pg_ctl"), "-D", data, "-m", "immediate", "stop"], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def window_titles(env):
    """Titles of the open windows, or None where they cannot be listed (macOS)."""
    if MACOS:
        return None
    if WINDOWS:
        import ctypes
        user32, titles = ctypes.windll.user32, []
        prototype = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def collect(window, _):
            if user32.IsWindowVisible(ctypes.c_void_p(window)):
                text = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(ctypes.c_void_p(window), text, 512)
                if text.value:
                    titles.append(text.value)
            return True

        user32.EnumWindows(prototype(collect), None)
        return titles
    _, tree = run(["xwininfo", "-root", "-tree"], env, 30)
    return re.findall(r'^\s+0x[0-9a-f]+ "(.*?)":', tree, re.M)


def screenshot(path, env):
    if WINDOWS:
        script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                  "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
                  "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
                  "[System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location,"
                  "[System.Drawing.Point]::Empty,$b.Size);"
                  f"$i.Save('{path}')")
        run(["powershell", "-NoProfile", "-Command", script], env, 60)
    elif MACOS:
        run(["screencapture", "-x", path], env, 60)
    elif shutil.which("import"):
        run(["import", "-window", "root", path], env, 60)


def stop(process):
    # The AppImage runtime starts the application as a child, so end the whole tree.
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def gui_step(name, command, env, artifacts, seconds):
    log_path = os.path.join(artifacts, f"{name}.log")
    with open(log_path, "wb") as log:
        before = window_titles(env) or []
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   start_new_session=not WINDOWS)
        time.sleep(seconds)
        code = process.poll()
        titles = window_titles(env)
        screenshot(os.path.join(artifacts, f"{name}.png"), env)
        stop(process)
    with open(log_path, errors="replace") as handle:
        output = handle.read()

    if code is not None:
        report(f"{name} stays running", f"exited with code {code}\n{output[-3000:]}")
        return
    report(f"{name} stays running")
    found = ERROR_TEXT.search(output)
    report(f"{name} starts without errors", output[-3000:] if found else "")
    if titles is not None:
        opened = [t for t in titles if t not in before]
        report(f"{name} opens a window", "" if opened else "no new window appeared")
        # Startup problems are shown in a dialog while the process keeps running.
        errors = [t for t in opened if re.search(r"\b(error|critical|crash)", t, re.I)]
        report(f"{name} shows no error dialog",
               f"windows: {opened}; see {name}.png" if errors else "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", required=True, help="directory holding the executables")
    parser.add_argument("--gui", help="how to start the GUI, if not <bindir>/pgmodeler")
    parser.add_argument("--artifacts", default="smoke-results", help="logs and screenshots")
    parser.add_argument("--gui-seconds", type=int, default=30)
    options = parser.parse_args()

    bindir = os.path.abspath(options.bindir)
    artifacts = os.path.abspath(options.artifacts)
    os.makedirs(artifacts, exist_ok=True)
    # Not mkdtemp: on Windows it locks the directory to the current account, and
    # initdb, which drops its administrator rights, can then not read it.
    work = os.path.join(tempfile.gettempdir(), f"pgm-{uuid.uuid4().hex[:8]}")
    os.mkdir(work)
    cli = os.path.join(bindir, "pgmodeler-cli" + EXE)

    env = dict(os.environ)
    # A fresh user profile, as on a first run.
    env.pop("LD_LIBRARY_PATH", None)
    env.pop("DYLD_LIBRARY_PATH", None)
    for variable in [v for v in env if v.startswith(("PGMODELER_", "QT_"))]:
        del env[variable]
    if WINDOWS:
        import ctypes
        # Report a missing DLL as an exit code instead of a blocking dialog.
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
        system = os.environ.get("SystemRoot", r"C:\Windows")
        for variable in [v for v in env if v.upper() == "PATH"]:
            del env[variable]
        env["PATH"] = os.pathsep.join([os.path.join(system, "System32"), system,
                                       os.path.join(system, "System32", "WindowsPowerShell", "v1.0")])
    else:
        env["HOME"] = os.path.join(work, "home")
        env.pop("XDG_CONFIG_HOME", None)
        env["LANG"] = env["LC_ALL"] = "en_US.UTF-8" if MACOS else "C.UTF-8"
        os.makedirs(env["HOME"])

    # Linux servers have no display: the CLI must work with the offscreen plugin.
    cli_env = dict(env, QT_QPA_PLATFORM="offscreen") if LINUX else env
    if LINUX:
        cli_env.pop("DISPLAY", None)
    if not WINDOWS:
        cli_env = dict(cli_env, HOME=os.path.join(work, "cli-home"))
        os.makedirs(cli_env["HOME"])

    # What a new user does first: open the application.
    gui = options.gui or os.path.join(bindir, "pgmodeler" + EXE)
    gui_step("pgmodeler", [gui], env, artifacts, options.gui_seconds)
    gui_step("pgmodeler-se", [os.path.join(bindir, "pgmodeler-se" + EXE)], env, artifacts, 10)

    # The CLI does not create its configuration on its own. "--missing-only" works
    # both on an empty profile and where the GUI has already written one (Windows,
    # macOS); "--force" fails on an empty profile.
    cli_step("pgmodeler-cli creates its configuration", cli, ["--create-configs", "--missing-only"], cli_env)

    samples = sorted(glob.glob(os.path.join(bindir, "samples", "*.dbm")))
    report("sample models are shipped", "" if samples else f"none in {bindir}/samples")

    _, usage = run([cli, "--help"], cli_env)
    for sample in samples:
        model = os.path.splitext(os.path.basename(sample))[0]
        for kind, mode in (("sql", "--export-to-file"), ("png", "--export-to-png"), ("svg", "--export-to-svg")):
            output = os.path.join(artifacts, f"{model}.{kind}")
            cli_step(f"{model}: export to {kind}", cli,
                     [mode, "--input", sample, "--output", output], cli_env, output, kind)

        if "--export-to-pdf" in usage:
            output = os.path.join(artifacts, f"{model}.pdf")
            cli_step(f"{model}: export to pdf", cli,
                     ["--export-to-pdf", "--input", sample, "--output", output], cli_env, output, "pdf")

        dictionary = os.path.join(artifacts, f"{model}.html")
        cli_step(f"{model}: export the data dictionary", cli,
                 ["--export-to-dict", "--input", sample, "--output", dictionary], cli_env,
                 dictionary, "html")
        fixed = os.path.join(work, f"{model}.fixed.dbm")
        cli_step(f"{model}: fix and save the model", cli,
                 ["--fix-model", "--input", sample, "--output", fixed], cli_env, fixed, "dbm")
        split = os.path.join(work, f"{model}.split")
        os.makedirs(split)
        if cli_step(f"{model}: export to separate SQL files", cli,
                    ["--export-to-file", "--split", "--input", sample, "--output", split], cli_env):
            report(f"{model}: separate SQL files were written",
                   "" if glob.glob(os.path.join(split, "**", "*.sql"), recursive=True) else "none found")

    demo = os.path.join(bindir, "samples", "demo.dbm")
    if os.path.isfile(demo):
        database_export(cli, demo, work, cli_env)

    shutil.rmtree(work, ignore_errors=True)
    print(f"\n{len(failures)} failure(s): {', '.join(failures)}" if failures else "\nall checks passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
