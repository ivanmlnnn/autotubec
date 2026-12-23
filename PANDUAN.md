# Panduan IVTECH AutoTube

## Cara kerja sehari-hari (tanpa komputer, tanpa API key)

1. Video dibuat otomatis sekitar **09:00 dan 17:00 WIB**.
2. Buka https://github.com/ivanmlnnn/autotubec/actions , pilih run hijau terbaru.
3. Gulir ke **Artifacts**, unduh **video** (zip), ekstrak. Isinya: `video.mp4`, `thumbnail.jpg`, `metadata.txt`.
4. **Tonton dan cek fakta**, lalu unggah sendiri ke YouTube. Salin judul, deskripsi, dan tag dari `metadata.txt`.
5. Artifact hanya disimpan 7 hari. Unduh sebelum itu.

## Membuat video dari cerita sendiri

Actions > **Produksi Shorts** > **Run workflow**, lalu isi:

| Kolom | Isi |
|---|---|
| Judul | Judul video. Jika sama persis dengan judul naskah stok, naskah stok dipakai. |
| Cerita | 80-110 kata. Satu kalimat = satu adegan. Latar dan gerak tokoh dipilih dari kata di kalimat. |
| Hook | Kalimat pembuka (opsional). Hindari salam dan perkenalan. |
| Kategori, Latar, Gaya | Biarkan *otomatis*, atau paksa satu latar/stickman. |

Kata yang dikenali, contoh: meletus, tsunami, candi, laut, hutan, malam, laut dalam, membatu, berdoa, menyelam.
Pakaian mengikuti daerah di cerita (Jawa, Minang, Nusa Tenggara, Yunani). Selain itu pakaian umum.

## Jika video gagal atau tidak muncul

| Gejala | Arti dan solusi |
|---|---|
| Run merah, "Video tanpa suara" | Suara Piper gagal diunduh. Jalankan ulang run. |
| Run merah, pesan lain | Buka run, klik langkah "Buat video", salin baris merah, kirim ke saya. |
| Metadata berawal "NASKAH INI DIPUTAR ULANG" | Stok naskah habis, naskah lama diputar lagi. Jangan unggah dobel; tambah naskah. |
| Tidak ada run baru | GitHub mematikan jadwal repo setelah 60 hari tanpa aktivitas. Tekan Run workflow sekali. |
| Run terlambat | Normal; jadwal GitHub bisa mundur puluhan menit. |

## Menambah naskah stok

Edit `content/naskah.json`. Tiap adegan: `["kalimat", "idle", "latar", "adegan"]`. Total 70-110 kata per video
(kurang dari 30 detik gagal QC). Adegan yang tersedia: flee, swept, mourn, boom, watch, travel, build, dig, meet,
reject, pray, stone, queen, sink, sail, komodo, bite, dragonrun, celebrate, cold, medusa, gaze, hero, dive, fish.

## Yang perlu Anda ketahui

- Fakta di naskah stok ditulis tanpa dicek ke sumber. Periksa sebelum unggah.
- Visual: lanskap 3D ilustratif buatan Python dan tokoh sederhana, bukan footage asli.
- Upload YouTube sengaja manual. Upload via API dari project yang belum diaudit Google akan terkunci private.
- Lisensi suara Piper: cek sebelum monetisasi.
