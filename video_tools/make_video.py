"""Make the vertical (1080x1920) MP4 of The Hygiene Trap from fridge-water.html.

    python make_video.py OUT.mp4 WORKDIR              the whole tour
    python make_video.py OUT.mp4 WORKDIR night spout  only these pictures (data-scene names)
    python make_video.py OUT.mp4 WORKDIR tiers:0,1,5  only those narration lines of a picture (0 = first)
    STILLS=1 python make_video.py OUT.mp4 WORKDIR     one frame per narration line, to check layout

See README.md in this folder."""
import sys, os, json, base64, threading, subprocess, time, functools, re
from fractions import Fraction
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import numpy as np, soundfile as sf, av

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT, WORK = sys.argv[1], sys.argv[2]
STILLS = bool(os.environ.get('STILLS'))
ACTCARD = 3.0
FPS, GAP, BETWEEN, ENDCARD, RATE = 15, 0.3, 0.8, 8.0, 48000
os.makedirs(WORK + '/frames', exist_ok=True)
page = open(ROOT + '/fridge-water.html', encoding='utf-8').read()
import html as _html
KEYS, TITLES, ACTS, sec, act = [], {}, {}, '', None
for m in re.finditer(r'<div class="wrap act"><div class="card-no">(?P<an>[^<]*)</div><h2>(?P<at>[^<]*)</h2>|<div class="card-no">(?P<no>Scene [^<]*)</div>\s*<h2>(?P<ti>[^<]*)</h2>|<canvas data-scene="(?P<k>\w+)"', page):
    if m['an']: act = (_html.unescape(m['an']), _html.unescape(m['at']))
    elif m['no']: sec = f"{m['no']}: {_html.unescape(m['ti'])}"
    else:
        k = m['k']; KEYS.append(k); TITLES[k] = sec
        if act: ACTS[k] = act; act = None
ONLY, LINES = [], {}                        # "tiers" is a whole picture; "tiers:0,1,5" is only those narration lines (0 = first)
for a in sys.argv[3:]:
    k, _, lines_ = a.partition(':')
    ONLY.append(k)
    if lines_: LINES[k] = {int(x) for x in lines_.split(',')}
if ONLY:
    unknown = [k for k in ONLY if k not in KEYS]
    if unknown: sys.exit(f'no such picture: {unknown}; choose from {KEYS}')
    cur, byk = None, {}
    for k in KEYS: cur = ACTS.get(k, cur); byk[k] = cur
    KEYS = [k for k in KEYS if k in ONLY]
    ACTS, seen_acts = {}, set()
    for k in KEYS:                                   # each act's card goes before its first picture that is in the cut
        if byk[k] and byk[k] not in seen_acts: ACTS[k] = byk[k]; seen_acts.add(byk[k])
    TITLES = {k: v.split(': ', 1)[-1] for k, v in TITLES.items()}   # no scene numbers: a cut would show gaps

# ---- audio first: its line lengths set the timeline
def load48(path):
    x, sr = sf.read(path, dtype='float32')
    if x.ndim > 1: x = x.mean(axis=1)
    rs = av.AudioResampler(format='flt', layout='mono', rate=RATE)
    f = av.AudioFrame.from_ndarray(x[None, :], format='flt', layout='mono'); f.sample_rate = sr
    out = rs.resample(f) + rs.resample(None)
    return np.concatenate([o.to_ndarray()[0] for o in out])
clips = {}
for k in KEYS:
    clips[k] = []
    i = 0
    while os.path.exists(f'{ROOT}/audio/{k}-{i}.ogg'):
        clips[k].append(load48(f'{ROOT}/audio/{k}-{i}.ogg')); i += 1
    assert clips[k], k
timeline, cards, t, audio_at = [], [], 0.4, []
for k in KEYS:
    if k in ACTS:
        cards.append(dict(start=t - 0.4, end=t - 0.4 + ACTCARD, no=ACTS[k][0], title=ACTS[k][1])); t += ACTCARD
    for i, c in enumerate(clips[k]):
        if k in LINES and i not in LINES[k]: continue
        d = len(c) / RATE
        timeline.append(dict(key=k, i=i, start=t, dur=d)); audio_at.append((t, c)); t += d + GAP
    t += BETWEEN
end_start, total = t, t + ENDCARD
for n, e in enumerate(timeline):
    e['until'] = timeline[n + 1]['start'] if n + 1 < len(timeline) else end_start
nframes = int(round(total * FPS))

HOOK_EXTRA = r'''
window.__v.painter = painter;
window.__sfx = async (C, timeAt, total) => {
  const groups = [];
  C.timeline.forEach(e => { const a = ACT_OF[e.key] || "fridge", g = groups[groups.length - 1]; if (!g || g.act !== a) groups.push({ act: a, t0: g ? e.start - 0.4 : 0 }); });
  groups.forEach((g, i) => g.t1 = i + 1 < groups.length ? groups[i + 1].t0 : total);
  let fired = 0; const keep = {};
  for (const g of groups) {
    const off = new OfflineAudioContext(2, Math.ceil((g.t1 - g.t0 + 2.5) * 48000), 48000); let NOW = 0;
    const proxy = new Proxy(off, { get(t, k) { if (k === "currentTime") return NOW; if (k === "state") return "running"; if (k === "resume" || k === "suspend") return () => Promise.resolve(); const v = t[k]; return typeof v === "function" ? v.bind(t) : v; } });
    ac = proxy; master = null; NB = null; bed = null; bedName = null; ahhTried = false; REC = {}; AHH = null; soundBox.checked = true; audio();
    for (let i = 0; i < 200 && !["ah", "swallow", "sip", "groan"].every(n => REC[n]); i++) await new Promise(r => setTimeout(r, 50));
    Object.keys(REC).forEach(n => keep[n] = 1);
    let pt = null, line = null, key = null;
    setBed(g.act);
    for (let n = Math.ceil(g.t0 * C.fps); n < Math.round(g.t1 * C.fps); n++) {
      const tau = n / C.fps; NOW = tau - g.t0;
      if (tau >= C.endStart) { if (line) { duck(false); setBed(null); line = null; } continue; }
      const { e, first, T } = timeAt(tau);
      if (tau < first.start || C.cards.some(c => tau >= c.start && tau < c.end)) { if (key) { duck(false); key = null; } continue; }
      if ((ACT_OF[e.key] || "fridge") !== g.act) continue;
      if (e.key !== key) { key = e.key; duck(true); }
      if (e !== line) { line = e; pt = null; }
      const fit = VOICE_FIT[e.key] && VOICE_FIT[e.key][e.i];
      if (pt !== null) for (const [per, at, fn] of CUES[e.key] || []) { const a = pt % per, b = T % per; if (b >= a ? a < at && at <= b : at > a || at <= b) { fn(fit ? (fit[1] - fit[0]) / e.dur : undefined); fired++; } }
      pt = T;
    }
    NOW = g.t1 - g.t0; duck(false); setBed(null);
    const buf = await off.startRendering();
    const out = new Float32Array(buf.length * 2); out.set(buf.getChannelData(0), 0); out.set(buf.getChannelData(1), buf.length);
    await fetch("/sfx/" + Math.round(g.t0 * 48000), { method: "POST", body: out.buffer });
  }
  return { fired, rec: Object.keys(keep), groups: groups.length };
};
'''

# ---- the harness: the real page, plus a compositor that posts frames back
hook = r'''
window.__v = { renderFrame, SYNC, NARR, LINKS, CHAIN, VOICE_FIT,
  titles: Object.fromEntries([...document.querySelectorAll("canvas[data-scene]")].map(c => [c.dataset.scene, c.closest("figure").querySelector(".win-title").textContent.trim()])) };
'''
hook += HOOK_EXTRA
cut = page.rfind('})();'); page = page[:cut] + hook + page[cut:]
for name in ('const tagBand = (p, a, b) => {', 'const bfTag = (p, a, b) => {'):
    assert page.count(name) == 1, name; page = page.replace(name, name + ' window.__band = [a, b];')
taus = [e['start'] + e['dur'] * 0.85 for e in timeline] if STILLS else None
if STILLS: nframes = len(taus)
CFG = dict(timeline=timeline, fps=FPS, nframes=nframes, endStart=end_start, titles=TITLES, cards=cards, taus=taus, total=total)
comp = r'''
<script>
addEventListener("load", async () => {
  const C = __CFG__, V = window.__v;
  await Promise.all(['600 80px "Pixelify Sans"', '400 40px "Pixelify Sans"', '400 52px "Literata"', '600 52px "Literata"'].map(f => document.fonts.load(f)));
  const fontsOk = document.fonts.check('600 80px "Pixelify Sans"') && document.fonts.check('400 52px "Literata"');
  const cv = document.createElement("canvas"); cv.width = 1080; cv.height = 1920; const g = cv.getContext("2d");
  const CROP = { spout: [30, 290] };   // trim empty margins so the small lettering gets bigger
  const INK = "#141414", PAPER = "#fbfbf8", TAG = { ESTABLISHED: ["#00BB00", "#000"], PLAUSIBLE: ["#0099FF", "#000"], UNTESTED: ["#FFFF00", "#000"], ANECDOTE: ["#FF6600", "#000"], REAL: ["#DD0000", "#fff"] };
  const txt = (s, x, y, font, fill = INK) => { g.font = font; g.fillStyle = fill; g.textAlign = "center"; g.textBaseline = "alphabetic"; g.fillText(s, x, y); };
  const wrap = (s, font, w) => { g.font = font; const out = []; let line = ""; for (const word of s.split(/\s+/)) { const t = line ? line + " " + word : word; if (g.measureText(t).width > w && line) { out.push(line); line = word; } else line = t; } if (line) out.push(line); return out; };
  const head = () => {
    g.fillStyle = PAPER; g.fillRect(0, 0, 1080, 1920);
    ["#5ebd3e", "#ffb900", "#f78200", "#e23838", "#973999", "#009cdf"].forEach((c, i) => { g.fillStyle = c; g.fillRect(i * 180, 0, 180, 14); });
    txt("The Hygiene Trap:", 540, 132, '600 82px "Pixelify Sans"'); txt("Fountain of putrescence?", 540, 200, '400 48px "Pixelify Sans"');
  };
  const chain = act => V.LINKS.forEach(([name, tag], i) => {
    const x = 60 + i * 192, y = 330, w = 192, h = 126, on = i === act, col = TAG[tag] || ["#fff", "#000"];
    g.fillStyle = col[0]; g.fillRect(x, y, w, h); g.strokeStyle = INK; g.lineWidth = 2; g.strokeRect(x, y, w, h);
    const ls = wrap(name, '600 25px "Pixelify Sans"', w - 14); ls.slice(0, 2).forEach((l, k) => txt(l, x + w / 2, y + 36 + k * 28, '600 25px "Pixelify Sans"', col[1]));
    txt(tag, x + w / 2, y + 108, '400 21px "Pixelify Sans"', col[1]);
    if (on) { g.lineWidth = 9; g.strokeStyle = INK; g.strokeRect(x + 5, y + 5, w - 10, h - 10); g.fillStyle = INK; g.beginPath(); g.moveTo(x + w / 2 - 18, y + h); g.lineTo(x + w / 2 + 18, y + h); g.lineTo(x + w / 2, y + h + 22); g.fill(); }
  });
  const timeAt = tau => {
    let e = C.timeline[0]; for (const x of C.timeline) if (tau >= x.start) e = x;
    const sy = V.SYNC[e.key], first = C.timeline.find(x => x.key === e.key), since = Math.max(0, tau - e.start), part = Math.min(since / e.dur, 1);
    const fit = V.VOICE_FIT[e.key] && V.VOICE_FIT[e.key][e.i], RT = [0, 14.9, 23.2, 36, 42.5];
    let T = 0;
    if (tau >= first.start) {
      if (fit) T = Math.min(fit[0] + since * (fit[1] - fit[0]) / e.dur, fit[1]);
      else if (e.key === "breathpath") T = RT[e.i] + part * (RT[e.i + 1] - RT[e.i] - 0.05);
      else if (sy) T = Math.min(sy[e.i] + since * Math.min(1, (sy[e.i + 1] - sy[e.i]) / e.dur), sy[e.i + 1] - 0.05);
      else T = tau - first.start;
    }
    return { e, first, T };
  };
  // pixel-font text drawn large: rewrap to short lines, draw on a small canvas with the page's painter, scale up
  const bigBand = (lines, y, label) => {
    const MAX = 36, out = [];
    const split = (l, max) => { const r = []; let cur = ""; for (const w of l.split(" ")) { const t = cur ? cur + " " + w : w; if (t.length > max && cur) { r.push(cur); cur = w; } else cur = t; } if (cur) r.push(cur); return r; };
    for (const l of lines) { const n = split(l, MAX).length; let m = MAX; while (m > 12 && split(l, m - 1).length === n) m--; out.push(...split(l, m)); }
    const sm = document.createElement("canvas"); sm.width = 150; sm.height = out.length * 8 + 5; const q = V.painter(sm, "#000000", "#ffffff");
    const col = TAG[Object.keys(TAG).find(k => lines[1].indexOf(k) === 0)];
    q.fill(0, 0, sm.width, sm.height, col ? col[0] : "#ffffff");
    out.forEach((l, i) => q.text(l, Math.round((150 - q.tw(l)) / 2), 4 + i * 8, 1, col ? col[1] : "#000000"));
    const k = out.length > 4 ? 6 : 7, w = sm.width * k, h = sm.height * k; g.imageSmoothingEnabled = false; g.drawImage(sm, (1080 - w) / 2, y, w, h); g.strokeStyle = INK; g.lineWidth = 4; g.strokeRect((1080 - w) / 2, y, w, h);
    return y + h;
  };
  const frame = tau => {
    head();
    if (tau >= C.endStart) {
      txt("Every claim has a label", 540, 520, '600 54px "Pixelify Sans"');
      Object.entries(TAG).forEach(([n, c], i) => { g.fillStyle = c[0]; g.fillRect(290, 580 + i * 104, 500, 80); g.strokeStyle = INK; g.lineWidth = 3; g.strokeRect(290, 580 + i * 104, 500, 80); txt(n, 540, 635 + i * 104, '600 42px "Pixelify Sans"', c[1]); });
      txt("Sources, limits and the full tour:", 540, 1200, '400 46px "Literata"'); txt("fridge-water.ownhealth.bio", 540, 1285, '600 58px "Literata"');
      txt("Illustrations of a hypothesis, not measurements.", 540, 1400, '400 36px "Literata"'); txt("Not medical advice. Narration is a synthetic voice.", 540, 1452, '400 36px "Literata"');
      ["Narration: Chatterbox, voice modelled on Kokoro af_heart.", "Groan: Mike Koenig, soundbible.com/831-Groan.html,", "CC BY 3.0, trimmed, faded and played at other speeds.", "Sip and swallow: odditonic, freesound.org/s/194808, CC0."].forEach((l, i) => txt(l, 540, 1560 + i * 40, '400 28px "Literata"', "#5b5b55"));
      return;
    }
    const card = C.cards.find(c => tau >= c.start && tau < c.end);
    if (card) { txt(card.no, 540, 800, '600 76px "Pixelify Sans"'); wrap(card.title, '600 58px "Literata"', 940).forEach((l, k) => txt(l, 540, 930 + k * 82, '600 58px "Literata"')); return; }
    const { e, first, T } = timeAt(tau);
    txt(C.titles[e.key], 540, 266, '400 38px "Pixelify Sans"'); txt(V.titles[e.key], 540, 306, '400 30px "Pixelify Sans"', "#5b5b55");
    chain(V.CHAIN[e.key] ?? -1);
    window.__band = null;
    const pic = V.renderFrame(e.key, T, true, 6), band = window.__band;
    const [sx, sw] = CROP[e.key] || [0, 320], sh = band ? 168 : 200, dh = Math.round(sh * 1080 / sw);
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high"; g.drawImage(pic, sx * 6, 0, sw * 6, sh * 6, 0, 492, 1080, dh);
    g.fillStyle = INK; g.fillRect(0, 488, 1080, 4); g.fillRect(0, 492 + dh, 1080, 4);
    let below = 492 + dh + 4; if (band) below = bigBand(band, below + 14, e.key);
    const top = below + 78, room = 1760 - below;
    let size = 54, ls = wrap(V.NARR[e.key][e.i], `400 ${size}px "Literata"`, 980);
    while (ls.length * size * 1.34 > room - 24 && size > 34) { size -= 1; ls = wrap(V.NARR[e.key][e.i], `400 ${size}px "Literata"`, 980); }
    if (tau >= first.start) ls.forEach((l, k) => txt(l, 540, top + k * size * 1.34, `400 ${size}px "Literata"`));
    txt("fridge-water.ownhealth.bio", 540, 1815, '600 36px "Literata"'); txt("A hypothesis under test, not medical advice", 540, 1862, '400 28px "Literata"', "#5b5b55");
  };
  await fetch("/info", { method: "POST", body: JSON.stringify({ fontsOk }) });
  for (let n = 0; n < C.nframes; n++) {
    frame(C.taus ? C.taus[n] : n / C.fps);
    const blob = await new Promise(r => cv.toBlob(r, "image/png"));
    await fetch("/frame/" + n, { method: "POST", body: blob });
  }
  if (!C.taus) { const fx = await window.__sfx(C, timeAt, C.total); await fetch("/info", { method: "POST", body: JSON.stringify(fx) }); }
  await fetch("/done", { method: "POST", body: "" });
});
</script>
'''
harness = (page + comp.replace('__CFG__', json.dumps(CFG))).encode()

done, info, err = threading.Event(), {}, []
fxbus = np.zeros((2, int(total * RATE) + RATE * 3), dtype='float32')
VID, enc, seen = WORK + '/video-only.mp4', {}, [0, time.time()]
if not STILLS:
    enc['c'] = av.open(VID, 'w'); v = enc['v'] = enc['c'].add_stream('libx264', rate=30)
    v.width, v.height, v.pix_fmt = 1080, 1920, 'yuv420p'; v.options = {'crf': '19', 'preset': 'medium', 'tune': 'animation', 'colorspace': 'bt709', 'color_primaries': 'bt709', 'color_trc': 'bt709'}
def take(n, body):
    if STILLS: open(f'{WORK}/frames/{n:06d}.png', 'wb').write(body); return
    assert n == seen[0], (n, seen[0])
    dec = av.CodecContext.create('png', 'r')
    frame = dec.decode(av.Packet(body)) or dec.decode(None)
    base = frame[0].reformat(format='yuv420p', dst_colorspace='ITU709')
    for j in range(2):
        base.pict_type = 0; base.pts = 2 * n + j; base.time_base = Fraction(1, 30)
        for p in enc['v'].encode(base): enc['c'].mux(p)
    seen[0] += 1
    if n % 1500 == 0: print(f'frame {n}/{nframes}  {time.time() - seen[1]:.0f}s', flush=True)
class H(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith('/_harness.html'):
            self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.send_header('Content-Length', str(len(harness))); self.end_headers(); self.wfile.write(harness)
        else: super().do_GET()
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        m = re.fullmatch(r'/frame/(\d+)', self.path)
        s_ = re.fullmatch(r'/sfx/(\d+)', self.path)
        if m: take(int(m.group(1)), body)
        elif s_:
            fx = np.frombuffer(body, dtype='float32'); half = len(fx) // 2; fx = np.stack([fx[:half], fx[half:]])
            a = int(s_.group(1)); n_ = min(fx.shape[1], fxbus.shape[1] - a); fxbus[:, a:a + n_] += fx[:, :n_]
        elif self.path == '/info': info.update(json.loads(body))
        elif self.path == '/done': done.set()
        self.send_response(204); self.end_headers()
srv = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(H, directory=ROOT))
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f'http://127.0.0.1:{srv.server_address[1]}/_harness.html'
log = open(WORK + '/chromium.log', 'w')
br = subprocess.Popen(['chromium-browser', '--headless', '--disable-gpu', '--no-first-run', '--mute-audio', '--remote-debugging-port=0', '--enable-logging=stderr', url], stdout=log, stderr=log)
print(f'rendering {nframes} frames, {total / 60:.1f} min of video, {len(KEYS)} pictures', flush=True)
ok = done.wait(timeout=5 * 3600)
try: br.terminate()
except PermissionError: print('note: could not close the headless browser (snap sandbox); close pid', br.pid, flush=True)
srv.shutdown()
if not ok: sys.exit('renderer did not finish; see ' + WORK + '/chromium.log')
print('frames done; fonts loaded:', info.get('fontsOk'), flush=True)
if STILLS: sys.exit(0)

# ---- audio track, subtitles, final file
for p_ in enc['v'].encode(None): enc['c'].mux(p_)
enc['c'].close()
mix = np.zeros(int(total * RATE) + RATE // 10, dtype='float32')
for at, c in audio_at:
    a = int(at * RATE); mix[a:a + len(c)] += c
voice = mix * 0.7
fx = fxbus[:, :len(mix)]
print('effects: peak %.3f rms %.4f, voice rms %.4f; cues fired %s; recordings %s; act chunks %s' % (np.abs(fx).max(), np.sqrt((fx**2).mean()), np.sqrt((voice**2).mean()), info.get('fired'), info.get('rec'), info.get('groups')), flush=True)
mix = np.stack([voice, voice]) + fx
mix *= 0.89 / max(1e-6, float(np.abs(mix).max()))
src = av.open(VID); cont = av.open(OUT, 'w', options={'movflags': 'faststart'})
vout = cont.add_stream_from_template(src.streams.video[0])
au = cont.add_stream('aac', rate=RATE); au.layout = 'stereo'; au.bit_rate = 160000
pos = [0]
def audio_until(sec):
    while pos[0] < mix.shape[1] and pos[0] / RATE <= sec:
        chunk = mix[:, pos[0]:pos[0] + 1024]
        f = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk.astype('float32')), format='fltp', layout='stereo'); f.sample_rate = RATE; f.pts = pos[0]; f.time_base = Fraction(1, RATE)
        for p_ in au.encode(f): cont.mux(p_)
        pos[0] += 1024
for pkt in src.demux(src.streams.video[0]):
    if pkt.dts is None: continue
    audio_until(float(pkt.dts * pkt.time_base))
    pkt.stream = vout; cont.mux(pkt)
audio_until(1e9)
for p_ in au.encode(None): cont.mux(p_)
cont.close(); src.close(); os.remove(VID)
a = page.index('const NARR = {'); b = page.index('\n};', a) + 3
open(WORK + '/narr.js', 'w').write(page[a:b] + '\nprocess.stdout.write(JSON.stringify(NARR))')
NARR = json.loads(subprocess.check_output(['node', WORK + '/narr.js']))
ts = lambda x: '%02d:%02d:%02d,%03d' % (x // 3600, x % 3600 // 60, x % 60, round(x * 1000) % 1000)
open(os.path.splitext(OUT)[0] + '.srt', 'w', encoding='utf-8').write(''.join(
    f"{n}\n{ts(e['start'])} --> {ts(e['start'] + e['dur'])}\n{NARR[e['key']][e['i']]}\n\n" for n, e in enumerate(timeline, 1)))
marks, last = [], None
for e in timeline:
    if TITLES[e['key']] != last:
        last = TITLES[e['key']]; at = 0 if not marks else e['start']; marks.append('%d:%02d %s' % (at // 60, at % 60, last.split(': ', 1)[-1]))
open(os.path.splitext(OUT)[0] + '.chapters.txt', 'w', encoding='utf-8').write('\n'.join(marks) + '\n')
json.dump(dict(timeline=timeline, cards=cards, endStart=end_start, total=total), open(WORK + '/timeline.json', 'w'), indent=1)
print('wrote', OUT, os.path.getsize(OUT), 'bytes', flush=True)
