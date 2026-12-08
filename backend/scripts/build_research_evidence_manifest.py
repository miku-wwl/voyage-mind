from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Iterable
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_ROOT = REPO_ROOT / "research/results/v1.1.0"
FINAL_FREEZE_ROOT = REPO_ROOT / "research/results/final-freeze-2026-12-08"
RESEARCH_ROOT = REPO_ROOT / "research"
MANUAL_ROOT = REPO_ROOT / "manual"
LEGACY_SUMS = RESULTS_ROOT / "SHA256SUMS.txt"
MANIFEST_PATH = REPO_ROOT / "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json"
SUMS_PATH = REPO_ROOT / "research/manifest/SHA256SUMS.txt"
GENERATOR_PATH = Path(__file__).resolve()
GENERATED_MANIFEST_PATHS = {
    "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json",
    "research/manifest/SHA256SUMS.txt",
}
MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
HASH_VALUE = re.compile(r"^[0-9a-fA-F]{7,64}$")
CACHE_DIRECTORIES = {
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".cache",
    ".tox",
    ".venv",
    "node_modules",
    ".idea",
    ".vscode",
    "tmp",
    "temp",
    "build",
    "dist",
    "build-cache",
    "dist-cache",
}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".temp",
    ".swp",
    ".swo",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".duckdb",
    ".log",
    ".bak",
    ".tar",
    ".zip",
    ".7z",
}
EXCLUDED_NAMES = {".ds_store", "thumbs.db"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_asset_bytes(data: bytes) -> bytes:
    """Normalize UTF-8 text line endings so the manifest is stable across checkouts."""
    if b"\0" in data:
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data.replace(b"\r\n", b"\n")


def _git_show_at_revision(revision_path: str, repo_root: Path = REPO_ROOT) -> bytes | None:
    result = subprocess.run(
        ["git", "show", revision_path],
        cwd=repo_root,
        check=False,
        capture_output=True,
    )
    return result.stdout if result.returncode == 0 else None


def _git_show(path: str, repo_root: Path = REPO_ROOT) -> bytes | None:
    return _git_show_at_revision(f"HEAD:{path}", repo_root)


def _git_blob_oid(revision_path: str, repo_root: Path = REPO_ROOT) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", revision_path],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _historical_checksum_origin(
    relative: str,
    expected_sha256: str,
    repo_root: Path = REPO_ROOT,
    *,
    canonical_sha256: str | None = None,
) -> tuple[str | None, str | None, int]:
    """Locate a recorded historical byte hash without substituting today's hash."""
    history = subprocess.run(
        ["git", "rev-list", "--all", "--", relative],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    commits = history.stdout.splitlines() if history.returncode == 0 else []
    for commit in commits:
        content = _git_show_at_revision(f"{commit}:{relative}", repo_root)
        if content is None:
            continue
        if _sha256(content) == expected_sha256 or (
            canonical_sha256 is not None
            and _sha256(_canonical_asset_bytes(content)) == canonical_sha256
        ):
            return commit, _git_blob_oid(f"{commit}:{relative}", repo_root), len(commits)
    return None, None, len(commits)


def _is_allowed_asset_path(relative: str) -> bool:
    parts = Path(relative).as_posix().split("/")
    lowered = [part.lower() for part in parts]
    if any(part in CACHE_DIRECTORIES for part in lowered):
        return False
    name = lowered[-1]
    if name in EXCLUDED_NAMES or name == ".env" or name.startswith(".env."):
        return False
    if name.endswith("~") or Path(name).suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    return True


def _tracked_asset_paths(
    repo_root: Path,
    scopes: Iterable[str],
    explicit_paths: Iterable[str] = (),
) -> list[Path]:
    """Return existing Git-index files in scope, excluding local/build artifacts.

    `git ls-files --cached` deliberately ignores untracked files, so a local cache or
    temporary file cannot silently enter the reproducibility manifest.
    """
    listing = subprocess.run(
        ["git", "ls-files", "--cached", "-z"],
        cwd=repo_root,
        check=False,
        capture_output=True,
    )
    if listing.returncode != 0:
        raise RuntimeError("Unable to enumerate Git-index files for the evidence manifest.")
    tracked = {
        raw.decode("utf-8").replace("\\", "/")
        for raw in listing.stdout.split(b"\0")
        if raw
    }
    normalized_scopes = tuple(scope.strip("/") for scope in scopes)
    candidates = {
        path
        for path in tracked
        if any(path == scope or path.startswith(f"{scope}/") for scope in normalized_scopes)
        and path not in GENERATED_MANIFEST_PATHS
    }
    candidates.update(Path(path).as_posix() for path in explicit_paths)

    result: list[Path] = []
    for relative in sorted(candidates):
        if not _is_allowed_asset_path(relative):
            continue
        if relative not in tracked:
            raise ValueError(f"Evidence asset is not tracked by Git: {relative}")
        target = (repo_root / Path(relative)).resolve()
        if repo_root.resolve() not in target.parents:
            raise ValueError(f"Evidence asset resolves outside the repository: {relative}")
        if not target.is_file():
            raise ValueError(f"Tracked evidence asset is missing from the worktree: {relative}")
        result.append(target)
    return result


def _blob_relation(raw: bytes, git_bytes: bytes) -> str:
    if git_bytes == raw:
        return "SAME_BYTES_AS_BASELINE_HEAD"
    if raw.replace(b"\r\n", b"\n") == git_bytes:
        return "WORKTREE_CRLF_NORMALIZES_TO_BASELINE_HEAD"
    if git_bytes.replace(b"\r\n", b"\n") == raw:
        return "BASELINE_CRLF_NORMALIZES_TO_WORKTREE"
    return "WORKTREE_DIFFERS_FROM_BASELINE_HEAD"


def _legacy_entries() -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for line_number, line in enumerate(LEGACY_SUMS.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        if len(line) < 66 or line[64] not in {" ", "*"}:
            raise ValueError(f"Malformed historical SHA256SUMS.txt line {line_number}.")
        expected = line[:64].lower()
        relative = line[65:].lstrip("* ")
        target = (LEGACY_SUMS.parent / relative).resolve()
        if REPO_ROOT not in target.parents or not target.is_file():
            raise ValueError(
                f"Historical checksum path is missing or outside the repository: {relative}"
            )
        raw = target.read_bytes()
        actual = _sha256(raw)
        canonical_actual_sha256 = _sha256(_canonical_asset_bytes(raw))
        repo_path = target.relative_to(REPO_ROOT).as_posix()
        git_bytes = _git_show(repo_path)
        git_digest = _sha256(git_bytes) if git_bytes is not None else ""
        canonical_git_digest = (
            _sha256(_canonical_asset_bytes(git_bytes)) if git_bytes is not None else ""
        )
        head_blob_oid = _git_blob_oid(f"HEAD:{repo_path}")
        historical_commit: str | None = None
        historical_blob_oid: str | None = None
        searched_commit_count = 0
        if actual == expected:
            status = "EXACT_WORKTREE_MATCH"
            relation = (
                "RECORDED_SHA_MATCHES_WORKTREE_AND_BASELINE_GIT_BLOB_AFTER_EOL_NORMALIZATION"
                if canonical_git_digest == canonical_actual_sha256
                else "RECORDED_SHA_MATCHES_WORKTREE_BUT_BASELINE_GIT_CONTENT_DIFFERS"
            )
            historical_commit, historical_blob_oid, searched_commit_count = (
                _historical_checksum_origin(
                    repo_path,
                    expected,
                    canonical_sha256=canonical_actual_sha256,
                )
            )
        elif git_digest == expected:
            status = "RECORDED_GIT_BLOB_MATCH"
            relation = "RECORDED_SHA_MATCHES_CURRENT_BASELINE_HEAD_CONTENT"
            historical_commit, historical_blob_oid, searched_commit_count = (
                _historical_checksum_origin(repo_path, expected)
            )
        else:
            historical_commit, historical_blob_oid, searched_commit_count = (
                _historical_checksum_origin(repo_path, expected)
            )
            status = "HISTORICAL_SHA_MISMATCH"
            relation = (
                "RECORDED_SHA_MATCHES_HISTORICAL_COMMIT_CONTENT_CURRENT_VERSION_CHANGED"
                if historical_commit
                else "RECORDED_SHA_UNVERIFIED_NO_MATCH_IN_LOCAL_PATH_HISTORY"
            )
        entries.append(
            {
                "path": repo_path,
                "recorded_sha256": expected,
                "worktree_sha256": actual,
                "head_blob_sha256": git_digest,
                "head_git_blob_oid": head_blob_oid or "",
                "historical_source_commit": historical_commit or "",
                "historical_git_blob_oid": historical_blob_oid or "",
                "historical_path_commit_count_searched": str(searched_commit_count),
                "current_version_relationship": relation,
                "status": status,
            }
        )
    return entries


def _asset_entries(
    paths: list[Path], repo_root: Path = REPO_ROOT
) -> list[dict[str, object]]:
    manifest_output_paths = {
        (repo_root / "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json").resolve(),
        (repo_root / "research/manifest/SHA256SUMS.txt").resolve(),
    }
    entries = []
    for path in sorted(paths, key=lambda item: item.relative_to(repo_root).as_posix()):
        if path in manifest_output_paths:
            continue
        raw = path.read_bytes()
        canonical_raw = _canonical_asset_bytes(raw)
        relative = path.relative_to(repo_root).as_posix()
        git_bytes = _git_show(relative, repo_root)
        if git_bytes is None:
            relation = "UNTRACKED_AT_BASELINE"
            git_digest = None
            git_blob_oid = None
        else:
            canonical_git_bytes = _canonical_asset_bytes(git_bytes)
            git_digest = _sha256(canonical_git_bytes)
            git_blob_oid = _git_blob_oid(f"HEAD:{relative}", repo_root)
            relation = (
                "MATCHES_BASELINE_GIT_BLOB_AFTER_EOL_NORMALIZATION"
                if canonical_raw == canonical_git_bytes
                else "WORKTREE_DIFFERS_FROM_BASELINE_HEAD"
            )
        entries.append(
            {
                "path": relative,
                "size_bytes": len(canonical_raw),
                "sha256": _sha256(canonical_raw),
                "baseline_head_sha256": git_digest,
                "baseline_head_git_blob_oid": git_blob_oid,
                "worktree_relation": relation,
            }
        )
    return entries


def _local_markdown_links(paths: list[Path]) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    for source in paths:
        if source.suffix.lower() != ".md":
            continue
        text = source.read_text(encoding="utf-8", errors="replace")
        for target_text in MARKDOWN_LINK.findall(text):
            target_text = target_text.strip().split("#", 1)[0]
            if not target_text or "://" in target_text or target_text.startswith(("mailto:", "#")):
                continue
            target = (source.parent / unquote(target_text)).resolve()
            exists = target.is_file() or target.is_dir()
            checks.append(
                {
                    "source": source.relative_to(REPO_ROOT).as_posix(),
                    "target": target_text,
                    "status": "OK" if exists else "MISSING",
                }
            )
    return checks


def _provenance_hash_references(
    json_paths: list[Path], asset_entries: list[dict[str, object]]
) -> list[dict[str, str]]:
    wanted = {
        "source_sha",
        "source_sha256",
        "source_git_sha",
        "dataset_sha",
        "dataset_sha256",
        "dataset_source_git_sha",
    }
    found: set[tuple[str, str, str, str | None]] = set()

    def walk(
        value: object, path: str, key_path: str, source_commit: str | None = None
    ) -> None:
        if isinstance(value, dict):
            local_commit = next(
                (
                    str(child).lower()
                    for key, child in value.items()
                    if str(key).lower()
                    in {
                        "source_git_sha",
                        "observed_source_git_sha",
                        "baseline_main_sha",
                        "dataset_source_git_sha",
                    }
                    and isinstance(child, str)
                    and HASH_VALUE.fullmatch(child)
                ),
                source_commit,
            )
            for key, child in value.items():
                key_text = str(key).lower()
                child_path = f"{key_path}.{key_text}"
                if key_text in wanted and isinstance(child, str) and HASH_VALUE.fullmatch(child):
                    found.add((path, child_path, child.lower(), local_commit))
                walk(child, path, child_path, local_commit)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, path, f"{key_path}[{index}]", source_commit)

    for path in json_paths:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            continue
        walk(value, path.relative_to(REPO_ROOT).as_posix(), "$")
    source_commit_cache: dict[str, bool] = {}
    dataset_tree_cache: dict[str, list[tuple[str, bytes]]] = {}

    def commit_exists(commit: str) -> bool:
        if commit not in source_commit_cache:
            result = subprocess.run(
                ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
                cwd=REPO_ROOT,
                check=False,
                capture_output=True,
            )
            source_commit_cache[commit] = result.returncode == 0
        return source_commit_cache[commit]

    def dataset_tree(commit: str) -> list[tuple[str, bytes]]:
        if commit not in dataset_tree_cache:
            listing = subprocess.run(
                [
                    "git",
                    "ls-tree",
                    "-r",
                    "--name-only",
                    commit,
                    "--",
                    "backend/app/evaluation/datasets",
                ],
                cwd=REPO_ROOT,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            files: list[tuple[str, bytes]] = []
            if listing.returncode == 0:
                for relative in listing.stdout.splitlines():
                    if not relative.lower().endswith((".json", ".jsonl", ".csv")):
                        continue
                    blob = subprocess.run(
                        ["git", "show", f"{commit}:{relative}"],
                        cwd=REPO_ROOT,
                        check=False,
                        capture_output=True,
                    )
                    if blob.returncode == 0:
                        files.append((relative, blob.stdout))
            dataset_tree_cache[commit] = files
        return dataset_tree_cache[commit]

    asset_hashes: dict[str, str] = {}
    for entry in asset_entries:
        for key in ("sha256", "baseline_head_sha256"):
            digest = entry.get(key)
            if isinstance(digest, str) and digest:
                asset_hashes[digest] = str(entry["path"])

    verified: list[dict[str, str]] = []
    for source, field, digest, source_commit in sorted(found):
        record = {
            "source_file": source,
            "field": field,
            "recorded_hash": digest,
        }
        if field.endswith(
            (
                ".source_git_sha",
                ".observed_source_git_sha",
                ".baseline_main_sha",
                ".dataset_source_git_sha",
                ".source_sha",
            )
        ):
            record["verification_status"] = (
                "SOURCE_COMMIT_EXISTS" if commit_exists(digest) else "SOURCE_COMMIT_NOT_FOUND"
            )
        elif field.endswith((".dataset_sha", ".dataset_sha256")):
            if digest in asset_hashes:
                record["verification_status"] = "MATCHES_MANIFEST_ASSET"
                record["matched_path"] = asset_hashes[digest]
            else:
                match: tuple[str, str] | None = None
                commits = [source_commit] if source_commit else []
                for commit in commits:
                    if not commit_exists(commit):
                        continue
                    for relative, blob in dataset_tree(commit):
                        if _sha256(blob) == digest:
                            match = (commit, relative)
                            break
                        if _sha256(blob.replace(b"\n", b"\r\n")) == digest:
                            match = (commit, relative)
                            break
                    if match:
                        break
                if match:
                    record["verification_status"] = "MATCHES_SOURCE_DATASET_BLOB_OR_CRLF"
                    record["matched_source_commit"] = match[0]
                    record["matched_path"] = match[1]
                else:
                    record["verification_status"] = "DATASET_HASH_NOT_FOUND_IN_RECORDED_SOURCE"
                    if source_commit:
                        record["recorded_source_commit"] = source_commit
        else:
            record["verification_status"] = "RECORDED_SHA256_NOT_CLASSIFIED"
        verified.append(record)
    return verified


def build_manifest() -> dict[str, object]:
    legacy = _legacy_entries()
    asset_paths = _tracked_asset_paths(
        REPO_ROOT,
        scopes=(
            RESEARCH_ROOT.relative_to(REPO_ROOT).as_posix(),
            MANUAL_ROOT.relative_to(REPO_ROOT).as_posix(),
        ),
        explicit_paths=(
            *(item["path"] for item in legacy),
            GENERATOR_PATH.relative_to(REPO_ROOT).as_posix(),
        ),
    )
    entries = _asset_entries(asset_paths, REPO_ROOT)
    links = _local_markdown_links(asset_paths)
    return {
        "schema_version": 1,
        "scope": "All Git-tracked research results, protocols, scripts, manifests, and related research artifacts; the full Chinese textbook source/diagram/build tree; all assets referenced by the preserved historical SHA256SUMS.txt; and this manifest generator. Generated manifest outputs and local/build artifacts are excluded.",
        "legacy_checksum_manifest": {
            "path": LEGACY_SUMS.relative_to(REPO_ROOT).as_posix(),
            "sha256": _sha256(LEGACY_SUMS.read_bytes()),
            "entry_count": len(legacy),
            "status_counts": {
                status: sum(item["status"] == status for item in legacy)
                for status in sorted({item["status"] for item in legacy})
            },
            "entries": legacy,
        },
        "asset_count": len(entries),
        "research_asset_count": sum(
            str(entry["path"]).startswith("research/") for entry in entries
        ),
        "final_freeze_asset_count": sum(
            str(entry["path"]).startswith("research/results/final-freeze-2026-12-08/")
            for entry in entries
        ),
        "textbook_asset_count": sum(str(entry["path"]).startswith("manual/") for entry in entries),
        "assets": entries,
        "local_markdown_link_count": len(links),
        "missing_local_markdown_links": [item for item in links if item["status"] == "MISSING"],
        "recorded_source_and_dataset_hashes": _provenance_hash_references(
            [path for path in asset_paths if path.suffix.lower() == ".json"], entries
        ),
    }


def _render(value: dict[str, object]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build or verify the unified VoyageMind research evidence manifest."
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    manifest_bytes = _render(build_manifest())
    sums_bytes = f"{_sha256(manifest_bytes)}  {MANIFEST_PATH.name}\n".encode("ascii")
    if args.write:
        MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST_PATH.write_bytes(manifest_bytes)
        SUMS_PATH.write_bytes(sums_bytes)
        print(
            json.dumps(
                {
                    "written": MANIFEST_PATH.relative_to(REPO_ROOT).as_posix(),
                    "sha256": _sha256(manifest_bytes),
                }
            )
        )
        return
    if not MANIFEST_PATH.is_file() or MANIFEST_PATH.read_bytes() != manifest_bytes:
        raise SystemExit("Unified research evidence manifest is stale or incomplete.")
    if not SUMS_PATH.is_file() or SUMS_PATH.read_bytes() != sums_bytes:
        raise SystemExit("Unified research evidence manifest checksum is stale.")
    print(
        json.dumps(
            {
                "verified": True,
                "asset_count": len(build_manifest()["assets"]),
                "sha256": _sha256(manifest_bytes),
            }
        )
    )


if __name__ == "__main__":
    main()
