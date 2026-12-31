import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest

import handoff_lint as lint


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "handoff_lint.py"
CALLER = "examples/caller.jsonl"
WORKER = "examples/worker.jsonl"


def chain(prefix="a", task="demo", rev=1):
    events = []
    for kind, sender, target in [
        ("dispatch", "alpha", "beta"),
        ("accept", "beta", "alpha"),
        ("result", "beta", "alpha"),
        ("ack", "alpha", "beta"),
    ]:
        event = dict(id=prefix + kind, task=task, rev=rev, kind=kind, to=target)
        event["from"] = sender
        if events:
            event["ref"] = events[-1]["id"]
        events.append(event)
    return events


def lines(*events):
    return b"".join(json.dumps(e).encode() + b"\n" for e in events)


def check(events, **options):
    return lint.audit([io.BytesIO(lines(*events))], **options)


def cli(*args, raw=b"", expected=0):
    run = subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), *args],
        cwd=ROOT, input=raw, capture_output=True, timeout=15,
    )
    if run.returncode != expected or run.stderr:
        raise AssertionError((run.returncode, run.stdout, run.stderr))
    return run.stdout.decode().replace("\r\n", "\n")


class HandoffTests(unittest.TestCase):
    def assert_issue(self, result, code, status="invalid"):
        self.assertEqual(result["status"], status)
        self.assertIn(code, [issue["code"] for issue in result["issues"]])

    def test_merge_ignores_file_and_line_order(self):
        for events in itertools.permutations(chain()):
            left, right = io.BytesIO(lines(*events[:2])), io.BytesIO(lines(*events[2:]))
            report = lint.audit([left, right])
            self.assertEqual(report["status"], "ok")
            self.assertEqual(report["chains"], 1)
            self.assertFalse(left.closed or right.closed)

    def test_interleaved_tasks_and_revisions(self):
        triples = zip(chain(), chain("b", rev=2), chain("c", task="next"))
        report = check(list(itertools.chain.from_iterable(triples)))
        self.assertEqual((report["status"], report["chains"]), ("ok", 3))

    def test_same_event_reordered_keys(self):
        events = chain()
        events.append(dict(reversed(list(events[2].items()))))
        result = check(events)
        self.assertEqual((result["status"], result["replays"]), ("ok", 1))
        strict = check(events, fail_on_replay=True)
        self.assert_issue(strict, "replay")
        self.assertEqual(strict["issues"][0]["related"], [1, 3])

    def test_conflicting_event_id(self):
        for patch in ({"rev": 2}, {"to": "gamma"}, {"ref": "other"}):
            events = chain()
            result = check(events + [events[2] | patch], allow_open=True)
            self.assert_issue(result, "id_conflict")
            self.assertEqual(result["replays"], 0)

    def test_conflicting_stage(self):
        for event in chain():
            self.assert_issue(check(chain() + [event | {"id": "extra"}]), "stage_conflict")

    def test_cross_chain_reference(self):
        for other in (chain("b", task="other"), chain("b", rev=2)):
            other[-1]["ref"] = chain()[2]["id"]
            self.assert_issue(check(chain() + other), "wrong_chain")

    def test_every_leg_checks_both_actors(self):
        for step in (1, 2, 3):
            for actor in ("from", "to"):
                events = chain()
                events[step][actor] = "third"
                self.assert_issue(check(events), "wrong_route")

    def test_skipped_self_and_unknown_links(self):
        for ref, reason in (("adispatch", "wrong_stage"), ("aack", "wrong_stage"),
                            ("absent", "unknown_ref")):
            events = chain()
            events[-1]["ref"] = ref
            self.assert_issue(check(events, allow_open=True), reason)

    def test_open_only_permits_contiguous_prefixes(self):
        for count, missing in enumerate(("accept", "result", "ack"), 1):
            prefix = chain()[:count]
            self.assert_issue(check(prefix), "missing_" + missing)
            self.assertEqual(check(prefix, allow_open=True)["status"], "ok")
        for missing in range(3):
            broken = chain()
            del broken[missing]
            self.assert_issue(check(broken, allow_open=True), "unknown_ref")

    def test_exact_input_contract(self):
        bad = [
            ({"kind": "review"}, "bad_kind"), ({"from": "beta"}, "self_route"),
            ({"ref": None}, "bad_fields"), ({"content": "omitted"}, "bad_fields"),
        ]
        for rev in (0, True, 1.0, -1, 2**31, None, "1"):
            bad.append(({"rev": rev}, "bad_revision"))
        for label in ("", "a" * 65, "two words", "a\n", "a/b", "_", {}, []):
            bad.append(({"id": label}, "bad_label"))
        for patch, reason in bad:
            self.assert_issue(check([chain()[0] | patch]), reason, "input_error")
        event = chain()[2]
        del event["ref"]
        self.assert_issue(check([event]), "bad_fields", "input_error")

    def test_duplicate_keys_and_invalid_json(self):
        for raw in (b"\xff", b"\n", b'{"a":', b"[" * 1500, b"{}{}"):
            self.assert_issue(lint.audit([io.BytesIO(raw)]), "bad_json", "input_error")
        raw = br'{"id":"one","\u0069d":"two"}'
        self.assert_issue(lint.audit([io.BytesIO(raw)]), "duplicate_key", "input_error")
        self.assert_issue(lint.audit([]), "empty_input", "input_error")

    def test_limits_and_diagnostic_cap(self):
        record = lines(chain()[0])
        repeated = record * (lint.MAX_ROWS + 1)
        result = lint.audit([io.BytesIO(repeated)], fail_on_replay=True)
        self.assert_issue(result, "record_limit", "input_error")
        self.assertEqual(len(result["issues"]), lint.MAX_ISSUES)
        self.assertEqual(result["errors"], lint.MAX_ROWS)
        self.assert_issue(lint.audit([io.BytesIO(b"x" * (lint.MAX_LINE + 1))]),
                          "line_limit", "input_error")
        self.assert_issue(lint.audit([io.BytesIO()] * (lint.MAX_INPUTS + 1)),
                          "source_limit", "input_error")

    def test_read_failure(self):
        class Broken:
            def readline(self, limit):
                raise OSError("hidden")

        report = lint.audit([Broken()])
        self.assert_issue(report, "read_error", "input_error")
        self.assertNotIn("hidden", str(report))


class CommandTests(unittest.TestCase):
    def test_readme(self):
        self.assertEqual(cli(CALLER, WORKER), "ok records=5 chains=1 replays=1 errors=0\n")
        self.assertEqual(cli("examples/wrong-ack.jsonl", expected=1),
                         "invalid records=8 chains=2 replays=0 errors=1\n"
                         "1:8 wrong_chain (see 1:3)\n")

    def test_repair_only_the_mismatched_ref(self):
        rows = (ROOT / "examples/wrong-ack.jsonl").read_bytes().splitlines()
        last = json.loads(rows[-1])
        last["ref"] = "gold-result"
        fixed = b"\n".join(rows[:-1] + [json.dumps(last).encode()])
        self.assertEqual(cli(raw=fixed), "ok records=8 chains=2 replays=0 errors=0\n")

    def test_mixed_stdin_and_file(self):
        report = json.loads(cli("--json", "-", WORKER, raw=(ROOT / CALLER).read_bytes()))
        self.assertEqual((report["status"], report["replays"]), ("ok", 1))

    def test_strict_across_files(self):
        report = json.loads(cli("--json", "--fail-on-replay", CALLER, WORKER, expected=1))
        self.assertEqual(report["issues"],
                         [{"code": "replay", "where": [2, 3], "related": [2, 1]}])

    def test_stdin(self):
        self.assertIn("ok records=4", cli(raw=lines(*chain()).replace(b"\n", b"\r\n")))
        self.assertIn("ok records=1", cli("--allow-open", "-", raw=lines(chain()[0]).strip()))

    def test_private_diagnostics(self):
        for args, raw, expected in [
            (["missing-sentinel"], b"", 2),
            ([CALLER, "missing-sentinel"], b"", 2),
            (["-", "-"], b"", 2),
            ([], b'{"sentinel":1}', 2),
            ([], lines(chain(task="sentinel")[0]), 1),
        ]:
            report = cli("--json", *args, raw=raw, expected=expected)
            self.assertNotIn("sentinel", report)
            self.assertTrue(json.loads(report)["errors"])
