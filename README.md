# IVTECH AUTOTUBE

Manajer produksi YouTube Shorts dengan editor workflow berbasis node.

## Menjalankan

Docker (belum pernah di-build/diuji):

    cp .env.example .env      # isi ADMIN_PASSWORD dan lainnya
    docker compose up --build

Tanpa Docker (butuh Python 3.11+, ffmpeg dengan libass, font DejaVu):

    pip install -r requirements.txt
    set -a; . ./.env; set +a
    python -m app             # http://localhost:8000
    python -m pytest -q       # perlu pytest

Server bawaan Flask hanya untuk satu pengguna. Untuk akses dari internet, pasang reverse proxy HTTPS
dan set `PUBLIC_URL=https://...` (cookie menjadi Secure).

Vercel tidak cocok: aplikasi butuh proses worker yang hidup terus, ffmpeg/Blender, dan disk permanen.
Pakai VPS atau komputer sendiri.

## Cara pakai

1. Salin `.env.example` menjadi `.env`, isi `ADMIN_PASSWORD` (min. 10 karakter) dan `GEMINI_API_KEY`.
2. Jalankan `docker compose up --build`, buka `http://localhost:8000`, masuk.
3. Buka "Jalankan workflow ini", isi topik, hook, dan naskah (80-120 kata), lalu Jalankan.
4. Tunggu status `waiting_approval`, tonton videonya, lalu Setujui atau Tolak.
5. Dubbing sendiri: buka kartu "Dubbing pakai suara sendiri" dan unggah rekaman.

Agar naskah ditulis otomatis dengan key yang sama:
`LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `LLM_API_KEY=<key>`, dan
`LLM_MODEL=<model teks Gemini yang tersedia di akun Anda>`.

## Menyiapkan integrasi

| Integrasi | Cara |
|---|---|
| LLM | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`. Tanpa LLM, isi naskah manual. |
| Suara Indonesia | Unduh `id_ID-news_tts-medium.onnx` dan `.onnx.json` dari `rhasspy/piper-voices` (Hugging Face) ke `models/`. Cek lisensi suara sebelum monetisasi. |
| Google OAuth | Google Cloud: aktifkan YouTube Data API v3 dan YouTube Analytics API, buat OAuth client "Web application", redirect URI `<PUBLIC_URL>/oauth/callback`. Lalu Pengaturan > Hubungkan YouTube. |
| Tren | Google Trends RSS (tanpa key); `YOUTUBE_API_KEY` opsional. |

**Penting:** video yang diunggah lewat project API yang belum lolos audit YouTube dikunci private.
Ajukan audit sebelum mengandalkan publikasi terjadwal.

## Keamanan

- Upload selalu `private`. Publikasi terjadwal hanya bila Anda mengisi jadwal saat menyetujui.
- Node upload mengecek persetujuan di database dan hash video; menghapus node approval tidak melewatinya.
- Token OAuth dienkripsi; password admin wajib; semua perubahan butuh token CSRF.

## Arsitektur

- `app/engine.py`: DAG persisten di SQLite (lease, heartbeat, retry, pause/resume, recovery).
- `app/content.py`, `app/media.py`, `app/youtube.py`: fungsi nyata tiap node.
- `app/render3d.py`: renderer 3D sederhana (CPU). `blender/stickman.py`: dipakai otomatis bila Blender ada.
- `app/server.py`: API dan autopilot (default mati; 09:00 dan 17:00 WIB).

## Status (jujur)

| Bagian | Status |
|---|---|
| Engine, approval, renderer bawaan, subtitle, SFX, musik, QC, UI | Diuji |
| YouTube upload/jadwal | Diuji hanya dengan server tiruan; belum dengan Google |
| OAuth, analytics, LLM, Google Trends, Wikipedia | Kode ada, belum diuji ke layanan asli |
| Dubbing dari rekaman | Diuji |
| Gemini TTS | Diuji hanya dengan respons tiruan |
| Piper, Blender, Docker | Belum diuji |

Belum ada: Neon/PostgreSQL (saat ini SQLite), CTR thumbnail, lip sync, banyak karakter dalam satu adegan,
pembersihan otomatis file lama di `data/runs/`.


## Offline Hidden Gem Story Engine

Workflow produksi dapat membuat cerita tanpa LLM/API generatif. Jika `GEMINI_API_KEY` tidak tersedia dan kolom Judul, Cerita, serta Hook dibiarkan kosong, AutoTube memilih topik yang belum dipakai dari `content/hidden_gems.json`.

- `app/offline_story.py` memilih topik, variasi hook, fakta editorial, dan penutup menggunakan template lokal.
- `content/hidden_gems.json` menyimpan fakta, kategori, jenis cerita, dan tautan sumber untuk setiap topik.
- `app/content.py` memakai daftar sumber lokal pada mode ini dan tidak menghubungi layanan riset eksternal.
- Tidak ada model bahasa tersembunyi: mesin ini menyusun naskah dari fakta yang sudah ditulis dan ditinjau, bukan menghasilkan pengetahuan baru seperti ChatGPT.
- Cerita berulang dihindari memakai `data/history.json`. Jika semua topik habis, sistem memberi peringatan bahwa topik akan diulang.
- Tautan sumber disertakan pada metadata/deskripsi; editor tetap wajib memeriksa klaim dan sumber sebelum menyetujui video.

Untuk menjalankan mode ini, kosongkan input Judul, Cerita, dan Hook di GitHub Actions. Kategori boleh dipilih.


## Profil narator AutoTube

Default workflow GitHub Actions memakai Piper lokal dengan model suara Indonesia `id_ID-news_tts-medium`, sehingga pembuatan dubbing tidak bergantung pada layanan TTS eksternal. Profil yang dituju: narator pria dewasa, artikulasi jelas, hangat, natural, dan tempo sedikit tenang. Jika memilih Edge TTS secara manual, profil pria memakai `id-ID-ArdiNeural`.

Suara ini adalah karakter narator orisinal dengan kualitas umum yang mirip narasi asisten yang jernih dan komunikatif; bukan salinan atau kloning identitas suara ChatGPT. Model Piper perlu dicek lisensinya sebelum monetisasi. Ketersediaan model tidak membuktikan hasil suara sudah cocok: dengarkan hasil render pertama dan sesuaikan model/tempo bila perlu.
