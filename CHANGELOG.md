# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- MIDI Remote script, bridge daemon, Python client and MCP server (23 tools) for Cubase Pro 16 on macOS.
- Named host values, custom values, actions, key commands (all except deleting data and closing the project),
  cursor/locators/tempo, DirectAccess object trees and parameters, plugin list/load/clear.
- Control Room access, including monitor, talkback and external input channels by DirectAccess ID.
- Listening: export the mix or single tracks and analyze loudness, dynamics, spectrum, stereo image,
  masking and comparison with a reference track.
- Claude Code skill (`skill/cubase`).
- Verification sweeps for key commands and Control Room values.

### Security

- The bridge's HTTP endpoint rejects requests from web browsers (Origin header, non-local Host, or a
  Content-Type other than `application/json`).
