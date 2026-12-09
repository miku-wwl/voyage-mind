from __future__ import annotations

import argparse
import csv
import hashlib
import json
import posixpath
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

CACHE_DIRECTORIES = {
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache",
    ".tox", ".venv", "node_modules", ".idea", ".vscode", "tmp", "temp",
    "build", "dist", "build-cache", "dist-cache",
}
EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".tmp", ".temp", ".swp", ".swo", ".db", ".sqlite",
    ".sqlite3", ".duckdb", ".log", ".bak", ".tar", ".zip", ".7z",
}
GENERATED = {
    "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json",
    "research/manifest/SHA256SUMS.txt",
}
MANIFEST_PATH = "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json"
MANIFEST_SUMS_PATH = "research/manifest/SHA256SUMS.txt"
LEGACY_SUMS_PATH = "research/results/v1.1.0/SHA256SUMS.txt"
GENERATOR_PATH = "backend/scripts/build_research_evidence_manifest.py"
EXPECTED_LEGACY_ENTRIES = 54
EXPECTED_LEGACY_MISMATCHES = 2
ARCHIVE_MAP = "docs/audit/ARCHIVED_ASSETS.csv"
ARCHIVED_SCREENSHOT_ROOT = "research/results/v1.1.0/closure-2026-12-08/browser-evidence/"
PRODUCT_RELEASE_SHA = "78c1bb2f0093e4fb74411adb1cee2bfa43552d10"
PRODUCT_ZIP_SHA256 = "4d11faa88f3d9674246a1222a3ab9d6f4bef9b1c8b2e9b079143122c42a5b85f"


def canonical_bytes(data: bytes) -> bytes:
    if b"\0" in data:
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data.replace(b"\r\n", b"\n")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_git(repo: Path, *args: str, binary: bool = False) -> bytes | str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True,
        text=not binary, encoding=None if binary else "utf-8",
    )
    return result.stdout if binary else result.stdout.strip()


def is_allowed_product_path(relative: str) -> bool:
    path = PurePosixPath(relative)
    parts = [part.lower() for part in path.parts]
    if any(part in CACHE_DIRECTORIES for part in parts):
        return False
    name = path.name.lower()
    if name in {".ds_store", "thumbs.db", ".env"} or name.startswith(".env."):
        return False
    return not (name.endswith("~") or path.suffix.lower() in EXCLUDED_SUFFIXES)


def compare_paths(expected: set[str], actual: set[str]) -> dict[str, list[str]]:
    return {"missing": sorted(expected - actual), "unexpected": sorted(actual - expected)}


def verify_asset_bytes(data: bytes, entry: dict[str, Any]) -> list[str]:
    canonical = canonical_bytes(data)
    problems: list[str] = []
    if len(canonical) != entry.get("size_bytes"):
        problems.append("size_bytes")
    if sha256(canonical) != entry.get("sha256"):
        problems.append("sha256")
    return problems


def revision_tree_paths(repo: Path, revision: str) -> set[str]:
    raw = run_git(repo, "ls-tree", "-r", "-z", "--name-only", revision, binary=True)
    assert isinstance(raw, bytes)
    return {item.decode("utf-8").replace("\\", "/") for item in raw.split(b"\0") if item}


def revision_blob(repo: Path, revision: str, relative: str) -> bytes:
    return run_git(repo, "show", f"{revision}:{relative}", binary=True)  # type: ignore[return-value]


def revision_tree_blobs(repo: Path, revision: str) -> tuple[dict[str, str], dict[str, bytes]]:
    """Read one immutable tree with a small number of Git subprocesses."""
    raw = run_git(repo, "ls-tree", "-r", "-z", revision, binary=True)
    assert isinstance(raw, bytes)
    object_by_path: dict[str, str] = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        metadata, encoded_path = record.split(b"\t", 1)
        _mode, object_type, object_id = metadata.decode("ascii").split()
        if object_type == "blob":
            object_by_path[encoded_path.decode("utf-8").replace("\\", "/")] = object_id

    object_ids = list(dict.fromkeys(object_by_path.values()))
    if not object_ids:
        return object_by_path, {}
    result = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=("\n".join(object_ids) + "\n").encode("ascii"),
        check=True, capture_output=True,
    )
    content_by_object: dict[str, bytes] = {}
    cursor = 0
    for requested in object_ids:
        newline = result.stdout.index(b"\n", cursor)
        header = result.stdout[cursor:newline].decode("ascii").split()
        if len(header) != 3 or header[1] != "blob" or header[0] != requested:
            raise ValueError(f"Unexpected git cat-file response for object {requested}")
        size = int(header[2])
        start = newline + 1
        end = start + size
        content_by_object[requested] = result.stdout[start:end]
        if result.stdout[end:end + 1] != b"\n":
            raise ValueError(f"Truncated git cat-file response for object {requested}")
        cursor = end + 1
    return object_by_path, {
        path: content_by_object[object_id] for path, object_id in object_by_path.items()
    }


def product_scope_paths(repo: Path, revision: str) -> set[str]:
    tracked = revision_tree_paths(repo, revision)
    scoped = {
        path for path in tracked
        if path.startswith(("research/", "manual/"))
        and path not in GENERATED and is_allowed_product_path(path)
    }
    sums = revision_blob(repo, revision, LEGACY_SUMS_PATH).decode("utf-8").splitlines()
    for line in sums:
        if not line.strip():
            continue
        if len(line) < 66 or line[64] not in {" ", "*"}:
            raise ValueError("Malformed historical SHA256SUMS.txt line")
        referenced = line[65:].lstrip("* ")
        normalized = posixpath.normpath(posixpath.join("research/results/v1.1.0", referenced))
        scoped.add(normalized)
    scoped.add(GENERATOR_PATH)
    return {path for path in scoped if is_allowed_product_path(path)}


def _verify_manifest_hash_sidecar(repo: Path, revision: str, manifest_data: bytes) -> list[str]:
    problems: list[str] = []
    sums = revision_blob(repo, revision, MANIFEST_SUMS_PATH).decode("ascii").strip()
    fields = sums.split()
    if len(fields) != 2 or fields[0].lower() != sha256(manifest_data):
        problems.append("manifest_sha256_sidecar_mismatch")
    elif fields[1] != Path(MANIFEST_PATH).name:
        problems.append("manifest_sha256_sidecar_filename_mismatch")
    return problems


def _verify_archived_screenshots(
    repo: Path, archive_map: bytes, entries: dict[str, dict[str, Any]], tracked: set[str],
) -> tuple[set[str], list[dict[str, Any]]]:
    verified: set[str] = set()
    errors: list[dict[str, Any]] = []
    for row in csv.DictReader(archive_map.decode("utf-8").splitlines()):
        if row.get("classification") != "browser_evidence":
            continue
        path = row.get("original_path", "")
        entry = entries.get(path)
        if (
            entry is None or not path.startswith(ARCHIVED_SCREENSHOT_ROOT)
            or PurePosixPath(path).suffix != ".png" or path in verified or path in tracked
            or row.get("archive_tag") != "v2.0.0"
            or row.get("archive_source_sha") != PRODUCT_RELEASE_SHA
            or row.get("archive_internal_path") != path
            or row.get("archive_sha256") != PRODUCT_ZIP_SHA256
            or row.get("original_sha256") != entry.get("sha256")
            or row.get("archive_member_sha256") != entry.get("sha256")
            or row.get("archive_byte_match") != "EXACT"
        ):
            errors.append({"kind": "invalid_archived_product_asset", "path": path})
            continue
        try:
            recovered = revision_blob(repo, PRODUCT_RELEASE_SHA, path)
        except subprocess.CalledProcessError:
            errors.append({"kind": "archive_source_blob_unavailable", "path": path})
            continue
        if verify_asset_bytes(recovered, entry):
            errors.append({"kind": "archive_source_blob_mismatch", "path": path})
            continue
        verified.add(path)
    return verified, errors


def check_manifest(repo: Path, revision: str = "HEAD") -> dict[str, Any]:
    repo = repo.resolve()
    head = run_git(repo, "rev-parse", "HEAD")
    target = run_git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}")
    if head != target:
        return {"ok": False, "revision": revision, "head": head, "errors": ["checkout_must_be_at_requested_revision"]}

    object_by_path, blobs = revision_tree_blobs(repo, revision)
    manifest_data = blobs[MANIFEST_PATH]
    manifest = json.loads(manifest_data)
    entries = {str(entry["path"]): entry for entry in manifest["assets"]}
    expected = set(entries)
    sums_data = blobs[LEGACY_SUMS_PATH]
    tracked = set(object_by_path)
    actual = {
        path for path in tracked
        if path.startswith(("research/", "manual/"))
        and path not in GENERATED and is_allowed_product_path(path)
    }
    for line in sums_data.decode("utf-8").splitlines():
        if not line.strip():
            continue
        if len(line) < 66 or line[64] not in {" ", "*"}:
            raise ValueError("Malformed historical SHA256SUMS.txt line")
        referenced = line[65:].lstrip("* ")
        normalized = posixpath.normpath(posixpath.join("research/results/v1.1.0", referenced))
        actual.add(normalized)
    actual.add(GENERATOR_PATH)
    actual = {path for path in actual if is_allowed_product_path(path)}
    archived, errors = _verify_archived_screenshots(repo, blobs.get(ARCHIVE_MAP, b""), entries, tracked)
    scope_diff = compare_paths(expected, actual | archived)
    if scope_diff["missing"] or scope_diff["unexpected"]:
        errors.append({"kind": "product_scope_mismatch", **scope_diff})

    for path, entry in entries.items():
        if path in archived:
            continue
        if path not in object_by_path:
            errors.append({"kind": "asset_not_in_git_tree", "path": path})
            continue
        local = repo.joinpath(*PurePosixPath(path).parts)
        if not local.is_file():
            errors.append({"kind": "asset_missing_from_worktree", "path": path})
            continue
        local_issues = verify_asset_bytes(local.read_bytes(), entry)
        blob = blobs[path]
        blob_issues = verify_asset_bytes(blob, entry)
        if local_issues or blob_issues:
            errors.append({"kind": "asset_hash_mismatch", "path": path, "worktree": local_issues, "git_blob": blob_issues})
        expected_blob_oid = entry.get("baseline_head_git_blob_oid")
        actual_blob_oid = object_by_path[path]
        if expected_blob_oid and actual_blob_oid != expected_blob_oid:
            errors.append({"kind": "baseline_git_blob_oid_mismatch", "path": path})

    legacy = manifest.get("legacy_checksum_manifest", {})
    legacy_entries = legacy.get("entries", [])
    legacy_counts = legacy.get("status_counts", {})
    mismatch_count = int(legacy_counts.get("HISTORICAL_SHA_MISMATCH", 0))
    if len(legacy_entries) != EXPECTED_LEGACY_ENTRIES:
        errors.append({"kind": "legacy_entry_count_changed", "expected": EXPECTED_LEGACY_ENTRIES, "actual": len(legacy_entries)})
    if mismatch_count != EXPECTED_LEGACY_MISMATCHES:
        errors.append({"kind": "historical_mismatch_count_changed", "expected": EXPECTED_LEGACY_MISMATCHES, "actual": mismatch_count})
    legacy_git_data = sums_data
    legacy_worktree_path = repo.joinpath(*PurePosixPath(LEGACY_SUMS_PATH).parts)
    legacy_worktree_data = legacy_worktree_path.read_bytes() if legacy_worktree_path.is_file() else b""
    recorded_legacy_hash = legacy.get("sha256")
    expanded_windows_data = legacy_git_data.replace(b"\n", b"\r\n") if b"\r" not in legacy_git_data else legacy_git_data
    same_canonical_bytes = canonical_bytes(legacy_worktree_data) == canonical_bytes(legacy_git_data)
    legacy_hash_verified = recorded_legacy_hash in {
        sha256(legacy_git_data), sha256(legacy_worktree_data), sha256(expanded_windows_data)
    } and same_canonical_bytes
    if not legacy_hash_verified:
        errors.append({"kind": "historical_checksum_file_changed"})
    errors.extend({"kind": problem} for problem in _verify_manifest_hash_sidecar(repo, revision, manifest_data))

    return {
        "ok": not errors,
        "revision": revision,
        "head": head,
        "asset_count": len(expected),
        "actual_product_scope_count": len(actual | archived),
        "product_assets_in_current_tree": len(actual),
        "archived_product_assets_verified": len(archived),
        "unexpected_product_scope_paths": scope_diff["unexpected"],
        "legacy_entry_count": len(legacy_entries),
        "legacy_status_counts": legacy_counts,
        "legacy_checksum_hash_verification": (
            "VERIFIED_WINDOWS_CRLF_CANONICALIZATION"
            if recorded_legacy_hash == sha256(expanded_windows_data)
            and recorded_legacy_hash != sha256(legacy_git_data)
            else "VERIFIED_GIT_OR_WORKTREE_BYTES"
        ) if legacy_hash_verified else "FAILED",
        "historical_search_metadata": "PRESERVED_AS_FROZEN_SNAPSHOT; NOT REQUERIED",
        "local_markdown_links": manifest.get("local_markdown_link_count"),
        "missing_local_markdown_links": len(manifest.get("missing_local_markdown_links", [])),
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministically verify the frozen product evidence manifest without re-running historical ref searches.")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    result = check_manifest(args.repo, args.revision)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
