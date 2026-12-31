# Security

## Scope

The current source snapshot is intended for offline development and CI with small, synthetic traces. It performs structural checks only. A passing report must never grant permissions, authorize execution or settle a transaction.

## Safe use

- Create new aliases for examples. Exclude message bodies, content fingerprints, credentials, personal information, internal identifiers and locations. A syntactically valid label can still carry sensitive information.
- Read only local, trusted regular files or bounded standard input. Supply file names yourself. Do not let an untrusted trace select paths, links, devices, pipes or mounts. The command rejects explicit network path prefixes and URL-style names. A local path can still refer to a remote mount or special file.
- Run with ordinary permissions. For untrusted fixtures apply memory and time limits outside the process. The checker holds an index in memory. Transport waiting time and interpreter resources are outside its control.
- The validator's findings use fixed codes and numeric locations. Your shell, CI runner, argument parser and surrounding application may log command arguments independently. Keep sensitive data out of both arguments and input.

## Reporting

Send a minimal synthetic reproduction privately to the maintainer who distributed this snapshot. Use private vulnerability reporting on the hosting platform if enabled. If no private channel is listed, request one without disclosing details. Include the version or file checksum, Python version, expected behavior and observed result. Do not post private traces or exploit details publicly.
