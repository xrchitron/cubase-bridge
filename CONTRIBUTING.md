# Contributing

Thanks for your interest in Agent Bridge for Cubase. Bug reports, fixes and new capabilities are welcome.

## Before you start

- For anything larger than a small fix, open an issue first so we can agree on the approach.
- Security issues: do not open a public issue; follow [SECURITY.md](SECURITY.md).

## Development setup

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python gen_script.py
```

Then in Cubase: open a project → Studio → MIDI Remote Manager → Reload Scripts. After editing `template.js`,
re-run `gen_script.py` and reload scripts in Cubase again. Check the connection with
`.venv/bin/python cubase.py rpc status`.

## Testing

There is no mock of Cubase: changes are tested against a running Cubase Pro. In the pull request, say which
Cubase version you used and what you exercised (the MCP tool or `cubase.py` call, and what you read back).

The sweeps in `verify/` fire every key command or write every Control Room value. Run them **only in a new,
throwaway project**. They restore state where they can, but key commands such as save, export or import do real
work.

## Guidelines

- Keep the bridge dialog-free and screen-free: it drives Cubase through the MIDI Remote API. `ui.py`
  (Accessibility) is only for detecting and closing dialogs and for bringing Cubase to the front.
- Do not bind key commands that delete data or close/revert the project (`excluded()` in `gen_script.py`).
- New MCP tools: document arguments and return values in the docstring the agent sees, and update the tool
  list in the README and, if it changes agent behaviour, `skill/cubase/SKILL.md`.
- Record Cubase quirks you work around as a comment at the workaround and in the README's known limitations.
- Code comments are currently in Traditional Chinese; comments in English are welcome.
- Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:` …) and add a line
  to `CHANGELOG.md` under *Unreleased*.

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
