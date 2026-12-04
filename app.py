"""LURA - backend aplikasi musik bergaya YouTube Music, memakai ytmusicapi.

Jalankan:  python app.py   ->  buka http://localhost:5000
"""
import collections
import concurrent.futures as cf
import functools
import json
import re
import shutil
import threading
import time

from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, Response, jsonify, request, stream_with_context
from ytmusicapi import YTMusic

try:  # opsional: tanpa yt-dlp, LURA tetap jalan memakai pemutar YouTube
    import yt_dlp
except ImportError:
    yt_dlp = None

app = Flask(__name__, static_folder="static", static_url_path="")

# Mode tanpa login (cukup untuk search, album, artis, playlist, lirik, chart).
# Bahasa Indonesia belum didukung ytmusicapi, jadi bahasa 'en' + lokasi ID.
yt = YTMusic(language="en", location="ID")


def cached(ttl=300):
    """Cache sederhana di memori supaya tidak membebani YouTube."""
    def deco(fn):
        store = {}

        @functools.wraps(fn)
        def wrap(*args):
            now = time.time()
            if args in store and now - store[args][0] < ttl:
                return store[args][1]
            value = fn(*args)
            store[args] = (now, value)
            return value
        return wrap
    return deco


@app.errorhandler(Exception)
def on_error(e):
    return jsonify(error=str(e)), 500


@app.route("/")
def index():
    return app.send_static_file("index.html")


# ---------------------------------------------------------------------------
# Audio langsung (opsional, butuh yt-dlp). Hanya untuk pemakaian pribadi.
# Server mengambil alamat audio lalu meneruskannya (proxy) ke browser,
# lengkap dengan dukungan seek (Range).
# ---------------------------------------------------------------------------
VID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
MIME = {"m4a": "audio/mp4", "mp4": "audio/mp4", "webm": "audio/webm", "opus": "audio/ogg"}
_stream_cache = {}


def _ydl_opts(fast=False):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "format": "bestaudio[ext=m4a]/bestaudio/best",
    }
    # yt-dlp terbaru butuh runtime JavaScript untuk YouTube (deno atau node)
    if not shutil.which("deno") and shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
    if fast:  # klien tanpa tantangan JavaScript: jauh lebih cepat di HP
        opts["extractor_args"] = {"youtube": {"player_client": ["android_vr"]}}
    return opts


STREAM_TTL = 4 * 3600  # alamat audio YouTube berlaku sekitar 6 jam
_extract_pool = cf.ThreadPoolExecutor(2, thread_name_prefix="lura-ydl")
_ydl_local = threading.local()  # YoutubeDL dipakai ulang per thread, bukan dibuat tiap lagu
_inflight = {}
_inflight_lock = threading.Lock()
_diag = {"fast_fail": 0, "fast_off": False, "recent": collections.deque(maxlen=12)}


def _run_extract(vid, fast):
    attr = "fast" if fast else "std"
    ydl = getattr(_ydl_local, attr, None)
    if ydl is None:
        ydl = yt_dlp.YoutubeDL(_ydl_opts(fast))
        setattr(_ydl_local, attr, ydl)
    info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    return {
        "url": info["url"],
        "headers": dict(info.get("http_headers") or {}),
        "ext": info.get("ext", "m4a"),
    }


def _url_ok(data):
    """Pastikan alamat audio benar-benar bisa dibuka sebelum dipakai."""
    try:
        h = dict(data["headers"])
        h["Range"] = "bytes=0-1"
        r = requests.get(data["url"], headers=h, stream=True, timeout=8)
        ok = r.status_code in (200, 206)
        r.close()
        return ok
    except Exception:
        return False


def _extract(vid, std_only=False):
    t0 = time.time()
    data, route, err = None, "biasa", ""
    if not _diag["fast_off"] and not std_only:
        try:
            data = _run_extract(vid, True)
            if not _url_ok(data):
                raise RuntimeError("alamat ditolak")
            route = "cepat"
        except Exception as e:  # jalur cepat gagal -> jalur biasa
            data, err = None, str(e)[:80]
            _diag["fast_fail"] += 1
            if _diag["fast_fail"] >= 3:  # gagal 3x berturut-turut: matikan sampai server dimulai ulang
                _diag["fast_off"] = True
    if data is None:
        data = _run_extract(vid, False)
    data["route"] = route
    took = time.time() - t0
    if len(_stream_cache) > 200:
        _stream_cache.clear()
    _stream_cache[vid] = (time.time(), data)
    _diag["recent"].append({"id": vid, "detik": round(took, 1), "jalur": route, "jalur_cepat_error": err})
    print(f"[LURA] audio {vid} siap dalam {took:.1f} detik (jalur {route})", flush=True)
    return data


def _stream_future(vid):
    """Ambil alamat audio; permintaan ganda untuk lagu yang sama digabung jadi satu."""
    hit = _stream_cache.get(vid)
    if hit and time.time() - hit[0] < STREAM_TTL:
        f = cf.Future()
        f.set_result(hit[1])
        return f
    with _inflight_lock:
        f = _inflight.get(vid)
        if f is None:
            f = _extract_pool.submit(_extract, vid)
            _inflight[vid] = f
            f.add_done_callback(lambda _f, v=vid: _inflight.pop(v, None))
        return f


_last_err = {}


def _stream_info(vid):
    try:
        return _stream_future(vid).result(timeout=90)
    except Exception as e:
        _last_err[vid] = str(e).replace("\n", " ")[:200]
        raise


@app.route("/api/prefetch/<vid>")
def prefetch(vid):
    """Siapkan alamat audio lagu berikutnya di latar belakang (tidak ditunggu)."""
    if yt_dlp is None or not VID_RE.match(vid):
        return jsonify(ok=False), 400
    _stream_future(vid)
    return jsonify(ok=True), 202


@app.route("/api/diag")
def diag():
    ver = None
    if yt_dlp is not None:
        try:
            ver = yt_dlp.version.__version__
        except Exception:
            pass
    return jsonify(
        yt_dlp=ver, node=shutil.which("node"), deno=shutil.which("deno"),
        jalur_cepat_nonaktif=_diag["fast_off"], gagal_beruntun=_diag["fast_fail"],
        cache=len(_stream_cache), terakhir=list(_diag["recent"]),
    )


@app.route("/api/capabilities")
def capabilities():
    return jsonify(ytdlp=yt_dlp is not None)


CHUNK = 4 * 1024 * 1024  # YouTube sering menolak rentang besar/terbuka pada alamat dari klien cepat


def _clamp_range(rng):
    rng = rng or "bytes=0-"
    m = re.match(r"bytes=(\d*)-(\d*)$", rng)
    if not m or m.group(1) == "":
        return rng
    start = int(m.group(1))
    upper = start + CHUNK - 1
    end = upper if m.group(2) == "" else min(int(m.group(2)), upper)
    return f"bytes={start}-{end}"


def _open_upstream(data, rng):
    headers = dict(data["headers"])
    headers["Range"] = _clamp_range(rng)
    return requests.get(data["url"], headers=headers, stream=True, timeout=20)


@app.route("/api/why/<vid>")
def why(vid):
    """Alasan gagal terakhir untuk sebuah lagu (tanpa mengulang ekstraksi)."""
    return jsonify(error=_last_err.get(vid))


@app.route("/api/audio/<vid>")
def audio(vid):
    if yt_dlp is None:
        return jsonify(error="yt-dlp belum terpasang"), 501
    if not VID_RE.match(vid):
        return jsonify(error="id video tidak valid"), 400
    rng = request.headers.get("Range")
    data = _stream_info(vid)
    up = _open_upstream(data, rng)
    if up.status_code >= 400 and data.get("route") == "cepat":
        # jalur cepat ditolak saat dipakai -> catat, lalu ulangi sekali dengan jalur biasa
        up.close()
        _stream_cache.pop(vid, None)
        _diag["fast_fail"] += 1
        if _diag["fast_fail"] >= 3:
            _diag["fast_off"] = True
        data = _extract_pool.submit(_extract, vid, True).result(timeout=90)
        up = _open_upstream(data, rng)
    if up.status_code >= 400:
        _stream_cache.pop(vid, None)
        up.close()
        msg = f"sumber menolak ({up.status_code})"
        _last_err[vid] = msg
        return jsonify(error=msg), 502
    if data.get("route") == "cepat":
        _diag["fast_fail"] = 0
    _last_err.pop(vid, None)
    out = {
        "Accept-Ranges": "bytes",
        "Content-Type": up.headers.get("Content-Type") or MIME.get(data["ext"], "audio/mp4"),
    }
    for h in ("Content-Length", "Content-Range"):
        if h in up.headers:
            out[h] = up.headers[h]

    def gen():
        try:
            for chunk in up.iter_content(64 * 1024):
                yield chunk
        finally:
            up.close()

    return Response(stream_with_context(gen()), status=up.status_code, headers=out)


# ---------------------------------------------------------------------------
# Terjemahan lirik (endpoint publik Google Translate, tanpa kunci API)
# ---------------------------------------------------------------------------
GT_URL = "https://translate.googleapis.com/translate_a/single"


def _gt(text, target):
    r = requests.post(
        GT_URL,
        params={"client": "gtx", "sl": "auto", "tl": target, "dt": "t"},
        data={"q": text},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=12,
    )
    r.raise_for_status()
    d = r.json()
    out = "".join(seg[0] for seg in (d[0] or []) if seg and seg[0])
    return out, (d[2] if len(d) > 2 else None)


@cached(3600)
def _translate(lines, target):
    idx = [i for i, t in enumerate(lines) if t.strip()]
    texts = [lines[i].strip() for i in idx]
    result = [""] * len(lines)
    chunks, cur, size = [], [], 0
    for k, t in enumerate(texts):
        if cur and size + len(t) > 3500:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(k)
        size += len(t) + 1
    if cur:
        chunks.append(cur)
    lang = None
    for ch in chunks:
        out, lg = _gt("\n".join(texts[k] for k in ch), target)
        lang = lang or lg
        if lang == target:  # sudah berbahasa target, tidak perlu diterjemahkan
            return {"lang": lang, "lines": None}
        parts = out.split("\n")
        if len(parts) != len(ch):  # jumlah baris tidak cocok -> terjemahkan per baris
            with ThreadPoolExecutor(6) as ex:
                parts = [p for p, _ in ex.map(lambda k: _gt(texts[k], target), ch)]
        for k, p in zip(ch, parts):
            result[idx[k]] = p.strip()
    return {"lang": lang, "lines": result}


@app.route("/api/translate", methods=["POST"])
def translate():
    body = request.get_json(silent=True) or {}
    lines = tuple(str(x)[:300] for x in (body.get("lines") or [])[:400])
    target = str(body.get("target") or "id")
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", target):
        target = "id"
    if not any(x.strip() for x in lines):
        return jsonify(lang=None, lines=None)
    return jsonify(_translate(lines, target))


# ---------------------------------------------------------------------------
# Impor playlist Spotify: daftar lagu (judul + artis) dicocokkan ke YouTube Music
# ---------------------------------------------------------------------------
STOP = {"official", "audio", "video", "lyrics", "lyric", "lirik", "feat", "ft", "featuring",
        "remastered", "remaster", "version", "live", "mv", "hd", "clip", "with", "the"}


def _tokens(text):
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", (text or "").lower())
    return {w for w in re.findall(r"[^\W_]+", text) if w not in STOP}


def _track_of(r):
    thumbs = r.get("thumbnails") or []
    return {
        "videoId": r["videoId"],
        "title": r.get("title", ""),
        "artist": ", ".join(a.get("name", "") for a in (r.get("artists") or []) if a.get("name")),
        "thumb": thumbs[-1]["url"] if thumbs else "",
        "dur": r.get("duration") or "",
    }


def _score(title, artist, dur, r):
    tt = _tokens(title)
    rtitle = _tokens(r.get("title", ""))
    if tt and len(tt & rtitle) / len(tt) < 0.5:  # judul harus mirip, bukan sekadar artis yang sama
        return 0.0
    q = tt | _tokens(artist)
    rt = rtitle | _tokens(" ".join(a.get("name", "") for a in (r.get("artists") or [])))
    if not q:
        return 0.0
    score = len(q & rt) / len(q)
    ds = r.get("duration_seconds")
    if dur and ds:
        diff = abs(ds - dur)
        score += 0.25 if diff <= 4 else (0.1 if diff <= 10 else -0.2)
    return score


@cached(3600)
def _match_one(title, artist, dur):
    best, best_score = None, 0.0
    for flt in ("songs", "videos"):
        try:
            found = yt.search(f"{title} {artist}".strip(), filter=flt, limit=5)
        except Exception:
            found = []
        for r in found:
            if not r.get("videoId"):
                continue
            sc = _score(title, artist, dur, r)
            if sc > best_score:
                best, best_score = r, sc
        if best_score >= 0.6:
            break
    return {"match": _track_of(best) if best and best_score >= 0.5 else None}


@app.route("/api/match", methods=["POST"])
def match():
    items = (request.get_json(silent=True) or {}).get("items") or []
    items = items[:25]

    def run(it):
        try:
            dur = int(float(it.get("dur") or 0))
        except (TypeError, ValueError):
            dur = 0
        return _match_one(str(it.get("title", ""))[:150], str(it.get("artist", ""))[:120], dur)

    with cf.ThreadPoolExecutor(4) as ex:
        return jsonify(results=list(ex.map(run, items)))


SP_RE = re.compile(r"(?:open\.spotify\.com/(?:intl-[a-z]{2}/)?playlist/|spotify:playlist:)([A-Za-z0-9]{10,30})")


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


@app.route("/api/spotify")
def spotify():
    """Ambil daftar lagu dari tautan playlist Spotify PUBLIK (halaman embed, tidak resmi)."""
    m = SP_RE.search(request.args.get("url", ""))
    if not m:
        return jsonify(error="Tautan playlist Spotify tidak dikenali"), 400
    r = requests.get(
        f"https://open.spotify.com/embed/playlist/{m.group(1)}",
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}, timeout=12,
    )
    if not r.ok:
        return jsonify(error=f"Spotify menolak permintaan ({r.status_code}). Pastikan playlist publik."), 502
    blob = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    if not blob:
        return jsonify(error="Format halaman Spotify berubah, tautan tidak bisa dibaca."), 502
    data = json.loads(blob.group(1))
    tracks, name = [], None
    for node in _walk(data):
        tl = node.get("trackList")
        if isinstance(tl, list) and tl:
            for t in tl:
                if isinstance(t, dict) and t.get("title"):
                    tracks.append({
                        "title": str(t["title"]).replace("\xa0", " "),
                        "artist": str(t.get("subtitle") or "").replace("\xa0", " "),
                        "dur": int((t.get("duration") or 0) / 1000),
                    })
            name = node.get("name") or node.get("title")
            break
    if not tracks:
        return jsonify(error="Tidak ada lagu yang terbaca dari tautan itu."), 502
    return jsonify(name=name or "Playlist Spotify", tracks=tracks, truncated=len(tracks) >= 100)


FILTERS = {"songs", "videos", "albums", "artists", "playlists"}


@cached(120)
def _search(q, f):
    return yt.search(q, filter=f or None, limit=30)


@app.route("/api/search")
def search():
    q = request.args.get("q", "").strip()
    f = request.args.get("filter", "")
    if not q:
        return jsonify([])
    return jsonify(_search(q, f if f in FILTERS else ""))


@app.route("/api/suggest")
def suggest():
    q = request.args.get("q", "").strip()
    return jsonify(yt.get_search_suggestions(q) if q else [])


@cached(600)
def _home():
    try:
        sections = yt.get_home(limit=4)
        if sections:
            return {"sections": sections}
    except Exception:
        pass
    charts = yt.get_charts("ID")
    sections = []
    for key, title in (("songs", "Lagu teratas"), ("videos", "Video teratas"),
                       ("artists", "Artis teratas"), ("trending", "Sedang tren")):
        block = charts.get(key)
        items = block.get("items") if isinstance(block, dict) else block
        if items:
            sections.append({"title": title, "contents": items})
    return {"sections": sections}


@app.route("/api/home")
def home():
    return jsonify(_home())


DEFAULT_RECS = [
    ("Hits Indonesia", "top hits indonesia"),
    ("Santai", "lagu santai chill"),
    ("Semangat olahraga", "workout semangat"),
    ("Fokus belajar", "fokus belajar instrumental"),
]


@cached(900)
def _recommend(seeds):
    """Rekomendasi playlist: artis favorit pengguna + pilihan umum (dicari paralel)."""
    jobs = [(f"Karena Anda suka {sd}", f"{sd} playlist") for sd in seeds]
    jobs += [(f"Pilihan LURA: {lb}", q) for lb, q in DEFAULT_RECS[: max(0, 4 - len(seeds)) + 1]]

    def run(job):
        try:
            return yt.search(job[1], filter="playlists", limit=10)
        except Exception:
            return []

    with cf.ThreadPoolExecutor(5) as ex:
        results = list(ex.map(run, jobs))
    sections = [{"title": j[0], "contents": r} for j, r in zip(jobs, results) if r]
    return {"sections": sections[:4]}


@app.route("/api/recommend")
def recommend():
    seeds = tuple(x.strip() for x in request.args.get("seeds", "").split("|") if x.strip())[:3]
    return jsonify(_recommend(seeds))


@cached(600)
def _album(bid):
    return yt.get_album(bid)


@app.route("/api/album/<bid>")
def album(bid):
    return jsonify(_album(bid))


@cached(600)
def _artist(cid):
    return yt.get_artist(cid)


@app.route("/api/artist/<cid>")
def artist(cid):
    return jsonify(_artist(cid))


@cached(600)
def _playlist(pid):
    return yt.get_playlist(pid, limit=100)


@app.route("/api/playlist/<pid>")
def playlist(pid):
    return jsonify(_playlist(pid))


@cached(600)
def _watch(vid):
    return yt.get_watch_playlist(videoId=vid, limit=25)


@app.route("/api/watch/<vid>")
def watch(vid):
    return jsonify(_watch(vid))


def _field(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


@cached(1800)
def _lyrics(bid):
    """Lirik dari YouTube Music; bila tersedia, lengkap dengan penanda waktu (ms)."""
    try:
        res = yt.get_lyrics(bid, timestamps=True)
    except TypeError:  # ytmusicapi lama tanpa parameter timestamps
        res = yt.get_lyrics(bid)
    if not res:
        return {"lyrics": None, "lines": None}
    body, source = res.get("lyrics"), res.get("source")
    if isinstance(body, list):
        lines = [{"t": int(_field(x, "start_time", 0) or 0), "text": _field(x, "text", "") or ""} for x in body]
        return {"lyrics": "\n".join(x["text"] for x in lines), "lines": lines, "source": source, "synced": True}
    return {"lyrics": body, "lines": None, "source": source, "synced": False}


@app.route("/api/lyrics/<bid>")
def lyrics(bid):
    return jsonify(_lyrics(bid))


# Cadangan: lirik berpenanda waktu dari LRCLIB (gratis, tanpa kunci API)
LRC_TS = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def _parse_lrc(text):
    lines = []
    for raw in text.splitlines():
        stamps = LRC_TS.findall(raw)
        if not stamps:
            continue
        content = LRC_TS.sub("", raw).strip()
        for m, sec in stamps:
            lines.append({"t": int((int(m) * 60 + float(sec)) * 1000), "text": content})
    lines.sort(key=lambda x: x["t"])
    return lines


@cached(3600)
def _lrclib(title, artist, dur):
    headers = {"User-Agent": "LURA personal music player"}
    for params in ({"track_name": title, "artist_name": artist}, {"q": f"{artist} {title}".strip()}):
        try:
            r = requests.get("https://lrclib.net/api/search", params=params, headers=headers, timeout=8)
            items = r.json() if r.ok else []
        except Exception:
            continue
        cands = [i for i in items if i.get("syncedLyrics")]
        if dur:  # hindari versi lagu lain yang waktunya tidak cocok
            cands = [i for i in cands if abs((i.get("duration") or 0) - dur) <= 10]
            cands.sort(key=lambda i: abs((i.get("duration") or 0) - dur))
        if cands:
            lines = _parse_lrc(cands[0]["syncedLyrics"])
            if lines:
                return {"lines": lines, "lyrics": "\n".join(x["text"] for x in lines), "source": "LRCLIB", "synced": True}
    return {"lines": None, "lyrics": None}


@app.route("/api/lrc")
def lrc():
    title = request.args.get("title", "").strip()
    artist = request.args.get("artist", "").strip()
    try:
        dur = int(float(request.args.get("dur") or 0))
    except ValueError:
        dur = 0
    if not title:
        return jsonify({"lines": None, "lyrics": None})
    return jsonify(_lrclib(title, artist, dur))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
