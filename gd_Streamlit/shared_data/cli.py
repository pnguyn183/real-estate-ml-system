"""Explicit entry points for local migrations, graph target setup and outbox delivery."""

from __future__ import annotations

import argparse
import json
import logging

from shared_data.config import database_settings, graph_settings
from shared_data.graph import Neo4jProjection
from shared_data.legacy_migration import import_fixture, inspect_fixture
from shared_data.migrations import apply_migrations
from shared_data.outbox import requeue_failed_event, run_forever, run_once
from shared_data.rebuild import rebuild_projection, reconcile_projection


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m shared_data.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply checksum-verified local SQL migrations.")
    commands.add_parser("initialize-graph", help="Mark an empty local Neo4j target.")
    worker = commands.add_parser("worker", help="Deliver PostgreSQL outbox events to Neo4j.")
    worker.add_argument("--once", action="store_true", help="Process at most one event.")
    worker.add_argument("--poll-seconds", type=float, default=1.0)
    retry = commands.add_parser("retry", help="Requeue one permanently failed outbox event.")
    retry.add_argument("event_id")
    fixture = commands.add_parser(
        "migrate-fixture",
        help="Preview or import a synthetic-only JSON fixture into the isolated test target.",
    )
    fixture.add_argument("source")
    fixture.add_argument("--source-system", required=True)
    fixture.add_argument("--batch-size", type=int, default=100)
    fixture.add_argument("--apply", action="store_true", help="Write to the TEST target.")
    commands.add_parser(
        "rebuild-graph",
        help="Reproject canonical TEST rows without clearing unrelated Neo4j nodes.",
    )
    commands.add_parser(
        "reconcile-graph",
        help="Compare the TEST Neo4j projection with canonical PostgreSQL rows.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.command == "migrate":
        settings = database_settings()
        applied = apply_migrations(settings)
        print(f"Target={settings.target}; database={settings.database}; applied={applied}")
    elif args.command == "initialize-graph":
        settings = graph_settings()
        projection = Neo4jProjection(settings)
        projection.initialize_target()
        projection.ensure_constraints()
        print(f"Initialized empty local Neo4j target={settings.target}")
    elif args.command == "worker":
        database_settings()
        graph_settings()
        if args.once:
            print(run_once())
        else:
            run_forever(args.poll_seconds)
    elif args.command == "retry":
        settings = database_settings()
        requeue_failed_event(args.event_id, settings=settings)
        print(f"Requeued event={args.event_id} target={settings.target}")
    elif args.command == "migrate-fixture":
        if args.apply:
            summary = import_fixture(
                args.source, args.source_system, batch_size=args.batch_size
            )
            mode = "applied-to-test"
        else:
            summary = inspect_fixture(args.source, args.source_system)
            mode = "dry-run"
        print(
            f"mode={mode}; source_count={summary.source_count}; "
            f"importable={summary.importable_count}; "
            f"quarantined={summary.quarantined_count}; "
            f"source_fingerprint={summary.source_fingerprint}"
        )
    elif args.command == "rebuild-graph":
        settings = database_settings()
        graph = Neo4jProjection(graph_settings())
        report = rebuild_projection(settings=settings, graph=graph)
        print(json.dumps(report.to_dict(), sort_keys=True))
    elif args.command == "reconcile-graph":
        settings = database_settings()
        graph = Neo4jProjection(graph_settings())
        report = reconcile_projection(settings=settings, graph=graph)
        print(json.dumps(report.to_dict(), sort_keys=True))


if __name__ == "__main__":
    main()
