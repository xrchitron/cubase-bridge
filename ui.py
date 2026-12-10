"""讀 Cubase 的視窗清單、關掉對話框（macOS 輔助使用功能，透過 osascript）。

MIDI Remote API 看不到 Cubase 的視窗；匯出、刪除 plugin 等操作可能跳 modal 對話框，
對話框開著時 Cubase 不回應 bridge，所以需要從外面看、從外面關。
開視窗類的 key command（例如 File/Export Audio Mixdown）只在 Cubase 是最前面的 app 時有作用。
"""
import subprocess

WINDOWS_SCRIPT = '''
set out to ""
tell application "System Events" to tell process "Cubase 16"
    repeat with w in windows
        set out to out & (name of w as text) & tab & (subrole of w as text) & linefeed
    end repeat
end tell
return out'''

DIALOG_TEXT_SCRIPT = '''
tell application "System Events" to tell process "Cubase 16"
    set d to first window whose subrole is "AXDialog"
    set out to ""
    repeat with t in (value of every static text of d)
        set out to out & (t as text) & " "
    end repeat
    return out
end tell'''


def windows():
    """-> [(title, subrole)]，對話框的 subrole 是 AXDialog。"""
    out = subprocess.run(['osascript', '-e', WINDOWS_SCRIPT], capture_output=True, text=True).stdout
    return [tuple(line.split('\t')) for line in out.splitlines() if line]


def dialog_open():
    return any(role == 'AXDialog' for _, role in windows())


def dialog_text():
    return subprocess.run(['osascript', '-e', DIALOG_TEXT_SCRIPT], capture_output=True, text=True).stdout.strip()


def press_escape():
    subprocess.run(['osascript', '-e', 'tell application "Cubase 16" to activate',
                    '-e', 'tell application "System Events" to key code 53'], capture_output=True)


def frontmost():
    """最前面 app 的 bundle id（process 名稱不一定等於 app 名稱，用 bundle id 才切得回去）。"""
    return subprocess.run(['osascript', '-e', 'tell application "System Events" to get bundle identifier of first '
                           'application process whose frontmost is true'], capture_output=True, text=True).stdout.strip()


def activate(bundle_id):
    subprocess.run(['osascript', '-e', f'tell application id "{bundle_id}" to activate'], capture_output=True)


def cubase_bundle_id():
    return subprocess.run(['osascript', '-e', 'tell application "System Events" to get bundle identifier of '
                           'process "Cubase 16"'], capture_output=True, text=True).stdout.strip()
