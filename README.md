# Agent Bridge for Cubase

[繁體中文](README.zh-TW.md)

Lets an AI agent (or any program) operate Cubase Pro without screen control. It talks to Cubase's
MIDI Remote API, sending JSON-RPC over sysex, and ships an MCP server plus a Claude Code skill so an agent can
mix, load plugins, run the transport, fire key commands, drive the Control Room, and "listen" to the mix by
exporting and analyzing it.

```
agent ─MCP─> mcp_server.py ─HTTP─> bridge.py ─virtual MIDI ports─> Cubase "Agent / Bridge" MIDI Remote script
                 (client.py)        127.0.0.1:7788   Agent To Cubase / Cubase To Agent
```

## Requirements

- macOS (virtual MIDI ports via CoreMIDI; `ui.py` uses AppleScript / System Events).
- Cubase Pro 16 (tested on 16.0.5). The version is detected from the running process and the newest
  `~/Library/Preferences/Cubase <N>` folder.
- Python 3.10 or newer.
- For `listen`, `cubase_dialog` and the sweeps: give your terminal / agent host Accessibility permission
  (System Settings → Privacy & Security → Accessibility). Without it these fail with an error.
- For `verify/sweep_commands.py --visual`: Screen Recording permission for the terminal.

## Install

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python gen_script.py            # generates and installs the MIDI Remote script
```

In Cubase: open a project → Studio → MIDI Remote Manager → Reload Scripts (in Cubase 16 this opens Settings →
External Devices → MIDI Remote Scripts; reload is the ↻ icon on the "Details" bar). While the bridge daemon is running,
Cubase detects the `Agent / Bridge` surface on its own. The daemon starts automatically the first time a client
calls it (log in `bridge.log`).

After changing `template.js` or your Key Commands, re-run `gen_script.py` and click Reload Scripts in Cubase
(firing the reload key command through the bridge does not work, even with Cubase in front). An agent with
computer use can do the reload itself; the skill has the steps.

### Use with Claude Code

```sh
claude mcp add --scope user cubase -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
ln -s "$PWD/skill/cubase" ~/.claude/skills/cubase
```

The MCP server works with any MCP client; the skill (`skill/cubase/SKILL.md`) teaches the agent the rules that
are easy to get wrong (value types, dialogs, object paths, listening workflow). When the agent also has computer
use, the skill has it use screen control only for what the API cannot reach: dialogs, the project window and
editors, MIDI tracks, the Mapping Assistant and reloading the script.

## Usage

With the MCP server and skill installed, ask the agent in plain language, for example:

- "Turn the bass down 3 dB and add a high-pass at 80 Hz on the vocals."
- "Put a compressor on the drum bus, 4:1, and show me what it changed."
- "Loop bars 17–25 and start playback."
- "Listen to the chorus and tell me whether the low end is muddy compared with this reference track."

From Python:

```python
import client as cb

cb.call('status')                                    # transport, time, selected track
cb.set_param('Bass', 'Volume', '-3')                 # display value (string) …
cb.set_param('Vocals/InputFilter', 'LC-On', 1)       # … or process value 0–1 (number)
cb.call('command', category='Transport', name='Start')
```

From the shell: `.venv/bin/python cubase.py --help`.

## Files

| File | Purpose |
|---|---|
| `template.js` | MIDI Remote script source (`__COMMANDS__` is filled in by the generator) |
| `gen_script.py` | Builds `Local/agent/bridge/agent_bridge.js` from the template and your `Key Commands.xml`, writes `commands.json` |
| `bridge.py` | Daemon: virtual MIDI ports + local HTTP |
| `client.py` | Python API: RPC, object path resolution, plugin loading |
| `mcp_server.py` | MCP server (stdio), 25 `cubase_*` tools |
| `listen.py` | Export the mix or single tracks and analyze loudness, dynamics, spectrum, stereo image, masking, reference comparison (exports go to `listen/`, git-ignored) |
| `ui.py` | Reads Cubase's windows and dialogs, cancels dialogs, brings Cubase to the front and back (osascript) |
| `cubase.py` | CLI for manual testing |
| `recipes/` | Batch job example (`vocal_chain.py`) |
| `skill/cubase/` | Claude Code skill |
| `verify/` | Sweeps that fire every key command and write every Control Room value, then restore (run only in a throwaway project) |

## MCP tools

`cubase_status`, `cubase_info`, `cubase_transport`, `cubase_locate`, `cubase_set_tempo`,
`cubase_find_commands`, `cubase_command`, `cubase_list_values`, `cubase_set_value`, `cubase_step_value`,
`cubase_action`, `cubase_tracks`, `cubase_select_track`, `cubase_find_objects`, `cubase_inspect`,
`cubase_set_param`, `cubase_list_plugins`, `cubase_load_plugin`, `cubase_clear_slot`, `cubase_direct_access`,
`cubase_listen`, `cubase_analyze_audio`, `cubase_events`, `cubase_front`, `cubase_dialog`.

## What it covers

- **Named host values** (get/set/increment/decrement): transport; the selected track's channel values,
  pre-filter, 4-band EQ, sends, cue sends, quick controls, strip modules, instrument slot, 16 insert slots;
  the focused plugin window (on/off and a 16-parameter bank); focused quick controls; the value under the mouse;
  Control Room (main/phones/cue/external input/talkback/monitor and source/target selection).
- **Custom host values** `custom.1`–`custom.8`: assign any parameter to one in Cubase's Mapping Assistant, then
  read and write it (reaches things no other route can, such as MIDI track parameters; no step).
- **Actions**: previous/next track, mixer bank paging, focused plugin and parameter bank paging.
- **Key commands**: every command in `Key Commands.xml` except deleting data and closing/reverting the project
  (Cubase 16: 2018 bound, 75 excluded; rules in `excluded()` in `gen_script.py`).
- **Time**: primary/secondary cursor and cycle locators, tempo.
- **DirectAccess**: mixconsole / selected / transport object trees, every parameter (default, unit,
  automatable, edit lock), plugin list/load/clear, any object by global ID (`#<id>` paths, `find_objects`),
  and any DirectAccess function.
- **App info**: version, slot counts, Control Room channel counts.
- **Listening** (added by the bridge, not part of the MIDI Remote API): select a channel (Stereo Out = full mix)
  → `File/Export Audio Mixdown` → `Audio Export/Sync Channel Selection with Mixer` →
  `Audio Export/Perform Audio Export` over the cycle range, then analyze with numpy/scipy/pyloudnorm. Format,
  file name and folder follow the export window's last settings; the exported file is found by scanning
  `CUBASE_EXPORT_ROOTS` (default `~/Documents:~/Music:~/Desktop`) for newly written audio files.

Not covered: switching mapping pages / sub pages. That is for hardware controllers with layered layouts; the
bridge has a single page.

## Known limitations

- Key commands that open dialogs (Add Track, Export, …) leave a modal dialog. `cubase_dialog` reads it and can
  cancel it; filling it in takes the user or an agent with computer use.
- MIDI tracks have no mixer channel and do not appear in the track list.
- Cubase 16's mixconsole `getChildObjectID` skips channels and repeats the last one, so the track list uses a
  64-channel mixer bank zone instead.
- Switches and enum parameters accept only process values (0–1), not display text.
- Window-opening key commands (e.g. `File/Export Audio Mixdown`) only act while Cubase is the frontmost app;
  `cubase_command(..., front=True)` and `listen` bring Cubase forward and switch back afterwards.
- Cubase does not redraw while in the background: clicks sent to it there take effect, but screenshots stay stale
  until it is in front (`cubase_front`). Its UI has no accessibility elements apart from window buttons, so
  screen control clicks by coordinates.
- Removing a mapping in the Mapping Assistant does not tell the script, so `custom.N` keeps the old title until
  Reload Scripts (the value is no longer connected).
- If the export target file already exists, Cubase asks what to do; `listen` cancels and reports an error, which
  is why every export is moved into `listen/`. Removing a plugin whose parameters changed may ask Keep / Discard.
- Values set through named values and key commands apply on Cubase's next cycle; `client.set_value` and the MCP
  tools wait one cycle (0.2 s) before reading back. DirectAccess `setParam` is synchronous.
- Occasionally a single request times out while Cubase is busy and succeeds when resent. A timed-out request may
  still have taken effect, so read state before resending anything that is not idempotent.
- Control Room values are empty until Control Room is enabled in Studio → Audio Connections, and each channel's
  values appear only once Cubase has created that channel object. In Cubase 16, `get…ChannelByIndex` returns no
  object for monitor, talkback and external input channels; reach them by DirectAccess ID instead
  (`cubase_find_objects("talkback|ext\\.|monitor")`, then `#<id>` paths; IDs differ per project). A channel's
  `Selected` flag, once set, cannot be cleared through DirectAccess.

## Testing

Everything above was exercised on a real Cubase Pro 16.0.5 project, including:

- every MCP tool;
- `verify/sweep_commands.py` fired 2017 of the 2018 bound key commands. Cubase acknowledged all of them with
  0 errors. 149 caused an observable change, 54 opened a dialog that the script cancelled, and the rest change
  things outside what the API can observe (preferences, editor operations). Restart Application was not run;
- `verify/sweep_control_room.py` wrote and restored every Control Room value and parameter. 320 accepted a
  write, 215 were read-only or no-ops, 34 open a modal dialog;
- with computer use: the reload recipe (a new `ready` event after the click), and assigning `custom.1` to
  Metronome Level in the Mapping Assistant, then writing it through the bridge and removing the mapping;
- `cubase_dialog`: read and cancelled the Add Track dialog (it exposes only its title; Esc closes it) with Cubase
  on another Space;
- `sweep_commands.py --visual` on 30 commands: idle noise 0–0.0015% of pixels, the smallest real change (Stop moving
  the cursor back) 0.07%, so the threshold is 0.01%;
- listening was checked with test tones on separate tracks. Spectral centroids and octave bands matched the
  generated frequencies, masking showed no false positives, and the selection and locators were restored.

The full test log is in [README.zh-TW.md](README.zh-TW.md).

## Contributing

Bug reports and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## Security

The bridge listens on localhost without authentication, and rejects requests from web browsers. See
[SECURITY.md](SECURITY.md) for the trust boundary and how to report a vulnerability.

## Disclaimer

Not affiliated with or endorsed by Steinberg Media Technologies GmbH. Cubase is a trademark of Steinberg.
This tool can change and save your project; try it on a copy first.

## License

[MIT](LICENSE)
