# LURA – aplikasi musik bergaya YouTube Music (ytmusicapi + Flask)

## Menjalankan
```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Buka http://localhost:5000

## Fitur
- Beranda, pencarian (filter lagu/video/album/artis/playlist), halaman album, artis, playlist.
- **Playlist buatan sendiri**: buat, ubah nama, hapus, tambah/hapus lagu (ikon +). Playlist/album
  dari YouTube Music bisa disimpan ke LURA lewat tombol "Simpan ke LURA".
- **Rekomendasi playlist**: berdasarkan artis yang paling sering muncul di favorit + playlist Anda,
  ditambah pilihan umum LURA. Tampil di Beranda dan halaman Playlist.
- **Acak & ulangi** (mati / satu lagu / semua lagu), antrean, lirik, favorit.
- Ikon SVG (tanpa emoji) dan font Poppins (dimuat dari Google Fonts, butuh internet saat pertama kali).
- Data playlist & favorit disimpan di localStorage browser.

## Audio langsung (opsional, untuk pemakaian pribadi)
Supaya lagu yang diblokir embed tetap bisa diputar dan musik jalan saat layar mati:
```bash
pip install -r requirements-audio.txt
```
- Di Termux, pasang juga `pkg install nodejs` (yt-dlp terbaru butuh runtime JavaScript untuk YouTube).
- Tombol ikon headphone di pemutar bawah mengganti sumber, bergantian 3 mode:
  otomatis (bawaan: mulai cepat lewat pemutar YouTube, lalu pindah ke audio langsung begitu siap),
  pemutar YouTube saja, atau audio langsung saja.
  Kalau satu gagal, LURA otomatis memakai yang lain, lalu melewati lagunya.
- Kalau tiba-tiba semua lagu gagal: `pip install -U yt-dlp` (YouTube sering berubah).
- Tanpa yt-dlp, LURA tetap jalan memakai pemutar YouTube saja.
- Cara ini melanggar ketentuan layanan YouTube. Jangan dipublikasikan/dikomersialkan.

## Impor playlist Spotify
Di halaman **Playlist** ada tombol **Impor Spotify**. Lagu dicocokkan otomatis ke YouTube Music
(judul, artis, dan durasi), lalu disimpan sebagai playlist LURA.
1. **File CSV (paling andal):** ekspor playlist lewat https://exportify.app (login Spotify, tombol Export),
   lalu pilih file CSV-nya. Playlist pribadi pun bisa.
2. **Tautan playlist publik:** cara tidak resmi lewat halaman embed Spotify, maksimal 100 lagu.
   Bisa berhenti bekerja kalau Spotify mengubah halamannya.
3. **Tempel daftar:** satu lagu per baris, format `Judul - Artis`.

## Diagnosa lambat / gagal
Buka http://localhost:5000/api/diag untuk melihat versi yt-dlp, ada tidaknya node, dan waktu
pengambilan audio lagu-lagu terakhir (jalur cepat atau biasa).

## Struktur
```
app.py                 backend Flask + ytmusicapi (+ proxy audio yt-dlp)
requirements-audio.txt yt-dlp (opsional)
static/index.html      kerangka halaman
static/css/style.css   seluruh tampilan
static/js/core.js      helper, favorit, playlist, modal
static/js/player.js    pemutar, acak/ulangi, antrean, lirik
static/js/views.js     halaman, rekomendasi, router
static/js/import.js    impor playlist Spotify
static/js/app.js       inisialisasi
```

## Catatan
- ytmusicapi hanya memberi metadata; audio diputar lewat YouTube IFrame Player (tombol video untuk menampilkan).
- API tidak resmi, bisa berubah: `pip install -U ytmusicapi`. Untuk pemakaian pribadi/belajar.
