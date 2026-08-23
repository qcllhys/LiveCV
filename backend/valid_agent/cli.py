"""Command-line entry points for setup, demo, audit verification, and benchmarking."""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .crypto import CompactTokenSigner, HMACKeyRing, generate_secret
from .service import AgentAuthority
from .store import SQLiteStore
from .util import hash_body
from .vault import FileKeyVault


def build_authority(database: Path) -> AgentAuthority:
    authority_key = generate_secret()
    token_keys = HMACKeyRing({"authority-v1": authority_key})
    return AgentAuthority(
        SQLiteStore(database),
        CompactTokenSigner(token_keys, "authority-v1"),
        HMACKeyRing(),
    )


def demo() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="valid-demo-") as directory:
        authority = build_authority(Path(directory) / "valid.db")
        try:
            principal = authority.register_principal(
                external_subject="oidc:https://company.example#alice",
                display_name="Alice",
            )
            owner_agent, owner_credential = authority.provision_agent(
                principal_id=principal.id,
                name="Alice personal agent",
                model_fingerprint="demo-owner-agent-v1",
            )
            worker_agent, worker_credential = authority.provision_agent(
                principal_id=principal.id,
                name="Research worker",
                parent_agent_id=owner_agent.id,
                model_fingerprint="demo-worker-v1",
            )
            work = authority.create_work_order(
                principal_id=principal.id,
                created_by_agent_id=owner_agent.id,
                title="Review the LiveCV architecture",
                purpose="Produce a read-only architecture review.",
                approval_evidence="oidc-session-approval:demo",
                risk_level="low",
            )
            root_token = authority.issue_root_mandate(
                work_order_id=work.id,
                subject_agent_id=owner_agent.id,
                capabilities=["research:*"],
                resources=["project://livecv/*"],
                limits={"max_actions": 20},
                constraints={"read_only": True},
                max_depth=2,
            )
            child_spec = authority.delegation_body(
                subject_agent_id=worker_agent.id,
                capabilities=["research:read"],
                resources=["project://livecv/docs/*"],
                limits={"max_actions": 5},
                constraints={"source_citation_required": True},
                ttl_seconds=300,
            )
            delegation_proof = owner_credential.create_proof(
                root_token,
                action="valid:delegate",
                resource=f"work-order:{work.id}",
                body=child_spec,
            )
            worker_token = authority.delegate(
                parent_token=root_token,
                delegator_proof=delegation_proof,
                **child_spec,
            )
            request_body = {"document": "ARCHITECTURE.md", "mode": "read-only"}
            proof = worker_credential.create_proof(
                worker_token,
                action="research:read",
                resource="project://livecv/docs/ARCHITECTURE.md",
                body=request_body,
            )
            decision = authority.authorize_action(
                token=worker_token,
                proof=proof,
                action="research:read",
                resource="project://livecv/docs/ARCHITECTURE.md",
                body=request_body,
            )
            authority.record_action_result(
                decision,
                outcome="completed",
                output={"finding_count": 3},
            )
            report = authority.responsibility_report(work.id)
            return {
                "principal": asdict(principal),
                "owner_agent": asdict(owner_agent),
                "worker_agent": asdict(worker_agent),
                "authorization": decision.public_dict(),
                "responsibility": report["responsibility"],
                "delegation_chain": report["delegation_chain"],
                "audit_integrity": report["audit_integrity"],
            }
        finally:
            authority.close()


def benchmark(iterations: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="valid-benchmark-") as directory:
        authority = build_authority(Path(directory) / "valid.db")
        try:
            principal = authority.register_principal(
                external_subject="benchmark#principal",
                display_name="Benchmark",
            )
            agent, credential = authority.provision_agent(
                principal_id=principal.id,
                name="Benchmark Agent",
            )
            work = authority.create_work_order(
                principal_id=principal.id,
                created_by_agent_id=agent.id,
                title="Benchmark",
                purpose="Measure offline authorization overhead",
                approval_evidence="benchmark",
                ttl_seconds=3600,
            )
            token = authority.issue_root_mandate(
                work_order_id=work.id,
                subject_agent_id=agent.id,
                capabilities=["benchmark:read"],
                resources=["memory://benchmark/*"],
                ttl_seconds=3600,
                max_depth=0,
            )
            digest = hash_body({"value": 1})
            proofs = [
                credential.create_proof(
                    token,
                    action="benchmark:read",
                    resource="memory://benchmark/item",
                    body_sha256=digest,
                )
                for _ in range(iterations)
            ]
            elapsed: list[int] = []
            started = time.perf_counter_ns()
            for proof in proofs:
                decision = authority.authorizer.evaluate(
                    token,
                    proof,
                    action="benchmark:read",
                    resource="memory://benchmark/item",
                    body_sha256=digest,
                )
                if not decision.allowed:
                    raise RuntimeError(decision.reason)
                elapsed.append(decision.elapsed_ns)
            total_ns = time.perf_counter_ns() - started
            ordered = sorted(elapsed)

            def percentile(value: float) -> float:
                index = min(len(ordered) - 1, int((len(ordered) - 1) * value))
                return ordered[index] / 1_000_000

            return {
                "iterations": iterations,
                "throughput_per_second": iterations / (total_ns / 1_000_000_000),
                "mean_ms": statistics.fmean(elapsed) / 1_000_000,
                "p50_ms": percentile(0.50),
                "p95_ms": percentile(0.95),
                "p99_ms": percentile(0.99),
                "network_calls_on_hot_path": 0,
            }
        finally:
            authority.close()


def serve(data_dir: Path, host: str, port: int) -> None:
    try:
        import uvicorn

        from .api import create_app
    except ImportError as error:
        raise SystemExit("Install the api extra: pip install -e '.[api]'") from error
    vault = FileKeyVault(data_dir)
    vault.initialize()
    agent_keys = HMACKeyRing(vault.agent_keys())
    authority = AgentAuthority(
        SQLiteStore(data_dir / "valid.db"),
        CompactTokenSigner(
            HMACKeyRing({"authority-v1": vault.authority_secret()}),
            "authority-v1",
        ),
        agent_keys,
    )
    app = create_app(
        authority,
        admin_token=vault.admin_token(),
        key_vault=vault,
        close_authority_on_shutdown=True,
    )
    uvicorn.run(app, host=host, port=port)


def main() -> None:
    parser = argparse.ArgumentParser(prog="validctl")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init_parser = subparsers.add_parser("init", help="create local mode-0600 key files")
    init_parser.add_argument("--data-dir", type=Path, default=Path(".data"))
    subparsers.add_parser("demo", help="run a complete in-memory responsibility flow")
    benchmark_parser = subparsers.add_parser("benchmark", help="measure offline hot-path cost")
    benchmark_parser.add_argument("--iterations", type=int, default=5000)
    verify_parser = subparsers.add_parser("verify-audit", help="verify a database audit chain")
    verify_parser.add_argument("--database", type=Path, required=True)
    serve_parser = subparsers.add_parser("serve", help="start the standalone API")
    serve_parser.add_argument("--data-dir", type=Path, default=Path(".data"))
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()

    if args.command == "init":
        print(json.dumps(FileKeyVault(args.data_dir).initialize(), ensure_ascii=False, indent=2))
    elif args.command == "demo":
        print(json.dumps(demo(), ensure_ascii=False, indent=2))
    elif args.command == "benchmark":
        if args.iterations <= 0:
            parser.error("--iterations must be positive")
        print(json.dumps(benchmark(args.iterations), ensure_ascii=False, indent=2))
    elif args.command == "verify-audit":
        print(json.dumps(SQLiteStore(args.database).verify_audit_chain(), indent=2))
    elif args.command == "serve":
        serve(args.data_dir, args.host, args.port)


if __name__ == "__main__":
    main()
