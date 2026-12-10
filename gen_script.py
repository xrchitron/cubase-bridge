"""從 template.js 與 Cubase 的 Key Commands.xml 產生 MIDI Remote script，裝到 Local 資料夾。"""
import json
import re
import pathlib
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).parent
KEY_COMMANDS = pathlib.Path.home() / 'Library/Preferences/Cubase 16/Key Commands.xml'
TARGET = pathlib.Path.home() / 'Documents/Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/agent/bridge/agent_bridge.js'


# 使用者決定不支援刪除資料與關閉專案：這些指令不綁定，agent 也就觸發不到。
# 開/關視窗（Open/Close Editor、Close All Plug-in Windows）與 Preferences 開關不算刪除，保留。
DESTRUCTIVE = re.compile(r'\b(delete|erase|remove)\b', re.I)
CLOSE_PROJECT = {('File', 'Close'), ('File', 'Quit'), ('File', 'Revert'), ('Media', 'Revert')}
KEEP = {('Tool', 'Delete Tool')}  # 只是切換到刪除工具


def excluded(category, name):
    if (category, name) in KEEP or category == 'Preferences':
        return False
    return (category, name) in CLOSE_PROJECT or bool(DESTRUCTIVE.search(name))


def load_commands():
    root = ET.parse(KEY_COMMANDS).getroot()
    out = []
    for cat in root.find("list[@name='Categories']"):
        cat_name = cat.find("string[@name='Name']").get('value')
        for cmd in cat.find("list[@name='Commands']"):
            name = cmd.find("string[@name='Name']").get('value')
            if not excluded(cat_name, name):
                out.append([cat_name, name])
    return out


def main():
    commands = load_commands()
    (HERE / 'commands.json').write_text(json.dumps(commands, ensure_ascii=False, indent=0))
    js = (HERE / 'template.js').read_text().replace('__COMMANDS__', json.dumps(commands, ensure_ascii=True))
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(js)
    print(f'{len(commands)} commands -> {TARGET}')


if __name__ == '__main__':
    main()
