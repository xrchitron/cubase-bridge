# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `cubase_command(..., front=True)` brings Cubase to the front for commands that open a window, then switches back.
- `cubase_front` brings Cubase to the front or restores the previous app (Cubase does not redraw in the background).
- `cubase_dialog` reads the open dialog (title, text, buttons) and can cancel it without confirming anything.
- Skill: computer-use mode for what the API cannot reach, with verified recipes for reloading the script and
  assigning `custom.N` in the Mapping Assistant.
- `verify/sweep_commands.py --visual` compares project window screenshots before and after each command;
  `--count N` runs a sample.
- MIDI Remote script, bridge daemon, Python client and MCP server (25 tools) for Cubase Pro 16 on macOS.
- Named host values, custom values, actions, key commands (all except deleting data and closing the project),
  cursor/locators/tempo, DirectAccess object trees and parameters, plugin list/load/clear.
- Control Room access, including monitor, talkback and external input channels by DirectAccess ID.
- Listening: export the mix or single tracks and analyze loudness, dynamics, spectrum, stereo image,
  masking and comparison with a reference track.
- Claude Code skill (`skill/cubase`).
- Verification sweeps for key commands and Control Room values.

### Changed

- The Cubase version is detected (running process, newest `~/Library/Preferences/Cubase <N>`) instead of
  being hard-coded to 16.
- `ui.py` raises when osascript fails, for example without Accessibility permission. Before, it returned an empty
  window list, so dialogs went unnoticed.

### Security

- The bridge's HTTP endpoint rejects requests from web browsers (Origin header, non-local Host, or a
  Content-Type other than `application/json`).
