"""Check causal links in small, possibly shuffled JSONL handoff traces."""

import argparse
import json
import re
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from typing import BinaryIO, Iterable

STAGES = ("dispatch", "accept", "result", "ack")
PRIOR = dict(zip(STAGES[1:], STAGES))
FIELDS = {"id", "task", "rev", "kind", "from", "to"}
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MAX_LINE = 4096
MAX_ROWS = 50_000
MAX_INPUTS = 64
MAX_ISSUES = 100


@dataclass(frozen=True, slots=True)
class Event:
    id: str
    task: str
    rev: int
    kind: str
    sender: str
    recipient: str
    ref: str | None


class _RecordError(ValueError):
    """An input error whose fixed code is safe to show in CI."""


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise _RecordError("duplicate_key")
        obj[key] = value
    return obj


def _parse(raw: bytes) -> Event:
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys)
    if not isinstance(obj, dict) or obj.get("kind") not in STAGES:
        raise _RecordError("bad_kind")
    required = FIELDS if obj["kind"] == "dispatch" else FIELDS | {"ref"}
    if obj.keys() != required:
        raise _RecordError("bad_fields")
    if type(obj["rev"]) is not int or not 1 <= obj["rev"] <= 2_147_483_647:
        raise _RecordError("bad_revision")
    for field in required - {"rev", "kind"}:
        if not isinstance(obj[field], str) or not LABEL.fullmatch(obj[field]):
            raise _RecordError("bad_label")
    if obj["from"] == obj["to"]:
        raise _RecordError("self_route")
    return Event(obj["id"], obj["task"], obj["rev"], obj["kind"],
                 obj["from"], obj["to"], obj.get("ref"))


def audit(streams: Iterable[BinaryIO], *, allow_open=False, fail_on_replay=False) -> dict:
    """Return a JSON-ready report. The caller owns the binary input streams."""
    by_id = {}
    chains = {}
    issues = []
    error_count = rows = replays = 0

    def flag(code, where, related=None, *, fatal=False):
        nonlocal error_count
        error_count += 1
        if len(issues) == MAX_ISSUES:
            if not fatal:
                return
            issues.pop()  # Keep a fatal input error visible after the cap.
        issues.append({"code": code, "where": where, "related": related})

    def report(status):
        return {"status": status, "records": rows, "chains": len(chains),
                "replays": replays, "errors": error_count, "issues": issues}

    def stop(code, where):
        flag(code, where, fatal=True)
        return report("input_error")

    # Index first: the worker's file can appear before the caller's file.
    for source, stream in enumerate(streams, 1):
        if source > MAX_INPUTS:
            return stop("source_limit", [source, 0])
        line = 0
        while True:
            pos = [source, line + 1]
            try:
                raw = stream.readline(MAX_LINE + 1)
            except OSError:
                return stop("read_error", pos)
            if not raw:
                break
            if len(raw) > MAX_LINE:
                return stop("line_limit", pos)
            if rows >= MAX_ROWS:
                return stop("record_limit", pos)
            try:
                event = _parse(raw)
            except _RecordError as exc:
                return stop(str(exc), pos)
            except (ValueError, RecursionError):
                return stop("bad_json", pos)
            line += 1
            rows += 1
            if event.id in by_id:
                first, origin = by_id[event.id]
                if first != event:
                    flag("id_conflict", pos, origin)
                else:
                    replays += 1
                    if fail_on_replay:
                        flag("replay", pos, origin)
                continue
            by_id[event.id] = (event, pos)
            chain = chains.setdefault((event.task, event.rev), {})
            if event.kind in chain:
                flag("stage_conflict", pos, chain[event.kind][1])
            else:
                chain[event.kind] = (event, pos)

    if not rows:
        return stop("empty_input", None)

    for chain in chains.values():
        for stage, (event, pos) in chain.items():
            if stage == "dispatch":
                continue
            if event.ref not in by_id:
                flag("unknown_ref", pos)
                continue
            parent, origin = by_id[event.ref]
            if (event.task, event.rev) != (parent.task, parent.rev):
                flag("wrong_chain", pos, origin)
            elif parent.kind != PRIOR[stage]:
                flag("wrong_stage", pos, origin)
            else:
                # The worker sends both the acceptance and the result.
                route = (parent.sender, parent.recipient)
                expected = route if stage == "result" else route[::-1]
                if (event.sender, event.recipient) != expected:
                    flag("wrong_route", pos, origin)
        if not allow_open and "dispatch" in chain and "ack" not in chain:
            last = max(STAGES.index(s) for s in chain)
            flag("missing_" + STAGES[last + 1], chain[STAGES[last]][1])

    return report("invalid" if error_count else "ok")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("files", nargs="*", help="JSONL files to merge, or - for stdin")
    cli.add_argument("--json", action="store_true", help="print a machine-readable report")
    cli.add_argument("--allow-open", action="store_true", help="permit valid unfinished chains")
    cli.add_argument("--fail-on-replay", action="store_true", help="flag identical redeliveries")
    args = cli.parse_args(argv)
    with ExitStack() as stack:
        sources = []
        for index, name in enumerate(args.files or ["-"], 1):
            try:
                if index > MAX_INPUTS:
                    raise ValueError
                if name == "-":
                    if sys.stdin.buffer in sources:
                        raise ValueError
                    stream = sys.stdin.buffer
                else:
                    if name.replace("\\", "/").startswith("//") or "://" in name:
                        raise ValueError
                    stream = stack.enter_context(open(name, "rb"))
                sources.append(stream)
            except (OSError, ValueError):
                code = "source_limit" if index > MAX_INPUTS else "bad_source"
                issue = {"code": code, "where": [index, 0], "related": None}
                result = {"status": "input_error", "records": 0, "chains": 0,
                          "replays": 0, "errors": 1, "issues": [issue]}
                break
        else:
            result = audit(sources, allow_open=args.allow_open,
                           fail_on_replay=args.fail_on_replay)

    if args.json:
        print(json.dumps(result, separators=(",", ":")))
    else:
        summary = "{status} records={records} chains={chains} replays={replays} errors={errors}"
        print(summary.format(**result))
        for issue in result["issues"]:
            where = issue["where"]
            site = "{}:{}".format(*where) if where else "input"
            other = issue["related"]
            suffix = " (see {}:{})".format(*other) if other else ""
            print(f"{site} {issue['code']}{suffix}")
        if result["errors"] > len(result["issues"]):
            print(f"showing {MAX_ISSUES} issues")
    return {"ok": 0, "invalid": 1, "input_error": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
