# Contributing

Start with a small synthetic trace that demonstrates a missing check or an incorrect finding. Describe which event should be accepted or rejected and why. Use neutral aliases and remove all real data before sharing a patch.

## Local checks

Use Python 3.10 or later in the project directory. There are no packages to install.

```sh
python -B -m unittest discover -s tests -v
python handoff_lint.py examples/caller.jsonl examples/worker.jsonl
python handoff_lint.py --json examples/wrong-ack.jsonl
```

The test suite and the first example should exit 0. The final example should exit 1 with `wrong_chain` at input 1, line 8.

Keep the command and importable function consistent. For each new rule include an accepting and a rejecting case, and check how retries and shuffled input affect both. Update the README for any change to the format, exit status or diagnostic codes.

Keep changes focused. Submit a patch that includes only files you are authorized to share. Exclude generated caches, environment files, private logs and recordings. See [SECURITY.md](SECURITY.md) for private reporting.
