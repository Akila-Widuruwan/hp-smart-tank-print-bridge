# Contributing

Thanks for considering a contribution!

## Getting started

1. Fork the repository and clone your fork.
2. Install Python 3.10+ and the runtime dependencies:
   `pip install pymupdf pillow pywin32`
3. Run the tests: `python -m unittest discover -s tests -v`
4. For manual testing on Windows: `python src\airprint.py` (the log is written to
   `C:\ProgramData\PrintRelay\airprint.log`, or set `PRINTBRIDGE_DIR` to a
   temporary directory).

## Pull requests

- Keep changes focused; one feature or fix per PR.
- Add or update unit tests in `tests/` for protocol or attribute changes.
- Run `python -m py_compile src/airprint.py src/relay.py` before submitting.
- If you change installer behaviour, update `scripts/install.ps1` and the README
  together.
- Describe the symptom, the root cause and the fix in the PR description.

## Code style

- Standard library Python, no type annotations required, 4-space indentation.
- Keep the IPP/mDNS code self-contained (no Bonjour or zeroconf dependency).
- Log meaningful events to `airprint.log` / `relay.log` — the logs are the main
  diagnostic tool for users.

## Reporting bugs

Open an issue with:

- printer model and Windows version,
- the client device (iOS/Android/Windows/Linux) and what you tried,
- the relevant lines from `airprint.log` / `relay.log`,
- whether the printer works locally from the PC.
