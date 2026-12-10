# Agent Bridge for Cubase

讓 AI agent（或任何程式）不靠畫面操作 Cubase Pro：透過 Cubase 的 MIDI Remote API，以 sysex 傳 JSON-RPC。

```
agent ─MCP─> mcp_server.py ─HTTP─> bridge.py ─虛擬 MIDI port─> Cubase「Agent / Bridge」MIDI Remote script
                 (client.py)        127.0.0.1:7788   Agent To Cubase / Cubase To Agent
```

## 檔案

| 檔案 | 用途 |
|---|---|
| `template.js` | MIDI Remote script 原始碼（`__COMMANDS__` 由產生器填入） |
| `gen_script.py` | 從 template + `Key Commands.xml` 產生 `Local/agent/bridge/agent_bridge.js`，並寫 `commands.json` |
| `bridge.py` | daemon：虛擬 MIDI port + HTTP；client 找不到它會自動在背景啟動（log 在 `bridge.log`） |
| `client.py` | Python API：RPC、物件路徑解析、plugin 載入 |
| `mcp_server.py` | MCP server（stdio），23 個 `cubase_*` tools |
| `listen.py` | 「聽」：匯出整首混音或單軌，分析響度、動態、頻譜、立體聲、多軌頻帶競爭、與參考曲比較（匯出檔在 `listen/`，不進 git） |
| `ui.py` | 從外面讀 Cubase 視窗清單、關對話框、切換最前面的 app（osascript） |
| `cubase.py` | CLI，手動測試用 |
| `recipes/` | 批次工作範例（`vocal_chain.py`） |
| `verify/sweep_commands.py` | 逐一觸發所有綁定的 key command 並記錄效果（只在丟棄用的專案跑；結果在 `verify/results/`，不進 git） |

## 安裝

```sh
python3 -m venv .venv && .venv/bin/pip install python-rtmidi mcp numpy scipy soundfile pyloudnorm
.venv/bin/python gen_script.py            # 產生並安裝 MIDI Remote script
claude mcp add --scope user cubase -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
```

Cubase 裡：開一個專案 → Studio → MIDI Remote Manager → Reload Scripts。bridge daemon 跑著時，Cubase 會自動偵測到 `Agent / Bridge`。
改了 `template.js` 或 Key Commands 之後，重跑 `gen_script.py` 並在 Cubase 手動 Reload Scripts（透過 bridge 觸發 reload 指令無效）。

## 涵蓋的 MIDI Remote API 能力

- **具名 host 值**（get/set/increment/decrement）：transport；選取軌道的 channel 值、pre-filter、EQ 4 段、sends、cue sends、quick controls、strip 模組、instrument slot、16 個 insert slot；焦點 plugin 視窗（開關 + 16 參數 bank）；focused quick controls；滑鼠下的值；control room（main/phones/cue/external input/talkback/monitor 與來源/目標選擇）。
- **自訂 host 值** `custom.1`~`custom.8`：控制器面板上的 8 個旋鈕。在 Mapping Assistant 點旋鈕 → Functions Browser 選參數 → Apply Mapping，之後就能讀寫（MIDI 軌參數等其他途徑碰不到的也行；不支援 step）。
- **actions**：上/下一軌、mixer bank 翻頁/位移、焦點 plugin 切換與參數 bank 翻頁。
- **key commands**：`Key Commands.xml` 裡除了刪除資料與關閉專案類以外的全部（Cubase 16：2018 個，排除 75 個；規則在 `gen_script.py` 的 `excluded()`）。
- **時間**：primary/secondary 的游標與 cycle 左右 locator 讀寫、tempo 讀寫。
- **DirectAccess**：mixconsole / selected / transport 物件樹、所有參數（含預設值、單位、automatable、edit lock）、plugin 清單/載入/清除，以及任意 DirectAccess 函式。
- **app 資訊**：版本、slot 數、control room channel 數。
- **聽（bridge 自己加的，不是 MIDI Remote API）**：選 channel（Stereo Out = 整首）→ `File/Export Audio Mixdown` → `Audio Export/Sync Channel Selection with Mixer` → `Audio Export/Perform Audio Export`，匯出左右 locator 範圍，再用 numpy/scipy/pyloudnorm 分析。格式、檔名、資料夾沿用 Cubase 匯出視窗上次的設定；找檔案時掃 `CUBASE_EXPORT_ROOTS`（預設 `~/Documents:~/Music:~/Desktop`）底下剛寫出的音檔。

未涵蓋：mapping page / sub page 的切換。這是給實體控制器切換多層配置用的；bridge 只有一個 page，沒有可切換的對象。

## 已知限制

- 會開對話框的 key command（Add Track、Export…）只能由使用者操作對話框。
- MIDI 軌沒有 mixer channel，不在軌道清單裡。
- Cubase 16 的 mixconsole `getChildObjectID` 會漏 channel、重複最後一個；軌道清單因此改走 64 channel 的 mixer bank zone。
- 開關與列舉參數只吃 process value（0~1），顯示文字無效。
- 開視窗類的 key command（例如 `File/Export Audio Mixdown`）只在 Cubase 是最前面的 app 時有作用；`listen` 匯出期間會把 Cubase 帶到前面，結束後切回原本的 app。
- 匯出時目標檔名已存在，Cubase 會跳對話框；`listen` 會取消並報錯，所以每次匯出完都把檔案搬到 `listen/`。移除改過參數的 plugin 時 Cubase 可能問要不要丟掉變更（Keep / Discard）。
- 透過具名值（surface 綁定）設的值與 key command，Cubase 下一輪才套用；`client.set_value` / MCP 會等一輪（0.2 s）再讀回。DirectAccess `setParam` 是同步的。
- 偶發單次請求逾時（Cubase 忙碌時），重送即成功；逾時的請求可能已經在 Cubase 生效，非冪等操作重送前先讀狀態。
- Control Room 的值需要在 Studio → Audio Connections 啟用 Control Room 才有內容。各 channel（main/phones/cue/外部輸入/talkback/monitor）的值只有在 Cubase 建立了該 channel 物件後才有內容。剛啟用 Control Room 時 main channel 不存在（DirectAccess base ID = -1）；開過 Control Room 視窗、觸發過 Control Room 指令之後就有了，script 不用 reload。phones/cue 要先在 Audio Connections → Control Room 加 channel，加完 reload 就有值（實測 Phones 1、Cue 1、Cue 2 讀寫與 step 可用）。Monitor、Talkback、External Input 三種 channel 的 `get…ChannelByIndex` 在 Cubase 16 回不到物件（named value 全空，DirectAccess base ID -1），但物件本身在 DirectAccess 裡：DirectAccess 物件 ID 是全域的，任何 base 都能讀寫，用 `find_objects`（MCP `cubase_find_objects`）依標題找到 ID，再用 `#ID` 路徑操作，例如 `#2045`（Talkback：Volume、Mute、click…40 個參數）、`#1222/Inserts`（Monitor 1 的 insert bypass）。ID 每個專案不同，要每次找。DirectAccess 對 Control Room 根物件只回 VST Mixer；`@controlRoomMain` 是 main channel（15 個參數：Listen、Select Mix/Cue、Main Dim、Apply Ref. Volume…）。

## 實測（Cubase 16.0.5）

transport（play/stop/cycle/metronome）、tempo、cursor 與 cycle locator、key command、選取軌道的 channel/EQ/pre-filter/send/insert 值、焦點 plugin 開關與參數 bank、step、track 與 focusPlugin action、插拔 plugin（Frequency、Limiter、Compressor）、物件路徑讀寫、DirectAccess 任意函式、全部 MCP tool 都在真實專案上跑過。
Control Room 全域值（reference level、dim、talkback、外部來源/監聽目標選擇）讀寫與 step 實測可用；main channel 20 個值都有內容，dim、Apply Ref. Volume 寫入、音量 step 實測可用，`@controlRoomMain` 可讀；Phones 1 mute、click、cue 來源、音量 step，Cue 1/2 click、talkback、click pan step 實測可用；用物件 ID 讀寫 Talkback mute/click、Ext. 1 mute/volume、Monitor 1 insert bypass 實測可用。`verify/sweep_control_room.py` 把 Control Room 全部值與參數（named value + Talkback、Ext. 1、Monitor 1/2 的 DirectAccess 參數含子物件）各寫一次再還原：320 個寫得進去，215 個值不變（唯讀、radio 中已選的、空 insert 格、不存在的 cue/外部輸入選擇），34 個會跳 modal 對話框（Open Patcher、Channel Configuration、freeze，已取消），reset 類 18 個不跑。來源/監聽目標選擇是 radio，要用「選另一個」來切換；channel 的 Selected 設成 On 後無法用 DirectAccess 取消。key command：`verify/sweep_commands.py` 逐一觸發綁定的 2018 個中的 1960 個，Cubase 端全部回報已觸發、0 錯誤；寫檔類 58 個另用 `--skipped` 跑了 57 個（Restart Application 不跑），也全部回報已觸發、0 錯誤，存檔/匯出視窗都取消，VST Connect 的 Performer Track 會在專案資料夾留下錄音檔；149 個有可觀察的變化（transport、位置、tempo、選取軌道、軌道清單、視窗），54 個跳出對話框（腳本送 Esc，Esc 無效時按 Cancel / No / OK），其餘的變化不在觀察範圍（偏好設定、編輯器內操作等）。開關類觸發兩次都還原，例外是 Shuttle Play（不是開關）與空 insert 格的編輯器；VariAudio 兩個模式切換在全跑時記成沒還原，是那次讀視窗清單失敗（清單幾乎是空的），單獨重跑確認觸發兩次後狀態相同。Quick controls（`track.qc*`、`focusQC.*`）讀寫與 step 實測可用；滑鼠下的值實測可讀寫（停在 Bass Pan 上：C → L50 → C）；`custom.*` 指派後實測可讀寫（step 對它沒有作用）；VU meter 用 TestGenerator 實測可讀。聽：TestGenerator 在 Audio 06（500 Hz、-20 dB）與 Audio 5（3000 Hz、-20 dB），2 秒範圍分別匯出兩軌與整首：頻譜重心 500 / 3000 Hz、能量全在對應的八度頻帶，整首兩個頻帶都有，兩軌之間沒有頻帶競爭，選取軌道與 locator 匯出後還原；三次匯出加分析 15 秒。
