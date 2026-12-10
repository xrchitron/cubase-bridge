// Agent Bridge：讓外部程式透過 sysex 上的 JSON-RPC 操作 Cubase，涵蓋 MIDI Remote API v1 的 host 端能力。
// 由 gen_script.py 產生，不要直接改輸出檔，改 template.js 後重新產生。
//
// 協定：每段 sysex = F0 7D <kind> <last> <ASCII JSON 片段...> F7
//   kind 1 = 請求（外部 → Cubase），2 = 回覆，3 = 事件推播
//   last 1 = 最後一段，接收端把片段串起來再 JSON.parse
// JSON 一律只含 ASCII（非 ASCII 字元以 \uXXXX 表示），所以每個 byte < 0x80。
//
// 能力分五類：
//   values   具名 host 值（custom variable 綁 host value）：get / set / increment / decrement
//   actions  host action，直接 trigger
//   commands key command（Key Commands.xml 全部），custom variable 0→1 觸發
//   time     transport / cycle locator 讀寫、tempo 讀寫
//   da       DirectAccess：走訪物件樹、讀寫任意參數、plugin manager

var midiremote_api = require('midiremote_api_v1')
var driver = midiremote_api.makeDeviceDriver('Agent', 'Bridge', 'Agent Bridge')
var defaults = midiremote_api.mDefaults

var midiIn = driver.mPorts.makeMidiInput()
var midiOut = driver.mPorts.makeMidiOutput()
driver.makeDetectionUnit().detectPortPair(midiIn, midiOut)
    .expectInputNameEquals('Agent To Cubase')
    .expectOutputNameEquals('Cubase To Agent')

var COMMANDS = __COMMANDS__ // [[category, name], ...]，來自 Key Commands.xml

var KIND_REQUEST = 1, KIND_REPLY = 2, KIND_EVENT = 3
var CHUNK = 256

var page = driver.mMapping.makePage('Bridge')
var host = page.mHostAccess
var surface = driver.mSurface

// page 啟用時才拿得到 activeMapping；action、DirectAccess、setTime 都要它。
var gMapping = null

// ---------- 輸出 ----------

function asciiJSON(obj) {
    return JSON.stringify(obj).replace(/[\u0080-￿]/g, function (c) {
        return '\\u' + ('0000' + c.charCodeAt(0).toString(16)).slice(-4)
    })
}

function send(dev, kind, obj) {
    var s = asciiJSON(obj)
    for (var i = 0; i < s.length || i === 0; i += CHUNK) {
        var part = s.substr(i, CHUNK)
        var last = i + CHUNK >= s.length ? 1 : 0
        var msg = [0xF0, 0x7D, kind, last]
        for (var j = 0; j < part.length; j++) msg.push(part.charCodeAt(j))
        msg.push(0xF7)
        midiOut.sendMidi(dev, msg)
    }
}

function emit(dev, event, data) {
    send(dev, KIND_EVENT, { event: event, data: data })
}

// ---------- values ----------

var values = {} // name -> { v: customVar, title }
var valueNames = []

// surfaceValue 省略時建立看不到的 custom variable；給了就綁在那個（看得到的）surface 元件上
function bindValue(name, hostValue, surfaceValue) {
    var v = surfaceValue || surface.makeCustomValueVariable(name)
    page.makeValueBinding(v, hostValue)
    var entry = { v: v, host: hostValue, title: '' }
    v.mOnTitleChange = function (dev, objectTitle, valueTitle) {
        entry.title = objectTitle + (valueTitle ? ' / ' + valueTitle : '')
    }
    values[name] = entry
    valueNames.push(name)
}

// 'mVolume' -> 'volume'，'mVUMeterMax' -> 'vuMeterMax'（開頭的大寫縮寫整段轉小寫）
function short(key) {
    return key.slice(1).replace(/^[A-Z]+(?=[A-Z][a-z]|$)|^[A-Z]/, function (head) { return head.toLowerCase() })
}

function bindKeys(prefix, obj, keys) {
    for (var i = 0; i < keys.length; i++) bindValue(prefix + '.' + short(keys[i]), obj[keys[i]])
}

var CHANNEL_KEYS = ['mVolume', 'mPan', 'mMute', 'mSolo', 'mMonitorEnable', 'mRecordEnable', 'mEditorOpen',
    'mInstrumentOpen', 'mSelected', 'mAutomationRead', 'mAutomationWrite',
    'mVUMeter', 'mVUMeterMax', 'mVUMeterClip', 'mVUMeterPeak']
var PREFILTER_KEYS = ['mBypass', 'mGain', 'mPhaseSwitch', 'mHighCutOn', 'mHighCutFreq', 'mHighCutSlope',
    'mLowCutOn', 'mLowCutFreq', 'mLowCutSlope']
var EQ_BAND_KEYS = ['mOn', 'mGain', 'mFreq', 'mFilterType']
var PLUGIN_KEYS = ['mOn', 'mBypass', 'mEdit', 'mAutomationRead', 'mAutomationWrite']
var SEND_KEYS = ['mOn', 'mPrePost', 'mLevel']
var CUE_SEND_KEYS = ['mOn', 'mPrePost', 'mLevel', 'mPan']
var STRIP_KEYS = ['mGate', 'mCompressor', 'mLimiter', 'mSaturator', 'mTools']
var CR_CHANNEL_KEYS = ['mLevelValue', 'mMuteValue', 'mBypassInserts', 'mSelectSourceMonitorMixValue',
    'mSelectSourceExternalInputValue', 'mListenEnabledValue', 'mListenLevelValue', 'mDimActiveValue',
    'mMetronomeClickActiveValue', 'mMetronomeClickLevelValue', 'mMetronomeClickPanValue',
    'mReferenceLevelEnabledValue', 'mSelectSourceAuxValue', 'mTalkbackEnabledValue', 'mTalkbackLevelValue']

// 只綁 channel 實際有的 key（control room 各種 channel 的值集合不同）
function bindCrChannel(prefix, chan, keys) {
    for (var i = 0; i < keys.length; i++) {
        if (chan[keys[i]] !== undefined) bindValue(prefix + '.' + short(keys[i]), chan[keys[i]])
    }
    if (chan.getSelectSourceCueValueByIndex) {
        for (var c = 0; c < defaults.getMaxControlRoomCueChannels(); c++) {
            bindValue(prefix + '.selectSourceCue' + (c + 1), chan.getSelectSourceCueValueByIndex(c))
        }
    }
}

// plugin 身分（名稱/廠商/版本/格式）由 mOnChangePluginIdentity 推來，快取起來給 status 用
var pluginIdentity = {}

function trackIdentity(name, pluginHost) {
    pluginHost.mOnChangePluginIdentity = function (dev, mapping, pluginName, vendor, version, format) {
        pluginIdentity[name] = { name: pluginName, vendor: vendor, version: version, format: format }
    }
}

// transport
var tv = host.mTransport.mValue
bindKeys('transport', tv, ['mStart', 'mStop', 'mRecord', 'mRewind', 'mForward', 'mCycleActive',
    'mMetronomeActive', 'mMetronomeClickLevel'])

// 選取中的軌道
var sel = host.mTrackSelection.mMixerChannel
bindKeys('track', sel.mValue, CHANNEL_KEYS)
for (var vc = 0; vc < 2; vc++) {
    bindValue('track.vuChannel' + (vc + 1), sel.mValue.getVUChannelMeterByChannelIndex(vc))
    bindValue('track.vuChannelMax' + (vc + 1), sel.mValue.getVUMeterMaxByChannelIndex(vc))
}
bindKeys('track.preFilter', sel.mPreFilter, PREFILTER_KEYS)
for (var b = 1; b <= 4; b++) bindKeys('track.eq' + b, sel.mChannelEQ['mBand' + b], EQ_BAND_KEYS)
for (var s = 0; s < defaults.getNumberOfSendSlots(); s++) bindKeys('track.send' + (s + 1), sel.mSends.getByIndex(s), SEND_KEYS)
bindValue('track.cueSends.bypass', sel.mCueSends.mBypass)
for (var cs = 0; cs < defaults.getMaxControlRoomCueChannels(); cs++) bindKeys('track.cue' + (cs + 1), sel.mCueSends.getByIndex(cs), CUE_SEND_KEYS)
for (var q = 0; q < defaults.getNumberOfQuickControls(); q++) bindValue('track.qc' + (q + 1), sel.mQuickControls.getByIndex(q))
for (var st = 0; st < STRIP_KEYS.length; st++) {
    var stripName = 'track.strip.' + short(STRIP_KEYS[st])
    var stripSlot = sel.mInsertAndStripEffects.mStripEffects[STRIP_KEYS[st]]
    bindKeys(stripName, stripSlot, PLUGIN_KEYS)
    trackIdentity(stripName, stripSlot)
}
bindKeys('track.instrument', sel.mInstrumentPluginSlot, PLUGIN_KEYS)
trackIdentity('track.instrument', sel.mInstrumentPluginSlot)
for (var ins = 0; ins < defaults.getNumberOfInsertEffectSlots(); ins++) {
    var viewer = sel.mInsertAndStripEffects.makeInsertEffectViewer('insert' + (ins + 1)).accessSlotAtIndex(ins)
    bindKeys('track.insert' + (ins + 1), viewer, PLUGIN_KEYS)
    trackIdentity('track.insert' + (ins + 1), viewer)
}

// 目前有焦點的 plugin 視窗：開關值 + 參數 bank（一次 16 個，用 focusPlugin.nextBank 等 action 翻頁）
var PARAM_BANK_SIZE = 16
var focusViewer = sel.mInsertAndStripEffects.makeInsertEffectViewer('focus').followPluginWindowInFocus()
bindKeys('focusPlugin', focusViewer, PLUGIN_KEYS)
trackIdentity('focusPlugin', focusViewer)
for (var fp = 0; fp < PARAM_BANK_SIZE; fp++) bindValue('focusPlugin.param' + (fp + 1), focusViewer.mParameterBankZone.makeParameterValue())

// focused quick controls、滑鼠下的值
var fqc = host.mFocusedQuickControls
for (var f = 0; f < fqc.getSize(); f++) bindValue('focusQC.' + (f + 1), fqc.getByIndex(f))
bindValue('focusQC.locked', fqc.mFocusLockedValue)
bindValue('mouse.valueUnderMouse', host.mMouseCursor.mValueUnderMouse)
bindValue('mouse.locked', host.mMouseCursor.mValueLocked)

// control room
var cr = host.mControlRoom
bindCrChannel('controlRoom.main', cr.mMainChannel, CR_CHANNEL_KEYS)
bindKeys('controlRoom', cr, ['mAlertDimActiveValue', 'mTalkbackActiveValue', 'mTalkbackDimLevelValue',
    'mListenDimLevelValue', 'mReferenceLevelValue', 'mSelectNextDownmixPresetValue'])
var CR_GROUPS = [
    ['phones', 'getPhonesChannelByIndex', defaults.getMaxControlRoomPhonesChannels()],
    ['cue', 'getCueChannelByIndex', defaults.getMaxControlRoomCueChannels()],
    ['externalInput', 'getExternalInputChannelByIndex', defaults.getMaxControlRoomExternalInputChannels()],
    ['talkback', 'getTalkbackChannelByIndex', defaults.getMaxControlRoomTalkbackChannels()],
    ['monitor', 'getMonitorChannelByIndex', defaults.getMaxControlRoomMonitorChannels()]
]
for (var g = 0; g < CR_GROUPS.length; g++) {
    for (var gi = 0; gi < CR_GROUPS[g][2]; gi++) {
        bindCrChannel('controlRoom.' + CR_GROUPS[g][0] + (gi + 1), cr[CR_GROUPS[g][1]](gi), CR_CHANNEL_KEYS)
    }
}
for (var ei = 0; ei < defaults.getMaxControlRoomExternalInputChannels(); ei++) {
    bindValue('controlRoom.selectSourceExternalInput' + (ei + 1), cr.getSelectSourceExternalInputValueByIndex(ei))
}
for (var mi = 0; mi < defaults.getMaxControlRoomMonitorChannels(); mi++) {
    bindValue('controlRoom.selectTargetMonitor' + (mi + 1), cr.getSelectTargetMonitorValueByIndex(mi))
}

// 自訂 host 值：控制器面板上 8 個看得到的旋鈕。使用者在 MIDI Remote Mapping Assistant 點旋鈕、
// 指派任意 Cubase 參數後，custom.N 就讀寫那個參數（Mapping Assistant 只能指派看得到的元件）。
var CUSTOM_COUNT = 8
for (var cu = 0; cu < CUSTOM_COUNT; cu++) {
    var customKnob = surface.makeKnob(cu * 2, 0, 2, 2)
    bindValue('custom.' + (cu + 1), page.mCustom.makeHostValueVariable('custom ' + (cu + 1)), customKnob.mSurfaceValue)
}

// ---------- mixer bank：channel 清單 ----------
// mixconsole 的 getChildObjectID 會漏掉 channel、重複回最後一個（Cubase 16 實測），
// 所以 channel 清單改用 mixer bank zone：每個 bank channel 各有一個 DirectAccess，base object 就是該 channel。
var BANK_SIZE = 64
var bank = host.mMixConsole.makeMixerBankZone('all')
    .includeAudioChannels().includeInstrumentChannels().includeSamplerChannels()
    .includeMIDIChannels().includeFXChannels().includeGroupChannels().includeVCAChannels()
    .includeInputChannels().includeOutputChannels()
    .setFollowVisibility(false)
var bankDA = []
for (var bc = 0; bc < BANK_SIZE; bc++) bankDA.push(host.makeDirectAccess(bank.makeMixerBankChannel()))

// ---------- actions ----------

var actions = {
    'track.next': host.mTrackSelection.mAction.mNextTrack,
    'track.prev': host.mTrackSelection.mAction.mPrevTrack,
    'bank.next': bank.mAction.mNextBank,
    'bank.prev': bank.mAction.mPrevBank,
    'bank.shiftLeft': bank.mAction.mShiftLeft,
    'bank.shiftRight': bank.mAction.mShiftRight,
    'bank.reset': bank.mAction.mResetBank,
    'focusPlugin.prev': focusViewer.mAction.mPrev,
    'focusPlugin.next': focusViewer.mAction.mNext,
    'focusPlugin.reset': focusViewer.mAction.mReset,
    'focusPlugin.prevBank': focusViewer.mParameterBankZone.mAction.mPrevBank,
    'focusPlugin.nextBank': focusViewer.mParameterBankZone.mAction.mNextBank,
    'focusPlugin.resetBank': focusViewer.mParameterBankZone.mAction.mResetBank
}

// ---------- commands：custom variable 從 0 跳到 1 即觸發 ----------

var commandVars = {} // 'Category/Name' -> customVar

for (var c = 0; c < COMMANDS.length; c++) {
    var key = COMMANDS[c][0] + '/' + COMMANDS[c][1]
    var cv = surface.makeCustomValueVariable('cmd:' + key)
    page.makeCommandBinding(cv, COMMANDS[c][0], COMMANDS[c][1])
    commandVars[key] = cv
}

// 觸發後等到下一次 idle 才放開，讓 Cubase 看得到按下的狀態。
var pendingRelease = []

driver.mOnIdle = function (dev) {
    while (pendingRelease.length) pendingRelease.pop().setProcessValue(dev, 0)
}

// ---------- time ----------

var td = host.mTransport.mTimeDisplay
var TIME_TARGETS = { position: 'mTransportLocator', cycleLeft: 'mCycleLocatorLeft', cycleRight: 'mCycleLocatorRight' }
var timeInfo = { primary: {}, secondary: {}, tempo: null }

function watchTime(display, details) {
    for (var t in TIME_TARGETS) {
        (function (target) {
            details[TIME_TARGETS[target]].mOnChange = function (dev, mapping, time, format) {
                timeInfo[display][target] = { time: time, format: format }
            }
        })(t)
    }
}
watchTime('primary', td.mPrimary)
watchTime('secondary', td.mSecondary)
td.mOnChangeTempoBPM = function (dev, mapping, bpm) {
    timeInfo.tempo = bpm
}

// ---------- 選取軌道名稱 ----------

var selectedTrack = null
sel.mOnTitleChange = function (dev, mapping, title) {
    selectedTrack = title
    emit(dev, 'track', title)
}

// ---------- DirectAccess ----------

var daBases = {
    selected: host.makeDirectAccess(sel),
    mixconsole: host.makeDirectAccess(host.mMixConsole),
    transport: host.makeDirectAccess(host.mTransport),
    // Control Room 根物件的 DirectAccess 只回 VST Mixer；main channel 的才有 Control Room 參數（listen、dim、來源選擇、monitor 輸出）
    controlRoomMain: host.makeDirectAccess(cr.mMainChannel)
}

page.mOnActivate = function (dev, mapping) {
    gMapping = mapping
    for (var k in daBases) daBases[k].activate(mapping)
    for (var i = 0; i < bankDA.length; i++) bankDA[i].activate(mapping)
    emit(dev, 'ready', {})
}

function da(base) {
    var d = daBases[base || 'mixconsole']
    if (!d) throw new Error('unknown DirectAccess base: ' + base)
    return d
}

function describeObject(d, id, depth) {
    var n = d.getNumberOfChildObjects(gMapping, id)
    var o = {
        id: id,
        title: d.getObjectTitle(gMapping, id),
        type: d.getObjectTypeName(gMapping, id),
        params: d.getNumberOfParameters(gMapping, id),
        childCount: n
    }
    if (depth > 0) {
        o.children = []
        for (var i = 0; i < n; i++) o.children.push(describeObject(d, d.getChildObjectID(gMapping, id, i), depth - 1))
    }
    return o
}

function describeParam(d, id, tag) {
    return {
        tag: tag,
        title: d.getParameterTitle(gMapping, id, tag, 128),
        value: d.getParameterProcessValue(gMapping, id, tag),
        display: d.getParameterDisplayValue(gMapping, id, tag),
        units: d.getParameterDisplayUnits(gMapping, id, tag),
        type: d.getParameterProcessValueType(gMapping, id, tag),
        default: d.getParameterDefaultDisplayValue(gMapping, id, tag),
        automatable: d.isParameterAutomatable(gMapping, id, tag),
        locked: d.getParameterEditLockState(gMapping, id, tag)
    }
}

function listParams(d, id) {
    var out = []
    var n = d.getNumberOfParameters(gMapping, id)
    for (var i = 0; i < n; i++) out.push(describeParam(d, id, d.getParameterTagByIndex(gMapping, id, i)))
    return out
}

function valueEntry(name) {
    var e = values[name]
    if (!e) throw new Error('unknown value: ' + name)
    return e
}

function readValue(dev, name) {
    var e = valueEntry(name)
    return { value: e.v.getProcessValue(dev), display: e.v.getDisplayValue(dev), title: e.title }
}

// ---------- RPC ----------

var methods = {
    ping: function (dev, p) {
        return { ok: true, mapping: gMapping !== null }
    },
    info: function (dev, p) {
        return {
            app: defaults.getAppName(),
            version: defaults.mAppVersion.getVersionString(),
            insertSlots: defaults.getNumberOfInsertEffectSlots(),
            stripSlots: defaults.getNumberOfStripEffectSlots(),
            sendSlots: defaults.getNumberOfSendSlots(),
            quickControls: defaults.getNumberOfQuickControls(),
            maxGainFactor: defaults.getMaxGainFactor(),
            controlRoom: {
                talkback: defaults.getMaxControlRoomTalkbackChannels(),
                externalInput: defaults.getMaxControlRoomExternalInputChannels(),
                cue: defaults.getMaxControlRoomCueChannels(),
                phones: defaults.getMaxControlRoomPhonesChannels(),
                monitor: defaults.getMaxControlRoomMonitorChannels()
            },
            commands: COMMANDS.length,
            values: valueNames.length,
            actions: Object.keys(actions)
        }
    },
    status: function (dev, p) {
        var transport = {}
        for (var i = 0; i < valueNames.length; i++) {
            if (valueNames[i].indexOf('transport.') === 0) transport[valueNames[i].slice(10)] = readValue(dev, valueNames[i]).display
        }
        return { track: selectedTrack, transport: transport, time: { primary: timeInfo.primary, secondary: timeInfo.secondary }, tempo: timeInfo.tempo, plugins: pluginIdentity }
    },
    // 具名值：prefix 篩選
    values: function (dev, p) {
        var out = {}
        var prefix = p.prefix || ''
        for (var i = 0; i < valueNames.length; i++) {
            if (valueNames[i].indexOf(prefix) === 0) out[valueNames[i]] = readValue(dev, valueNames[i])
        }
        return out
    },
    get: function (dev, p) {
        return readValue(dev, p.name)
    },
    // surface 值的變更要到 Cubase 下一輪處理才生效，這裡讀回的 display 還是舊的，所以不回傳；
    // 要確認結果請稍後再 get（client.set_value 會做）。
    set: function (dev, p) {
        valueEntry(p.name).v.setProcessValue(dev, p.value)
        return { requested: p.value }
    },
    step: function (dev, p) {
        var e = valueEntry(p.name)
        var n = p.steps || 1
        for (var i = 0; i < Math.abs(n); i++) {
            if (n > 0) e.host.increment(gMapping)
            else e.host.decrement(gMapping)
        }
        return { steps: n }
    },
    action: function (dev, p) {
        if (!actions[p.name]) throw new Error('unknown action: ' + p.name)
        actions[p.name].trigger(gMapping)
        return { triggered: p.name }
    },
    command: function (dev, p) {
        var key = p.category + '/' + p.name
        var v = commandVars[key]
        if (!v) throw new Error('unknown command: ' + key)
        v.setProcessValue(dev, 1)
        pendingRelease.push(v)
        return { fired: key }
    },
    // display: primary | secondary；target: position | cycleLeft | cycleRight
    setTime: function (dev, p) {
        var display = p.display === 'secondary' ? 'mSecondary' : 'mPrimary'
        var target = TIME_TARGETS[p.target || 'position']
        if (!target) throw new Error('unknown time target: ' + p.target)
        td[display][target].setTime(gMapping, p.time)
        return { target: p.target || 'position', time: p.time }
    },
    setTempo: function (dev, p) {
        td.setTempoBPM(gMapping, p.bpm)
        return { bpm: p.bpm }
    },
    channels: function (dev, p) {
        var out = []
        for (var i = 0; i < bankDA.length; i++) {
            var d = bankDA[i]
            var id = d.getBaseObjectID(gMapping)
            if (id < 0) continue
            out.push({
                index: i,
                id: id,
                title: d.getObjectTitle(gMapping, id),
                type: d.getObjectTypeName(gMapping, id),
                visible: d.isMixerChannelVisible(gMapping, id),
                color: d.getObjectColor(gMapping, id)
            })
        }
        return out
    },
    tree: function (dev, p) {
        var d = da(p.base)
        var id = p.id === undefined ? d.getBaseObjectID(gMapping) : p.id
        return describeObject(d, id, p.depth === undefined ? 1 : p.depth)
    },
    params: function (dev, p) {
        return listParams(da(p.base), p.id)
    },
    param: function (dev, p) {
        return describeParam(da(p.base), p.id, p.tag)
    },
    // display（字串）走 setParameterDisplayValue；value（0~1）走 setParameterProcessValue
    setParam: function (dev, p) {
        var d = da(p.base)
        if (p.display !== undefined) d.setParameterDisplayValue(gMapping, p.id, p.tag, String(p.display))
        else d.setParameterProcessValue(gMapping, p.id, p.tag, p.value)
        return describeParam(d, p.id, p.tag)
    },
    // 插槽可載入的 plugin；q 篩名稱/廠商/分類（不分大小寫）
    plugins: function (dev, p) {
        var pm = da(p.base).mPluginManager
        var q = (p.q || '').toLowerCase()
        var out = []
        var n = pm.getNumberOfPluginCollections(gMapping, p.slot)
        for (var c = 0; c < n; c++) {
            var col = pm.getPluginCollectionByIndex(gMapping, p.slot, c)
            for (var e = 0; e < col.mEntries.length; e++) {
                var en = col.mEntries[e]
                var hay = (en.mPluginName + ' ' + en.mPluginVendor + ' ' + en.mSubCategories).toLowerCase()
                if (hay.indexOf(q) < 0) continue
                out.push({ collection: col.mName, name: en.mPluginName, vendor: en.mPluginVendor, category: en.mSubCategories, version: en.mPluginVersion, uid: en.mPluginUID })
            }
        }
        return out
    },
    loadPlugin: function (dev, p) {
        return { ok: da(p.base).mPluginManager.trySetSlotPlugin(gMapping, p.slot, p.uid, true) }
    },
    clearSlot: function (dev, p) {
        da(p.base).mPluginManager.resetSlotPlugin(gMapping, p.slot)
        return { ok: true }
    },
    // 直接呼叫任一 DirectAccess（或其 plugin manager）方法：{base, fn, args, pluginManager}
    // activeMapping 自動補在第一個參數
    da: function (dev, p) {
        var d = da(p.base)
        var target = p.pluginManager ? d.mPluginManager : d
        if (typeof target[p.fn] !== 'function') throw new Error('unknown DirectAccess function: ' + p.fn)
        var r = target[p.fn].apply(target, [gMapping].concat(p.args || []))
        return r === undefined ? null : r  // void 函式（set…）也要有 result 欄位
    },
    // 依標題找物件。物件 ID 是全域的，任何 base 都能讀寫；Control Room 的 monitor/talkback/外部輸入
    // channel 只能這樣找到（getMonitorChannelByIndex 等在 Cubase 16 回不到物件）。
    // 不存在的 ID 標題是空字串；ID 有空洞，連續 1000 個空的才停。
    findObjects: function (dev, p) {
        var d = da(p.base), re = new RegExp(p.pattern, 'i'), out = [], empty = 0
        for (var id = 0; empty < 1000; id++) {
            var t = d.getObjectTitle(gMapping, id)
            empty = t ? 0 : empty + 1
            if (t && re.test(t)) {
                out.push({ id: id, title: t, type: d.getObjectTypeName(gMapping, id), params: d.getNumberOfParameters(gMapping, id) })
            }
        }
        return out
    }
}

var rx = ''

midiIn.mOnSysex = function (dev, msg) {
    if (msg[1] !== 0x7D || msg[2] !== KIND_REQUEST) return
    for (var i = 4; i < msg.length - 1; i++) rx += String.fromCharCode(msg[i])
    if (msg[3] !== 1) return
    var text = rx
    rx = ''
    var req = JSON.parse(text)
    var reply = { id: req.id }
    try {
        if (!methods[req.method]) throw new Error('unknown method: ' + req.method)
        if (gMapping === null && req.method !== 'ping') throw new Error('mapping page not active yet')
        reply.result = methods[req.method](dev, req.params || {})
    } catch (e) {
        reply.error = String(e && e.message ? e.message : e)
    }
    send(dev, KIND_REPLY, reply)
}
