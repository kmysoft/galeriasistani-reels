# galeriasistani-reels

Galeri Asistanı'nın **Araç Reels** videolarını hazırlayan GitHub Actions deposu (v3.91).
Galericinin seçtiği fotoğraflardan, Gemini ile seslendirilmiş 1080 × 1920 dikey video üretir ve videoyu Galeri Asistanı'na geri yükler.

## Kurulum (bir kez)

1. GitHub'da **özel (private)** bir depo açın, ör. `kmysoft/galeriasistani-reels`. Bu klasördeki dosyaları olduğu gibi yükleyin (`.github/workflows/reels.yml`, `render.py`, `fonts/`).
2. Depo → **Settings → Secrets and variables → Actions → New repository secret**
   - Ad: `GEMINI_API_KEY`
   - Değer: aistudio.google.com'dan aldığınız Gemini API anahtarı (seslendirme bununla üretilir).
3. GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
   - Repository access: *Only select repositories* → bu depo
   - Permissions → Repository → **Contents: Read and write** (repository_dispatch bunu ister)
   - Çıkan `github_pat_…` anahtarını kopyalayın.
4. Galeri Asistanı → **Yönetim → Ayarlar → Araç Reels**
   - GitHub deposu: `kmysoft/galeriasistani-reels`
   - GitHub erişim anahtarı: 3. adımdaki anahtar
   - Gemini API anahtarı (metin): boş bırakılırsa Web piyasa taramasındaki anahtar kullanılır.

## İsteğe bağlı

- **Müzik:** Depoya `muzik.mp3` koyarsanız seslendirmenin altında kısık sesle çalar. Yalnızca kullanım hakkı sizde olan (telifsiz / lisanslı) bir parça koyun. Koymazsanız galerici Instagram'ın kendi müzik kütüphanesinden ekleyebilir.
- **Süre:** Bir video ~2–4 dakikada hazırlanır. Özel depoda GitHub'ın ücretsiz planı ayda 2.000 dakika verir (yaklaşık 500–800 video). Aşılırsa GitHub → Settings → Billing'den sınır açılabilir.

## Yerelde deneme

```
pip install pillow   # ffmpeg de kurulu olmalı
IS_ADRESI='https://galeriasistani.com/asistan/reels-is?t=KOD' GEMINI_API_KEY=… python render.py
```
`REELS_HIZLI=1` küçük çözünürlükte hızlı dener.

Yazı tipi: Inter (SIL Open Font License 1.1, `fonts/LISENS-Inter-OFL.txt`).
