# Automasi gratis lewat GitHub Actions (tanpa komputer)

**Tanpa API key dan tanpa Telegram:** jadwal memakai naskah siap pakai di `content/naskah.json`
(10 video), dubbing Piper, hasilnya diunduh dari Artifacts. Secret di bawah ini semuanya opsional.

Dua kali sehari (sekitar 09:00 dan 17:00 WIB): riset, naskah, dubbing Piper, render, kirim ke Telegram.
Anda menonton, lalu mengunggah sendiri dari aplikasi YouTube. Itu sekaligus persetujuannya.

1. Simpan kode ini di repo GitHub.
2. Repo > Settings > Secrets and variables > Actions > New repository secret:
   - `GEMINI_API_KEY` (Google AI Studio)
   - `TELEGRAM_BOT_TOKEN` (buat bot lewat @BotFather)
   - `TELEGRAM_CHAT_ID` (kirim pesan ke bot Anda, lalu buka `https://api.telegram.org/bot<TOKEN>/getUpdates`, lihat `chat.id`)
3. Tab Actions > Produksi Shorts > Run workflow untuk percobaan pertama.

Tanpa Telegram, video ada di Artifacts pada halaman run (disimpan 7 hari).
Kalau 10 naskah habis, run akan gagal sampai naskah baru ditambahkan.

Catatan: jadwal GitHub bisa terlambat. Di repo publik, jadwal mati setelah 60 hari tanpa aktivitas,
dan artifact bisa diunduh pengguna GitHub lain. Jangan taruh key di kode.

## Membuat video dari cerita sendiri

Actions > Produksi Shorts > **Run workflow**, lalu isi:

- **Judul**
- **Cerita**: 80-110 kata, tiap kalimat menjadi satu adegan. Latar dipilih dari kata di kalimat
  (gunung api, laut, tsunami, danau, candi, desa, hutan, malam, laut dalam).
- **Hook** (opsional), **Kategori**, **Latar** (paksa satu latar), **Gaya** (stickman bila diinginkan).

Visualnya lanskap 3D bergaya ilustrasi yang dibuat dengan Python (bukan footage asli).
Manusia dan hewan belum dimodelkan.
