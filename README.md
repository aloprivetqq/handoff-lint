# handoff-lint

Catch a worker result acknowledged by the wrong task revision. Merge small JSON Lines traces from a caller and a worker, even if the files arrive out of order. Run locally with Python 3.10+ and the standard library. No installation, services or credentials required.

## Try it in a minute

Run these commands from the directory containing `handoff_lint.py`. Use `python3` if that is the Python 3 command on your system.

```sh
python handoff_lint.py examples/caller.jsonl examples/worker.jsonl
```

```text
ok records=5 chains=1 replays=1 errors=0
```

The [caller](examples/caller.jsonl) recorded dispatch and acknowledgement. The [worker](examples/worker.jsonl) recorded its result before its acceptance in the export and delivered the same result twice. All four distinct events agree. An identical delivery adds one replay. To make that fail a CI job, use `--fail-on-replay`.

Now check [two revisions of one task](examples/wrong-ack.jsonl).

```sh
python handoff_lint.py examples/wrong-ack.jsonl
```

```text
invalid records=8 chains=2 replays=0 errors=1
1:8 wrong_chain (see 1:3)
```

Line 8 acknowledges revision 2 using the result from revision 1 on line 3. The sender and recipient look correct, so checking each record in isolation misses the bug. In a copy of the example, change the last `ref` from `blue-result` to `gold-result`. Both chains should now pass.

## Map your test fixture

Export **only** the metadata below. Use synthetic aliases throughout. Never feed raw production logs to this tool. Each nonempty file contains one JSON object per line, encoded in UTF-8 without a BOM. Empty lines are errors.

```json
{"id":"gold-ack","task":"sample","rev":2,"kind":"ack","from":"planner","to":"worker","ref":"gold-result"}
```

A chain represents one caller and one worker for one `(task, rev)`. Each event has a distinct `id`. Its receipt link, `ref`, names the previous event's `id` in the same chain.

| kind | from | to | ref |
| --- | --- | --- | --- |
| `dispatch` | caller | worker | Omit the field |
| `accept` | worker | caller | Dispatch ID |
| `result` | worker | caller | Acceptance ID |
| `ack` | caller | worker | Result ID |

- `task`, `id`, `from`, `to` and any `ref` are case-sensitive aliases of 1 to 64 ASCII characters. Start with a letter or digit. Letters, digits, dot, underscore and hyphen are allowed thereafter. Use globally unique event IDs across all files in one run.
- `rev` is a JSON integer from 1 through 2147483647. Revisions are independent. Gaps are allowed.
- Use one event per stage. Preserve its ID when retrying delivery. Changed metadata under the same ID is a conflict. A second ID for the same stage is also a conflict. JSON key order and spacing are insignificant.
- An acknowledgement means the caller recorded receipt of the result. If your system lacks a stage, leave the chain open. Do not invent events to pass validation.

## Command line

```text
python handoff_lint.py [--json] [--allow-open] [--fail-on-replay] [FILE ...]
```

With no files, the tool reads standard input. A single `-` can stand for standard input among files. Use local files only. Each run starts with an empty index.

| Exit | Report status | Meaning |
| --- | --- | --- |
| 0 | `ok` | Every chain passes the selected rules |
| 1 | `invalid` | A conflict, broken link, incomplete chain or disallowed replay |
| 2 | `input_error` | Unreadable, malformed, oversized or wholly empty input. Counts may be partial. Command usage errors also exit 2 and print usage to stderr. |

`--allow-open` permits a chain to stop after dispatch, acceptance or result. Every link that is present must still be valid. This is useful for a snapshot of work in progress.

```sh
python handoff_lint.py --json --allow-open --fail-on-replay examples/caller.jsonl examples/worker.jsonl
```

```json
{"status":"invalid","records":5,"chains":1,"replays":1,"errors":1,"issues":[{"code":"replay","where":[2,3],"related":[2,1]}]}
```

Locations use one-based input number and line number. Line zero indicates an input source error. `null` means there is no corresponding location. Reports omit paths and field values. `records` counts parsed lines including replays, `chains` counts indexed task revisions, and `errors` counts findings. Up to 100 issues are returned. The first occurrence of an ID or stage is the reference point when records conflict.

| Finding | What to check |
| --- | --- |
| `id_conflict`, `stage_conflict`, `replay` | Compare the two cited deliveries and check your retry key |
| `wrong_chain`, `wrong_stage`, `wrong_route` | Check revision, parent stage and direction against the cited record |
| `unknown_ref` | Include the referenced event or correct its ID |
| `missing_accept`, `missing_result`, `missing_ack` | Check the next expected receipt after the last stage |
| `bad_json`, `duplicate_key`, `bad_fields`, `bad_kind`, `bad_revision`, `bad_label`, `self_route` | Check encoding, exact keys, values and distinct participants |
| `empty_input`, `bad_source`, `read_error`, `source_limit`, `line_limit`, `record_limit` | Check the files, stdin and limits |

## Use from a Python test

```python
from handoff_lint import audit

with open("examples/caller.jsonl", "rb") as caller, open("examples/worker.jsonl", "rb") as worker:
    report = audit([caller, worker], fail_on_replay=False)
assert report["status"] == "ok", report["issues"]
assert report["replays"] == 1
```

`audit(streams, *, allow_open=False, fail_on_replay=False)` accepts binary streams at their current position. The caller closes them. It returns the same dictionary as the JSON command. To run the regression suite, use `python -B -m unittest discover -s tests -v`.

## Limits and trust

This checks the consistency of recorded metadata. A fabricated but internally consistent trace can pass. The checker cannot authenticate the actors, verify payloads, establish wall-clock order, prove that a person read a reply or prevent duplicate execution. It keeps no durable state. Test runtime idempotency separately at the receiver.

Model one handoff per revision. For fan-out use distinct task aliases. There is no model for cancellation, supersession, partial results or the relationship between different chains. Files must use the format above. There is no automatic conversion from a vendor's event schema.

The index uses memory proportional to the number of unique events. Limits per run are 64 sources, 50,000 records and 4,096 bytes per line including any line ending. See [SECURITY.md](SECURITY.md) for input handling and [CONTRIBUTING.md](CONTRIBUTING.md) to propose a change.

## License

Released under the [MIT License](LICENSE).
