"""讓 agent「聽」：把整首混音或單軌從 Cubase 匯出成音檔，再分析響度、動態、頻譜、立體聲。

匯出完全不碰介面，只用 key command：
  選要聽的 channel（Stereo Out = 整首混音）→ File/Export Audio Mixdown（開匯出視窗）
  → Audio Export/Sync Channel Selection with Mixer（匯出對象 = mixer 上選的 channel）
  → Audio Export/Perform Audio Export。
開匯出視窗的指令只在 Cubase 是最前面的 app 時有作用，所以匯出期間把 Cubase 帶到前面，結束後切回原本的 app。
範圍是左右 locator；格式、檔名、資料夾沿用匯出視窗上次的設定（預設在專案的 Mixdown 資料夾，檔名 = 專案名）。
檔案寫好後搬到 bridge 的 listen/ 資料夾，下次匯出才不會撞名（撞名時 Cubase 會跳對話框）。
選取軌道與 locator 用完會還原。
"""
import os
import pathlib
import re
import shutil
import time

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import resample_poly, welch, butter, sosfilt

import client as cb
import ui

HERE = pathlib.Path(__file__).resolve().parent
LISTEN_DIR = HERE / 'listen'
# 匯出檔在專案資料夾裡；專案路徑 MIDI Remote 拿不到，所以在這些根目錄底下找剛寫出的檔案。
EXPORT_ROOTS = [pathlib.Path(p).expanduser() for p in
                os.environ.get('CUBASE_EXPORT_ROOTS', '~/Documents:~/Music:~/Desktop').split(':')]
AUDIO_EXT = {'.wav', '.aif', '.aiff', '.flac', '.mp3'}
EXPORT_TIMEOUT = 600

OCTAVES = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
FLOOR_DB = -90      # 低於這個當作沒有訊號（雜訊底），回報 None
PRESENT_DB = -30    # 頻帶能量比整體低不到這麼多，才算這軌在這個頻帶「有東西」


# ---------- 匯出 ----------

def _new_audio_files(since):
    found = []
    for root in EXPORT_ROOTS:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith('.') and d != 'Library']
            if dirpath.count(os.sep) - str(root).count(os.sep) >= 5:
                dirnames[:] = []
            for f in filenames:
                p = pathlib.Path(dirpath) / f
                if p.suffix.lower() in AUDIO_EXT and p.stat().st_mtime > since and p.stat().st_size > 0:
                    found.append(p)
    return found


def _wait_for_export(since):
    """等匯出視窗關掉、檔案大小不再變。匯出中跳對話框（例如檔名已存在）就取消並報錯。"""
    deadline = time.time() + EXPORT_TIMEOUT
    last = None
    while time.time() < deadline:
        time.sleep(1)
        if ui.dialog_open():
            text = ui.dialog_text()
            ui.press_escape()
            raise cb.CubaseError(f'export stopped by a Cubase dialog, cancelled it: {text!r}')
        if any(title == 'Export Audio Mixdown' for title, _ in ui.windows()):
            continue
        files = _new_audio_files(since)
        sizes = [(f, f.stat().st_size) for f in files]
        if files and sizes == last:
            return files
        last = sizes
    raise cb.CubaseError('export did not finish in time')


def export(track='Stereo Out', start=None, end=None):
    """匯出一個 channel（預設整首混音）在 start~end（顯示格式字串，同 cubase_locate；省略 = 目前 cycle 範圍）。
    -> 匯出檔路徑（已搬到 listen/）。"""
    status = cb.call('status')
    cycle = status['time']['primary']
    selected = status['track']
    if start:
        cb.call('setTime', time=start, target='cycleLeft')
    if end:
        cb.call('setTime', time=end, target='cycleRight')
    front = ui.frontmost()
    try:
        ui.activate(ui.cubase_bundle_id())
        cb.select_track(track)
        since = time.time()
        for cat, name in [('File', 'Export Audio Mixdown'), ('Audio Export', 'Sync Channel Selection with Mixer'),
                          ('Audio Export', 'Perform Audio Export')]:
            cb.call('command', category=cat, name=name)
            time.sleep(1)
        files = _wait_for_export(since)
    finally:
        cb.call('setTime', time=cycle['cycleLeft']['time'], target='cycleLeft')
        cb.call('setTime', time=cycle['cycleRight']['time'], target='cycleRight')
        if selected:
            cb.select_track(selected)
        ui.activate(front)
    # 匯出期間別的程式剛好也寫了音檔就會有兩個以上：這時什麼都不搬，免得搬走使用者的檔案
    if len(files) != 1:
        raise cb.CubaseError(f'expected one exported file, found {[str(p) for p in files]}; nothing was moved')
    LISTEN_DIR.mkdir(exist_ok=True)
    dest = LISTEN_DIR / f'{time.strftime("%Y%m%d-%H%M%S")}-{re.sub(r"[^\w.-]+", "_", track)}{files[0].suffix}'
    shutil.move(str(files[0]), dest)
    return dest


# ---------- 分析 ----------

def _db(x):
    if x <= 0:
        return None
    v = 20 * np.log10(x)
    return round(float(v), 1) if v > FLOOR_DB else None


def _lufs(meter, x):
    v = meter.integrated_loudness(x)
    return round(float(v), 1) if np.isfinite(v) else None


def _short_term(meter, x, sr):
    win, hop = 3 * sr, sr
    vals = [meter.integrated_loudness(x[i:i + win]) for i in range(0, max(1, len(x) - win + 1), hop)]
    return np.array([v for v in vals if np.isfinite(v)])


def _octave_bands(mono, sr):
    """各八度頻帶能量（dB，相對整體），以及絕對能量（dB，比較不同軌用）、頻譜重心。呼叫前已排除靜音。"""
    f, psd = welch(mono, sr, nperseg=min(8192, len(mono)))
    total = psd.sum()
    rel, absolute = {}, {}
    for c in OCTAVES:
        band = psd[(f >= c / np.sqrt(2)) & (f < c * np.sqrt(2))].sum()
        key = f'{c:g}'
        rel[key] = _db(np.sqrt(band / total))
        absolute[key] = _db(np.sqrt(band))
    return rel, absolute, float((f * psd).sum() / total)


def analyze(path):
    """-> 響度、動態、頻譜、立體聲。dB 值為 None 表示該處沒有訊號。"""
    x, sr = sf.read(str(path), always_2d=True)
    mono = x.mean(axis=1)
    peak = np.abs(x).max()
    result = {'file': str(path), 'duration_s': round(len(x) / sr, 2), 'sample_rate': sr, 'channels': x.shape[1],
              'peak_dbfs': _db(peak)}
    if peak < 10 ** (-90 / 20):
        return {**result, 'silent': True}
    meter = pyln.Meter(sr)
    st = _short_term(meter, x, sr)
    gated = st[st > -70]
    gated = gated[gated > (gated.mean() - 20)] if len(gated) else gated
    rms = np.sqrt((x ** 2).mean())
    rel, absolute, centroid = _octave_bands(mono, sr)
    result.update({
        'silent': False,
        'true_peak_dbtp': _db(np.abs(resample_poly(x, 4, 1, axis=0)).max()),
        'rms_dbfs': _db(rms),
        'crest_db': round(float(20 * np.log10(peak / rms)), 1),
        'clipped_samples': int((np.abs(x) >= 0.999).sum()),
        'lufs_integrated': _lufs(meter, x),
        'lufs_short_term_max': round(float(st.max()), 1) if len(st) else None,
        'loudness_range_lu': round(float(np.percentile(gated, 95) - np.percentile(gated, 10)), 1) if len(gated) > 1 else None,
        'spectral_centroid_hz': round(centroid),
        'octave_bands_db_rel': rel,
        'octave_bands_db': absolute,
    })
    if x.shape[1] == 2:
        left, right = x[:, 0], x[:, 1]
        mid, side = (left + right) / 2, (left - right) / 2
        low = butter(4, 150, 'lowpass', fs=sr, output='sos')
        ll, lr = sosfilt(low, left), sosfilt(low, right)
        result['stereo'] = {
            'correlation': round(float(np.corrcoef(left, right)[0, 1]), 2) if left.std() and right.std() else None,
            'side_to_mid_db': _db(np.sqrt((side ** 2).mean()) / np.sqrt((mid ** 2).mean())) if mid.any() else None,
            'low_end_correlation': round(float(np.corrcoef(ll, lr)[0, 1]), 2) if ll.std() and lr.std() else None,
        }
    return result


def masking(analyses, within_db=6):
    """多軌在同一個八度頻帶都有東西（PRESENT_DB），且能量接近（最大的那軌往下 within_db 以內）就列為互相競爭。
    -> {頻帶: [軌，大到小]}"""
    contested = {}
    for band in map('{:g}'.format, OCTAVES):
        levels = {name: a['octave_bands_db'][band] for name, a in analyses.items()
                  if not a['silent'] and a['octave_bands_db'][band] is not None
                  and a['octave_bands_db_rel'][band] is not None and a['octave_bands_db_rel'][band] >= PRESENT_DB}
        if len(levels) < 2:
            continue
        top = max(levels.values())
        close = sorted((n for n, v in levels.items() if v >= top - within_db), key=lambda n: -levels[n])
        if len(close) > 1:
            contested[band] = close
    return contested


def compare(mix, reference):
    """混音 vs 參考曲：響度、動態、各頻帶（相對整體，等於先對齊響度）差多少，正數 = 混音比較多。
    只有一邊有能量的頻帶，另一邊當作雜訊底（FLOOR_DB）算；兩邊都沒有就是 None。"""
    def diff(a, b):
        return round(a - b, 1) if a is not None and b is not None else None

    def band_diff(a, b):
        if a is None and b is None:
            return None
        return round((FLOOR_DB if a is None else a) - (FLOOR_DB if b is None else b), 1)
    return {
        'lufs_integrated': diff(mix['lufs_integrated'], reference['lufs_integrated']),
        'crest_db': diff(mix['crest_db'], reference['crest_db']),
        'loudness_range_lu': diff(mix['loudness_range_lu'], reference['loudness_range_lu']),
        'octave_bands_db': {b: band_diff(mix['octave_bands_db_rel'][b], reference['octave_bands_db_rel'][b])
                            for b in mix['octave_bands_db_rel']},
    }


def listen(tracks=(), start=None, end=None, reference=None):
    """匯出並分析。tracks 空 = 整首混音；多軌時附上頻帶競爭（masking）；reference = 參考曲檔案路徑。"""
    names = list(tracks) or ['Stereo Out']
    analyses = {name: analyze(export(name, start, end)) for name in names}
    result = {'tracks': analyses}
    if len(names) > 1:
        result['masking'] = masking(analyses)
    if reference:
        ref = analyze(reference)
        result['reference'] = ref
        result['vs_reference'] = {n: compare(a, ref) for n, a in analyses.items() if not a['silent']}
    return result
