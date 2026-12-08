from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import build_research_evidence_manifest as manifest

SCOPES = (
    "manual",
    "research",
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _initialized_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    _git(repo, "config", "user.name", "Manifest Test")
    _git(repo, "config", "user.email", "manifest-test@example.invalid")
    (repo / "manual/chapters").mkdir(parents=True)
    (repo / "manual/chapters/01.md").write_bytes(b"chapter one\n")
    (repo / "research/results/v1.1.0").mkdir(parents=True)
    (repo / "research/results/v1.1.0/experiment.csv").write_bytes(b"case,result\n1,pass\n")
    (repo / "research/results/v1.0.0/experiment.json").parent.mkdir(parents=True)
    (repo / "research/results/v1.0.0/experiment.json").write_text(
        '{"result": "pass"}\n', encoding="utf-8"
    )
    (repo / "research/results/final-freeze-2026-12-08").mkdir(parents=True)
    (repo / "research/results/final-freeze-2026-12-08/FINAL.md").write_bytes(
        b"final freeze evidence\n"
    )
    (repo / "research/protocols").mkdir(parents=True)
    (repo / "research/protocols/study.json").write_text('{"protocol": 1}\n', encoding="utf-8")
    (repo / "research/scripts").mkdir(parents=True)
    (repo / "research/scripts/runner.py").write_text("print('runner')\n", encoding="utf-8")
    (repo / "research/manifest").mkdir(parents=True)
    (repo / "research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json").write_text(
        "generated manifest\n", encoding="utf-8"
    )
    (repo / "research/manifest/SHA256SUMS.txt").write_text(
        "generated checksum\n", encoding="utf-8"
    )
    _git(repo, "add", "manual", "research")
    _git(repo, "commit", "--quiet", "-m", "manifest baseline")
    return repo


def _paths(repo: Path) -> list[Path]:
    return manifest._tracked_asset_paths(repo, SCOPES)


def _manifest_bytes(repo: Path) -> bytes:
    return manifest._render({"assets": manifest._asset_entries(_paths(repo), repo)})


def test_manifest_uses_git_tracked_release_files_and_ignores_caches_and_untracked_files(
    tmp_path: Path,
) -> None:
    repo = _initialized_repo(tmp_path)
    original = {path.relative_to(repo).as_posix() for path in _paths(repo)}
    original_manifest = _manifest_bytes(repo)
    assert original == {
        "manual/chapters/01.md",
        "research/protocols/study.json",
        "research/results/v1.1.0/experiment.csv",
        "research/results/v1.0.0/experiment.json",
        "research/results/final-freeze-2026-12-08/FINAL.md",
        "research/scripts/runner.py",
    }

    cache = repo / "manual/__pycache__/build_diagrams.cpython-313.pyc"
    cache.parent.mkdir()
    cache.write_bytes(b"bytecode")
    (repo / "research/results/v1.1.0/untracked.tmp").write_bytes(b"temporary")
    (repo / "research/results/v1.1.0/untracked-study.json").write_text(
        '{"candidate": "not staged"}\n', encoding="utf-8"
    )
    assert {path.relative_to(repo).as_posix() for path in _paths(repo)} == original
    assert _manifest_bytes(repo) == original_manifest

    _git(repo, "add", "manual/__pycache__/build_diagrams.cpython-313.pyc")
    _git(repo, "add", "research/results/v1.1.0/untracked.tmp")
    assert {path.relative_to(repo).as_posix() for path in _paths(repo)} == original
    assert _manifest_bytes(repo) == original_manifest


def test_manifest_detects_real_research_file_changes_and_retains_git_blob_relation(
    tmp_path: Path,
) -> None:
    repo = _initialized_repo(tmp_path)
    paths = _paths(repo)
    before = manifest._asset_entries(paths, repo)
    relative = "research/results/v1.1.0/experiment.csv"
    before_entry = next(item for item in before if item["path"] == relative)
    assert before_entry["worktree_relation"] == (
        "MATCHES_BASELINE_GIT_BLOB_AFTER_EOL_NORMALIZATION"
    )

    (repo / relative).write_bytes(b"case,result\n1,changed\n")
    after = manifest._asset_entries(_paths(repo), repo)
    after_entry = next(item for item in after if item["path"] == relative)
    assert after_entry["sha256"] != before_entry["sha256"]
    assert after_entry["baseline_head_sha256"] == before_entry["baseline_head_sha256"]
    assert after_entry["worktree_relation"] == "WORKTREE_DIFFERS_FROM_BASELINE_HEAD"


def test_manifest_is_stable_when_a_text_asset_uses_windows_crlf(tmp_path: Path) -> None:
    repo = _initialized_repo(tmp_path)
    original_manifest = _manifest_bytes(repo)
    chapter = repo / "manual/chapters/01.md"
    chapter.write_bytes(chapter.read_bytes().replace(b"\n", b"\r\n"))

    assert _manifest_bytes(repo) == original_manifest


def test_historical_checksum_source_is_stable_for_an_lf_blob_and_crlf_checkout(
    tmp_path: Path,
) -> None:
    repo = _initialized_repo(tmp_path)
    relative = "manual/chapters/01.md"
    content = (repo / relative).read_bytes()
    crlf_content = content.replace(b"\n", b"\r\n")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()
    blob_oid = manifest._git_blob_oid(f"HEAD:{relative}", repo)

    source = manifest._historical_checksum_origin(
        relative,
        manifest._sha256(crlf_content),
        repo,
        canonical_sha256=manifest._sha256(content),
    )
    assert source == (commit, blob_oid, 1)

    (repo / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
    _git(repo, "add", "unrelated.txt")
    _git(repo, "commit", "--quiet", "-m", "unrelated change")
    assert manifest._historical_checksum_origin(
        relative,
        manifest._sha256(crlf_content),
        repo,
        canonical_sha256=manifest._sha256(content),
    ) == source


def test_manifest_can_identify_the_exact_git_blob_for_a_tracked_asset(tmp_path: Path) -> None:
    repo = _initialized_repo(tmp_path)
    relative = "manual/chapters/01.md"
    expected = subprocess.run(
        ["git", "rev-parse", f"HEAD:{relative}"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()

    assert manifest._git_blob_oid(f"HEAD:{relative}", repo) == expected
    entry = next(
        item for item in manifest._asset_entries(_paths(repo), repo) if item["path"] == relative
    )
    assert entry["baseline_head_git_blob_oid"] == expected


def test_manifest_fails_when_a_tracked_research_file_is_missing_from_checkout(
    tmp_path: Path,
) -> None:
    repo = _initialized_repo(tmp_path)
    (repo / "research/results/v1.1.0/experiment.csv").unlink()

    with pytest.raises(ValueError, match="Tracked evidence asset is missing"):
        _paths(repo)


def test_manifest_paths_exist_and_remain_inside_declared_release_scope(tmp_path: Path) -> None:
    repo = _initialized_repo(tmp_path)
    paths = _paths(repo)

    assert paths
    for path in paths:
        relative = path.relative_to(repo).as_posix()
        assert path.is_file()
        assert relative.startswith(
            (
                "manual/",
                "research/",
            )
        )


def test_manifest_classifies_windows_crlf_against_the_exact_git_blob() -> None:
    assert manifest._blob_relation(b"chapter\r\n", b"chapter\n") == (
        "WORKTREE_CRLF_NORMALIZES_TO_BASELINE_HEAD"
    )
    assert manifest._blob_relation(b"chapter\n", b"chapter\r\n") == (
        "BASELINE_CRLF_NORMALIZES_TO_WORKTREE"
    )
    assert manifest._blob_relation(b"chapter\r\n", b"other\n") == (
        "WORKTREE_DIFFERS_FROM_BASELINE_HEAD"
    )
