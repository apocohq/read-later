#!/usr/bin/env python3
"""
The library page's server: the small HTTP API the interactive `Read later` artifact calls
through DAM's artifact bridge (`platform.request`). Standard library only.

    python3 scripts/server.py --ensure STATE_DIR   start it unless it already answers (what the SessionStart hook runs)
    python3 scripts/server.py STATE_DIR            run it in the foreground (what --ensure starts)

It listens on 127.0.0.1:5555, the port DAM relays to (the Artifact API Port), and reads and writes
only inside STATE_DIR. DAM checks that the caller owns the artifact; this server checks every input.

    GET    /health                     {"app": "read-later", "version", "pid", "stateDir"}
and every route of library_api.py, which holds the rules.

--ensure prints one JSON object: {"running": true, "started": true|false, "pid", "log"}, or {"running": false, "error", "log", "logTail"}.
A running server of an older version (the skill was updated) is stopped and started again.
It starts the server with `platform-keep` when the agent has it, so the platform lists it and keeps it running.

Exit codes: 0 runs (or ran), 1 --ensure could not start it, 2 bad arguments, 3 STATE_DIR not usable or the port is taken.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_api  # noqa: E402

HOST, PORT = "127.0.0.1", 5555
APP = "read-later"
VERSION = hashlib.sha256(b"".join((Path(__file__).parent / n).read_bytes() for n in ("server.py", "library_api.py", "render.py"))).hexdigest()[:12]  # a change in any of them restarts the old server
MAX_BODY = 1024 * 1024  # DAM's cap each way


def log(msg: str) -> None:
    print(f"{library_api.now()} {msg}", file=sys.stderr, flush=True)


# ---------- HTTP ----------

def make_handler(root: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"{APP}/{VERSION}"

        def log_message(self, fmt, *args):  # one line per request on stderr, no client address (always loopback)
            log(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}")

        def reply(self, status: int, doc: dict) -> None:
            data = json.dumps(doc, ensure_ascii=False).encode("utf-8", "replace")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def route(self) -> None:
            path = self.path.split("?", 1)[0]
            try:
                if path == "/health":
                    if self.command != "GET":
                        self.reply(405, {"error": f"{self.command} not allowed on {path}"})
                        return
                    self.reply(200, {"app": APP, "version": VERSION, "pid": os.getpid(), "stateDir": str(root)})
                    return
                size = int(self.headers.get("Content-Length") or 0) if self.command in ("PUT", "PATCH") else 0
                if size > MAX_BODY:
                    self.reply(413, {"error": "body too large"})
                    return
                try:
                    body = json.loads(self.rfile.read(size) or b"{}")
                except ValueError:
                    self.reply(400, {"error": "body is not JSON"})
                    return
                self.reply(*library_api.handle(root, self.command, self.path, body))
            except Exception as err:  # noqa: BLE001 - one bad request must not stop the server
                log(f"error     {self.command} {path}: {err!r}")
                self.reply(500, {"error": "internal error, see server.log"})

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = route

    return Handler


def serve(root: Path, port: int) -> int:
    try:
        httpd = HTTPServer((HOST, port), make_handler(root))  # one request at a time: no two writes race
    except OSError as err:
        print(f"error: cannot listen on {HOST}:{port}: {err}", file=sys.stderr)
        return 3
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)  # --ensure stops an old version with SIGTERM
    log(f"listening {HOST}:{port} version {VERSION} state {root}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()
    log("stopped")
    return 0


# ---------- --ensure ----------

def health(port: int) -> dict | None:
    """The running server's /health, {} when something else answers, None when nothing listens."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/health", timeout=2) as res:
            doc = json.loads(res.read())
            return doc if isinstance(doc, dict) and doc.get("app") == APP else {}
    except urllib.error.HTTPError:
        return {}
    except (OSError, ValueError):
        return None


def tail(path: Path, lines: int = 15) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def ensure(root: Path, port: int, dry_run: bool) -> int:
    logfile = root / "server.log"
    h = health(port)
    if h and h.get("version") == VERSION and h.get("stateDir") == str(root):
        print(json.dumps({"running": True, "started": False, "pid": h.get("pid"), "log": str(logfile)}))
        return 0
    if h == {}:
        print(json.dumps({"running": False, "error": f"another program answers on {HOST}:{port}; stop it first", "log": str(logfile)}))
        return 1
    if dry_run:
        print(json.dumps({"running": False, "wouldStart": True, "stops": h.get("pid") if h else None, "log": str(logfile)}))
        return 0
    if h:  # an older version, or another state dir: stop it and wait for the port
        log(f"ensure: stopping pid {h.get('pid')} (version {h.get('version')})")
        try:
            os.kill(int(h["pid"]), signal.SIGTERM)
        except (KeyError, ValueError, OSError):
            pass
        for _ in range(50):
            if health(port) is None:
                break
            time.sleep(0.1)
    cmd = [sys.executable, str(Path(__file__).resolve()), str(root)] + (["--port", str(port)] if port != PORT else [])
    keep = shutil.which("platform-keep")
    if keep:  # DAM: own session, output to the log, listed in the Processes panel and kept running
        subprocess.run([keep, "--log", str(logfile), "--", *cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)
    else:
        with logfile.open("a") as out:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    for _ in range(100):
        time.sleep(0.1)
        if (h := health(port)) and h.get("version") == VERSION:
            print(json.dumps({"running": True, "started": True, "pid": h.get("pid"), "log": str(logfile), "keep": bool(keep)}))
            return 0
    print(json.dumps({"running": False, "error": "started, but /health did not answer within 10 s", "log": str(logfile), "logTail": tail(logfile)}))
    return 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="server.py", description="Serve the read-later library page's API on 127.0.0.1:5555, or with --ensure start it unless it already runs.")
    ap.add_argument("state_dir", metavar="STATE_DIR", help="e.g. ~/work/read-later")
    ap.add_argument("--ensure", action="store_true", help="start the server in the background unless the current version already answers; print JSON and exit")
    ap.add_argument("--dry-run", action="store_true", help="with --ensure: say what it would do, start and stop nothing")
    ap.add_argument("--port", type=int, default=PORT, help=argparse.SUPPRESS)  # tests only: DAM relays to 5555 and nothing else
    args = ap.parse_args(argv)
    root = Path(args.state_dir).expanduser().resolve()
    if not (root / "items").is_dir():
        print(f"error: {root}/items is missing; is STATE_DIR right?", file=sys.stderr)
        return 3
    if args.ensure:
        return ensure(root, args.port, args.dry_run)
    if args.dry_run:
        ap.error("--dry-run needs --ensure")
    return serve(root, args.port)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
