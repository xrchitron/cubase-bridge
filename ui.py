"""Cubase 的視窗、對話框與前景切換（macOS，透過 osascript）。

MIDI Remote API 看不到 Cubase 的視窗；匯出、刪除 plugin 等操作可能跳 modal 對話框，
對話框開著時 Cubase 不回應 bridge，所以需要從外面看、從外面關。
開視窗類的 key command（例如 File/Export Audio Mixdown）只在 Cubase 是最前面的 app 時有作用。

讀視窗、按按鈕、送按鍵要「輔助使用」權限（給執行 python 的程式：terminal 或 agent host）。
沒有權限時 osascript 會失敗，這裡直接報錯，不當作「沒有對話框」。前景切換（frontmost / activate）不需要權限。
"""
import contextlib
import functools
import re
import subprocess
import time

# Cubase 依序檢查的按鈕：只取消、不確認任何事。只有 OK 的訊息框才按 OK。
DISMISS_BUTTONS = ('Cancel', 'No', 'OK')


class UIError(Exception):
    pass


def _osa(script):
    r = subprocess.run(['osascript', '-e', script], capture_output=True, text=True)
    if r.returncode:
        hint = ('; give the app that runs this Accessibility permission '
                '(System Settings → Privacy & Security → Accessibility)') if 'assistive access' in r.stderr else ''
        raise UIError(f'osascript failed: {r.stderr.strip()}{hint}')
    return r.stdout.rstrip('\n')


@functools.cache
def process_name():
    """執行中 Cubase 的 process 名稱，例如 "Cubase 16"（版本號從執行檔路徑取，不寫死）。"""
    out = subprocess.run(['ps', '-axo', 'comm'], capture_output=True, text=True).stdout
    names = set(re.findall(r'/(Cubase \d+)\.app/Contents/MacOS/\1$', out, re.M))
    if len(names) != 1:
        raise UIError(f'expected one running Cubase, found {sorted(names) or "none"}')
    return names.pop()


def windows():
    """-> [(title, subrole)]，對話框的 subrole 是 AXDialog。"""
    out = _osa(f'''
set out to ""
tell application "System Events" to tell process "{process_name()}"
    repeat with w in windows
        set out to out & (name of w as text) & tab & (subrole of w as text) & linefeed
    end repeat
end tell
return out''')
    return [tuple(line.split('\t')) for line in out.splitlines() if line]


def dialog():
    """最上層的對話框 -> {'title', 'text', 'buttons'}；沒有對話框 -> None。"""
    out = _osa(f'''
tell application "System Events" to tell process "{process_name()}"
    set ds to windows whose subrole is "AXDialog"
    if ds is {{}} then return ""
    set d to item 1 of ds
    set out to (name of d as text) & linefeed
    repeat with t in (value of every static text of d)
        set out to out & (t as text) & " "
    end repeat
    set out to out & linefeed
    repeat with b in (name of every button of d)
        set out to out & (b as text) & tab
    end repeat
    return out
end tell''')
    if not out:
        return None
    title, text, buttons = (out.split('\n') + ['', ''])[:3]
    return {'title': title, 'text': text.strip(), 'buttons': [b for b in buttons.split('\t') if b]}


def press_button(name):
    _osa(f'tell application "System Events" to tell process "{process_name()}" to '
         f'click button "{name}" of (first window whose subrole is "AXDialog")')


def dismiss_dialog():
    """關掉最上層的對話框而不確認任何事（DISMISS_BUTTONS 的順序）。
    -> 按下的按鈕；沒有對話框或沒有這些按鈕（例如 Keep / Discard）-> None，留給使用者決定。"""
    d = dialog()
    if d is None:
        return None
    for name in DISMISS_BUTTONS:
        if name in d['buttons']:
            press_button(name)
            return name
    return None


def press_escape():
    activate(cubase_bundle_id())
    _osa('tell application "System Events" to key code 53')


def frontmost():
    """最前面 app 的 bundle id（process 名稱不一定等於 app 名稱，用 bundle id 才切得回去）。"""
    return _osa('tell application "System Events" to get bundle identifier of first '
                'application process whose frontmost is true')


def activate(bundle_id):
    _osa(f'tell application id "{bundle_id}" to activate')


def cubase_bundle_id():
    return _osa(f'tell application "System Events" to get bundle identifier of process "{process_name()}"')


@contextlib.contextmanager
def cubase_in_front(settle=0.5):
    """把 Cubase 帶到最前面（開視窗類的 key command 才有作用；Cubase 在背景時也不重繪畫面），
    結束後切回原本的 app。"""
    front = frontmost()
    activate(cubase_bundle_id())
    time.sleep(settle)
    try:
        yield
    finally:
        activate(front)
