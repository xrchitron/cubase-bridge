"""Bridge daemon：建立虛擬 MIDI port，把本機 HTTP 請求轉成 sysex JSON-RPC 送進 Cubase 的 Agent Bridge script。

  python bridge.py        前景執行（client.ensure_bridge() 會在背景自動起它）

HTTP（127.0.0.1:7788）：
  POST /   {"method": ..., "params": {...}}  -> Cubase 的回覆 {"id", "result" | "error"}
  GET  /   最近的事件推播
"""
import collections
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import rtmidi

ADDR = ('127.0.0.1', 7788)
PORT_TO_CUBASE = 'Agent To Cubase'
PORT_FROM_CUBASE = 'Cubase To Agent'
KIND_REQUEST, KIND_REPLY, KIND_EVENT = 1, 2, 3
CHUNK = 256
TIMEOUT = 10.0


class Bridge:
    def __init__(self):
        self.out = rtmidi.MidiOut()
        self.out.open_virtual_port(PORT_TO_CUBASE)
        self.inp = rtmidi.MidiIn()
        self.inp.ignore_types(sysex=False, timing=True, active_sense=True)
        self.inp.open_virtual_port(PORT_FROM_CUBASE)
        self.inp.set_callback(self._on_midi)
        self.buf = {KIND_REPLY: '', KIND_EVENT: ''}
        self.waiting = {}  # id -> [Event, reply]
        self.events = collections.deque(maxlen=200)
        self.next_id = 0
        self.lock = threading.Lock()

    def _on_midi(self, packet, _):
        msg = packet[0]
        if len(msg) < 5 or msg[0] != 0xF0 or msg[1] != 0x7D or msg[2] not in self.buf:
            return
        kind = msg[2]
        self.buf[kind] += bytes(msg[4:-1]).decode('ascii')
        if msg[3] != 1:
            return
        obj = json.loads(self.buf[kind])
        self.buf[kind] = ''
        if kind == KIND_EVENT:
            self.events.append(obj)
            return
        slot = self.waiting.get(obj['id'])
        if slot:
            slot[1] = obj
            slot[0].set()

    def call(self, method, params):
        # 一次只送一個請求：Cubase 端逐一處理，回覆分段不會交錯
        with self.lock:
            self.next_id += 1
            rid = self.next_id
            slot = self.waiting[rid] = [threading.Event(), None]
            text = json.dumps({'id': rid, 'method': method, 'params': params}, ensure_ascii=True)
            for i in range(0, len(text), CHUNK):
                part = text[i:i + CHUNK]
                last = 1 if i + CHUNK >= len(text) else 0
                self.out.send_message([0xF0, 0x7D, KIND_REQUEST, last, *part.encode('ascii'), 0xF7])
            try:
                if not slot[0].wait(TIMEOUT):
                    return {'id': rid, 'error': 'timeout: Cubase did not answer. Is a project open and the '
                                                 'Agent Bridge MIDI Remote script loaded?'}
                return slot[1]
            finally:
                del self.waiting[rid]


def main():
    bridge = Bridge()

    class Handler(BaseHTTPRequestHandler):
        def _json(self, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            self._json(bridge.call(req['method'], req.get('params', {})))

        def do_GET(self):
            self._json(list(bridge.events))

        def log_message(self, *a):
            pass

    print(f'bridge up: ports "{PORT_TO_CUBASE}" / "{PORT_FROM_CUBASE}", http://{ADDR[0]}:{ADDR[1]}', flush=True)
    ThreadingHTTPServer(ADDR, Handler).serve_forever()


if __name__ == '__main__':
    main()
