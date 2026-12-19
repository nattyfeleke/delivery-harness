"""Building, checking and running product versions.

implement  copy the product template into the product's own git repository, write the mold,
           commit under the harness's identity with the issue and run named in the message
evaluate   the gate: run the held-out checks (checks/<template>/, never copied into the product
           repository) against the candidate's code and mold; release only if they all pass
deploy     start the version as its own process on a free port, wait until /healthz is ready,
           then switch the product's live version (the old one drains and is stopped)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .config import ROOT
from .records import now_iso

log = logging.getLogger(__name__)

TEMPLATES = ROOT / "templates"
CHECKS = ROOT / "checks"
BOT_NAME = "delivery-harness[bot]"
BOT_EMAIL = "delivery-harness-bot@users.noreply.github.com"


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL,
           "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL}
    out = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True)
    return out.stdout.strip()


@dataclass
class Built:
    version: str
    repo: Path
    commit: str
    mold_path: Path
    issue: str


def implement(workspace: Path, template: str, mold: dict[str, Any], version: str, issue_title: str,
              issue_body: str, run_id: str, order_id: str) -> Built:
    """Instantiate the template at `version` in the product repo and commit it."""
    repo = workspace / "repo"
    fresh = not (repo / ".git").exists()
    repo.mkdir(parents=True, exist_ok=True)
    if fresh:
        _git(repo, "init", "-q", "-b", "main")
    # code: replace the package with the template's (the template carries no checks)
    src = TEMPLATES / template / template
    dst = repo / template
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    (repo / "mold.json").write_text(json.dumps(mold, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (repo / "README.md").write_text(
        f"# {mold.get('client_name', 'Product')}: {template.replace('_', ' ')}\n\n"
        f"Built by the delivery harness from `mold.json` (version {version}).\n"
        f"Run: `MOLD_PATH=mold.json PRODUCT_VERSION={version} WORLD_MCP_URL=... WORLD_APP_TOKEN=... "
        f"DATA_DIR=data PORT=9000 python -m {template}`\n", encoding="utf-8")
    (repo / ".gitignore").write_text("data/\n__pycache__/\n", encoding="utf-8")
    # issue: kept in the repo until the product has a hosted home with real issues
    issues_dir = repo / "issues"
    issues_dir.mkdir(exist_ok=True)
    n = len(list(issues_dir.glob("*.md"))) + 1
    issue = f"#{n}"
    (issues_dir / f"{n:03d}.md").write_text(
        f"# {issue} {issue_title}\n\nopened: {now_iso()}\nrun: {run_id}\norder: {order_id}\n\n{issue_body}\n",
        encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", f"{issue_title} (v{version})\n\nIssue: {issue}\nRun: {run_id}\nOrder: {order_id}")
    commit = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "-f", f"v{version}")
    return Built(version, repo, commit, repo / "mold.json", issue)


def evaluate(built: Built, template: str, runs: int = 2) -> dict[str, Any]:
    """The gate. Runs the held-out checks `runs` times (money-moving checks more than once). The runs go
    side by side, each in its own process and temporary folders, so a change order goes live sooner
    (Larkspur Run B: the change was live 58 virtual minutes after its order)."""
    env = {**os.environ, "MOLD_PATH": str(built.mold_path),
           "PYTHONPATH": os.pathsep.join([str(built.repo), str(ROOT)])}
    for key in ("GEMINI_API_KEY", "MISTRAL_API_KEY", "SIMHOURS_MODEL_API_KEY", "GATEWAY_API_KEY"):
        env.pop(key, None)  # the checks run without a model: rules are code, the reader falls back
    t0 = time.monotonic()
    base = Path(tempfile.mkdtemp(prefix="gate-"))
    procs = [subprocess.Popen(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={base / f'run{i + 1}'}",
         str(CHECKS / template)],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(runs)]
    results = []
    for i, proc in enumerate(procs):
        out, err = proc.communicate()
        tail = out.strip().splitlines()[-1] if out.strip() else err[-300:]
        results.append({"run": i + 1, "passed": proc.returncode == 0, "summary": tail,
                        "seconds": round(time.monotonic() - t0, 2),
                        "failures": [ln for ln in out.splitlines() if ln.startswith("FAILED")][:20]})
    return {"passed": all(r["passed"] for r in results) and len(results) == runs, "runs": results}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Fleet:
    """The running product versions (one process each)."""

    def __init__(self, var_dir: Path):
        self.var_dir = var_dir
        self.procs: dict[tuple[str, str], subprocess.Popen] = {}
        self.started: dict[tuple[str, str], tuple] = {}  # how each version was started, to restart it
        self._reviving: dict[tuple[str, str], asyncio.Lock] = {}

    async def start(self, product_id: str, built: Built, template: str, world: dict[str, Any],
                    gateway_env: dict[str, str], workspace: Path, *, fresh: bool = True) -> str:
        self.started[(product_id, built.version)] = (built, template, world, gateway_env, workspace)
        port = free_port()
        logs = workspace / "logs"
        logs.mkdir(exist_ok=True)
        env = {**os.environ, **gateway_env,
               "MOLD_PATH": str(built.mold_path), "PRODUCT_VERSION": built.version,
               "DATA_DIR": str(workspace / "data"), "PORT": str(port),
               "WORLD_MCP_URL": world.get("mcp_url", ""), "WORLD_APP_TOKEN": world.get("app_token", ""),
               "PYTHONPATH": str(built.repo)}
        for k in ("SIMHOURS_SECRET", "SIMHOURS_SIGNING_SECRET"):
            env.pop(k, None)  # the product never holds the harness's signing secret
        # Run from a frozen copy of this version so the repo can move on to the next version.
        frozen = workspace / "versions" / built.version
        if fresh or not (frozen / template).exists():
            if frozen.exists():
                shutil.rmtree(frozen)
            shutil.copytree(built.repo / template, frozen / template)
            shutil.copy2(built.mold_path, frozen / "mold.json")
        env["MOLD_PATH"] = str(frozen / "mold.json")
        env["PYTHONPATH"] = str(frozen)
        out = open(logs / f"{built.version}.log", "a", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-m", template], cwd=frozen, env=env, stdout=out,
                                stderr=subprocess.STDOUT)
        self.procs[(product_id, built.version)] = proc
        base = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(timeout=3) as http:
            for _ in range(120):  # up to ~60 s
                if proc.poll() is not None:
                    raise RuntimeError(f"version {built.version} exited with {proc.returncode}; see {logs}")
                try:
                    r = await http.get(f"{base}/healthz")
                    if r.status_code == 200 and r.json().get("ok"):
                        return base
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        proc.terminate()
        raise RuntimeError(f"version {built.version} did not become healthy")

    async def revive(self, product_id: str, version: str) -> str | None:
        """Restart a version whose process has exited (same frozen code, same data); its new base URL,
        or None if it is still running or was never started here."""
        key = (product_id, version)
        lock = self._reviving.setdefault(key, asyncio.Lock())
        async with lock:
            proc = self.procs.get(key)
            if key not in self.started or (proc is not None and proc.poll() is None):
                return None
            built, template, world, gateway_env, workspace = self.started[key]
            log.warning("version %s of %s exited (%s); restarting it", version, product_id,
                        proc.returncode if proc else "no process")
            return await self.start(product_id, built, template, world, gateway_env, workspace, fresh=False)

    async def drain_and_stop(self, product_id: str, version: str, inflight: dict, timeout_s: float = 300) -> None:
        deadline = time.monotonic() + timeout_s
        while inflight.get((product_id, version), 0) > 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.5)
        await asyncio.sleep(5)  # let a delivery that was routed just before the switch finish
        proc = self.procs.pop((product_id, version), None)
        self.started.pop((product_id, version), None)  # a stopped old version is never revived
        if proc and proc.poll() is None:
            proc.terminate()

    def stop_all(self) -> None:
        for proc in self.procs.values():
            if proc.poll() is None:
                proc.terminate()
