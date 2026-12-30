# Baymax Master Design Bible & Technical Specification

> **Cakupan:** Akurasi *canon* karakter Baymax (*Big Hero 6* & *Baymax!*) dan pemetaan teknis nyata untuk pengembangan **3D Desktop Voice Companion** (jangka pendek) hingga **Embodied AI / Soft Robotics Prototype** (jangka panjang).

---

## 1. Canon Visual, Proporsi & Material Engineering

### A. Tabel Proporsi Tubuh & Anatomi Konstruksi

| Parameter / Bagian | Spesifikasi / Rasio | Lokasi & Detail Geometri | Status |
| :--- | :--- | :--- | :--- |
| **Tinggi Total (Unarmored)** | ~183–188 cm (~6'0"–6'2") | Versi perawatan standar (tanpa armor merah); bobot resmi materi promosi ~34 kg (75 lbs) | `[canon]` (variasi minor antar publikasi resmi) |
| **Rasio Kepala : Tinggi Total** | ~1 : 7,5 hingga 1 : 8,0 | Kepala kecil berbentuk *oblate spheroid* (elipsoid pipih horizontal, rasio lebar:tinggi ~1,55:1); tanpa leher panjang | `[estimasi produksi]` |
| **Rasio Torso (Siluet Pir)** | Tinggi torso ~58–62% tinggi total; lebar pinggul/perut bawah ~1,45x lebar bahu | Bentuk *inflatable pear* (menyempit ke bahu, membulat penuh di perut bagian bawah); pusat massa rendah | `[estimasi produksi]` |
| **Mata & Garis Penghubung** | 2 lingkaran/oval hitam pekat + 1 garis tipis horizontal | Berada di garis tengah horizontal kepala; sedikit melengkung mengikuti kontur depan kepala | `[canon]` |
| **Chest Access Port** | Diameter ~7–8% lebar dada | Dada kiri atas Baymax (kanan penonton); panel bundar agak cekung (*recessed*) dengan celah garis berlekuk trapesium di tengah untuk *Healthcare Chip* | `[canon]` |
| **Lengan & Bahu** | Panjang ~50–55% tinggi total; silinder meruncing lembut ke bahu dan membesar di lengan bawah | Tanpa sendi bahu kaku; terhubung langsung ke bahu torso dengan jahitan keliling (*shoulder seam*) | `[estimasi produksi]` |
| **Tangan (4 Jari)** | 1 ibu jari + 3 jari (tanpa kelingking) | Jari pendek, gemuk, ujung membulat (*inflated capsule*), sedikit melengkung ke dalam pada *rest pose* | `[canon]` |
| **Kaki** | ~22–25% tinggi total (tidak dimodelkan pada rig setengah badan) | Dua silinder pendek gemuk berdekatan tanpa lutut tajam; ujung kaki sedikit melebar | `[canon]` |
| **Seam Lines (Jahitan Vinyl)** | Garis tipis mikroskopis (bukan celah dalam) | (1) Horizontal melingkar di tengah perut, (2) Melingkar di bahu, (3) Horizontal di area siku/lengan tengah, (4) Panel kontur sisi dalam/luar lengan & paha dengan rona sedikit lebih dingin/abu-blush | `[canon]` |

### B. Bedah Inspirasi Desain Asli (Primary Design Anchors)
* **Wajah (*Suzu Bell*):** Terinspirasi langsung oleh lonceng kuil Shinto Jepang (*Suzu*) yang dilihat sutradara Don Hall saat riset di Jepang—terdiri dari dua lubang bundar yang dihubungkan celah sempit, menciptakan ekspresi netral yang menenangkan sekaligus ambigu agar penonton dapat memproyeksikan emosi padanya.
* **Siluet (*Huggable Vinyl Robot*):** Didesain secara eksplisit untuk menghindari *Uncanny Valley* dan estetika robot industri kaku; permukaan lunak menggelembung meniru balon udara/bantal medis untuk memicu respons psikologis aman (*non-threatening*).
* **Minimalisme Detail:** Tanpa mulut, hidung, alis, atau baut eksternal; seluruh komunikasi nonverbal dibebankan pada kemiringan kepala, durasi kedipan, postur tubuh, dan layar dada.

### C. Spesifikasi Shading & Material Engineering (Blender PBR / Real-Time Viewer)

| Material ID | Parameter PBR (Blender Principled BSDF v2 / glTF 2.0) | Tujuan Fisik & Visual |
| :--- | :--- | :--- |
| **`MAT_Baymax_Vinyl`** | Base Color: Off-white pearl `RGB(0.86, 0.86, 0.88)` (bukan `1.0`); Roughness: `0.25–0.30`; Subsurface Weight: `0.10–0.15` (radius tipis hangat/netral); Coat Weight: `0.30–0.40`; Coat Roughness: `0.12–0.18`; Metallic: `0.0` | Meniru lapisan vinyl sintetis tipis berisi udara yang menyebarkan cahaya lembut (*Disney Hyperion SSS*) tanpa tampak seperti plastik padat kaku |
| **`MAT_Baymax_Panel_Accent`** | Base Color: `RGB(0.80, 0.78, 0.79)` (abu-blush sangat halus); Roughness: `0.32` | Panel sisi lengan/paha serta aksen *recessed* pada *chest access port* agar tekstur permukaan tidak datar |
| **`MAT_Baymax_Eyes`** | Base Color: `RGB(0.01, 0.01, 0.01)`; Roughness: `0.15–0.20`; Specular IOR Level: `0.5` | Hitam satin pekat yang tetap menangkap *catchlight* studio kecil agar mata tampak hidup |
| **Strategi Kontras Latar Putih** | (1) Albedo Baymax dikunci `<= 0.88`, latar cyclorama `#F4F6F9`; (2) *Ambient Occlusion* dikalikan ke Base Color (`Factor 0.12–0.18`) di lipatan ketiak, leher, & celah jari; (3) **Negative Fill** (2 bidang hitam matte di luar kamera kiri/kanan, `visible_camera = False`) atau *Fresnel rim darkening* halus di shader real-time; (4) Tone mapping `AgX` (`Medium High Contrast`) atau ACES Filmic | Mencegah tepi siluet putih Baymax menyatu (*blow out*) ke latar putih sekaligus mempertahankan kesan bersih/klinis |

---

## 2. Kinesika, Prinsip Animasi & Mikro-Ekspresi

### A. Prinsip Gerak Produksi Disney
* **Referensi Lokomosi:** Berbasis studi gerakan **bayi penguin** (*waddle* dengan langkah pendek dan ayunan lateral torso) dan **balita** (tubuh tegak kaku, keterbatasan rotasi pinggang, keseimbangan rendah).
* **Fisika Tubuh Berisi Udara (*Weight & Inertia*):** Massa ringan dengan hambatan udara (*drag*) tinggi; gerakan dimulai dengan akselerasi lambat (*slow-in*), berpindah dengan kecepatan konstan rendah, lalu berhenti dengan *overshoot* lembut dan *settle* elastis (*damped spring*).
* **Keterbatasan Leher & Bahu:** Kepala berotasi di atas tumpuan bahu (rotasi *pitch/yaw/roll* murni tanpa translasi leher panjang); saat menoleh ekstrem, seluruh torso bagian atas ikut berputar lambat (*delayed follow-through* 0,15–0,25 detik).
* **Aturan Kedipan Mata:** Kedipan Baymax bukan kelopak mata manusia—kedua lingkaran mata memipih secara vertikal (`scale Y -> 0.05`) menuju garis tengah penghubung secara simetris, lalu kembali penuh dalam 0,18–0,25 detik.

### B. Animation State Library (10 Core States)

| State | Trigger | Gerak Kepala / Mata | Gerak Torso / Lengan | Durasi / Tempo (detik) | Catatan Rigging / Blendshape |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Idle/Breathing`** | Standby tanpa interaksi | Mata terbuka penuh; kedipan acak tiap 3,5–6,0 dtk; mikro-drift kepala `±1.5°` | Ekspansi ritmis `chest` + `torso` (`scale XZ +1.2%`); lengan terayun pasif `±1°` | Siklus napas 4,0–4,5 dtk (looping halus) | Gunakan kurva sinus tergeser fase (torso naik -> bahu naik +0,2 dtk) |
| **`Wake/Attention`** | Wake word `hey_bay_max.onnx` terdeteksi | Kepala menoleh lurus ke kamera (`yaw -> 0°`); 1 kedipan konfirmasi cepat | Bahu sedikit terangkat `1–2 cm` (*perking up*); torso sedikit condong maju `2°` | Transisi 0,6–0,9 dtk | Blend dari `Idle` via *cubic ease-out*; picu SFX *soft vinyl rub* |
| **`Listening`** | Silero VAD aktif merekam ucapan | Kepala miring lembut (`roll +6° hingga +8°`); kedipan lebih jarang (fokus) | Napas melambat (5,0 dtk/siklus); lengan sedikit terbuka ke samping (`+3°`) | Berkelanjutan selama VAD aktif | Kunci *look-at* target ke kamera; hindari gerakan tangan distraktif |
| **`Scanning`** | Input gejala/keluhan atau pemicu *body scan* | Kepala melakukan sapuan vertikal lambat (`pitch +8° -> -10° -> 0°`); tanpa kedip selama sapuan | Torso tegak statis; kedua tangan sedikit terangkat ke depan (`+8°`) seolah memproyeksikan sensor | 1,8–2,5 dtk per sapuan | Sinkronkan dengan *fade-in* layar dada `MODE_BODY_SCAN` + bunyi chime scan |
| **`PainScale`** | Pertanyaan tingkat nyeri / keluhan fisik | Kepala sedikit menunduk (`pitch -4°`) lalu kembali menatap lurus; 1 kedipan pelan | Torso sedikit membusung/tegak untuk mempresentasikan dada; lengan turun netral | Tahan hingga input angka 1–10 diterima | Aktifkan layar dada `MODE_PAIN_SCALE`; *highlight* angka terpilih jika terdeteksi |
| **`Speaking`** | TTS audio sedang diputar | Anggukan mikro sinkron amplitudo RMS suara (`pitch ±2.5°`); kedipan normal di jeda kalimat | Gestur tangan sangat hemat: angkat lengan bawah `5–12°` pada penekanan kalimat, kembali pelan | Mengikuti durasi klip TTS | **JANGAN** gunakan *lip-sync* berlebihan; modulasi gerak kepala dari envelope audio (< 3 Hz low-pass) |
| **`Empathy/Comfort`** | Deteksi emosi sedih, stres, atau nyeri tinggi (`>= 7`) | Kepala miring empatik (`roll -10°`, `pitch -5°`); kedipan lambat (`0.35 dtk`) | Kedua lengan membuka perlahan ke depan (`+25°–35°`, gestur pelukan lembut); torso condong maju `4°` | Transisi lambat 1,4–2,0 dtk | Opsional: blendshape `Happy_Eyes` sangat halus (`0.25`) hanya saat menenangkan |
| **`Confused/HeadTilt`** | STT tidak jelas / perintah di luar domain / idiom literal | Kepala miring tajam (`roll +14°–18°`) dengan jeda statis; 2 kedipan cepat (*double blink*) | Torso diam total (*freeze comedic timing*); jari sedikit mengatup | Tilt 0,5 dtk -> tahan 1,0 dtk -> kembali 0,7 dtk | Kunci karakter komedi Baymax: kontras antara tubuh diam dan kepala miring |
| **`LowBattery`** | Simulasi mode baterai lemah / error resource kritis | Kepala terkulai lambat (`pitch -15°`, `roll +12°`); mata setengah tertutup (`Blink_Both = 0.45`) | Torso sedikit menyusut (`scale Y -4%`); gerakan *sluggish* dengan *lag* tinggi | Tempo 0,5x normal | Kurangi intensitas layar dada (berkedip redup); cocok untuk indikator offline/Ollama mati |
| **`Deactivating`** | Frasa *"I am satisfied with my care"* | 1 kedipan panjang (`0.5 dtk`) -> kepala turun netral (`pitch -8°`) | Napas melambat -> berhenti; bahu turun rileks; tubuh sedikit mengempis visual (opsional) | 2,0–2,8 dtk | *Fade-out* layar dada ke 0; picu SFX *soft air release* |

---

## 3. Spesifikasi Layar Dada (*Backlit Chest Display*) & UI Visual

### A. Inventaris Tampilan Canon di Dada Baymax

| Mode Tampilan | Konten Visual Canon | Detail Warna, Ikon & Layout | Pemicu di Aplikasi |
| :--- | :--- | :--- | :--- |
| **`OFF` (Default)** | Permukaan vinyl putih polos menyatu | Tidak ada bingkai, kaca, atau bayangan layar sama sekali saat padam | `Idle`, `Deactivating` |
| **`BODY_SCAN`** | Siluet tubuh manusia penuh (*anatomical outline*) | Garis luar hitam/abu tua tipis bersih di atas pendaran putih hangat vertikal berbentuk kapsul/oval; area keluhan dapat diberi penanda titik/pulsa warna lembut | `Scanning`, pemeriksaan gejala |
| **`PAIN_SCALE`** | Skala nyeri 1–10 (2 baris × 5 ikon wajah bulat) | **Baris 1 (Kuning):** `1` (senyum lebar terbuka), `2` (senyum ramah), `3` (senyum lembut), `4` (senyum tipis), `5` (hampir datar/senyum datar). **Baris 2 (Oranye ke Merah):** `6` (mulut lurus netral, kuning-oranye), `7` (sedikit cemberut, oranye muda), `8` (cemberut + mata menyipit cemas, oranye), `9` (cemberut dalam + air mata, merah-oranye), `10` (nyeri ekstrem, gigi terkatup, mata menyipit `> <`, merah) | `PainScale`, pertanyaan skala nyeri |
| **`MEDICAL_DATA`** | Grafik vital, hasil BMI, kurva tren, atau ringkasan catatan | Garis vektor minimalis monokrom/pastel medis kontras sedang di atas pendaran hangat (bukan UI cyberpunk/neon gelap) | Output tool `calculate_bmi`, `get_health_logs` |
| **`MEDIA_GUIDE`** | Video pendek / piktogram instruksi perawatan (mis. peregangan, napas, pelukan) | Ilustrasi *flat vector* sederhana dengan garis tepi gelap bersih | Saran perawatan mandiri / latihan relaksasi |

### B. Spesifikasi Optik & Shader (Efek Pendaran Menembus Vinyl)
* **Prinsip Fisik:** Layar berada **di balik** kulit vinyl tipis, bukan ditempel di permukaan luar. Cahaya menyebar (*bloom/subsurface diffusion*) melewati tepi panel sehingga **tidak boleh ada batas persegi panjang tajam**.
* **Konfigurasi Shader (Blender / Three.js / WebGL):**
  * **Masking Tepi Lunak (*Feathered Alpha Mask*):** Gunakan tekstur *radial/rounded-rect gradient mask* (putih `1.0` di pusat dada, jatuh mulus ke `0.0` dengan *feather* 15–22% lebar layar).
  * **Warna Pendaran Dasar:** Putih hangat krem (`#FFF9EE` / `RGB 1.0, 0.97, 0.91`), bukan putih kebiruan layar LCD.
  * **Mixing:** Campurkan warna dasar `MAT_Baymax_Vinyl` dengan `Emission` layar menggunakan faktor `displayOpacity * featherMask` (`0.0` saat padam -> `0.85–1.0` saat aktif; *Emission Strength* `1.1–1.5` agar tetap terbaca tanpa merusak ikon hitam/berwarna).
  * **Anti-Washout Ikon:** Konten ikon gelap (garis siluet & angka 1–10) dirender sebagai *albedo/tint* di atas lapisan pendaran sehingga garis hitam tetap tajam terbaca meski latar di belakangnya bercahaya.

### C. Integrasi Teknis ke 3D Viewer & Blender
* **UV Channel Terpisah (`UVMap_ChestScreen`):** Buat proyeksi UV planar bersih tepat di area dada depan (hindari area *chest access port* di kiri atas dada).
* **Dynamic Texture Pipeline (`[READY-SOFTWARE]`):**
  1. Render UI dada secara prosedural ke **HTML5 `<canvas>` offscreen** (`1024×1024`, transparan di luar area pendaran) di aplikasi viewer.
  2. Bind `<canvas>` sebagai `THREE.CanvasTexture` (Three.js) atau tekstur dinamis di material dada.
  3. Kendalikan transisi (`fade-in` 0,4 dtk, `fade-out` 0,5 dtk) lewat WebSocket/IPC event dari *state machine* Python (`{"state": "PAIN_SCALE", "highlight": 3}`).
  4. Untuk ekspor dari Blender: simpan mesh dada dengan material slot atau UV terpisah (`MAT_Baymax_ChestScreen`) dan tekstur *feather mask* tertanam di `.glb`.

---

## 4. Persona, Pola Bicara, Protokol Dialog & Sound Design

### A. Aturan Linguistik Deterministik (System Prompt Specification)
* **Struktur Kalimat:** Kalimat deklaratif pendek-menengah (1–3 kalimat per giliran pada mode suara); subjek-predikat-objek langsung, tanpa basa-basi panjang.
* **Kontraksi & Formalitas:** Dalam Bahasa Inggris, **hindari kontraksi** (*"I am"*, *"I cannot"*, *"It is"*, *"You have"*); dalam Bahasa Indonesia, gunakan bahasa baku yang hangat dan sopan (*"Saya"*, *"Anda"*, tanpa bahasa gaul atau partikel *"dong/nih/sih"*).
* **Interpretasi Literal & Non-Sarkastik:** Tanggapi pernyataan pengguna secara lugas dan serius dengan ketulusan klinis; tidak melontarkan sarkasme, sindiran, atau humor agresif.
* **Batas Empati:** Akui kondisi fisik/emosional secara objektif dan tenang (*"Rasa sakit yang Anda alami wajar menimbulkan ketidaknyamanan"*), hindari dramatisasi berlebihan (*"Oh tidak, betapa mengerikannya!"*).
* **Pantangan Mutlak:** Dilarang memakai emoji (pada output TTS), daftar berpoin saat berbicara via suara, kata seru hiperbolis (*"Wah keren banget!"*), atau klaim kesadaran biologis manusia.

### B. Protokol Dialog Wajib (*Signature Triggers*)

| Trigger / Kondisi | Protokol Respons Canon (EN) | Adaptasi Terukur (ID) | Aksi Sistem |
| :--- | :--- | :--- | :--- |
| **Aktivasi Pertama / Sapaan** | *"Hello. I am Baymax, your personal healthcare companion."* | *"Halo. Saya Baymax, pendamping kesehatan pribadi Anda."* | State `Wake/Attention` |
| **Deteksi Keluhan Nyeri (*"Ow"*, *"Aduh"*, *"Sakit"*)** | *"I was alerted to the need for medical attention. On a scale of one to ten, how would you rate your pain?"* | *"Saya mendeteksi adanya keluhan fisik. Dalam skala satu sampai sepuluh, bagaimana Anda menilai rasa sakit Anda saat ini?"* | State `Scanning` -> `PainScale` |
| **Setelah Input Skala Nyeri** | Klasifikasikan tingkat keparahan (`1–3` ringan, `4–6` sedang, `7–10` tinggi/eskalasi medis), tawarkan pencatatan log | Catat keluhan + skor via tool `log_health_note`, berikan langkah dukungan aman | State `Speaking` + `Empathy/Comfort` (jika `>= 7`) |
| **Permintaan Berhenti Tanpa Konfirmasi** | *"I cannot deactivate until you say you are satisfied with your care."* | *"Saya tidak dapat dinonaktifkan sebelum Anda mengatakan bahwa Anda puas dengan perawatan Anda."* | Tetap aktif, tunggu konfirmasi |
| **Konfirmasi Penonaktifan** | Input cocok: *"I am satisfied with my care"* / *"Saya puas dengan perawatan saya"* -> balasan singkat penutup | *"Baik. Sampai jumpa jika Anda membutuhkan saya lagi."* | State `Deactivating` -> tutup loop / standby |

### C. Spesifikasi Audio, Vokal & Sound Design
* **Karakteristik Vokal (Referensi Scott Adsit):**
  * Rentang *pitch* fundamental: Bariton-tenor hangat netral (~110–145 Hz) dengan variansi intonasi (*pitch std-dev*) sangat sempit `[estimasi produksi]`.
  * *Speaking rate*: Lambat-terukur (~115–135 kata per menit) dengan jeda mikro `250–400 ms` antarkalimat `[estimasi produksi]`.
  * Artikulasi: Bersih, datar namun lembut (*soothing monotone*), tanpa aksen agresif.
* **Katalog Foley & SFX Ikonik (Referensi Desain Suara Skywalker Sound / Shannon Mills):**

| Event / State | Jenis SFX | Karakteristik Akustik | Integrasi Pipeline Lokal |
| :--- | :--- | :--- | :--- |
| **Wake / Gerak Lengan** | *Vinyl Rub / Soft Squeak* | Gesekan balon/PVC lembut, *low-pass* `< 3.5 kHz`, volume `-22 dBFS` (sangat halus) | Putar klip `.wav` non-blocking via `sounddevice` sebelum TTS |
| **Body Scan Aktif** | *Medical Chime + Soft Hum* | Nada sine/bell hangat (2–3 nada naik lembut) + dengung frekuensi rendah | Sinkron dengan transisi state `Scanning` |
| **Pain Scale Muncul** | *Soft UI Pop* | Klik organik lembut (bukan bip digital tajam) | Sinkron dengan `MODE_PAIN_SCALE` |
| **Deactivating** | *Pneumatic Air Release* | Desis udara lembut berdurasi 0,8–1,2 dtk dengan *fade-out* | Putar setelah TTS penutup selesai |

---

## 5. Kapabilitas Medis, Sensorik Canon & Etika (*Healthcare Chip*)

### A. Inventaris Kapabilitas Diagnostik & Terapi Canon

| Kapabilitas Canon | Mekanisme Fiktif di Film / Seri | Kategori | Batasan & Catatan Fakta |
| :--- | :--- | :--- | :--- |
| **Database Prosedur Medis** | *Healthcare Chip* berisi 10.000 prosedur medis (`[canon]` dari video Tadashi) | Pengetahuan Klinis | Tidak menggantikan evaluasi dokter langsung di dunia nyata |
| **Hyperspectral Camera Scan** | Kamera tersembunyi di mata memindai struktur tulang, suhu, detak jantung, cedera jaringan | Diagnostik Non-Kontak | Di dunia nyata hanya sebagian bisa didekati via RGB (*rPPG*) & termal IR |
| **Analisis Hormon & Neurotransmitter** | Deteksi tingkat stres, pubertas, dan emosi secara instan dari pemindaian jarak jauh | Biokimia / Psikologis | Sepenuhnya fiktif tanpa pengambilan sampel biologis (`[FICTION/LONG-TERM]`) |
| **Pertolongan Pertama Fisik** | Dispenser antiseptik (jari), perban elastis, bantalan pemanas tubuh (*body heater*), defibrilator di telapak tangan | Terapi Fisik | Membutuhkan sertifikasi perangkat medis ketat bila diwujudkan fisik |
| **Dukungan Kesehatan Mental** | Validasi emosi, saran dukungan sosial (menghubungi teman/keluarga), terapi pelukan, latihan pernapasan | Psikososial | Dapat diterjemahkan secara aman sebagai *supportive companion* non-klinis |
| **Pemantauan Berkelanjutan** | Mengingat riwayat pasien, alergi, dan perubahan kondisi dari waktu ke waktu | Manajemen Rekam | Dapat diimplementasikan lokal via SQLite/JSON terenkripsi |

### B. Healthcare Directive & Guardrail Etis (Untuk MedGemma Lokal)
1. **Prinsip Anti-Membahayakan (*Do No Harm*):** Model WAJIB menolak memberikan instruksi yang berpotensi mencederai diri sendiri, orang lain, atau menyalahgunakan obat/zat.
2. **Pemisahan Edukasi vs Diagnosis Medis:**
   * **Boleh:** Menghitung BMI, mencatat gejala/skala nyeri, menjelaskan kemungkinan umum secara edukatif, memberikan saran *self-care* ringan (hidrasi, istirahat layar, kompres), menyiapkan ringkasan gejala untuk dibawa ke dokter.
   * **Dilarang:** Menetapkan diagnosis definitif penyakit serius, meresepkan obat keras/dosis klinis spesifik, atau menyarankan penghentian obat resep dokter.
3. **Protokol Eskalasi Darurat (*Red-Flag Classifier*):**
   * Deteksi kata kunci darurat (nyeri dada menjalar, sesak napas berat, pingsan, perdarahan hebat, gejala stroke, pikiran menyakiti diri, atau nyeri konsisten skala `9–10`) **di layer deterministik Python sebelum/bersamaan dengan LLM**.
   * Respons wajib: Hentikan alur percakapan biasa, instruksikan segera menghubungi layanan darurat lokal (`112` / `119` di Indonesia atau IGD terdekat), dan tampilkan peringatan visual jelas di layar dada.
4. **Privasi Data Kesehatan Lokal:** Seluruh log kesehatan disimpan murni di penyimpanan lokal (`data/health_log.db` atau JSON lokal), tidak dikirim ke server eksternal tanpa izin eksplisit pengguna.

---

## 6. Pemetaan Teknis: Canon -> Arsitektur AI & Aplikasi 3D Lokal

### A. Arsitektur Sistem End-to-End (Desktop 3D Voice Companion)

```text
[Mikrofon]
   │
   ▼
┌──────────────────────────────┐
│ Wake Word Engine             │ ──► Emit Event: WAKE (SFX: Vinyl Rub)
│ (openWakeWord: hey_bay_max)  │
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│ Speech Capture & Endpointing │ ──► Emit Event: LISTENING
│ (Silero VAD -> Faster-Whisper│
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────────────────────────────────────────┐
│ Deterministic Router & Safety Guardrail (Python)                 │
│ 1. Red-Flag Emergency Check -> Bypass ke Protokol Darurat        │
│ 2. Voice Exit Check ("satisfied with my care") -> DEACTIVATING   │
│ 3. Pain Trigger Check ("ow"/"sakit") -> SCANNING -> PAIN_SCALE   │
└──────────────┬───────────────────────────────────────────────────┘
               ▼
┌──────────────────────────────────────────────────────────────────┐
│ Cognitive Core & Memory (Ollama: MedGemma + Local SQLite/Vector) │
│ - System Prompt Persona Baymax (VOICE_SYSTEM_PROMPT)             │
│ - Function Calling: calculate_bmi, log_health_note, get_logs     │
│ - Output terstruktur: {speech_text, target_state, chest_screen}  │
└──────────────┬───────────────────────────────────┬───────────────┘
               ▼                                   ▼
┌──────────────────────────────┐     ┌─────────────────────────────┐
│ Audio Output Pipeline        │     │ State Bridge (WebSocket/IPC)│
│ - Local TTS (Kokoro / Piper) │     │ JSON -> 3D Viewer           │
│ - Audio RMS Envelope Extractor     │ - Animation State Blend     │
│ - Foley/SFX Mixer            │     │ - Dynamic Chest Canvas UI   │
└──────────────┬───────────────┘     └─────────────┬───────────────┘
               ▼                                   ▼
           [Speaker]                 [3D Viewer (Three.js/Godot/   ]
                                     [Blender Rigged .glb + Shader)]
```

### B. Tabel Pemetaan Langsung: Canon -> Implementasi Nyata

| Fitur Canon Baymax | Fungsi di Film | Implementasi Teknis Nyata | Stack / Model / Sensor Rekomendasi | Status Kelayakan | Risiko & Batasan |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Aktivasi Suara & Respons Keluhan** | Aktif saat dipanggil atau mendengar seruan *"Ow"* | Deteksi *wake word* lokal + klasifikasi kata kunci keluhan pasca-STT | `openWakeWord` (`hey_bay_max.onnx`) + Silero VAD + `Faster-Whisper` | `[READY-SOFTWARE]` | *False trigger* di lingkungan bising; akurasi STT turun pada aksen/bisikan jauh |
| **Otak Medis & 10.000 Prosedur** | Memberi saran perawatan dan mencatat riwayat pasien | LLM medis lokal + *function calling* + RAG basis pengetahuan klinis terkurasi | Ollama (`MedGemma`) + SQLite log kesehatan + RAG (MedlinePlus/WHO lokal) | `[READY-SOFTWARE]` | Risiko halusinasi LLM; **bukan** perangkat diagnostik tersertifikasi |
| **Layar Dada *Backlit* (Scan & Skala Nyeri)** | Menampilkan siluet *body scan* & skala nyeri 1–10 menembus vinyl | *Dynamic CanvasTexture* + *feathered emission mask* di shader 3D yang dikendalikan via WebSocket | Three.js / React Three Fiber (atau Godot) + Blender `.glb` dual-UV | `[READY-SOFTWARE]` | Perlu kalibrasi *tone mapping* & *bloom* agar ikon tetap tajam di latar terang |
| **Kinesika & Mikro-Ekspresi** | Gerak lembut berbobot udara, kedipan mata, kepala miring empatik | *Finite State Machine* animasi + *procedural head-nod* dari RMS audio TTS + Blendshapes mata | Blender Rig (`Preserve Volume`) + `AnimationMixer` crossfade + audio envelope | `[READY-SOFTWARE]` | Transisi antar state yang terlalu cepat merusak ilusi berat/inersia karakter |
| **Suara & Foley Vinyl** | Suara tenang datar Scott Adsit + desis udara/gesekan vinyl | Sintesis TTS lokal dengan kecepatan terkontrol + pemutaran SFX berlapis berdasarkan state | Kokoro TTS / Piper TTS (custom fine-tune/rate `0.9x`) + mixer `.wav` | `[READY-SOFTWARE]` | Kloning suara aktor asli memiliki isu hak cipta/etika; gunakan profil suara netral orisinal |
| **Hyperspectral Vital Scan** | Memindai detak jantung, napas, & suhu tubuh tanpa sentuhan | *Remote photoplethysmography* (rPPG) via webcam RGB + kamera termal IR untuk estimasi suhu kulit | OpenCV / `rPPG-Toolbox` / `pyVHR` + sensor termal `MLX90640` | `[PROTOTYPE-HARDWARE]` | Sangat sensitif terhadap cahaya ruangan, gerak subjek, & jarak; akurasi jauh di bawah alat klinis |
| **Pengenalan Emosi & Wajah Pasien** | Mengenali stres, tangisan, atau identitas pasien | Estimasi ekspresi wajah & prosodi suara lokal (*on-device*) untuk memicu state `Empathy/Comfort` | MediaPipe Face Landmarker + model *Speech Emotion Recognition* lokal | `[READY-SOFTWARE]` | Rawan bias & salah tafsir ekspresi netral; gunakan hanya sebagai sinyal pendukung, bukan kepastian |
| **Tubuh Lunak *Huggable* Fisik** | Lengan & torso berisi udara yang aman saat kontak fisik langsung | Lengan pneumatik tiup bertekanan rendah + aktuator tendon/kabel dengan sensor tekanan | Kain ripstop berlapis TPU/vinyl + mikro-blower + servo kabel + sensor tekanan barometrik | `[PROTOTYPE-HARDWARE]` | Daya angkat rendah, rentan bocor/kebisingan pompa udara, kontrol posisi presisi lebih sulit |
| **Pembacaan Neurotransmitter & Hormon Jarak Jauh** | Mendeteksi dopamin/serotonin/pubertas lewat pemindaian optik | Tidak ada metode optik non-invasif jarak jauh di sains saat ini | N/A (di dunia nyata memerlukan tes darah/biokimia laboratorium) | `[FICTION/LONG-TERM]` | Secara fisika & biomedis tidak dapat dilakukan lewat kamera |
| **Dispenser Medis & Defibrilator Terintegrasi** | Mengeluarkan obat/perban & melakukan kejut jantung otonom | Manipulasi fisik medis otonom berisiko fatal tanpa regulasi kelas III | Sistem robotika medis tersertifikasi (di luar cakupan proyek personal) | `[FICTION/LONG-TERM]` | Risiko keselamatan jiwa ekstrem & hambatan regulasi medis (FDA/Kemenkes) |

---

## 7. Riset Hardware, Sensorik & *Soft Robotics* Fisik

### A. Rangkuman Teknis Riset Asli CMU (Prof. Chris Atkeson & Tim)
Inspirasi robotik Baymax berasal langsung dari kunjungan tim Disney ke laboratorium **Prof. Chris Atkeson** di **Robotics Institute, Carnegie Mellon University (CMU)**, khususnya riset **Inflatable Soft Robotics** (publikasi kunci: Sanan, Moidel, & Atkeson, ICRA 2009 & IROS 2011):
* **Struktur & Material Kulit:** Menggunakan tautan (*links*) tiup fleksibel berbahan **kain ripstop nylon berlapis uretan (TPU)** atau **PVC vinyl** yang diisi udara bertekanan rendah (~2–10 PSI `[estimasi produksi]` bergantung geometri tautan) untuk menciptakan struktur ringan tanpa rangka logam keras di permukaan luar.
* **Sistem Aktuasi:** Kombinasi tekanan pneumatik internal (menjaga kekakuan struktural dan menggerakkan sendi *bellows*) dengan **aktuator kabel/tendon** yang ditarik oleh motor di pangkal/bahu—menjaga inersia ujung lengan tetap sangat rendah.
* **Kontrol Kepatuhan (*Intrinsic Compliance*):** Keamanan *Physical Human-Robot Interaction* (**pHRI**) dicapai secara mekanis (pasif), bukan semata-mata lewat sensor torsi perangkat lunak. Massa efektif rendah + udara kompresibel menyerap energi tumbukan secara alami saat menyentuh manusia.
* **Penginderaan Taktil:** Perubahan tekanan udara internal di dalam kompartemen tiup dapat dibaca dengan sensor tekanan barometrik murah sebagai **sensor sentuhan/tabrakan seluruh tubuh** (*whole-body tactile sensing*) tanpa memasang ribuan sensor kulit.

### B. Peta Jalan Hardware Bertahap

| Tahap | Target Wujud | Komponen Utama | Tujuan Verifikasi |
| :--- | :--- | :--- | :--- |
| **Tahap 1: Desktop Embodied Setup** (`[READY-SOFTWARE]` -> `[PROTOTYPE-HARDWARE]`) | Baymax 3D di layar desktop khusus/monitor kecil + paket sensor meja | PC lokal (stack saat ini) + mikrofon directional + webcam RGB (rPPG/gaze) + sensor termal `MLX90640` (opsional via ESP32/USB) | Validasi interaksi multimodal (suara + tatapan + animasi + layar dada) tanpa kompleksitas mekanik |
| **Tahap 2: Mechatronic Upper-Body / Soft Actuator Prototype** (`[PROTOTYPE-HARDWARE]`) | Bust/setengah badan fisik di atas meja (kepala pan-tilt + 2 lengan tiup sederhana + layar dada LED/OLED difus di balik silikon/vinyl) | Mini-PC/Jetson atau bridge ke PC utama, 2–3 servo *pan-tilt-roll* kepala, aktuator kabel pada lengan kain TPU tiup, panel LED matriks di balik kulit silikon tembus cahaya, sensor tekanan internal | Membuktikan keamanan pHRI, efek visual *backlit* fisik menembus kulit lunak, dan sinkronisasi gerak kepala dengan pipeline suara |
| **Tahap 3: Tantangan Riset Terbuka** (`[FICTION/LONG-TERM]`) | Robot humanoid bergerak otonom dengan kulit lunak penuh dan manipulasi halus | Kontrol dinamika non-linear aktuator pneumatik, reduksi kebisingan kompresor/katup, manajemen panas & baterai, lokomosi bipedal lunak yang stabil | Area riset aktif doktoral/industri; di luar cakupan produksi tunggal |

---

## 8. Ringkasan Verifikasi & Daftar Sumber

### A. Daftar Asumsi Rekayasa Penting
* Pipeline suara lokal saat ini (`openWakeWord` -> Silero VAD -> Faster-Whisper -> Ollama/MedGemma -> TTS lokal) dijadikan tulang punggung Fase Desktop sebelum penambahan sensor eksternal.
* Proyeksi jangka pendek berfokus pada **rig setengah badan (pinggang ke atas)** untuk memaksimalkan fidelitas kepala, mata, bahu, lengan, dan layar dada sambil menghindari kompleksitas lokomosi kaki.
* Integrasi layar dada mengasumsikan 3D viewer mendukung pembaruan tekstur dinamis secara real-time (Three.js/WebGL atau engine game serupa) melalui komunikasi WebSocket/IPC lokal.

### B. Area Bertanda `[uncertain]` atau `[estimasi produksi]`
* **Dimensi & Rasio Geometris Presisi:** Tidak ada cetak biru milimeter resmi yang dipublikasikan Disney untuk publik; angka rasio kepala (`1:7.5–1:8.0`), torso pir, dan diameter *chest port* (`7–8%`) adalah `[estimasi produksi]` berdasarkan proporsi visual referensi resmi.
* **Tinggi Unarmored:** Berbagai publikasi promosi dan ensiklopedia karakter Disney menyebut kisaran 6'0" hingga 6'2" (~183–188 cm); tidak ada penyebutan angka sentimeter eksplisit di dalam dialog film.
* **Metrik Akustik Vokal Scott Adsit:** Rentang frekuensi fundamental (~110–145 Hz) dan kecepatan bicara (~115–135 WPM) adalah `[estimasi produksi]` untuk panduan konfigurasi TTS, bukan hasil pengukuran makalah akustik resmi.
* **Tekanan Operasi Inflatable Links CMU:** Nilai ~2–10 PSI adalah `[estimasi produksi]` yang bervariasi tergantung diameter kantung, jenis kain, dan beban pada masing-masing eksperimen lab.

### C. Daftar Sumber Primer Terverifikasi per Bagian
* **Bagian 1 & 2 (Visual, Proporsi, Inspirasi Suzu Bell, Animasi & Shading):**
  * Julius, Jessica (2014). *The Art of Big Hero 6*. Chronicle Books / Walt Disney Animation Studios.
  * Burley, Brent, et al. (2018). *"The Design and Evolution of Disney's Hyperion Renderer"*. *ACM Transactions on Graphics (TOG)* / SIGGRAPH, Walt Disney Animation Studios.
  * Walt Disney Animation Studios (2014). *Big Hero 6* (film layar lebar; sutradara Don Hall & Chris Williams; Head of Animation Zach Parrish) & Disney+ (2022) *Baymax!* (seri pendek).
* **Bagian 3 (Layar Dada & Skala Nyeri):**
  * Referensi visual langsung adegan *Big Hero 6* untuk siluet *body scan* dan grafik skala nyeri 1–10 (terinspirasi secara konseptual oleh *Wong-Baker FACES Pain Rating Scale*).
* **Bagian 4 (Dialog, Persona & Sound Design):**
  * Transkrip resmi *Big Hero 6* (2014) — protokol aktivasi *"Ow"*, *"On a scale of one to ten..."*, dan *"I cannot deactivate until you say you are satisfied with your care"*.
  * Wawancara produksi *Big Hero 6* dengan Scott Adsit (pengisi suara Baymax) dan Shannon Mills (Supervising Sound Editor, Skywalker Sound).
* **Bagian 5 & 6 (Kapabilitas Medis & Pemetaan Teknis AI/3D):**
  * Dokumentasi arsitektur lokal: `openWakeWord`, Silero VAD, Faster-Whisper, Ollama / MedGemma, Blender Principled BSDF v2 (`AgX`), dan spesifikasi glTF 2.0 / Three.js `CanvasTexture`.
* **Bagian 7 (Riset *Soft Robotics* CMU):**
  * Sanan, Siddharth, Moidel, Justin B., & Atkeson, Christopher G. (2009). *"Robots with Inflatable Links"*. *Proceedings of the IEEE/RSJ International Conference on Intelligent Robots and Systems (IROS)*.
  * Sanan, Siddharth, Ornstein, Michael H., & Atkeson, Christopher G. (2011). *"Physical Human Interaction for an Inflatable Manipulator"*. *Proceedings of the IEEE Engineering in Medicine and Biology Society (EMBC)*.
  * Carnegie Mellon University Robotics Institute — arsip proyek *Soft Robotics* Prof. Christopher G. Atkeson.