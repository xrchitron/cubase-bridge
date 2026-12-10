"""每條 vocal 軌：input filter low cut + channel EQ + insert Compressor，套 vocal 起手設定。

  vocal_chain.py [--slot N] [軌道名 ...]

沒給軌道名就用名稱比對（vox / vocal / voc / bv / harm / choir；"Lead Guitar" 不算）自動找。
compressor 掛在 insert slot N（預設 1）；slot 已有 Compressor 就沿用（可重跑），有別的 plugin 就停。
參數值：字串 = 顯示值；數字 = process value（0~1，開關與 slope 這類只能用它設）。
"""
import argparse
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import client as cb  # noqa: E402

VOCAL = re.compile(r'vox|vocal|voc\b|\bbv\b|harm|choir', re.I)

LOW_CUT = {'LC-On': 1, 'LC-Freq': '100', 'LC-Slope': 0.25}  # slope 0.25 = 12 dB/Oct
EQ = {
    'EQ 2 On': 1, 'EQ 2 Freq': '300', 'EQ 2 Gain': '-2', 'EQ 2 Q': '1.4',
    'EQ 3 On': 1, 'EQ 3 Freq': '3000', 'EQ 3 Gain': '2', 'EQ 3 Q': '1.0',
}
COMP = {'Threshold': '-18', 'Ratio': '3', 'Attack': '10', 'Release': '100'}


def set_all(path, values):
    return {title: cb.set_param(path, title, v)['display'] for title, v in values.items()}


def apply(track, slot):
    slot_path = cb.insert_slot_path(track, slot)
    base, slot_id = cb.resolve(slot_path)
    occupied = [k['title'] for k in cb.children(base, slot_id)]
    if occupied and occupied[0] != 'Compressor':
        raise SystemExit(f'{track}: insert slot {slot} already has {occupied[0]}; pick another --slot')
    print(f'== {track}')
    print('  low cut:', set_all(f'{track}/InputFilter', LOW_CUT))
    print('  EQ     :', set_all(f'{track}/Strip/*/EQ', EQ))
    if not occupied:
        cb.load_plugin(slot_path, 'Compressor')
    print(f'  slot {slot} :', set_all(f'{slot_path}/Compressor', COMP))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--slot', type=int, default=1)
    ap.add_argument('tracks', nargs='*')
    args = ap.parse_args()
    tracks = args.tracks or [c['title'] for c in cb.channels() if c['type'] == 'AudioChannel' and VOCAL.search(c['title'])]
    if not tracks:
        raise SystemExit('no vocal tracks found')
    print('vocal tracks:', tracks)
    for t in tracks:
        apply(t, args.slot)


if __name__ == '__main__':
    main()
