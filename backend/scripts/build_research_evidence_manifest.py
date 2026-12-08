from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_ROOT = REPO_ROOT / "research/results/v1.1.0"
MANUAL_ROOT = REPO_ROOT / "manual"
LEGACY_SUMS = RESULTS_ROOT / "SHA256SUMS.txt"
MANIFEST_PATH = REPO_ROOT / "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json"
SUMS_PATH = REPO_ROOT / "research/manifest/SHA256SUMS.txt"
GENERATOR_PATH = Path(__file__).resolve()
MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
HASH_VALUE = re.compile(r"^[0-9a-fA-F]{7,64}$")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git_show(path: str) -> bytes | None:
    result = subprocess.run(
        ["git", "show", f"HEAD:{path}"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
    )
    return result.stdout if result.returncode == 0 else None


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
        actual = _sha256(target.read_bytes())
        repo_path = target.relative_to(REPO_ROOT).as_posix()
        git_bytes = _git_show(repo_path)
        git_digest = _sha256(git_bytes) if git_bytes is not None else ""
        if actual == expected:
            status = "EXACT_WORKTREE_MATCH"
        elif git_digest == expected:
            status = "RECORDED_GIT_BLOB_MATCH"
        else:
            status = "HISTORICAL_SHA_MISMATCH"
        entries.append(
            {
                "path": repo_path,
                "recorded_sha256": expected,
                "worktree_sha256": actual,
                "head_blob_sha256": git_digest,
                "status": status,
            }
        )
    return entries


def _asset_entries(legacy: list[dict[str, str]]) -> list[dict[str, object]]:
    paths = {path.resolve() for path in RESULTS_ROOT.rglob("*") if path.is_file()}
    paths.update(path.resolve() for path in MANUAL_ROOT.rglob("*") if path.is_file())
    paths.update(REPO_ROOT / item["path"] for item in legacy)
    paths.add(GENERATOR_PATH.resolve())
    manifest_output_paths = {MANIFEST_PATH.resolve(), SUMS_PATH.resolve()}
    entries = []
    for path in sorted(paths, key=lambda item: item.relative_to(REPO_ROOT).as_posix()):
        if path in manifest_output_paths:
            continue
        raw = path.read_bytes()
        relative = path.relative_to(REPO_ROOT).as_posix()
        git_bytes = _git_show(relative)
        if git_bytes is None:
            relation = "UNTRACKED_AT_BASELINE"
            git_digest = None
        else:
            git_digest = _sha256(git_bytes)
            if git_bytes == raw:
                relation = "SAME_BYTES_AS_BASELINE_HEAD"
            elif raw.replace(b"\r\n", b"\n") == git_bytes:
                relation = "WORKTREE_CRLF_NORMALIZES_TO_BASELINE_HEAD"
            elif git_bytes.replace(b"\r\n", b"\n") == raw:
                relation = "BASELINE_CRLF_NORMALIZES_TO_WORKTREE"
            else:
                relation = "WORKTREE_DIFFERS_FROM_BASELINE_HEAD"
        entries.append(
            {
                "path": relative,
                "size_bytes": len(raw),
                "sha256": _sha256(raw),
                "baseline_head_sha256": git_digest,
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


def _provenance_hash_references(json_paths: list[Path]) -> list[dict[str, str]]:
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
    for entry in _asset_entries(_legacy_entries()):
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
    asset_paths = [path for path in RESULTS_ROOT.rglob("*") if path.is_file()]
    asset_paths.extend(path for path in MANUAL_ROOT.rglob("*") if path.is_file())
    asset_paths.extend(REPO_ROOT / item["path"] for item in legacy)
    asset_paths.append(GENERATOR_PATH.resolve())
    asset_paths = sorted(set(asset_paths), key=lambda item: item.relative_to(REPO_ROOT).as_posix())
    entries = _asset_entries(legacy)
    links = _local_markdown_links(asset_paths)
    return {
        "schema_version": 1,
        "scope": "Complete v1.1.0 research tree, the full Chinese textbook source/diagram/build tree, all assets referenced by the preserved historical SHA256SUMS.txt, and this generator.",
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
            str(entry["path"]).startswith("research/results/v1.1.0/") for entry in entries
        ),
        "textbook_asset_count": sum(str(entry["path"]).startswith("manual/") for entry in entries),
        "assets": entries,
        "local_markdown_link_count": len(links),
        "missing_local_markdown_links": [item for item in links if item["status"] == "MISSING"],
        "recorded_source_and_dataset_hashes": _provenance_hash_references(
            [path for path in asset_paths if path.suffix.lower() == ".json"]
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
