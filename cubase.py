"""Agent Bridge CLI（MCP server 之外的手動入口）。

  cubase.py rpc <method> [key=value ...]   直接呼叫 script RPC；value 能 parse 成 JSON 就當 JSON（display= 一律字串）
  cubase.py cmd <Category> <Command>       觸發 key command
  cubase.py find <文字>                    搜尋 key command
  cubase.py tracks                         列出軌道
  cubase.py inspect <路徑> [depth]          看物件的子物件與參數，例如 inspect "Lead Vox/Inserts/1"
  cubase.py set <路徑> <參數> <顯示值>       用顯示值設參數，例如 set Bass Volume -6
  cubase.py setv <路徑> <參數> <0~1>         用 process value 設參數（開關、列舉），例如 setv "Bass/InputFilter" LC-On 1
  cubase.py load <slot 路徑> <plugin>       載入 plugin，例如 load "Bass/Inserts/2" Frequency
  cubase.py clear <slot 路徑>               清空 slot
  cubase.py events                         最近的事件推播
"""
import json
import sys

import client as cb


def parse_kv(args):
    params = {}
    for a in args:
        k, v = a.split('=', 1)
        if k == 'display':  # 顯示值一律是字串，"-24" 也不能變成數字
            params[k] = v
            continue
        try:
            params[k] = json.loads(v)
        except json.JSONDecodeError:
            params[k] = v
    return params


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    op, rest = argv[0], argv[1:]
    try:
        if op == 'rpc':
            res = cb.call(rest[0], **parse_kv(rest[1:]))
        elif op == 'cmd':
            res = cb.call('command', category=rest[0], name=rest[1])
        elif op == 'find':
            res = cb.find_commands(' '.join(rest))
        elif op == 'tracks':
            res = cb.channels()
        elif op == 'inspect':
            res = cb.inspect(rest[0], int(rest[1]) if len(rest) > 1 else 1)
        elif op == 'set':
            res = cb.set_param(rest[0], rest[1], rest[2])
        elif op == 'setv':
            res = cb.set_param(rest[0], rest[1], float(rest[2]))
        elif op == 'load':
            res = cb.load_plugin(rest[0], rest[1])
        elif op == 'clear':
            res = cb.clear_slot(rest[0])
        elif op == 'events':
            res = cb.events()
        else:
            print(__doc__)
            return 1
    except cb.CubaseError as e:
        print(f'error: {e}', file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
