"""
The helper that fetches and parses pages for ingest.py: a sub-agent of this agent that holds no connection.

A page from the web is parsed by large libraries (lxml, PyMuPDF). When a page breaks one of them, it breaks out into a
machine with nothing on it: no Gmail, no Slack, no GitHub, no model. The helper cannot open a link back to its parent.
The parent sends one request per page over SSH and takes back one JSON answer, which ingest.py checks field by field.

The parent makes the helper and takes away its connections. Only the owner can give it network access, once:
    dam network apply-preset <helper> --preset all --yes

Standard library only. Nothing here reads page text.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

FILES = ("ingest.py", "fetcher.py", "pdf_to_md.py")
REMOTE_DIR = "read-later"  # under the helper's home
MAX_ANSWER = 32_000_000
PAGE_TIMEOUT = 950  # above ingest.py's PDF_TIMEOUT: the first PDF also installs PyMuPDF
NO_ROOM = "can't start yet"  # too many agents are awake; the platform puts idle ones to sleep to make room
ROOM_TRIES, ROOM_WAIT = 10, float(os.environ.get("READ_LATER_ROOM_WAIT_MS", 60_000)) / 1000
RUN = f"env UV_CACHE_DIR=.cache/read-later-uv uv run --quiet {REMOTE_DIR}/ingest.py"


class HelperDown(Exception):
    """The helper cannot be used now. Its message comes from this file or the dam CLI, never from a page or the helper."""


class NoAnswer(HelperDown):
    """The connection ended without an answer: the helper is gone, or one page took it down."""


def dam(*args: str) -> str:
    for left in reversed(range(ROOM_TRIES)):
        try:
            run = subprocess.run(["dam", *args], capture_output=True, text=True, timeout=300, check=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HelperDown(f"dam {' '.join(args[:2])}: {e}") from None
        if run.returncode == 0 or NO_ROOM not in run.stderr or not left:
            break
        time.sleep(ROOM_WAIT)
    if run.returncode != 0:
        raise HelperDown(f"dam {' '.join(args[:2])}: {(run.stderr or run.stdout).strip()[-300:]}")
    return run.stdout


class Helper:
    def __init__(self, name: str):
        self.name = name
        me = os.environ.get("PLATFORM_AGENT_ID")
        if not me:
            raise HelperDown("PLATFORM_AGENT_ID is not set; a helper needs a DAM agent")
        try:
            self.prepare(name, me)
        except (ValueError, KeyError, TypeError) as e:
            raise HelperDown(f"cannot read the dam CLI's answer ({type(e).__name__})") from None
        self.install()

    def prepare(self, name: str, me: str) -> None:
        """Finds or makes the helper, and takes every connection away from it."""
        find = lambda: next((a["id"] for a in json.loads(dam("agent", "list", "--json")) if a["name"] == name and a.get("parentId") == me), None)
        self.id = find()
        if not self.id:
            dam("agent", "create", name, "--parent", me, "--harness", "claude-code", "--description", "Fetches and parses saved pages for read-later. Holds no connection.", "--wait")
            self.id = find()
        if not re.fullmatch(r"[A-Za-z0-9-]+", self.id or ""):
            raise HelperDown("it was made, but dam agent list does not show it")
        held = [c["id"] for c in json.loads(dam("connection", "list", self.id, "--json"))]
        if held:
            dam("connection", "revoke", self.id, *(x for c in held for x in ("--connection", c)))
            if json.loads(dam("connection", "list", self.id, "--json")):
                raise HelperDown("it still holds a connection; no page was sent")
        dam("file", "list", self.id)  # wakes it, and waits when there is no room; ssh would only fail

    def ssh(self, command: str, data: bytes, timeout: int) -> bytes:
        """Runs a command on the helper. Its stderr is dropped: the helper reads pages, so its words must not reach this agent."""
        late = threading.Event()
        with tempfile.TemporaryFile() as stdin:
            stdin.write(data)
            stdin.seek(0)
            try:
                proc = subprocess.Popen(["ssh", "-a", "-x", "-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes", f"sub-{self.id}", command],
                                        stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                raise HelperDown(f"ssh: {e}") from None
            timer = threading.Timer(timeout, lambda: (late.set(), proc.kill()))
            timer.start()
            try:
                out = proc.stdout.read(MAX_ANSWER + 1)
                if len(out) > MAX_ANSWER:
                    proc.kill()
                proc.wait()
            finally:
                timer.cancel()
                proc.stdout.close()
        if late.is_set():
            raise NoAnswer(f"ssh to sub-{self.id}: no answer within {timeout} s")
        if len(out) > MAX_ANSWER:
            raise RuntimeError("the helper's answer is too large")
        if proc.returncode == 255:  # ssh itself failed, or the helper's command claims so
            raise NoAnswer(f"ssh to sub-{self.id} failed")
        if proc.returncode != 0:
            raise RuntimeError(f"the helper's command failed with exit {proc.returncode}")
        return out

    def install(self) -> None:
        """Puts this folder's scripts on the helper when they changed there or here, and checks that they run there."""
        here = Path(__file__).resolve().parent
        for name in FILES:
            data = (here / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            path = f"{REMOTE_DIR}/{name}"
            self.command(f"echo '{digest}  {path}' | sha256sum -c --status 2>/dev/null || (mkdir -p {REMOTE_DIR} && cat > {path}.new && mv {path}.new {path})", data)
        self.command("curl -fsS -m 20 -o /dev/null https://pypi.org/simple/lxml/", b"", f"it has no network access. The owner gives it once: dam network apply-preset {self.id} --preset all --yes")
        self.command(f"{RUN} --help >/dev/null 2>&1", b"", "ingest.py does not start on it")  # installs the libraries the first time

    def command(self, command: str, data: bytes, failure: str = "cannot put the scripts on it") -> None:
        try:
            self.ssh(command, data, 300)
        except RuntimeError:
            raise HelperDown(failure) from None

    def call(self, request: dict) -> dict:
        """One page. HelperDown when the helper is gone; RuntimeError when it is there and this page is what failed."""
        try:
            out = self.ssh(f"timeout {PAGE_TIMEOUT} {RUN} --extract 2>{REMOTE_DIR}/last-error.log", json.dumps(request).encode(), PAGE_TIMEOUT + 30)
        except NoAnswer:
            self.ssh("true", b"", 60)  # raises again when the helper is really gone
            raise RuntimeError("the helper stopped on this page") from None
        try:
            doc = json.loads(out)
        except (ValueError, RecursionError):
            raise RuntimeError("the helper's answer is not JSON") from None  # the parser's own message can quote the page
        if not isinstance(doc, dict) or "content" not in doc:
            raise RuntimeError("the helper's answer has no content field")
        return doc
