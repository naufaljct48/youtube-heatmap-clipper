# YouTube Heatmap Clipper

**Bahasa Indonesia** · [English](README_EN.md)

Temukan bagian video YouTube yang paling sering diputar ulang, sesuaikan potongannya, lalu ekspor hingga **30 klip** sekaligus. Untuk video di komputer, pilih rentangnya langsung di timeline. Pemrosesan berjalan lokal tanpa API key.

[Mulai](#mulai-di-windows) · [Pilih klip](#pilih-klip) · [Subtitle](#subtitle) · [Hasil ekspor](#hasil-ekspor) · [CLI](#cli) · [Kendala umum](#kendala-umum)

![Studio dengan timeline, dua klip terpilih, dan pengaturan ekspor vertikal](images/studio.png)

## Mulai di Windows

Siapkan **Python 3.11** dan Git. Untuk YouTube, pasang juga **Node.js atau Deno**. Buka PowerShell dan jalankan perintah berikut.

```powershell
git clone https://github.com/naufaljct48/youtube-heatmap-clipper.git
cd youtube-heatmap-clipper
.\update-ffmpeg.ps1
.\start.bat
```

- **Sudah punya FFmpeg?** Lewati `update-ffmpeg.ps1` jika `ffmpeg` dan `ffprobe` tersedia di PATH. Gunakan build dengan libx264, AAC dan libass. Skrip Windows x64 memasang versi 9.1 di `.cache/ffmpeg/` setelah memeriksa SHA-256. Aplikasi mengutamakan versi lokal ini.
- **Untuk pemakaian berikutnya**, klik dua kali `start.bat`. Launcher membuat atau memakai ulang `venv`, memasang dependensi utama, dan mencoba memasang Faster-Whisper. Instalasi awal memerlukan internet.
- Buka [Studio](http://127.0.0.1:5000/). Biarkan terminal terbuka selama aplikasi berjalan.

**Coba tanpa URL.** Demo *Alpine Sunset* memakai video tanpa suara dan heatmap simulasi. Klik **Ekspor 1 klip**, lalu putar hasilnya di **Riwayat**. Untuk membuat dua klip seperti pada gambar, klik **Tambah klip** sebelum ekspor dan ubah judul masing-masing dengan ikon pensil.

<details>
<summary>Instalasi manual, macOS, Linux, dan opsi launcher</summary>

Dari folder proyek, jalankan perintah berikut. Di macOS atau Linux, gunakan `python3` untuk membuat environment dan ganti `.\venv\Scripts\python.exe` dengan `./venv/bin/python`. Pasang FFmpeg dan ffprobe melalui pengelola paket sistem.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -U -r requirements.txt
# Opsional, hanya untuk transkripsi Whisper
.\venv\Scripts\python.exe -m pip install -U -r requirements-subtitles.txt
.\venv\Scripts\python.exe run.py --check
.\venv\Scripts\python.exe webapp.py
```

Untuk mengubah perilaku `start.bat`, atur variabel berikut di PowerShell sebelum menjalankan launcher. Pengaturan berlaku di sesi terminal tersebut.

| Variabel | Efek |
| --- | --- |
| `$env:YHC_SKIP_WHISPER='1'` | Lewati pemasangan Whisper. Subtitle YouTube dan impor SRT tetap tersedia. |
| `$env:YHC_UPDATE='1'` | Perbarui paket di `venv`, termasuk yt-dlp. |
| `$env:YHC_CHECK_ONLY='1'` | Jalankan persiapan dan pemeriksaan tanpa membuka server. |

</details>

## Pilih klip

1. **Masukkan video.** Tempel tautan YouTube dan klik **Analisis video**, atau pilih **Video lokal**. Untuk file lokal, gunakan format yang bisa diputar browser, sebaiknya MP4 H.264/AAC di bawah 2 GiB. Browser mengirim salinan ke server lokal saat ekspor. Aplikasi menghapus salinan sementara setelah pemrosesan.
2. **Baca daftar klip.** Judul berasal dari chapter atau kalimat subtitle. Studio mengambil subtitle YouTube yang tersedia setelah analisis, meskipun subtitle ekspor dimatikan. Klik pensil untuk mengganti judul. Kosongkan kolom untuk memulihkan usulan.
3. **Atur batas waktu.** Seret area hijau atau ujungnya. Tombol panah menggeser ujung yang aktif 0,1 detik, atau 1 detik dengan Shift. Kolom waktu menerima detik desimal, `MM:SS` dan `HH:MM:SS`. Durasi minimal satu detik.
4. **Pilih hasil.** Centang klip yang diinginkan. Pilih rasio 9:16, 4:5, 1:1, 16:9 atau **Asli**. Selain rasio asli, sisi pendek bisa 720 atau 1080 piksel. Aktifkan **Normalisasi audio** bila perlu untuk menargetkan −16 LUFS.

### Arti skor putar ulang

**100/100** menandai puncak *Most Replayed* pada video itu. Angka 89 menunjukkan intensitas relatif terhadap puncak tersebut. Skor ini tidak mengukur persentase penonton atau peluang viral.

Studio memilih bagian dengan skor minimal 40/100 dari yang tertinggi, menghindari rentang yang tumpang tindih dan membatasi setiap saran hingga 60 detik. Jika tidak ada yang memenuhi syarat, Studio memakai awal chapter atau menyediakan pilihan manual. Setelah mengubah **Pengaturan heatmap**, klik **Analisis video** lagi. Rentang yang sudah diedit diekspor tanpa tambahan waktu baru.

### Ikuti pembicara

Untuk 9:16, 4:5 dan 1:1, Studio memilih **Ikuti pembicara · YuNet** secara otomatis saat memuat video YouTube atau lokal. Pelacakan berlangsung **saat ekspor**. Pemutar YouTube menampilkan sumber dengan batas detik bulat. Pratinjau rasio tersedia untuk demo dan file lokal pada tata letak statis.

OpenCV YuNet menggunakan posisi wajah dan gerakan mulut untuk memperkirakan siapa yang berbicara. Crop mengikuti gerakan dan berpindah saat kamera berganti. Grup yang terlalu lebar tampil utuh dengan latar blur. Jika tidak ada wajah, aplikasi memakai potong tengah. Saat beberapa orang bicara bersamaan, periksa hasil di Riwayat atau pilih tata letak tetap.

## Subtitle

Aktifkan **Subtitle otomatis** dan pilih bahasa percakapan. Mode otomatis mencoba subtitle kreator sesuai bahasa, lalu trek otomatis bahasa asli YouTube. Jika keduanya tidak tersedia, aplikasi mencoba Whisper lokal.

| Sumber | Cara pakai |
| --- | --- |
| YouTube | Pilih **Periksa transkrip** untuk membaca dan mengoreksi baris sebelum ekspor. |
| Impor SRT | Gunakan UTF-8, maksimal 2 MB, waktu sesuai **video sumber**, tanpa rentang yang tumpang tindih. |
| Whisper | Model berjalan di CPU saat ekspor. Model bawaan `small` diunduh saat pertama dipakai. Masukkan nama dan istilah khusus sebagai petunjuk transkripsi. |

Di editor transkrip, waktu dihitung dari awal **masing-masing klip**. Kosongkan baris untuk menghapus teks, lalu pilih **Terapkan koreksi**. Koreksi berlaku selama sesi untuk sumber, bahasa, dan rentang yang sama.

Pilih **Sorot kata**, **Putih**, atau **Latar gelap**. Jika waktu per kata tidak tersedia atau jumlah kata berubah setelah diedit, teks tampil per frasa. Untuk font sendiri, simpan TTF/OTF di subfolder seperti `fonts/Brand`, lalu isi nama font dan foldernya.

## Hasil ekspor

[Riwayat ekspor](http://127.0.0.1:5000/#exports) menampilkan 30 pekerjaan web terbaru. Klik gambar untuk memutar MP4 final atau pilih **Perbesar**. Klip yang selesai bisa langsung ditonton saat klip berikutnya diproses.

![Dua hasil ekspor dengan pratinjau video, rentang sumber, dan tombol unduh](images/exports.png)

Hasil tetap tersimpan di `clips/<id>/` sampai Anda menghapusnya.

| Berkas | Isi |
| --- | --- |
| `clip_1.mp4` | Video H.264, audio AAC jika tersedia, dan subtitle yang menyatu dengan gambar jika diaktifkan. |
| `clip_1.srt` | Teks dan waktu relatif terhadap klip, tanpa efek visual. Mengedit SRT tidak mengubah MP4 yang sudah jadi. |
| `job.json` | Judul klip, status, sumber subtitle dan statistik pelacakan jika tersedia. Khusus ekspor web. |

## CLI

Ekspor delapan detik dari demo, lalu coba tiga rekomendasi dari YouTube. Ganti URL dengan video yang ingin diproses.

```powershell
.\venv\Scripts\python.exe run.py --file static/sample.mp4 --start 00:08 --end 00:16 --ratio 4:5 --crop fit --subtitle n
.\venv\Scripts\python.exe run.py --url "https://youtu.be/YE7VzlLtp-4" --max-clips 3 --ratio 9:16 --crop speaker --subtitle y --language id
```

Untuk video lokal, berikan `--start` dan `--end`. Hasil CLI masuk ke folder tersendiri di `clips/` dan tidak muncul di Riwayat web.

| Tujuan | Opsi |
| --- | --- |
| Pakai SRT sendiri | `--srt sumber.srt` |
| Transkripsi lokal | `--subtitle y --subtitle-source whisper --whisper-model large-v3-turbo --vocabulary "Nama, istilah"` |
| Atur tampilan | `--subtitle-style highlight --subtitle-size medium --subtitle-location bottom` |
| Lihat semua opsi | `.\venv\Scripts\python.exe run.py --help` |
| Jalankan tes lokal dengan FFmpeg | `.\venv\Scripts\python.exe -m unittest -v` |

## Kendala umum

| Gejala | Langkah yang bisa dicoba |
| --- | --- |
| FFmpeg atau ffprobe tidak ditemukan | Hentikan aplikasi, pasang kedua program, lalu jalankan `run.py --check` dengan Python dari `venv`. |
| Unduhan per rentang macet | Pilih **Video utuh sekali** jika ruang disk cukup. Pilih **Hanya rentang terpilih** untuk menghemat kuota. |
| YouTube gagal dimuat | Perbarui yt-dlp dan periksa Node.js atau Deno. Jika video membatasi pemutar tertanam, buka tautan YouTube di bawah pemutar. Untuk video yang meminta login, gunakan file lokal yang boleh Anda proses. |
| Suara tidak terdeteksi | Periksa audio dan bahasa, impor SRT, atau ekspor tanpa subtitle. |

Mode unduh otomatis mencoba satu unduhan bersama jika ukuran stream yang dilaporkan memenuhi batas total 512 MiB. Untuk video di atas 15 menit, mode ini mencari minimal 720p. Jika format yang sesuai tidak tersedia, aplikasi mencoba mengunduh tiap rentang melalui FFmpeg.

## Kredit dan lisensi

Proyek ini berawal dari [yt-heatmap-clipper](https://github.com/0xACAB666/yt-heatmap-clipper) dan memakai [lisensi MIT](LICENSE).

- [AutoClip](https://github.com/zhouxiaoka/autoclip/tree/880128148ead635125f2a77a1ee71a899b8bd1d0/backend/services/studio/framing_parts) menjadi dasar adaptasi pelacakan di `autoframe/`. Lihat [lisensi AutoClip](autoframe/LICENSE-AutoClip.txt) dan [lisensi model YuNet](autoframe/face_detection_yunet-LICENSE.txt).
- [OpenMotion](https://github.com/nexu-io/openmotion) dan [ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) menjadi referensi untuk penyuntingan transkrip, subtitle dan pemrosesan media.
- Aplikasi memuat [ikon Tabler](static/tabler-LICENSE.txt) dan [font](fonts/) dari folder proyek.
