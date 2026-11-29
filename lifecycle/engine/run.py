#!/usr/bin/env python3
"""The lifecycle engine's command line: plan, then apply.

    python -m lifecycle.engine.run plan  --feed F --ledger L (--target URL | --directory SNAPSHOT) [options]
    python -m lifecycle.engine.run apply --feed F --ledger L --target URL [options]

``plan`` reads the feed and the directory and prints what would change, in
Terraform's words, and never writes. ``apply`` plans the same way and then
writes, managers first. The bearer token for ``--target`` comes from the
environment variable named by ``--token-env`` (``SCIM_TOKEN`` by default)
and never from an argument, so it is in no shell history and no job log.

Exit codes
    0   nothing to say, or the plan was applied
    1   ``plan --fail-on-changes`` and the plan would change something
    2   the feed, a file, or an argument could not be used
    3   the plan was refused by the deactivation breaker
    4   the apply stopped on a directory error; the message says how far it got
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from .apply import ApplyError, apply_plan
from .feed import FeedError, load_feed
from .naming import Ledger, NamingError, ReservedNames
from .plan import DirectorySnapshot, Plan, Policy, build_plan
from .scim import SCIMClient, SCIMError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lifecycle", description="Workforce lifecycle from the HCM feed: plan, then apply.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--feed", required=True, help="the HCM feed JSON")
        p.add_argument("--ledger", required=True, help="the name ledger JSON; created on first apply")
        p.add_argument("--reserved", help="names reserved by downstream systems, JSON")
        p.add_argument("--target", help="SCIM 2.0 base URL, for example http://127.0.0.1:8080/scim/v2")
        p.add_argument("--token-env", default="SCIM_TOKEN", help="environment variable holding the bearer token (default SCIM_TOKEN)")
        p.add_argument("--as-of", help="YYYY-MM-DD; defaults to the feed's as_of, then today")
        p.add_argument("--domain", default="example.com", help="mail domain for new accounts")
        p.add_argument("--preboard-days", type=int, default=7)
        p.add_argument("--contractor-notice-days", type=int, default=14)
        p.add_argument("--max-deactivations", type=int, default=10)
        p.add_argument("--max-deactivation-fraction", type=float, default=0.05)
        p.add_argument("--deactivate-on-leave", action="store_true")
        p.add_argument("--report", help="write the plan (and the apply result) as JSON here")
        p.add_argument("--quiet", action="store_true", help="print the summary line only")
        if name == "plan":
            p.add_argument("--directory", help="a saved directory snapshot JSON, to plan offline instead of against --target")
            p.add_argument("--fail-on-changes", action="store_true", help="exit 1 when the plan would change anything")
    return parser


def _print_plan(plan: Plan, quiet: bool) -> None:
    print(f"Plan as of {plan.as_of.isoformat()}: {plan.summary()}")
    if quiet:
        return
    for a in plan.creates:
        print(f"  + create     {a.user_name:<22} worker {a.worker.worker_id} ({a.name_reason}); groups: {', '.join(sorted(a.groups))}")
    for a in plan.updates:
        verb = "reactivate" if a.reactivate else "update"
        parts = [op.get("path", "?") for op in a.operations]
        if a.manager_external_id is not None:
            parts.append("manager (after create)")
        for g in sorted(a.group_add):
            parts.append(f"+group {g}")
        for g in sorted(a.group_remove):
            parts.append(f"-group {g}")
        print(f"  ~ {verb:<10} {a.user_name:<22} worker {a.worker.worker_id}: {', '.join(parts)}")
    for a in plan.deactivates:
        print(f"  - deactivate {a.user_name:<22} worker {a.worker.worker_id} ({a.reason})")
    for n in plan.notices:
        marker = "!" if n.level == "anomaly" else "?"
        print(f"  {marker} {n.level:<8} {n.subject}: {n.message} [{n.code}]")
    if plan.never_provisioned:
        print(f"  . {plan.never_provisioned} terminated worker(s) never had an account; nothing to do")
    if plan.refusal:
        print(f"REFUSED: {plan.refusal}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        feed = load_feed(args.feed)
    except FeedError as exc:
        print(f"feed: {exc}", file=sys.stderr)
        return 2
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else (feed.as_of or date.today())
    except ValueError:
        print(f"--as-of {args.as_of!r} is not a YYYY-MM-DD date", file=sys.stderr)
        return 2
    try:
        ledger = Ledger.load(args.ledger)
        reserved = ReservedNames.load(args.reserved)
    except (OSError, ValueError, KeyError, NamingError) as exc:
        print(f"cannot read the ledger or the reserved names: {exc}", file=sys.stderr)
        return 2

    policy = Policy(
        domain=args.domain,
        preboard_days=args.preboard_days,
        contractor_notice_days=args.contractor_notice_days,
        max_deactivations=args.max_deactivations,
        max_deactivation_fraction=args.max_deactivation_fraction,
        deactivate_on_leave=args.deactivate_on_leave,
    )

    client: SCIMClient | None = None
    directory_path = getattr(args, "directory", None)
    if args.target:
        token = os.environ.get(args.token_env)
        if not token:
            print(f"--target needs a bearer token in ${args.token_env}; it is not set", file=sys.stderr)
            return 2
        client = SCIMClient(args.target, token)
        try:
            directory = client.snapshot()
        except SCIMError as exc:
            print(f"directory: {exc}", file=sys.stderr)
            return 2
    elif directory_path:
        try:
            directory = DirectorySnapshot.load(directory_path)
        except (OSError, ValueError, KeyError) as exc:
            print(f"cannot read the directory snapshot: {exc}", file=sys.stderr)
            return 2
    else:
        print("give --target URL (or, for plan, --directory SNAPSHOT)", file=sys.stderr)
        return 2

    plan = build_plan(feed, directory, ledger, [reserved], policy, as_of)
    _print_plan(plan, args.quiet)
    report: dict = {"plan": plan.to_document()}

    code = 0
    if plan.refusal:
        code = 3
    elif args.command == "plan":
        code = 1 if (args.fail_on_changes and plan.has_changes) else 0
    else:
        assert client is not None
        try:
            result = apply_plan(plan, client, ledger, args.ledger, as_of)
            print(f"Applied: {result.summary()}")
            report["apply"] = {
                "created": result.created,
                "updated": result.updated,
                "reactivated": result.reactivated,
                "deactivated": result.deactivated,
                "groups_created": result.groups_created,
                "members_added": result.members_added,
                "members_removed": result.members_removed,
            }
        except ApplyError as exc:
            print(f"apply: {exc}", file=sys.stderr)
            report["apply"] = {"error": str(exc)}
            code = 4

    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
