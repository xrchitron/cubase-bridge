"""Cubase MCP server（stdio）：把 Agent Bridge 的能力開成 MCP tools。

bridge daemon 沒在跑會自動在背景啟動；Cubase 端要已載入 Agent Bridge MIDI Remote script 且開著專案。
"""
import functools
import time
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import client as cb
import listen
import ui

INSTRUCTIONS = """\
Control a running Cubase Pro (tested on 16) through its MIDI Remote API. No screen control is involved.

Five ways to act, from most to least specific:
- Object paths (cubase_inspect / cubase_set_param / plugin tools): every mixer channel and everything inside it.
  Paths are "/"-separated and each segment matches a child's title or type, case-insensitive; "*" matches any child.
  Examples: "Lead Vox", "Lead Vox/Inserts/1/Compressor", "Lead Vox/Strip/*/EQ", "Lead Vox/InputFilter",
  "Lead Vox/Sends/1". Paths may start at a base: "@transport/...", "@selected/...", "@controlRoomMain/...",
  or at an object id from cubase_find_objects: "#2045/...".
  Control Room: controlRoom.* named values for main/phones/cue; "@controlRoomMain" for the main channel's params.
  Monitor, talkback and external input channels have no named values in Cubase 16: find them with
  cubase_find_objects("talkback|ext\\.|monitor") and use "#<id>" paths.
  Values: a string sets the display value ("-6", "3000", "4.00"); a number sets the normalized process value 0..1.
  On/Off switches and enum params (filter slope, EQ type) only accept process values, e.g. 1 = On.
- Named host values (cubase_list_values / cubase_set_value / cubase_step_value): transport.*, track.* (selected
  track incl. preFilter, eq1-4, sends, cue sends, quick controls, strip modules, inserts, instrument),
  focusPlugin.* (plugin window in focus, 16-param bank), focusQC.*, mouse.*, controlRoom.*, and custom.1-8
  (assignable by the user in Cubase's MIDI Remote Mapping Assistant to any parameter, e.g. MIDI track params). Values are 0..1.
- Actions (cubase_action): track.next/prev, bank.*, focusPlugin.prev/next/prevBank/nextBank/...
- Key commands (cubase_find_commands, cubase_command): every command in Cubase's Key Commands list except
  deleting data and closing/quitting/reverting the project (excluded by the user's decision).
  Commands that open a window (editors, Settings, Mapping Assistant) need front=True. Commands that open a
  dialog (Add Track, Export, Save As...) leave it open: cubase_dialog reads it and can cancel it. Prefer
  dialog-free routes (e.g. select a track, Project/Duplicate Tracks, then rename via its "Name" parameter).
- Raw DirectAccess (cubase_direct_access) for anything else the API offers.

Listening (cubase_listen, cubase_analyze_audio): exports the full mix or single tracks for a time range (Cubase's
export, faster than realtime, takes a few seconds per track) and measures loudness (LUFS), peaks, crest factor,
octave-band spectrum, stereo correlation; several tracks also get "masking" (octave bands where tracks compete);
a reference file gets a band-by-band comparison. Use it to check a change instead of guessing: listen, adjust,
listen again. It cannot judge taste; tell the user what the numbers show and let them decide.

Tracks: cubase_tracks lists mixer channels (MIDI tracks have no mixer channel and do not appear).
Always inspect before setting unfamiliar parameters, and read back the returned display value.
"""

mcp = MCPServer('cubase', instructions=INSTRUCTIONS)


def tool():
    """@mcp.tool()，但 CubaseError / UIError 轉成 ToolError。SDK 只把 ToolError 的訊息交給 agent，其他例外都當成
    crash，agent 只看到 "Error executing tool <name>"，看不到「沒有權限」「Cubase 沒回應」這類提示。"""
    def register(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except (cb.CubaseError, ui.UIError) as e:
                raise ToolError(str(e)) from e
        return mcp.tool()(run)
    return register


@tool()
def cubase_status() -> dict[str, Any]:
    """Transport state, position/cycle locators, tempo, selected track, plugins in the selected track's slots."""
    return cb.call('status')


@tool()
def cubase_info() -> dict[str, Any]:
    """Cubase app/version, slot counts, control room channel counts, number of bound commands and values, action names."""
    return cb.call('info')


@tool()
def cubase_transport(action: Literal['play', 'stop', 'record', 'rewind', 'forward', 'cycle', 'metronome'],
                     on: bool = True) -> dict[str, Any]:
    """Transport control. play/stop/record/rewind/forward press the button (on=False releases rewind/forward);
    cycle and metronome switch on or off."""
    name = {'play': 'start'}.get(action, action)
    name = {'cycle': 'cycleActive', 'metronome': 'metronomeActive'}.get(name, name)
    return cb.set_value(f'transport.{name}', 1 if on else 0)


@tool()
def cubase_locate(time: str, target: Literal['position', 'cycleLeft', 'cycleRight'] = 'position',
                  display: Literal['primary', 'secondary'] = 'primary') -> dict[str, Any]:
    """Move the project cursor or a cycle locator. time uses the display's current format, as cubase_status shows
    it (e.g. "5. 1. 1.  0" in Bars+Beats)."""
    return cb.call('setTime', time=time, target=target, display=display)


@tool()
def cubase_set_tempo(bpm: float) -> dict[str, Any]:
    """Set the project tempo in BPM."""
    return cb.call('setTempo', bpm=bpm)


@tool()
def cubase_find_commands(query: str) -> list[dict[str, str]]:
    """Search Cubase key commands by text in "Category/Name" (case-insensitive)."""
    return cb.find_commands(query)


@tool()
def cubase_command(category: str, name: str, front: bool = False) -> dict[str, Any]:
    """Run a key command exactly as listed by cubase_find_commands. front=True brings Cubase to the front while it
    runs and switches back after: commands that open a window (editors, Devices/MIDI Remote Manager, MIDI Remote
    Mapping Assistant, File/Export Audio Mixdown) do nothing while another app is frontmost."""
    if not front:
        return cb.call('command', category=category, name=name)
    with ui.cubase_in_front():
        result = cb.call('command', category=category, name=name)
        time.sleep(1)  # 指令在 Cubase 下一輪才執行，切回去之前讓它在前景跑完
    return result


@tool()
def cubase_front(restore: str = '') -> dict[str, Any]:
    """Bring Cubase to the front, or with restore=<bundle id> switch back to that app. Returns the app that was in
    front, to pass as restore when done. Cubase does not redraw while in the background, so screenshots of it are
    stale until it is in front; clicks sent to it in the background still take effect."""
    previous = ui.frontmost()
    ui.activate(restore or ui.cubase_bundle_id())
    return {'previous': previous}


@tool()
def cubase_dialog(dismiss: bool = False) -> dict[str, Any] | None:
    """The modal dialog Cubase shows, if any: {title, text, buttons}; null when there is none. While a dialog is
    open Cubase may not answer the bridge. dismiss=True closes it without confirming anything: presses Esc, and if
    the dialog stays, Cancel, else No, else OK (message boxes only have OK), and reports it in "pressed"; other
    choices (Keep / Discard, Save) stay for the user. Cubase's own dialogs (Add Track...) list no buttons: only Esc
    reaches them. Cubase comes to the front while it reads (its windows are invisible from another Space), then
    focus is restored. Needs Accessibility permission for the app running this MCP server."""
    with ui.cubase_in_front():
        dialog = ui.dialog()
        if dialog and dismiss:
            dialog['pressed'] = ui.dismiss_dialog()
    return dialog


@tool()
def cubase_list_values(prefix: str = '') -> dict[str, Any]:
    """Read named host values whose name starts with prefix (e.g. "transport.", "track.eq2", "controlRoom.main").
    Each has value (0..1), display text and title."""
    return cb.call('values', prefix=prefix)


@tool()
def cubase_set_value(name: str, value: float) -> dict[str, Any]:
    """Set a named host value to a normalized 0..1 value; returns the value read back."""
    return cb.set_value(name, value)


@tool()
def cubase_step_value(name: str, steps: int = 1) -> dict[str, Any]:
    """Increment (steps > 0) or decrement (steps < 0) a named host value by Cubase's own step size."""
    return cb.step_value(name, steps)


@tool()
def cubase_action(name: str) -> dict[str, Any]:
    """Trigger a host action (names from cubase_info: track.next, track.prev, bank.*, focusPlugin.*)."""
    return cb.call('action', name=name)


@tool()
def cubase_tracks() -> list[dict[str, Any]]:
    """List mixer channels (audio, instrument, sampler, FX, group, VCA, input, output) with id, type, visibility, color."""
    return cb.channels()


@tool()
def cubase_select_track(name: str) -> dict[str, Any]:
    """Select a track by name (replaces the current selection)."""
    return cb.select_track(name)


@tool()
def cubase_find_objects(pattern: str) -> list[dict[str, Any]]:
    """Find DirectAccess objects anywhere in Cubase by title (case-insensitive regex), e.g. "talkback|ext\\.|monitor"
    for Control Room channels. Returns [{id, title, type, params}]; use the id as a path: "#2045", "#1222/Inserts"."""
    return cb.find_objects(pattern)


@tool()
def cubase_inspect(path: str, depth: int = 1) -> dict[str, Any]:
    """Show an object's children (to `depth`) and all its parameters (tag, title, value, display, units, default)."""
    return cb.inspect(path, depth)


@tool()
def cubase_set_param(path: str, param: str, value: str | float) -> dict[str, Any]:
    """Set a parameter of the object at path. param is the parameter title (or tag). value: string = display
    value ("-6", "3000", "4.00"); number = normalized process value 0..1 (needed for On/Off and enum params)."""
    return cb.set_param(path, param, value)


@tool()
def cubase_list_plugins(slot_path: str, query: str = '') -> list[dict[str, Any]]:
    """Plugins loadable into a slot (e.g. "Bass/Inserts/2"), filtered by name/vendor/category text."""
    return cb.plugins(slot_path, query)


@tool()
def cubase_load_plugin(slot_path: str, plugin: str) -> dict[str, Any]:
    """Load a plugin (exact name, unique partial name, or uid) into a slot, replacing what is there."""
    return cb.load_plugin(slot_path, plugin)


@tool()
def cubase_clear_slot(slot_path: str) -> dict[str, Any]:
    """Remove the plugin from a slot."""
    return cb.clear_slot(slot_path)


@tool()
def cubase_direct_access(fn: str, args: list[Any] | None = None,
                         base: Literal['mixconsole', 'selected', 'transport', 'controlRoomMain'] = 'mixconsole',
                         plugin_manager: bool = False) -> dict[str, Any]:
    """Call any MIDI Remote DirectAccess function (or its plugin manager's) directly; activeMapping is supplied.
    E.g. fn="getObjectUniqueIDString", args=[466]; fn="setParameterEditLockState", args=[466, 1025, true]."""
    return {'result': cb.call('da', fn=fn, args=args or [], base=base, pluginManager=plugin_manager)}


@tool()
def cubase_listen(tracks: list[str] | None = None, start: str = '', end: str = '', reference: str = '') -> dict[str, Any]:
    """Export and analyze audio. tracks: mixer channel names (empty = the full mix, "Stereo Out").
    start/end: export range in the time display's format, as cubase_status shows it (empty = current cycle range;
    keep it short, e.g. a chorus, for speed). reference: path of a reference track file to compare against.
    Per track: lufs_integrated, lufs_short_term_max, loudness_range_lu, peak_dbfs, true_peak_dbtp, rms_dbfs,
    crest_db, clipped_samples, spectral_centroid_hz, octave_bands_db_rel (31.5 Hz..16 kHz, dB relative to the
    track's total; None = no energy), octave_bands_db (absolute), stereo (correlation, side_to_mid_db,
    low_end_correlation below 150 Hz). Several tracks add masking {band: [tracks]}; a reference adds vs_reference
    (positive = more than the reference). Cubase comes to the front during export; focus is restored after."""
    return listen.listen(tracks or [], start or None, end or None, reference or None)


@tool()
def cubase_analyze_audio(path: str, reference: str = '') -> dict[str, Any]:
    """Analyze an audio file (same measurements as cubase_listen), optionally compared with a reference file."""
    result = listen.analyze(path)
    if reference:
        result['vs_reference'] = listen.compare(result, listen.analyze(reference))
    return result


@tool()
def cubase_events() -> list[dict[str, Any]]:
    """Recent events pushed by Cubase (selected track changes, script ready)."""
    return cb.events()


if __name__ == '__main__':
    mcp.run()
