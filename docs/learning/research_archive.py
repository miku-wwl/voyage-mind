from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from zipfile import ZipFile

ARCHIVE_MAP = "docs/audit/ARCHIVED_ASSETS.csv"
PRODUCT_RELEASE_SHA = "78c1bb2f0093e4fb74411adb1cee2bfa43552d10"
PRODUCT_ZIP_SHA256 = "4d11faa88f3d9674246a1222a3ab9d6f4bef9b1c8b2e9b079143122c42a5b85f"
PRODUCT_ZIP_URL = (
    "https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/"
    "VoyageMind_Final_Research_Evidence.zip"
)
PRODUCT_CLASSES = {"browser_evidence", "historical_raw", "duplicate_generated"}
ARCHIVE_CLASSES = PRODUCT_CLASSES | {"frontend_unused", "historical_runner"}
ORIGINAL_SOURCES = {"ee6a031c7ecec37e52d936967a7251901625780a", "c0f46939df9981427f881b524b0ff781deb9a8b4"}
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


def git(repo: Path, *arguments: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), *arguments], check=True, capture_output=True, input=data,
    ).stdout


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def git_blob_oid(value: bytes) -> str:
    return hashlib.sha1(f"blob {len(value)}\0".encode() + value, usedforsecurity=False).hexdigest()


def valid_relative(value: str) -> bool:
    path = PurePosixPath(value)
    return (
        not path.is_absolute() and bool(path.parts) and value == path.as_posix()
        and all(part not in {".", ".."} for part in path.parts)
        and not any(character in value for character in ("\\", ":", "\0", "\n", "\r"))
    )


def mappings(map_bytes: bytes) -> dict[str, dict[str, str]]:
    rows = {}
    for row in csv.DictReader(map_bytes.decode("utf-8").splitlines()):
        path = row["original_path"]
        kind = row["classification"]
        if (
            not valid_relative(path) or path in rows or kind not in ARCHIVE_CLASSES
            or (kind in PRODUCT_CLASSES and not path.startswith("research/results/"))
            or row["archive_tag"] != "v2.0.0" or row["archive_source_sha"] != PRODUCT_RELEASE_SHA
            or row["archive_url"] != PRODUCT_ZIP_URL or row["archive_sha256"] != PRODUCT_ZIP_SHA256
            or row["archive_internal_path"] != path
            or row["archive_byte_match"] not in {"EXACT", "CRLF_TO_LF", "GIT_ONLY"}
            or row["original_source_sha"] not in ORIGINAL_SOURCES
            or not re.fullmatch(r"[a-f0-9]{40}", row["original_git_blob_oid"])
            or not re.fullmatch(r"[a-f0-9]{64}", row["original_sha256"])
        ):
            raise ValueError(f"Unexpected archive mapping: {path}")
        rows[path] = row
    return rows


def check_recovered(row: dict[str, str], data: bytes) -> None:
    if (
        len(data) != int(row["original_size_bytes"])
        or digest(data) != row["original_sha256"]
        or git_blob_oid(data) != row["original_git_blob_oid"]
    ):
        raise ValueError(f"Recovered Git blob differs: {row['original_path']}")


def git_recover(repo: Path, rows: dict[str, dict[str, str]]) -> dict[str, bytes]:
    if not rows:
        return {}
    raw = git(repo, "cat-file", "--batch", data="".join(f"{PRODUCT_RELEASE_SHA}:{path}\n" for path in rows).encode())
    position = 0
    assets = {}
    for path, row in rows.items():
        end = raw.index(b"\n", position)
        fields = raw[position:end].split()
        if len(fields) != 3 or fields[1] != b"blob" or fields[0].decode() != row["original_git_blob_oid"]:
            raise ValueError(f"Pinned source asset is unavailable or has a different blob: {path}")
        start = end + 1
        position = start + int(fields[2]) + 1
        data = raw[start:position - 1]
        check_recovered(row, data)
        assets[path] = data
    return assets


def download_zip(path: Path) -> None:
    request = Request(PRODUCT_ZIP_URL, headers={"User-Agent": "VoyageMind-evidence-recovery"})
    with urlopen(request, timeout=45) as response:
        data = response.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES or digest(data) != PRODUCT_ZIP_SHA256:
        raise ValueError("The release ZIP failed its pinned SHA-256 check.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as destination:
        destination.write(data)


def zip_recover(zip_path: Path, rows: dict[str, dict[str, str]]) -> dict[str, bytes]:
    if zip_path.stat().st_size > MAX_ARCHIVE_BYTES or digest(zip_path.read_bytes()) != PRODUCT_ZIP_SHA256:
        raise ValueError("The release ZIP failed its pinned SHA-256 check.")
    assets = {}
    with ZipFile(zip_path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate member names in release ZIP.")
        for path, row in rows.items():
            if row["archive_byte_match"] == "GIT_ONLY":
                raise ValueError(f"Asset is only available from the pinned Git source: {path}")
            member = archive.read(path)
            if digest(member) != row["archive_member_sha256"]:
                raise ValueError(f"Release member SHA-256 mismatch: {path}")
            data = member.replace(b"\r\n", b"\n") if row["archive_byte_match"] == "CRLF_TO_LF" else member
            check_recovered(row, data)
            assets[path] = data
    return assets


def write_assets(repo: Path, destination: Path, assets: dict[str, bytes]) -> None:
    destination = destination.resolve()
    repo = repo.resolve()
    work = repo / "work"
    if destination == repo or (destination.is_relative_to(repo) and not destination.is_relative_to(work)):
        raise ValueError("Restore into the ignored work directory or a separate directory.")
    targets = {}
    for path in assets:
        target = destination.joinpath(*PurePosixPath(path).parts)
        resolved = target.resolve()
        if not resolved.is_relative_to(destination) or target.exists() or target.is_symlink():
            raise ValueError(f"Recovery would escape the output directory or overwrite an existing file: {path}")
        targets[path] = target
    for path, target in targets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(assets[path])


def main() -> None:
    parser = argparse.ArgumentParser(description="List, recover and verify VoyageMind's pinned historical assets.")
    parser.add_argument("command", choices=("list", "verify", "restore"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--file", action="append", default=[], help="One exact archived path. Repeat to select multiple assets.")
    parser.add_argument("--phase", help="Match a research stage, for example v1.1.0 or final-freeze-2026-12-08.")
    parser.add_argument("--from-zip", type=Path, help="Use the SHA-256-pinned v2.0.0 evidence ZIP at this path.")
    parser.add_argument("--download", action="store_true", help="Fetch the pinned public ZIP if it is missing.")
    parser.add_argument("--output", type=Path, help="Restore into this directory. Defaults to work/recovered-evidence.")
    args = parser.parse_args()
    try:
        rows = mappings(git(args.repo, "show", f"HEAD:{ARCHIVE_MAP}"))
        selected = set(args.file)
        if args.phase:
            selected.update(path for path in rows if args.phase in PurePosixPath(path).parts)
        if args.phase and not selected:
            raise ValueError(f"No registered assets for stage {args.phase!r}")
        missing = selected - rows.keys()
        if missing:
            raise ValueError(f"Unknown archive paths: {', '.join(sorted(missing))}")
        if selected:
            rows = {path: row for path, row in rows.items() if path in selected}
        if args.command == "list":
            print(json.dumps(list(rows.values()), indent=2))
            return
        subset = rows
        if args.from_zip:
            if args.download and not args.from_zip.exists():
                download_zip(args.from_zip)
            if not selected:
                subset = {path: row for path, row in rows.items() if row["archive_byte_match"] != "GIT_ONLY"}
            assets = zip_recover(args.from_zip, subset)
        else:
            assets = git_recover(args.repo, subset)
        if args.command == "restore":
            write_assets(args.repo, args.output or args.repo / "work/recovered-evidence", assets)
        print(json.dumps({"verified": len(assets), "bytes": sum(map(len, assets.values())), "source": "zip" if args.from_zip else "git"}))
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Research evidence recovery failed. {error}\n")


if __name__ == "__main__":
    main()
