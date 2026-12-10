"""逐一觸發 bridge 綁定的 key command，記錄每個指令有沒有可觀察的效果。

  verify/sweep_commands.py [--start N]    # 中途停下時從第 N 個接著跑
  verify/sweep_commands.py --skipped      # 改跑平常跳過的寫檔類（Restart Application 除外），會留下測試檔

只能在丟棄用的專案跑：指令會改軌道、事件、視窗與設定（刪除與關專案類已不綁定）。
每個指令：觸發 → 比對前後狀態（transport、位置、tempo、選取軌道、軌道清單、Cubase 視窗）→ 記錄。
- 跳出對話框（AXDialog）就記下標題，對 Cubase 送 Esc 關掉；Esc 無效再按對話框的 Cancel / No / OK（使用者同意的範圍）。
- 開關類指令（Preferences、Toggle、Show/Hide、On/Off、Open/Close…）觸發第二次還原。
- 會寫檔或改全域設定的指令不跑（SKIP）。
結果寫到 verify/results/commands-<時間>.jsonl，最後印統計。
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import client as cb  # noqa: E402

WAIT = 0.3

# 會寫檔、切換/關閉專案、改全域設定、開瀏覽器的指令：不在測試裡觸發
SKIP_CATEGORIES = {'Export', 'Audio Export', 'Render in Place', 'Help', 'Hub', 'VST Connect SE'}
SKIP = {
    ('File', n) for n in ['New', 'Open', 'Save', 'Save New Version', 'Save As', 'Back up Project', 'Restart Application',
                          'Write MIDI File to Project Folder', 'Save as Template', 'Print', 'Save Pool',
                          'Replace Audio in Video File', 'Perform Export Selected Events']
} | {('Workspaces', 'New'), ('Workspaces', 'Organize'), ('Workspaces', 'Update Workspace'),
     ('Edit', 'Save as Default'), ('Macro', 'Export Audio Mixdown Whole Song')}
SKIP_NAME = re.compile(r'\b(export|freeze|bounce)\b', re.I)
TOGGLE = re.compile(r'toggle|show/hide|on/off|open/close|activate|enable|lock|/', re.I)


NEVER = {('File', 'Restart Application')}  # 會重啟 Cubase，使用者決定不跑


def skipped(cat, name):
    return cat in SKIP_CATEGORIES or (cat, name) in SKIP or (cat != 'Preferences' and bool(SKIP_NAME.search(name)))


WINDOWS_SCRIPT = '''
set out to ""
tell application "System Events" to tell process "Cubase 16"
    repeat with w in windows
        set out to out & (name of w as text) & tab & (subrole of w as text) & linefeed
    end repeat
end tell
return out'''


def windows():
    out = subprocess.run(['osascript', '-e', WINDOWS_SCRIPT], capture_output=True, text=True).stdout
    return [tuple(line.split('\t')) for line in out.splitlines() if line]


def press_escape():
    subprocess.run(['osascript', '-e', 'tell application "Cubase 16" to activate',
                    '-e', 'tell application "System Events" to key code 53'], capture_output=True)


# Esc 關不掉的提示（例如只有 OK 的訊息框）：用輔助使用功能按對話框裡的按鈕。
# 使用者同意：有 Cancel 按 Cancel，Yes/No 對話框按 No，都沒有才按 OK，不按其他按鈕。
PRESS_BUTTON_SCRIPT = '''
tell application "System Events" to tell process "Cubase 16"
    set d to first window whose subrole is "AXDialog"
    set names to name of every button of d
    if names contains "Cancel" then
        click button "Cancel" of d
    else if names contains "No" then
        click button "No" of d
    else if names contains "OK" then
        click button "OK" of d
    end if
end tell'''


def press_dialog_button():
    subprocess.run(['osascript', '-e', PRESS_BUTTON_SCRIPT], capture_output=True)


def snapshot():
    st = cb.call('status')
    return {
        'transport': st['transport'],
        'position': st['time']['primary']['position']['time'],
        'tempo': st['tempo'],
        'track': st['track'],
        'channels': sorted(c['title'] for c in cb.channels()),
        'windows': sorted(n for n, _ in windows()),
    }


def diff(a, b):
    return {k: [a[k], b[k]] for k in a if a[k] != b[k]}


def close_dialogs(rec):
    # 對話框上可能還疊著彈出選單，每次 Esc 只關最上層
    for attempt in range(8):
        dialogs = [n for n, role in windows() if role == 'AXDialog']
        if not dialogs:
            return True
        rec.setdefault('dialogs', []).extend(d for d in dialogs if d not in rec.get('dialogs', []))
        if attempt < 6:
            press_escape()
        else:
            press_dialog_button()
        time.sleep(0.7)
    return not [n for n, role in windows() if role == 'AXDialog']


def stop_transport():
    st = cb.call('status')['transport']
    if st['start'] == 'On' or st['record'] == 'On':
        cb.set_value('transport.stop', 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', type=int, default=0)
    ap.add_argument('--skipped', action='store_true')
    args = ap.parse_args()

    cmds = json.loads((HERE.parent / 'commands.json').read_text())
    if args.skipped:
        todo = [(c, n) for c, n in cmds if skipped(c, n) and (c, n) not in NEVER][args.start:]
    else:
        todo = [(c, n) for c, n in cmds if not skipped(c, n)][args.start:]
    out_dir = HERE / 'results'
    out_dir.mkdir(exist_ok=True)
    prefix = 'skipped' if args.skipped else 'commands'
    out = open(out_dir / f'{prefix}-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w')
    print(f'{len(cmds)} bound, {len(cmds) - len([1 for c, n in cmds if not skipped(c, n)])} skipped, running {len(todo)}', flush=True)

    counts = {'effect': 0, 'dialog': 0, 'none': 0, 'error': 0}
    errors_in_row = 0
    for i, (cat, name) in enumerate(todo):
        rec = {'i': args.start + i, 'category': cat, 'name': name}
        try:
            before = snapshot()
            rec['ack'] = cb.call('command', category=cat, name=name)['fired']
            time.sleep(WAIT)
            closed = close_dialogs(rec)
            after = snapshot()
            rec['changed'] = diff(before, after)
            if not closed:
                rec['stuck_dialog'] = True
            if (cat == 'Preferences' or TOGGLE.search(name)) and not rec.get('dialogs'):
                cb.call('command', category=cat, name=name)
                time.sleep(WAIT)
                close_dialogs(rec)
                rec['restored'] = diff(before, snapshot()) == {}
            stop_transport()
            kind = 'dialog' if rec.get('dialogs') else 'effect' if rec['changed'] else 'none'
        except cb.CubaseError as e:
            rec['error'] = str(e)
            kind = 'error'
        rec['kind'] = kind
        errors_in_row = errors_in_row + 1 if kind == 'error' else 0
        counts[kind] += 1
        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
        out.flush()
        if rec.get('stuck_dialog'):
            print(f'stuck dialog after {cat}/{name}; stopping', flush=True)
            break
        if errors_in_row == 5:
            print(f'5 errors in a row at {cat}/{name}; Cubase not answering, stopping', flush=True)
            break
        if i % 100 == 0:
            print(f'{i}/{len(todo)} {counts}', flush=True)
    print('done', counts, out.name, flush=True)


if __name__ == '__main__':
    main()
