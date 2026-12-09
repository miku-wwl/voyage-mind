from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

MANIFEST = "docs/learning/LEARNING_ASSET_MANIFEST.json"
SCOPES = (
    "docs/ai-agent-engineering-masterclass/",
    "docs/advanced-agent-learning/",
    "docs/learning/",
)
EXCLUDED = {MANIFEST}
CACHE = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache", ".venv", "node_modules", "build", "dist", "tmp", "temp"}
SUFFIXES = {".pyc", ".pyo", ".tmp", ".log", ".db", ".sqlite", ".zip"}
APP_BASELINE = "78c1bb2f0093e4fb74411adb1cee2bfa43552d10"


def run_git(repo: Path, *args: str, binary: bool = False) -> bytes | str:
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=not binary, encoding=None if binary else "utf-8")
    return result.stdout if binary else result.stdout.strip()


def allowed(path: str) -> bool:
    p = PurePosixPath(path)
    if path in EXCLUDED or any(part.lower() in CACHE for part in p.parts):
        return False
    if p.name.lower().startswith(".env") or p.suffix.lower() in SUFFIXES:
        return False
    return any(path.startswith(scope) for scope in SCOPES)


def tracked_paths(repo: Path, revision: str | None) -> list[str]:
    if revision is None:
        raw = run_git(repo, "ls-files", "--cached", "-z", binary=True)
    else:
        raw = run_git(repo, "ls-tree", "-r", "-z", "--name-only", revision, binary=True)
    assert isinstance(raw, bytes)
    paths = [item.decode("utf-8").replace("\\", "/") for item in raw.split(b"\0") if item]
    return sorted(path for path in paths if allowed(path))


def build_manifest(repo: Path, revision: str | None = None) -> dict[str, Any]:
    entries = []
    for path in tracked_paths(repo, revision):
        spec = f"{revision}:{path}" if revision else f":{path}"
        blob = run_git(repo, "show", spec, binary=True)
        oid = run_git(repo, "rev-parse", spec)
        assert isinstance(blob, bytes) and isinstance(oid, str)
        entries.append({"path": path, "size_bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest(), "git_blob_oid": oid})
    return {
        "schema_version": 1,
        "scope": list(SCOPES),
        "excluded_generated_path": MANIFEST,
        "application_baseline_tag": "v2.0.0",
        "application_baseline_sha": APP_BASELINE,
        "entries": entries,
        "entry_count": len(entries),
    }


def render(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def check_manifest(repo: Path, revision: str = "HEAD") -> dict[str, Any]:
    repo = repo.resolve()
    expected = run_git(repo, "show", f"{revision}:{MANIFEST}", binary=True)
    assert isinstance(expected, bytes)
    generated = render(build_manifest(repo, revision))
    return {"ok": expected == generated, "revision": revision, "entry_count": len(json.loads(generated)["entries"]), "manifest_sha256": hashlib.sha256(expected).hexdigest(), "errors": [] if expected == generated else ["learning_manifest_stale"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build/check a separate manifest for learning documents and experiments.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true", help="Generate from the current Git index; stage source files first.")
    action.add_argument("--check", action="store_true", help="Verify the committed manifest against HEAD.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    repo = args.repo.resolve()
    path = repo / MANIFEST
    if args.write:
        value = render(build_manifest(repo, None))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
        print(json.dumps({"written": MANIFEST, "entry_count": len(json.loads(value)["entries"]), "sha256": hashlib.sha256(value).hexdigest()}))
        return
    result = check_manifest(repo)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
