"""Copy the server's records into this repository, unchanged except where noted.

    uv run python scripts/collect_records.py <unpacked /data archive>

The server keeps its records in a Docker volume (/data). Copied from it, by hand, with:
    docker compose ... exec -T harness tar -czf - -C /data var/workspace conversations deliveries \
        ledger orders releases > records.tgz

What this does:
- ledger/, deliveries/, orders/, releases/: the server's files, copied as they are. The server's
  files are append-only supersets of older copies, so a copy replaces the older one.
- conversations/: order ids repeat across runs ("larkspur-order-1" in every Larkspur run) and the
  server appended every run's questions to one file. Each record is assigned to the run whose order
  of that id came last before it (orders/orders.jsonl gives each order's time and run), tagged with
  run_id and product_id, and written to conversations/<order_id>~<run_id[:8]>.jsonl.
- molds/<product_id>/<version>.json: each released version's mold, read from the product
  repository at its tag (git show v<version>:mold.json).
- products/<product_id>/: the product repository as a git bundle (clone it with
  `git clone <bundle>`), plus its issues/ and its commit log (author, date, message) as text.

It refuses to write anything that looks like a token or a secret.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(r"whsec_|eyJ[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,}|"
                    r"Bearer [A-Za-z0-9._-]{20,}")


def check_clean(text: str, where: str) -> None:
    if SECRET.search(text):
        sys.exit(f"refusing: {where} looks like it holds a token or secret")


def copy_folder(src: Path, name: str) -> int:
    n = 0
    for f in sorted((src / name).glob("*.jsonl")):
        text = f.read_text(encoding="utf-8")
        check_clean(text, str(f))
        (ROOT / name).mkdir(exist_ok=True)
        (ROOT / name / f.name).write_text(text, encoding="utf-8")
        n += 1
    return n


def split_conversations(src: Path) -> int:
    orders = [json.loads(line) for line in (src / "orders" / "orders.jsonl").read_text(encoding="utf-8").splitlines()
              if line.strip()]
    by_id: dict[str, list[dict]] = {}
    for o in orders:
        by_id.setdefault(o["order_id"], []).append(o)
    for lst in by_id.values():
        lst.sort(key=lambda o: o["recorded_at"])
    out: dict[str, list[str]] = {}
    for f in sorted((src / "conversations").glob("*.jsonl")):
        order_id = f.stem.split("~")[0]
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            run_id, product_id = rec.get("run_id") or "", rec.get("product_id") or ""
            if not run_id:
                # an order's records start a moment before the order is logged as received
                # (the order is logged when its stage loop starts), so allow a minute's slack
                prior = [o for o in by_id.get(order_id, []) if o["recorded_at"] <= _plus(rec["recorded_at"], 60)]
                if prior:
                    run_id, product_id = prior[-1]["run_id"], prior[-1]["product_id"]
            rec = {**rec, "run_id": run_id or "unknown", "product_id": product_id or "unknown"}
            out.setdefault(f"{order_id}~{(run_id or 'unknown')[:8]}", []).append(json.dumps(rec, ensure_ascii=False))
    (ROOT / "conversations").mkdir(exist_ok=True)
    for name, lines in out.items():
        text = "\n".join(lines) + "\n"
        check_clean(text, name)
        (ROOT / "conversations" / f"{name}.jsonl").write_text(text, encoding="utf-8")
    return len(out)


def _plus(iso: str, seconds: int) -> str:
    from datetime import datetime, timedelta
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")) + timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          encoding="utf-8").stdout


def collect_products(src: Path) -> list[str]:
    done = []
    for ws in sorted((src / "var" / "workspace").glob("*")):
        repo = ws / "repo"
        if not (repo / ".git").exists():
            continue
        pid = ws.name
        dest = ROOT / "products" / pid
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        git(repo, "bundle", "create", str(dest / f"{pid}.bundle"), "--all")
        log = git(repo, "log", "--reverse", "--format=commit %H%nAuthor: %an <%ae>%nDate:   %aI%n%n%B")
        (dest / "commits.txt").write_text(log, encoding="utf-8")
        if (repo / "issues").exists():
            shutil.copytree(repo / "issues", dest / "issues")
        molds = ROOT / "molds" / pid
        molds.mkdir(parents=True, exist_ok=True)
        for tag in git(repo, "tag", "--list", "v*").split():
            mold = git(repo, "show", f"{tag}:mold.json")
            check_clean(mold, f"{pid} {tag} mold")
            (molds / f"{tag[1:]}.json").write_text(mold, encoding="utf-8")
        for f in dest.rglob("*"):
            if f.is_file() and f.suffix in (".md", ".txt"):
                check_clean(f.read_text(encoding="utf-8"), str(f))
        done.append(pid)
    return done


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    for name in ("ledger", "deliveries", "orders", "releases"):
        print(f"{name}: {copy_folder(src, name)} file(s)")
    print(f"conversations: {split_conversations(src)} file(s), one per order and run")
    print(f"products and molds: {', '.join(collect_products(src))}")


if __name__ == "__main__":
    main()
