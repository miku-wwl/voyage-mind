"""Verify and recover historical assets from the immutable v2.2.0 Git tree."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

INDEX_PATH = Path(__file__).resolve().parents[1] / "docs" / "ARCHIVE_INDEX.json"
PINNED_TAG = "v2.2.0"
PINNED_COMMIT = "69c20a9ec6167f2f309b5da6a8e8035888205470"
PINNED_TREE = "1df0a4178550abdca7d20c39add935bef0d07e5d"
PINNED_ARCHIVED_FILES = 383
PINNED_ARCHIVED_BYTES = 9_367_421
PINNED_INVENTORY_SHA256 = "2fd45c6d65cd11b65af659b22a9378646dce7330a75251c6a706ebe812b62e54"


class ArchiveError(ValueError):
    """The pinned archive or a requested recovery path failed validation."""


def normalize_archive_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ArchiveError("An archive path must be a non-empty relative path.")
    normalized = value.replace("\\", "/")
    if normalized.startswith("/") or ":" in normalized:
        raise ArchiveError("Absolute paths and drive-qualified paths are not allowed.")
    components = normalized.split("/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in components):
        raise ArchiveError("The archive path contains an unsafe component.")
    return path.as_posix()


def is_archived_path(index: dict[str, Any], value: str) -> bool:
    try:
        path = normalize_archive_path(value)
    except ArchiveError:
        return False
    if path in index.get("exact_paths", []):
        return True
    for scope in index.get("scopes", []):
        prefix = scope.get("path_prefix", "")
        if prefix and path.startswith(prefix) and path not in scope.get("excluded_paths", []):
            return True
    return False


def _git(repo: Path, *args: str, input_bytes: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ArchiveError(f"git {' '.join(args[:2])} failed: {message}")
    return result.stdout


def load_index(path: Path = INDEX_PATH) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ArchiveError("Unsupported archive index schema.")
    return data


def _validate_source(repo: Path, index: dict[str, Any]) -> None:
    if (index.get("source_tag"), index.get("source_commit"), index.get("source_tree_oid")) != (
        PINNED_TAG,
        PINNED_COMMIT,
        PINNED_TREE,
    ):
        raise ArchiveError("The archive index does not identify the fixed v2.2.0 source.")
    if (
        index.get("archived_file_count"),
        index.get("archived_blob_bytes"),
        index.get("archived_inventory_sha256"),
    ) != (PINNED_ARCHIVED_FILES, PINNED_ARCHIVED_BYTES, PINNED_INVENTORY_SHA256):
        raise ArchiveError("The archive index does not match the fixed archived inventory.")
    tag = PINNED_TAG
    expected_commit = PINNED_COMMIT
    commit = _git(repo, "rev-parse", "--verify", f"{tag}^{{commit}}").decode().strip()
    if commit != expected_commit:
        raise ArchiveError(f"Pinned tag {tag} resolves to {commit}, expected {expected_commit}.")
    tree = _git(repo, "rev-parse", "--verify", f"{tag}^{{tree}}").decode().strip()
    if tree != index["source_tree_oid"]:
        raise ArchiveError(f"Pinned tree changed: {tree}.")


def _scope_match(path: str, scope: dict[str, Any]) -> bool:
    prefix = scope.get("path_prefix", "")
    return bool(prefix and path.startswith(prefix) and path not in scope.get("excluded_paths", []))


def _row_bytes(row: dict[str, Any]) -> bytes:
    return f"{row['path']}\t{row['size_bytes']}\t{row['git_blob_oid']}\t{row['sha256']}\n".encode(
        "utf-8"
    )


def verify_archive(repo: Path, index_path: Path = INDEX_PATH) -> dict[str, Any]:
    repo = repo.resolve()
    index = load_index(index_path)
    _validate_source(repo, index)
    tag = index["source_tag"]
    raw_tree = _git(repo, "ls-tree", "-r", "-z", "--full-tree", tag)
    objects: dict[str, str] = {}
    for record in raw_tree.split(b"\0"):
        if not record:
            continue
        metadata, encoded_path = record.split(b"\t", 1)
        _mode, kind, oid = metadata.decode("ascii").split()
        if kind == "blob":
            path = encoded_path.decode("utf-8", "surrogateescape")
            objects[path] = oid

    selected: set[str] = set(index.get("exact_paths", []))
    for path in objects:
        if any(_scope_match(path, scope) for scope in index["scopes"]):
            selected.add(path)
    if not selected.issubset(objects):
        missing = sorted(selected - set(objects))
        raise ArchiveError(f"Archive index references missing source paths: {missing[:5]}")
    object_ids = list(dict.fromkeys(objects[path] for path in sorted(selected)))
    payload = _git(
        repo, "cat-file", "--batch", input_bytes=("\n".join(object_ids) + "\n").encode("ascii")
    )
    content_by_oid: dict[str, bytes] = {}
    cursor = 0
    for requested in object_ids:
        newline = payload.find(b"\n", cursor)
        if newline < 0:
            raise ArchiveError("Truncated Git batch header.")
        header = payload[cursor:newline].decode("ascii").split()
        if len(header) != 3 or header[1] != "blob" or header[0] != requested:
            raise ArchiveError(f"Unexpected Git object response for {requested}.")
        size = int(header[2])
        start, end = newline + 1, newline + 1 + size
        data = payload[start:end]
        if len(data) != size or payload[end : end + 1] != b"\n":
            raise ArchiveError(f"Truncated Git blob {requested}.")
        actual_oid = hashlib.sha1(b"blob " + str(size).encode("ascii") + b"\0" + data).hexdigest()
        if actual_oid != requested:
            raise ArchiveError(f"Git blob verification failed for {requested}.")
        content_by_oid[requested] = data
        cursor = end + 1
    if cursor != len(payload):
        raise ArchiveError("Unexpected trailing bytes in Git object stream.")

    rows = []
    for path in sorted(selected):
        data = content_by_oid[objects[path]]
        rows.append(
            {
                "path": path,
                "size_bytes": len(data),
                "git_blob_oid": objects[path],
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    digest = hashlib.sha256(b"".join(_row_bytes(row) for row in rows)).hexdigest()
    if (
        len(rows) != index["archived_file_count"]
        or sum(row["size_bytes"] for row in rows) != index["archived_blob_bytes"]
        or digest != index["archived_inventory_sha256"]
    ):
        raise ArchiveError(
            "The archive inventory differs from its pinned counts, sizes, or digest."
        )

    scope_results = []
    for scope in index["scopes"]:
        scope_rows = [row for row in rows if _scope_match(row["path"], scope)]
        scope_digest = hashlib.sha256(b"".join(_row_bytes(row) for row in scope_rows)).hexdigest()
        actual = (len(scope_rows), sum(row["size_bytes"] for row in scope_rows), scope_digest)
        expected = (scope["file_count"], scope["blob_bytes"], scope["inventory_sha256"])
        if actual != expected:
            raise ArchiveError(f"Scope verification failed for {scope['path_prefix']}.")
        scope_results.append(
            {
                "path_prefix": scope["path_prefix"],
                "file_count": actual[0],
                "blob_bytes": actual[1],
                "inventory_sha256": actual[2],
            }
        )

    contents = {path: content_by_oid[objects[path]] for path in selected}
    evidence = index["historical_evidence"]
    manifest_path = "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json"
    manifest_data = contents[manifest_path]
    manifest = json.loads(manifest_data)
    manifest_entries = manifest.get("assets", [])
    if len(manifest_entries) != evidence["product_manifest_assets"]:
        raise ArchiveError("The frozen Product Manifest count does not match the archive index.")
    sidecar = contents["research/manifest/SHA256SUMS.txt"].decode("ascii").strip().split()
    if (
        len(sidecar) != 2
        or sidecar[0].lower() != hashlib.sha256(manifest_data).hexdigest()
        or sidecar[1] != Path(manifest_path).name
    ):
        raise ArchiveError("The frozen Product Manifest sidecar does not match its source bytes.")
    learning = json.loads(contents["docs/learning/LEARNING_ASSET_MANIFEST.json"])
    if len(learning.get("entries", [])) != evidence["learning_manifest_entries"]:
        raise ArchiveError("The frozen Learning Manifest count does not match the archive index.")
    mapping_bytes = contents["docs/audit/ARCHIVED_ASSETS.csv"].decode("utf-8-sig")
    mapping_count = sum(1 for _ in csv.DictReader(io.StringIO(mapping_bytes)))
    if mapping_count != evidence["original_archive_mappings"]:
        raise ArchiveError("The frozen archive mapping count does not match the archive index.")
    legacy_lines = (
        contents["research/results/v1.1.0/SHA256SUMS.txt"].decode("utf-8-sig").splitlines()
    )
    legacy_count = sum(1 for line in legacy_lines if line.strip())
    if legacy_count != evidence["historical_checksum_entries"]:
        raise ArchiveError(
            "The frozen historical checksum entry count does not match the archive index."
        )
    return {
        "status": "PASS",
        "source_tag": tag,
        "source_commit": index["source_commit"],
        "source_tree_oid": index["source_tree_oid"],
        "archived_file_count": len(rows),
        "archived_blob_bytes": sum(row["size_bytes"] for row in rows),
        "archived_inventory_sha256": digest,
        "scopes": scope_results,
        "product_manifest_assets": len(manifest_entries),
        "learning_manifest_entries": len(learning["entries"]),
        "original_archive_mappings": mapping_count,
        "historical_checksum_entries": legacy_count,
        "historical_checksum_verified": evidence["verified_historical_checksum_entries"],
        "unrecovered_historical_source": evidence["unrecovered_historical_source"],
    }


def list_archived(repo: Path, index: dict[str, Any], prefix: str | None = None) -> list[str]:
    raw = _git(repo, "ls-tree", "-r", "-z", "--name-only", index["source_tag"])
    paths = [item.decode("utf-8", "surrogateescape") for item in raw.split(b"\0") if item]
    if prefix is not None:
        prefix = normalize_archive_path(prefix).rstrip("/") + "/"
    return sorted(
        path
        for path in paths
        if is_archived_path(index, path) and (prefix is None or path.startswith(prefix))
    )


def validate_output_path(repo: Path, output: Path) -> Path:
    repo = repo.resolve()
    target = output.expanduser().resolve(strict=False)
    try:
        target.relative_to(repo)
    except ValueError:
        return target
    raise ArchiveError("Recovered files must be written outside the current repository.")


def write_exclusive(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            target.unlink(missing_ok=True)
        finally:
            raise


def extract_archived_file(
    repo: Path, relative: str, output: Path, index_path: Path = INDEX_PATH
) -> dict[str, str | int]:
    repo = repo.resolve()
    index = load_index(index_path)
    _validate_source(repo, index)
    relative = normalize_archive_path(relative)
    if not is_archived_path(index, relative):
        raise ArchiveError(f"Path is outside the archived allowlist: {relative}")
    target = validate_output_path(repo, output)
    object_id = (
        _git(repo, "rev-parse", "--verify", f"{index['source_tag']}:{relative}").decode().strip()
    )
    data = _git(repo, "cat-file", "blob", object_id)
    actual_oid = hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()
    if actual_oid != object_id:
        raise ArchiveError("Recovered Git blob failed verification.")
    write_exclusive(target, data)
    return {
        "path": relative,
        "output": str(target),
        "git_blob_oid": object_id,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def archive_main(argv: list[str] | None = None, repo: Path | None = None) -> int:
    repo = (repo or Path(__file__).resolve().parents[1]).resolve()
    parser = argparse.ArgumentParser(
        prog="voyagemind archive",
        description="Verify or recover historical assets from immutable v2.2.0.",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser(
        "verify", help="Verify every indexed archived Git object and frozen manifest"
    )
    listing = actions.add_parser("list", help="List recoverable historical paths")
    listing.add_argument("--prefix", help="Limit the list to an archived directory")
    extract = actions.add_parser(
        "extract", help="Recover one archived file without overwriting anything"
    )
    extract.add_argument("path")
    extract.add_argument(
        "--output", required=True, type=Path, help="New output path outside this checkout"
    )
    args = parser.parse_args(argv)
    index = load_index()
    if args.action == "verify":
        result = verify_archive(repo)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.action == "list":
        paths = list_archived(repo, index, args.prefix)
        for path in paths:
            print(path)
        print(
            f"{len(paths)} recoverable files from {index['source_tag']} ({index['source_commit']})"
        )
    else:
        result = extract_archived_file(repo, args.path, args.output)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(archive_main())
    except (ArchiveError, FileExistsError, OSError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f"archive error: {exc}")
