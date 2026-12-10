"""Control Room 每個值、每個參數都寫一次再還原，記錄寫得進去（changed）、讀到但寫不動（readonly）、空的（empty）。

  verify/sweep_control_room.py

- controlRoom.* named values（main、phones、cue、全域值）：set 一個不同的值 → 讀回 → set 回原值。
- monitor / talkback / 外部輸入 channel 沒有 named value，用 find_objects 找物件 ID，
  逐一改 DirectAccess 參數（含子物件 Inserts、Input Filter）再還原。
- 不跑：reset 類（動作不是開關，觸發後無法還原）；Input Filter 的 Active（Cubase 依濾波器開關自己算，寫不回去）。
- 有些參數一寫就跳 modal 對話框（Open Patcher、Channel Configuration、freeze…），Cubase 在對話框關掉前不回應：
  每次寫入時背景盯著視窗，跳出就取消（Esc / Cancel，使用者同意的範圍），該參數記成 dialog。
- 來源 / 監聽目標選擇是 radio：選 A 會取消 B，把 A 設回 Off 不會選回 B，所以最後把原本選中的重新選一次。
"""
import re
import sys
import pathlib
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import client as cb  # noqa: E402
import sweep_commands  # noqa: E402

SKIP_PARAM = re.compile(r'^reset', re.I)
CR_OBJECTS = r'^(talkback|ext\. \d+|monitor \d+)$'


def twice(fn, *args, **kw):
    """偶發單次逾時（README 已知限制）時重送一次；這裡的寫入都是設絕對值，重送不會重複改動。"""
    try:
        return fn(*args, **kw)
    except cb.CubaseError:
        return fn(*args, **kw)


def guarded(fn, *args, **kw):
    """呼叫期間跳出的對話框一律取消 -> (結果, 有沒有跳對話框)。對話框開著時 Cubase 不回應，取消後請求才回來。"""
    done, seen = threading.Event(), {}

    def watch():
        while not done.wait(0.5):
            if any(role == 'AXDialog' for _, role in sweep_commands.windows()):
                sweep_commands.close_dialogs(seen)

    threading.Thread(target=watch, daemon=True).start()
    try:
        return twice(fn, *args, **kw), bool(seen)
    finally:
        done.set()
        time.sleep(0.6)


def other(v):
    """跟 v 不同、仍在 0~1 內的值：開關翻轉，連續值移 0.1。"""
    return 1 - round(v) if v in (0, 1) else (v - 0.1 if v >= 0.1 else v + 0.1)


def named_values(counts):
    values = cb.call('values', prefix='controlRoom.')
    for name, before in values.items():
        if not before['title']:
            counts['empty'] += 1
            continue
        after = twice(cb.set_value, name, other(before['value']))
        restored = twice(cb.set_value, name, before['value'])
        kind = 'changed' if after['display'] != before['display'] else 'readonly'
        counts[kind] += 1
        ok = restored['display'] == before['display']
        print(f'{kind:8} {name} [{before["title"]}] {before["display"]} -> {after["display"]} -> {restored["display"]}'
              + ('' if ok else '  NOT RESTORED'), flush=True)
        counts['not_restored'] += not ok
    for name, before in values.items():
        if before['title'] and before['value'] == 1 and cb.call('get', name=name)['value'] != 1:
            twice(cb.set_value, name, 1)
            print(f'reselect {name}', flush=True)


def object_params(obj_id, label, counts):
    for p in cb.call('params', base='mixconsole', id=obj_id):
        if SKIP_PARAM.match(p['title']) or (label.endswith('/Input Filter') and p['title'] == 'Active'):
            counts['skipped'] += 1
            continue
        after, dialog = guarded(cb.call, 'setParam', base='mixconsole', id=obj_id, tag=p['tag'], value=other(p['value']))
        restored, dialog2 = guarded(cb.call, 'setParam', base='mixconsole', id=obj_id, tag=p['tag'], value=p['value'])
        kind = 'dialog' if dialog or dialog2 else 'changed' if after['display'] != p['display'] else 'readonly'
        counts[kind] += 1
        ok = restored['display'] == p['display']
        print(f'{kind:8} {label} / {p["title"]}: {p["display"]} -> {after["display"]} -> {restored["display"]}'
              + ('' if ok else '  NOT RESTORED'), flush=True)
        counts['not_restored'] += not ok
    for child in cb.call('tree', base='mixconsole', id=obj_id, depth=1)['children']:
        if child['params']:
            object_params(child['id'], f'{label}/{child["title"]}', counts)


def main():
    counts = {'changed': 0, 'readonly': 0, 'dialog': 0, 'empty': 0, 'skipped': 0, 'not_restored': 0}
    named_values(counts)
    for o in cb.find_objects(CR_OBJECTS):
        object_params(o['id'], f'#{o["id"]} {o["title"]}', counts)
    print('done', counts)


if __name__ == '__main__':
    main()
