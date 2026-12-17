"""逐一觸發 bridge 綁定的 key command，記錄每個指令有沒有可觀察的效果。

  verify/sweep_commands.py [--start N]    # 中途停下時從第 N 個接著跑
  verify/sweep_commands.py --skipped      # 改跑平常跳過的寫檔類（Restart Application 除外），會留下測試檔
  verify/sweep_commands.py --visual       # 另外比對專案視窗前後的截圖（要「螢幕錄製」權限）
  verify/sweep_commands.py --count N      # 只跑 N 個（抽樣）

只能在丟棄用的專案跑：指令會改軌道、事件、視窗與設定（刪除與關專案類已不綁定）。
每個指令：觸發 → 比對前後狀態（transport、位置、tempo、選取軌道、軌道清單、Cubase 視窗）→ 記錄。
- 跳出對話框（AXDialog）就記下標題，對 Cubase 送 Esc 關掉；Esc 無效再按對話框的 Cancel / No / OK（使用者同意的範圍）。
- 開關類指令（Preferences、Toggle、Show/Hide、On/Off、Open/Close…）觸發第二次還原。
- 會寫檔或改全域設定的指令不跑（SKIP）。
- --visual：MIDI Remote 看不到的變化（編輯器內容、選取、縮放、顯示切換）用專案視窗的截圖比對，
  變動像素比例記在 visual。Cubase 在背景時不重繪，所以全程把 Cubase 留在最前面。
結果寫到 verify/results/commands-<時間>.jsonl，最後印統計。
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import client as cb  # noqa: E402
import ui  # noqa: E402
from ui import windows, press_escape, dismiss_dialog  # noqa: E402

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


# ---------- 畫面比對（--visual）----------

# 標題是 "Cubase <版本> Project - <專案>" 的視窗；沒有螢幕錄製權限時讀不到標題，也就找不到
PROJECT_WINDOW_JS = '''
ObjC.import('CoreGraphics');
const ws = ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly, 0));
let id = 0;
for (let i = 0; i < ws.count; i++) {
  const w = ws.objectAtIndex(i);
  if (/^Cubase .*Project/.test(ObjC.unwrap(w.objectForKey('kCGWindowName')) || '')) id = ObjC.unwrap(w.objectForKey('kCGWindowNumber'));
}
id;'''
# 變動像素比例超過這個才算畫面有變。Cubase 16 實測：閒置雜訊 0~0.0015%，最小的真效果（Stop 把游標拉回）0.07%
VISUAL_THRESHOLD = 0.0001


def capture(path):
    wid = subprocess.run(['osascript', '-l', 'JavaScript', '-e', PROJECT_WINDOW_JS],
                         capture_output=True, text=True).stdout.strip()
    if wid in ('', '0'):
        raise SystemExit('Cubase project window not on screen, or no Screen Recording permission for this terminal '
                         '(System Settings → Privacy & Security → Screen Recording)')
    r = subprocess.run(['screencapture', '-x', '-o', '-l', wid, '-t', 'bmp', str(path)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'screencapture failed: {r.stderr.strip()}')
    return read_bmp(path)


def read_bmp(path):
    """未壓縮 BMP -> (高, 寬, 每像素位元組) uint8 陣列（列的上下順序不影響比對）。"""
    b = np.fromfile(path, np.uint8)
    offset, width, height, bpp = (int.from_bytes(b[o:o + n].tobytes(), 'little', signed=True)
                                  for o, n in ((10, 4), (18, 4), (22, 4), (28, 2)))
    height, depth = abs(height), bpp // 8
    row = (width * depth + 3) // 4 * 4
    return b[offset:offset + row * height].reshape(height, row)[:, :width * depth].reshape(height, width, depth)


def visual_change(a, b):
    """兩張截圖之間變動像素的比例（任一色版差超過 16 算變動）；尺寸不同 = 1。"""
    if a.shape != b.shape:
        return 1.0
    return float((np.abs(a.astype(np.int16) - b).max(axis=2) > 16).mean())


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
            dismiss_dialog()  # Esc 關不掉的提示（例如只有 OK 的訊息框）：Cancel > No > OK，使用者同意的範圍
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
    ap.add_argument('--visual', action='store_true')
    ap.add_argument('--count', type=int)
    args = ap.parse_args()

    cmds = json.loads((HERE.parent / 'commands.json').read_text())
    if args.skipped:
        todo = [(c, n) for c, n in cmds if skipped(c, n) and (c, n) not in NEVER][args.start:]
    else:
        todo = [(c, n) for c, n in cmds if not skipped(c, n)][args.start:]
    todo = todo[:args.count]
    out_dir = HERE / 'results'
    out_dir.mkdir(exist_ok=True)
    prefix = 'skipped' if args.skipped else 'commands'
    out = open(out_dir / f'{prefix}-{time.strftime("%Y%m%d-%H%M%S")}.jsonl', 'w')
    print(f'{len(cmds)} bound, {len(cmds) - len([1 for c, n in cmds if not skipped(c, n)])} skipped, running {len(todo)}', flush=True)
    shots = pathlib.Path(tempfile.mkdtemp())
    # 對話框與視窗只在 Cubase 所在的桌面看得到，開視窗類的 key command 也只在它在最前面時有作用
    ui.activate(ui.cubase_bundle_id())
    time.sleep(1)
    if args.visual:
        noise = visual_change(capture(shots / 'a.bmp'), capture(shots / 'b.bmp'))
        print(f'visual noise between two idle captures: {noise:.4%} (threshold {VISUAL_THRESHOLD:.2%})', flush=True)

    counts = {'effect': 0, 'dialog': 0, 'none': 0, 'error': 0}
    errors_in_row = 0
    for i, (cat, name) in enumerate(todo):
        rec = {'i': args.start + i, 'category': cat, 'name': name}
        try:
            before = snapshot()
            shot = capture(shots / 'before.bmp') if args.visual else None
            rec['ack'] = cb.call('command', category=cat, name=name)['fired']
            time.sleep(WAIT)
            closed = close_dialogs(rec)
            after = snapshot()
            rec['changed'] = diff(before, after)
            if args.visual:
                rec['visual'] = round(visual_change(shot, capture(shots / 'after.bmp')), 6)
            if not closed:
                rec['stuck_dialog'] = True
            if (cat == 'Preferences' or TOGGLE.search(name)) and not rec.get('dialogs'):
                cb.call('command', category=cat, name=name)
                time.sleep(WAIT)
                close_dialogs(rec)
                rec['restored'] = diff(before, snapshot()) == {}
            stop_transport()
            kind = 'dialog' if rec.get('dialogs') else \
                'effect' if rec['changed'] or rec.get('visual', 0) > VISUAL_THRESHOLD else 'none'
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
