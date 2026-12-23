"""Step 2: run the project's tests against a throwaway copy of the project.

The author's real files are only ever read. Every edit happens in the copy.
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SKIP = shutil.ignore_patterns(
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".pytest_cache", ".tox",
    ".mypy_cache", ".ruff_cache", "dist", "build", ".env", ".env.*",
)


@dataclass
class Result:
    status: str                                   # "ok", "broken" or "timeout"
    passed: set[str] = field(default_factory=set)
    failed: dict[str, str] = field(default_factory=dict)  # test id -> error message
    seconds: float = 0.0


class Sandbox:
    """A temporary copy of a repo that we can break and test safely."""

    def __init__(self, repo: Path, test_cmd: str, tests: list[str] | None = None,
                 timeout: float = 120.0):
        self.test_cmd = shlex.split(test_cmd)
        self.tests = tests or []  # what to run when no single test is asked for
        self.timeout = timeout
        self.tmp = Path(tempfile.mkdtemp(prefix="codeviva-"))
        self.root = self.tmp / "repo"
        shutil.copytree(repo, self.root, ignore=SKIP, symlinks=True)

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *exc) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_with(self, path: str, new_source: str, tests: list[str] | None = None) -> Result:
        """Swap one file's text, run the tests, then put the file back."""
        target = self.root / path
        if target.is_symlink() or not target.resolve().is_relative_to(self.root.resolve()):
            raise SystemExit(f"{path} is a symlink or outside the repo; refusing to edit it")
        original = target.read_bytes()
        try:
            target.write_bytes(new_source.encode("utf-8"))
            return self.run(tests)
        finally:
            target.write_bytes(original)

    def run(self, tests: list[str] | None = None) -> Result:
        report = self.tmp / "report.xml"
        report.unlink(missing_ok=True)
        env = dict(os.environ)
        # Without this Python may reuse a cached .pyc from the previous mutant.
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Make imports find the copy before any installed version of the project.
        env["PYTHONPATH"] = os.pathsep.join([str(self.root / "src"), str(self.root)])
        cmd = [
            *self.test_cmd, "-q", "-p", "no:cacheprovider", "--tb=short",
            "-o", "junit_family=xunit1", f"--junitxml={report}", *(tests or self.tests),
        ]
        began = time.monotonic()
        # A new session lets us stop the tests and anything they started.
        proc = subprocess.Popen(
            cmd, cwd=self.root, env=env, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            code = proc.wait(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            stop(proc)
            return Result("timeout", seconds=time.monotonic() - began)
        except BaseException:  # Ctrl-C: do not leave the tests running
            stop(proc)
            raise
        seconds = time.monotonic() - began
        # pytest exits with 0 (all passed) or 1 (some failed). Anything else
        # means it could not even start the tests, e.g. an import error.
        if code not in (0, 1) or not report.exists():
            return Result("broken", seconds=seconds)
        return read_report(report, seconds)


def stop(proc: subprocess.Popen) -> None:
    """Kill the tests and everything they started."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass  # already finished
    proc.wait()


def read_report(report: Path, seconds: float) -> Result:
    result = Result("ok", seconds=seconds)
    for case in ET.parse(report).iter("testcase"):
        test = test_id(case)
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            message = (problem.get("message") or "").strip().splitlines()
            result.failed[test] = message[0][:300] if message else "failed"
        elif case.find("skipped") is None:
            result.passed.add(test)
    result.passed -= set(result.failed)
    return result


def test_id(case: ET.Element) -> str:
    """Rebuild the id pytest accepts on the command line, file::Class::name."""
    file = case.get("file") or ""
    module = file.removesuffix(".py").replace("/", ".")
    inside = (case.get("classname") or "").removeprefix(module).strip(".")
    return "::".join([file, *(inside.split(".") if inside else []), case.get("name") or ""])
