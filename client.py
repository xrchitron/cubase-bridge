"""Agent Bridge client：呼叫 bridge daemon，並把「軌道名稱/路徑」解析成 DirectAccess 物件。

物件路徑：以 "/" 分段，每段比對子物件的 title 或 type（不分大小寫）。
  "Lead Vox"                         軌道（mixer channel）
  "Lead Vox/Inserts/1/Compressor"    第 1 個 insert slot 裡的 plugin
  "Lead Vox/Strip/*/EQ"              channel strip 的 EQ 模組（"*" = 任一子物件）
  "Lead Vox/InputFilter"             pre-filter（low/high cut）
  "@selected/..." "@transport/..." "@mixconsole/..." "@controlRoomMain/..."  從指定 base 的根物件開始
  "#2045/..."                       從物件 ID 開始（ID 用 find_objects 找；Control Room 的 monitor/talkback/外部輸入只能這樣到）
"""
import json
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
URL = 'http://127.0.0.1:7788/'
BASES = ('mixconsole', 'selected', 'transport', 'controlRoomMain')


class CubaseError(Exception):
    pass


def _http(method=None, params=None):
    if method is None:
        return json.load(urllib.request.urlopen(URL, timeout=15))
    data = json.dumps({'method': method, 'params': params or {}}).encode()
    req = urllib.request.Request(URL, data, {'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=15))


def ensure_bridge():
    """bridge daemon 沒在跑就在背景起一個，等它開好 HTTP。"""
    try:
        _http()
        return
    except urllib.error.URLError:
        pass
    log = open(HERE / 'bridge.log', 'a')
    subprocess.Popen([sys.executable, str(HERE / 'bridge.py')], stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    deadline = time.time() + 5
    while time.time() < deadline:
        time.sleep(0.2)
        try:
            _http()
            return
        except urllib.error.URLError:
            continue
    raise CubaseError(f'bridge daemon did not start; see {HERE / "bridge.log"}')


def call(method, **params):
    ensure_bridge()
    res = _http(method, params)
    if 'error' in res:
        raise CubaseError(f'{method}: {res["error"]}')
    return res['result']


def events():
    ensure_bridge()
    return _http()


# ---------- 具名 host 值 ----------
# 透過 surface 綁定設的值，Cubase 在下一輪處理才套用（實測 set 當下讀回的 display 是舊的），
# 所以設完等一輪再讀回。DirectAccess 的 setParam 是同步的，不需要等。
HOST_CYCLE = 0.2


def set_value(name, value):
    call('set', name=name, value=value)
    time.sleep(HOST_CYCLE)
    return call('get', name=name)


def step_value(name, steps):
    call('step', name=name, steps=steps)
    time.sleep(HOST_CYCLE)
    return call('get', name=name)


# ---------- key commands ----------

def find_commands(query):
    needle = query.lower()
    return [{'category': c, 'name': n} for c, n in json.loads((HERE / 'commands.json').read_text())
            if needle in f'{c}/{n}'.lower()]


# ---------- 物件路徑 ----------

def channels():
    return call('channels')


def find_channel(name):
    chans = channels()
    for ch in chans:
        if ch['title'].lower() == name.lower():
            return ch
    raise CubaseError(f'no track "{name}"; tracks: {", ".join(c["title"] for c in chans)}')


def children(base, obj_id):
    return call('tree', base=base, id=obj_id, depth=1)['children']


def resolve(path):
    """路徑 -> (base, object id)。"""
    parts = [p for p in path.split('/') if p]
    if not parts:
        raise CubaseError('empty path')
    if parts[0].startswith('#'):
        base, obj_id = 'mixconsole', int(parts[0][1:])
    elif parts[0].startswith('@'):
        base = parts[0][1:]
        if base not in BASES:
            raise CubaseError(f'unknown base "{base}"; bases: {", ".join(BASES)}')
        obj_id = call('tree', base=base, depth=0)['id']
    else:
        base = 'mixconsole'
        obj_id = find_channel(parts[0])['id']
    found = _walk(base, obj_id, parts[1:])
    if found is None:
        raise CubaseError(f'{path!r} not found; inspect the parent to see its children')
    return base, found


def _walk(base, obj_id, segs):
    """依序比對路徑段；"*" 代表任一子物件（例如 "Strip/*/EQ"，strip 模組順序可由使用者調整）。"""
    if not segs:
        return obj_id
    seg, rest = segs[0], segs[1:]
    for k in children(base, obj_id):
        if seg == '*' or seg.lower() in (k['title'].lower(), k['type'].lower()):
            found = _walk(base, k['id'], rest)
            if found is not None:
                return found
    return None


def find_objects(pattern):
    """依標題（regex，不分大小寫）找 DirectAccess 物件 -> [{id, title, type, params}]。"""
    return call('findObjects', base='mixconsole', pattern=pattern)


def inspect(path, depth=1):
    base, obj_id = resolve(path)
    obj = call('tree', base=base, id=obj_id, depth=depth)
    obj['parameters'] = call('params', base=base, id=obj_id)
    return obj


def find_param(base, obj_id, param):
    params = call('params', base=base, id=obj_id)
    for p in params:
        if p['tag'] == param or p['title'].lower() == str(param).lower():
            return p
    raise CubaseError(f'no parameter "{param}"; parameters: {", ".join(p["title"] for p in params)}')


def set_param(path, param, value):
    """value 是字串 -> 顯示值（"-6"、"3000"、"On"）；數字 -> process value 0~1（開關、列舉要用這個）。"""
    base, obj_id = resolve(path)
    tag = find_param(base, obj_id, param)['tag']
    if isinstance(value, str):
        return call('setParam', base=base, id=obj_id, tag=tag, display=value)
    return call('setParam', base=base, id=obj_id, tag=tag, value=value)


def select_track(name):
    return set_param(name, 'Selected', 1)


# ---------- plugin ----------

def insert_slot_path(track, slot):
    return f'{track}/Inserts/{slot}'


def plugins(slot_path, query=''):
    base, slot_id = resolve(slot_path)
    return call('plugins', base=base, slot=slot_id, q=query)


def load_plugin(slot_path, plugin):
    """plugin 可以是名稱（完全相同優先，否則唯一的部分符合）或 uid。"""
    base, slot_id = resolve(slot_path)
    found = call('plugins', base=base, slot=slot_id, q='')
    picks = [f for f in found if plugin in (f['uid'], f['name'])] \
        or [f for f in found if f['name'].lower() == plugin.lower()] \
        or [f for f in found if plugin.lower() in f'{f["name"]} {f["vendor"]}'.lower()]
    if len({f['uid'] for f in picks}) != 1:
        raise CubaseError(f'{len(picks)} plugins match "{plugin}": '
                          + ', '.join(f'{f["name"]} ({f["vendor"]})' for f in picks[:20]))
    ok = call('loadPlugin', base=base, slot=slot_id, uid=picks[0]['uid'])['ok']
    if not ok:
        raise CubaseError(f'Cubase refused to load {picks[0]["name"]} into {slot_path}')
    return {'loaded': picks[0]['name'], 'vendor': picks[0]['vendor'], 'slot': slot_path,
            'contents': [k['title'] for k in children(base, slot_id)]}


def clear_slot(slot_path):
    base, slot_id = resolve(slot_path)
    call('clearSlot', base=base, slot=slot_id)
    return {'cleared': slot_path}
