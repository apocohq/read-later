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
import subprocess
from pathlib import Path

FILES = ("ingest.py", "fetcher.py", "pdf_to_md.py")
REMOTE_DIR = "read-later"  # under the helper's home
MAX_ANSWER = 32_000_000
CALL_TIMEOUT = 1000  # above ingest.py's PDF_TIMEOUT: the first PDF also installs PyMuPDF


class HelperDown(Exception):
    """The helper cannot be used now. Its message comes from this file or the dam CLI, never from a page."""


def dam(*args: str) -> str:
    try:
        run = subprocess.run(["dam", *args], capture_output=True, text=True, timeout=300, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HelperDown(f"dam {' '.join(args[:2])}: {e}") from None
    if run.returncode != 0:
        raise HelperDown(f"dam {' '.join(args[:2])}: {(run.stderr or run.stdout).strip()[-300:]}")
    return run.stdout


class Helper:
    def __init__(self, name: str):
        self.name = name
        me = os.environ.get("PLATFORM_AGENT_ID")
        if not me:
            raise HelperDown("PLATFORM_AGENT_ID is not set; a helper needs a DAM agent")
        find = lambda: next((a["id"] for a in json.loads(dam("agent", "list", "--json")) if a["name"] == name and a.get("parentId") == me), None)
        self.id = find()
        if not self.id:
            dam("agent", "create", name, "--parent", me, "--harness", "claude-code", "--description", "Fetches and parses saved pages for read-later. Holds no connection.", "--wait")
            self.id = find()
        held = [c["id"] for c in json.loads(dam("connection", "list", self.id, "--json"))]
        if held:
            dam("connection", "revoke", self.id, *(x for c in held for x in ("--connection", c)))
            if json.loads(dam("connection", "list", self.id, "--json")):
                raise HelperDown("it still holds a connection; no page was sent")
        self.install()

    def ssh(self, command: str, data: bytes, timeout: int) -> bytes:
        try:
            proc = subprocess.Popen(["ssh", "-o", "BatchMode=yes", f"sub-{self.id}", command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = proc.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise HelperDown(f"no answer within {timeout} s") from None
        except OSError as e:
            raise HelperDown(f"ssh: {e}") from None
        if proc.returncode == 255:  # ssh itself failed
            raise HelperDown(f"ssh: {err.decode(errors='replace').strip()[-300:]}")
        if proc.returncode != 0:
            raise RuntimeError(f"the helper's command failed with exit {proc.returncode}")
        return out

    def install(self) -> None:
        """Puts this folder's scripts on the helper when they changed there or here, and checks that it reaches the network."""
        here = Path(__file__).resolve().parent
        for name in FILES:
            data = (here / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            path = f"{REMOTE_DIR}/{name}"
            self.command(f"echo '{digest}  {path}' | sha256sum -c --status 2>/dev/null || (mkdir -p {REMOTE_DIR} && cat > {path}.new && mv {path}.new {path})", data)
        self.command("curl -sS -m 20 -o /dev/null https://pypi.org/simple/lxml/", b"", f"it has no network access. The owner gives it once: dam network apply-preset {self.id} --preset all --yes")

    def command(self, command: str, data: bytes, failure: str = "cannot put the scripts on it") -> None:
        try:
            self.ssh(command, data, 120)
        except RuntimeError:
            raise HelperDown(failure) from None

    def call(self, request: dict) -> dict:
        out = self.ssh(f"cd {REMOTE_DIR} && UV_CACHE_DIR=$HOME/.cache/read-later-uv uv run --quiet ingest.py --extract 2>last-error.log", json.dumps(request).encode(), CALL_TIMEOUT)
        if len(out) > MAX_ANSWER:
            raise RuntimeError("the helper's answer is too large")
        doc = json.loads(out)
        if not isinstance(doc, dict):
            raise RuntimeError("the helper's answer is not an object")
        return doc
