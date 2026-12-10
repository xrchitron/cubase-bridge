"""從 template.js 與 Cubase 的 Key Commands.xml 產生 MIDI Remote script，裝到 Local 資料夾。"""
import json
import pathlib
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).parent
KEY_COMMANDS = pathlib.Path.home() / 'Library/Preferences/Cubase 16/Key Commands.xml'
TARGET = pathlib.Path.home() / 'Documents/Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/agent/bridge/agent_bridge.js'


def load_commands():
    root = ET.parse(KEY_COMMANDS).getroot()
    out = []
    for cat in root.find("list[@name='Categories']"):
        cat_name = cat.find("string[@name='Name']").get('value')
        cmds = cat.find("list[@name='Commands']")
        for cmd in cmds if cmds is not None else []:
            out.append([cat_name, cmd.find("string[@name='Name']").get('value')])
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
