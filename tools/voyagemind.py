"""Maintained local commands for VoyageMind development and reproduction."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
POSTGRES_IMAGE = "docker.io/library/postgres:18.7-alpine@sha256:4239b4eefbca93fc6c8acc998198c6fdccfdf74d1c05f4aebf882998bdc01411"
LABS = {
    "queue": "concurrent_plan_requests or cancellation_and_research_rows",
    "lease": "expired_worker or records_real_attempt",
    "hang": "hung_tool_and_solver or killed_api",
    "checkpoint": "records_real_attempt or postgres_trip_run_checkpoint",
    "budget": "provider_timeout or crash_preserves_provider_response or model_budget_reservations",
}


def run(*command: str, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    executable = shutil.which(command[0]) or command[0]
    subprocess.run((executable, *command[1:]), cwd=cwd, env=env, check=True)


def output(*command: str) -> str:
    return subprocess.check_output(command, cwd=ROOT, text=True).strip()


def uv(*command: str, env: dict[str, str] | None = None) -> None:
    run("uv", "run", "--frozen", "--no-sync", *command, cwd=BACKEND, env=env)


def run_lab(topic: str) -> None:
    """Use a random loopback port and a throwaway PostgreSQL tmpfs."""
    token = uuid4().hex[:12]
    name = f"voyagemind-lab-{token}"
    label = "org.voyagemind.reliability-lab"
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("VOYAGEMIND_", "AWS_", "DEEPSEEK_"))}
    password = uuid4().hex
    container = output(
        "docker", "run", "--detach", "--rm", "--name", name, "--label", f"{label}={token}",
        "--publish", "127.0.0.1::5432", "--tmpfs", "/var/lib/postgresql",
        "-e", "POSTGRES_USER=voyagemind", "-e", f"POSTGRES_PASSWORD={password}",
        "-e", "POSTGRES_DB=voyagemind", POSTGRES_IMAGE,
    )
    try:
        binding = output("docker", "port", container, "5432/tcp")
        host, port = binding.rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdigit():
            raise RuntimeError("The lab requires a single loopback PostgreSQL port.")
        for _ in range(60):
            ready = subprocess.run(
                ["docker", "exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "voyagemind"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("The lab's disposable PostgreSQL did not become available.")
        dsn = f"postgresql+psycopg://voyagemind:{password}@{binding}/voyagemind"
        env.update({
            "VOYAGEMIND_DATABASE_URL": dsn, "VOYAGEMIND_TEST_DATABASE_URL": dsn,
            "VOYAGEMIND_MODEL_PROVIDER": "FIXTURE_MODEL", "VOYAGEMIND_MAX_COST_USD": "0",
            "VOYAGEMIND_MAX_BATCH_COST_USD": "0", "VOYAGEMIND_DATA_MODE": "SIMULATED_DATA",
            "AWS_EC2_METADATA_DISABLED": "true",
        })
        uv("alembic", "upgrade", "head", env=env)
        selection = ("-k", LABS[topic]) if topic != "all" else ()
        uv("pytest", "-q", "--tb=short", *selection, env=env)
    finally:
        actual = output("docker", "inspect", "--format", "{{index .Config.Labels \"" + label + "\"}}", container)
        if actual != token:
            raise RuntimeError("The lab container's ownership label changed.")
        output("docker", "stop", container)


def verify_assets(directory: Path) -> None:
    """Verify root-level assets retrieved from an immutable release."""
    manifest = directory / "SHA256SUMS.txt"
    if not manifest.exists():
        manifest = directory / "SHA256SUMS"
    seen: set[str] = set()
    for line in manifest.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        checksum, name = line.split(maxsplit=1)
        name = name.removeprefix("*")
        if name in seen or name in {"", ".", ".."} or any(char in name for char in "/\\:"):
            raise ValueError(f"Release checksum has an invalid or duplicate member: {name}")
        seen.add(name)
        asset = directory / name
        if asset.is_symlink() or not asset.is_file():
            raise ValueError(f"Missing or unsafe release asset: {name}")
        with asset.open("rb") as contents:
            if hashlib.file_digest(contents, "sha256").hexdigest() != checksum.lower():
                raise ValueError(f"Release asset hash mismatch: {name}")
    if not seen:
        raise ValueError("The release checksum contained no assets.")
    print(f"Verified {len(seen)} assets in {directory}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in {
        "up": "Start the source-build fixture stack",
        "backend": "Run backend static checks",
        "frontend": "Lint, test, and build the frontend",
        "regression": "Use an isolated PostgreSQL plus frontend tests and evidence checks",
        "evidence": "Validate frozen product and maintained learning manifests",
    }.items():
        commands.add_parser(name, help=description)
    lab = commands.add_parser("lab", help="Run a reliability lab in disposable PostgreSQL")
    lab.add_argument("topic", choices=(*LABS, "all"))
    restore = commands.add_parser("recover", help="Recover and verify archived research bytes")
    restore.add_argument("options", nargs=argparse.REMAINDER)
    benchmark = commands.add_parser("benchmark", help="Measure a running loopback fixture stack")
    benchmark.add_argument("endpoint")
    benchmark.add_argument("output")
    benchmark.add_argument("--count", type=int, default=100)
    release = commands.add_parser("release-verify", help="Verify the hashes of already downloaded public assets")
    release.add_argument("directory", type=Path)
    args = parser.parse_args()

    if args.command == "up":
        run("docker", "compose", "up", "-d", "--build")
    if args.command in {"backend", "regression"}:
        uv("ruff", "check", "app", "tests", "scripts/benchmark_runtime.py")
        uv("mypy", "app")
    if args.command in {"frontend", "regression"}:
        for command in ("lint", "test", "build"):
            run("pnpm", command, cwd=FRONTEND)
    if args.command in {"evidence", "regression"}:
        run(sys.executable, "docs/learning/verify_product_manifest.py")
        run(sys.executable, "docs/learning/build_learning_asset_manifest.py", "--check")
        run(sys.executable, "docs/advanced-agent-learning/run_experiments.py", "--check-index")
    if args.command in {"lab", "regression"}:
        run_lab(args.topic if args.command == "lab" else "all")
    if args.command == "recover":
        run(sys.executable, "docs/learning/research_archive.py", *args.options)
    if args.command == "benchmark":
        run(sys.executable, "backend/scripts/benchmark_runtime.py", args.endpoint, args.output, "--count", str(args.count))
    if args.command == "release-verify":
        verify_assets(args.directory)


if __name__ == "__main__":
    main()
