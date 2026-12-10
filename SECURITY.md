# Security

## What this software can do

Agent Bridge gives any program that can reach it the same control over Cubase that a MIDI Remote script has:
transport, mixer and plugin parameters, plugin loading, and every bound key command (saving and exporting
included). Deleting data and closing or reverting the project are deliberately not bound. `listen` additionally
exports audio into the project folder and moves the exported file into `listen/` in this repository.
`ui.py` uses macOS Accessibility (System Events) to read Cubase's window list, press Esc or a dialog's
Cancel / No / OK button, and bring Cubase or the previously frontmost app to the front.

## Trust boundary

- `bridge.py` listens on `127.0.0.1:7788` only, with no authentication. Any process running as any user on the
  same machine can drive Cubase through it. Do not run it on a shared machine you do not trust.
- Requests from web browsers are rejected: a request carrying an `Origin` header, a `Host` other than
  `127.0.0.1:7788` / `localhost:7788` (DNS rebinding), or a POST whose `Content-Type` is not
  `application/json` gets HTTP 403. This stops web pages from driving Cubase through the bridge.
- The MCP server runs over stdio and acts on whatever the connected agent asks. Treat the agent's permission
  prompts as the control point; `cubase_direct_access` and `cubase_command` are broad by design.
- `cubase_analyze_audio` reads any audio file path it is given, with the permissions of the MCP server process.

## Reporting a vulnerability

Please report security issues privately through GitHub's **Report a vulnerability** button on the repository's
Security tab, not through public issues. Include steps to reproduce and the affected version or commit.
