# Agent Bridge for Cubase

[English](README.md)

讓 AI agent（或任何程式）不靠畫面操作 Cubase Pro。透過 Cubase 的 MIDI Remote API，以 sysex 傳 JSON-RPC；附 MCP server 與 Claude Code skill，agent 可以混音、掛 plugin、控制 transport、觸發 key command、操作 Control Room，也能匯出並分析音訊來「聽」混音。

```
agent ─MCP─> mcp_server.py ─HTTP─> bridge.py ─虛擬 MIDI port─> Cubase「Agent / Bridge」MIDI Remote script
                 (client.py)        127.0.0.1:7788   Agent To Cubase / Cubase To Agent
```

## 需求

- macOS（虛擬 MIDI port 走 CoreMIDI；`ui.py` 用 AppleScript / System Events）。
- Cubase Pro 16（實測 16.0.5）。版本從執行中的 process 與最新的 `~/Library/Preferences/Cubase <N>` 資料夾判斷。
- Python 3.10 以上。
- `listen`、`cubase_dialog` 與驗證腳本需要輔助使用權限：系統設定 → 隱私權與安全性 → 輔助使用，允許終端機或 agent 主程式。沒有權限會直接報錯。
- `verify/sweep_commands.py --visual` 需要終端機的螢幕錄製權限。

## 安裝

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python gen_script.py            # 產生並安裝 MIDI Remote script
```

Cubase 裡：開一個專案 → Studio → MIDI Remote Manager → Reload Scripts（Cubase 16 會開到 Settings → External Devices → MIDI Remote Scripts，reload 是「Details」列右邊的 ↻）。bridge daemon 跑著時，Cubase 會自動偵測到 `Agent / Bridge`；daemon 在 client 第一次呼叫時自動在背景啟動（log 在 `bridge.log`）。

改了 `template.js` 或 Key Commands 之後，重跑 `gen_script.py` 並在 Cubase 手動 Reload Scripts（透過 bridge 觸發 reload 指令無效，Cubase 在最前面也一樣）。有 computer use 的 agent 可以自己 reload，步驟在 skill 裡。

### 搭配 Claude Code

```sh
claude mcp add --scope user cubase -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
ln -s "$PWD/skill/cubase" ~/.claude/skills/cubase
```

MCP server 任何 MCP client 都能用；skill（`skill/cubase/SKILL.md`）教 agent 容易做錯的規則（值的型別、對話框、物件路徑、聽的流程）。agent 也有 computer use 時，skill 只讓它用畫面操作處理 API 碰不到的部分：對話框、專案視窗與編輯器、MIDI 軌、Mapping Assistant、reload script。

## 使用

裝好 MCP server 與 skill 後，直接用一般的話跟 agent 說，例如：

- 「Bass 降 3 dB，人聲軌加 80 Hz 的 high-pass。」
- 「在 drum bus 掛 compressor，4:1，告訴我改了什麼。」
- 「循環第 17～25 小節並開始播放。」
- 「聽一下副歌，跟這首參考曲比，低頻會不會太糊？」

Python：

```python
import client as cb

cb.call('status')                                    # transport、時間、選取軌道
cb.set_param('Bass', 'Volume', '-3')                 # 顯示值（字串）…
cb.set_param('Vocals/InputFilter', 'LC-On', 1)       # …或 process value 0～1（數字）
cb.call('command', category='Transport', name='Start')
```

命令列：`.venv/bin/python cubase.py --help`。

## 檔案

| 檔案 | 用途 |
|---|---|
| `template.js` | MIDI Remote script 原始碼（`__COMMANDS__` 由產生器填入） |
| `gen_script.py` | 從 template 與你的 `Key Commands.xml` 產生 `Local/agent/bridge/agent_bridge.js`，並寫 `commands.json` |
| `bridge.py` | daemon：虛擬 MIDI port + 本機 HTTP |
| `client.py` | Python API：RPC、物件路徑解析、plugin 載入 |
| `mcp_server.py` | MCP server（stdio），25 個 `cubase_*` tools |
| `listen.py` | 匯出整首混音或單軌，分析響度、動態、頻譜、立體聲、多軌頻帶競爭、與參考曲比較（匯出檔在 `listen/`，不進 git） |
| `ui.py` | 讀 Cubase 視窗與對話框、取消對話框、把 Cubase 帶到最前面再切回（osascript） |
| `cubase.py` | CLI，手動測試用 |
| `recipes/` | 批次工作範例（`vocal_chain.py`） |
| `skill/cubase/` | Claude Code skill |
| `verify/` | 逐一觸發所有 key command、寫入所有 Control Room 值再還原的驗證腳本（只在丟棄用的專案跑） |

## MCP tools

`cubase_status`、`cubase_info`、`cubase_transport`、`cubase_locate`、`cubase_set_tempo`、`cubase_find_commands`、`cubase_command`、`cubase_list_values`、`cubase_set_value`、`cubase_step_value`、`cubase_action`、`cubase_tracks`、`cubase_select_track`、`cubase_find_objects`、`cubase_inspect`、`cubase_set_param`、`cubase_list_plugins`、`cubase_load_plugin`、`cubase_clear_slot`、`cubase_direct_access`、`cubase_listen`、`cubase_analyze_audio`、`cubase_events`、`cubase_front`、`cubase_dialog`。

## 涵蓋範圍

- **具名 host 值**（get/set/increment/decrement）：transport；選取軌道的 channel 值、pre-filter、EQ 4 段、sends、cue sends、quick controls、strip 模組、instrument slot、16 個 insert slot；焦點 plugin 視窗（開關 + 16 參數 bank）；focused quick controls；滑鼠下的值；Control Room（main/phones/cue/外部輸入/talkback/monitor 與來源/目標選擇）。
- **自訂 host 值** `custom.1`～`custom.8`：在 Cubase 的 Mapping Assistant 把任何參數指派上去就能讀寫（MIDI 軌參數等其他途徑碰不到的也行；不支援 step）。
- **actions**：上/下一軌、mixer bank 翻頁/位移、焦點 plugin 切換與參數 bank 翻頁。
- **key commands**：`Key Commands.xml` 裡除了刪除資料與關閉/還原專案類以外的全部（Cubase 16：綁定 2018 個，排除 75 個；規則在 `gen_script.py` 的 `excluded()`）。
- **時間**：primary/secondary 游標與 cycle locator、tempo。
- **DirectAccess**：mixconsole / selected / transport 物件樹、所有參數（預設值、單位、automatable、edit lock）、plugin 清單/載入/清除、用全域 ID 存取任意物件（`#<id>` 路徑、`find_objects`），以及任意 DirectAccess 函式。
- **app 資訊**：版本、slot 數、Control Room channel 數。
- **聽**（bridge 自己加的，不是 MIDI Remote API）：選 channel（Stereo Out = 整首）→ `File/Export Audio Mixdown` → `Audio Export/Sync Channel Selection with Mixer` → `Audio Export/Perform Audio Export`，匯出 cycle 範圍，再用 numpy/scipy/pyloudnorm 分析。格式、檔名、資料夾沿用匯出視窗上次的設定；找檔案時掃 `CUBASE_EXPORT_ROOTS`（預設 `~/Documents:~/Music:~/Desktop`）底下剛寫出的音檔。

未涵蓋：mapping page / sub page 的切換。這是給實體控制器切換多層配置用的；bridge 只有一個 page。

## 已知限制

- 會開對話框的 key command（Add Track、Export…）會留下 modal 對話框。`cubase_dialog` 讀得到內容、也能取消；要填內容得靠使用者或有 computer use 的 agent。
- MIDI 軌沒有 mixer channel，不在軌道清單裡。
- Cubase 16 的 mixconsole `getChildObjectID` 會漏 channel、重複最後一個；軌道清單因此改走 64 channel 的 mixer bank zone。
- 開關與列舉參數只吃 process value（0～1），顯示文字無效。
- 開視窗類的 key command（例如 `File/Export Audio Mixdown`）只在 Cubase 是最前面的 app 時有作用；`cubase_command(..., front=True)` 與 `listen` 會把 Cubase 帶到前面，結束後切回原本的 app。
- Cubase 在背景時不重繪：送過去的點擊會生效，但截圖要等它到最前面（`cubase_front`）才是新的。它的介面除了視窗按鈕沒有輔助使用元件，畫面操作只能按座標點。
- 在 Mapping Assistant 刪掉 mapping 不會通知 script，`custom.N` 會一直顯示舊標題直到 Reload Scripts（值已經沒有連著）。
- 匯出目標檔名已存在時 Cubase 會跳對話框；`listen` 會取消並報錯，所以每次匯出完都把檔案搬到 `listen/`。移除改過參數的 plugin 時 Cubase 可能問 Keep / Discard。
- 透過具名值與 key command 設的值，Cubase 下一輪才套用；`client.set_value` 與 MCP tool 會等一輪（0.2 s）再讀回。DirectAccess `setParam` 是同步的。
- 偶發單次請求逾時（Cubase 忙碌時），重送即成功；逾時的請求可能已經生效，非冪等操作重送前先讀狀態。
- Control Room 的值要在 Studio → Audio Connections 啟用 Control Room 才有內容，各 channel 的值也要 Cubase 建立了該 channel 物件後才有。剛啟用時 main channel 不存在（DirectAccess base ID = -1），開過 Control Room 視窗或觸發過 Control Room 指令後就有，script 不用 reload；phones/cue 要先在 Audio Connections → Control Room 加 channel，加完 reload。Cubase 16 的 `get…ChannelByIndex` 對 monitor、talkback、外部輸入 channel 回不到物件，但物件在 DirectAccess 裡（物件 ID 是全域的，任何 base 都能讀寫）：用 `cubase_find_objects("talkback|ext\\.|monitor")` 找 ID，再用 `#<id>` 路徑操作，例如 `#2045`（Talkback：Volume、Mute、click 等 40 個參數）、`#1222/Inserts`（Monitor 1 的 insert bypass）；ID 每個專案不同。`@controlRoomMain` 是 main channel（15 個參數：Listen、Select Mix/Cue、Main Dim、Apply Ref. Volume…）。channel 的 `Selected` 設成 On 後無法用 DirectAccess 取消。

## 測試（Cubase 16.0.5）

transport（play/stop/cycle/metronome）、tempo、cursor 與 cycle locator、key command、選取軌道的 channel/EQ/pre-filter/send/insert 值、焦點 plugin 開關與參數 bank、step、track 與 focusPlugin action、插拔 plugin（Frequency、Limiter、Compressor）、物件路徑讀寫、DirectAccess 任意函式、全部 MCP tool 都在真實專案上跑過。
Control Room 全域值（reference level、dim、talkback、外部來源/監聽目標選擇）讀寫與 step 實測可用；main channel 20 個值都有內容，dim、Apply Ref. Volume 寫入、音量 step 實測可用，`@controlRoomMain` 可讀；Phones 1 mute、click、cue 來源、音量 step，Cue 1/2 click、talkback、click pan step 實測可用；用物件 ID 讀寫 Talkback mute/click、Ext. 1 mute/volume、Monitor 1 insert bypass 實測可用。`verify/sweep_control_room.py` 把 Control Room 全部值與參數（named value + Talkback、Ext. 1、Monitor 1/2 的 DirectAccess 參數含子物件）各寫一次再還原：320 個寫得進去，215 個值不變（唯讀、radio 中已選的、空 insert 格、不存在的 cue/外部輸入選擇），34 個會跳 modal 對話框（Open Patcher、Channel Configuration、freeze，已取消），reset 類 18 個不跑。來源/監聽目標選擇是 radio，要用「選另一個」來切換；channel 的 Selected 設成 On 後無法用 DirectAccess 取消。key command：`verify/sweep_commands.py` 逐一觸發綁定的 2018 個中的 1960 個，Cubase 端全部回報已觸發、0 錯誤；寫檔類 58 個另用 `--skipped` 跑了 57 個（Restart Application 不跑），也全部回報已觸發、0 錯誤，存檔/匯出視窗都取消，VST Connect 的 Performer Track 會在專案資料夾留下錄音檔；149 個有可觀察的變化（transport、位置、tempo、選取軌道、軌道清單、視窗），54 個跳出對話框（腳本送 Esc，Esc 無效時按 Cancel / No / OK），其餘的變化不在觀察範圍（偏好設定、編輯器內操作等）。開關類觸發兩次都還原，例外是 Shuttle Play（不是開關）與空 insert 格的編輯器；VariAudio 兩個模式切換在全跑時記成沒還原，是那次讀視窗清單失敗（清單幾乎是空的），單獨重跑確認觸發兩次後狀態相同。Quick controls（`track.qc*`、`focusQC.*`）讀寫與 step 實測可用；滑鼠下的值實測可讀寫（停在 Bass Pan 上：C → L50 → C）；`custom.*` 指派後實測可讀寫（step 對它沒有作用）；VU meter 用 TestGenerator 實測可讀。搭配 computer use：reload 流程（點擊後收到新的 `ready` 事件）、在 Mapping Assistant 把 `custom.1` 指派到 Metronome Level，透過 bridge 寫入再刪掉 mapping，都實測可用。`cubase_dialog` 在 Cubase 位於另一個桌面時讀到並取消 Add Track 對話框（它只露出標題，Esc 關得掉）。`sweep_commands.py --visual` 跑 30 個指令：閒置雜訊 0~0.0015% 像素，最小的真效果（Stop 把游標拉回）0.07%，門檻定在 0.01%。聽：TestGenerator 在 Audio 06（500 Hz、-20 dB）與 Audio 5（3000 Hz、-20 dB），2 秒範圍分別匯出兩軌與整首：頻譜重心 500 / 3000 Hz、能量全在對應的八度頻帶，整首兩個頻帶都有，兩軌之間沒有頻帶競爭，選取軌道與 locator 匯出後還原；三次匯出加分析 15 秒。

## 參與貢獻

歡迎回報問題與發 pull request，請先看 [CONTRIBUTING.md](CONTRIBUTING.md)（英文）。變更紀錄在 [CHANGELOG.md](CHANGELOG.md)。

## 安全性

bridge 只聽本機、沒有驗證，會拒絕來自瀏覽器的請求。信任邊界與回報漏洞的方式見 [SECURITY.md](SECURITY.md)。

## 聲明

本專案與 Steinberg Media Technologies GmbH 無關，也未經其認可。Cubase 是 Steinberg 的商標。這個工具會修改並儲存你的專案，請先在副本上試。

## 授權

[MIT](LICENSE)
