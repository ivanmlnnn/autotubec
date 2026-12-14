# Automasi gratis lewat GitHub Actions (tanpa komputer)

Dua kali sehari (sekitar 09:00 dan 17:00 WIB): riset, naskah, dubbing Piper, render, kirim ke Telegram.
Anda menonton, lalu mengunggah sendiri dari aplikasi YouTube. Itu sekaligus persetujuannya.

1. Simpan kode ini di repo GitHub.
2. Repo > Settings > Secrets and variables > Actions > New repository secret:
   - `GEMINI_API_KEY` (Google AI Studio)
   - `TELEGRAM_BOT_TOKEN` (buat bot lewat @BotFather)
   - `TELEGRAM_CHAT_ID` (kirim pesan ke bot Anda, lalu buka `https://api.telegram.org/bot<TOKEN>/getUpdates`, lihat `chat.id`)
3. Tab Actions > Produksi Shorts > Run workflow untuk percobaan pertama.

Tanpa Telegram, video ada di Artifacts pada halaman run (disimpan 7 hari).
Tanpa GEMINI_API_KEY, isi kolom naskah saat Run workflow; jadwal otomatis akan gagal.

Catatan: jadwal GitHub bisa terlambat. Di repo publik, jadwal mati setelah 60 hari tanpa aktivitas,
dan artifact bisa diunduh pengguna GitHub lain. Jangan taruh key di kode.
