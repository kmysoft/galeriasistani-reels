#!/usr/bin/env python3
"""
Tanıtım sitesi için örnek Reels (v3.103). Araçlar ve galeri uydurmadır:
  1. Her araç için Gemini görsel modeliyle, bir oto galeri ortamında 4 kare üretilir (ilk kare referans alınarak aynı araç).
     Marka, logo ve plaka yazısı istenmez.
  2. Her araç için yerel iş dosyası (ornek/<ad>.json) yazılır ve render.py ile video hazırlanır (IS_DOSYA modu).
Çıktı: cikti/<ad>.mp4 + cikti/<ad>.jpg (kapak) + cikti/<ad>-1.jpg… (üretilen kareler)
Ortam: GEMINI_API_KEY (zorunlu), GORSEL_MODEL (isteğe bağlı, virgüllü yedek listesi), SADECE (isteğe bağlı: tek araç adı)
"""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request

KOK = os.path.dirname(os.path.abspath(__file__))
ANAHTAR = os.environ.get('GEMINI_API_KEY', '').strip()
MODELLER = [m.strip() for m in (os.environ.get('GORSEL_MODEL') or 'gemini-3-pro-image-preview,gemini-2.5-flash-image').split(',') if m.strip()]
ADRES = 'https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent'

GALERI = {'ad': 'Örnek Otomotiv', 'telefon': '', 'vitrin': 'galeriasistani.com/vitrin'}
ORTAK = ('Photorealistic vertical 9:16 smartphone photo taken at a Turkish used car dealership (oto galeri) lot, '
         'other cars for sale softly blurred in the background, natural daylight, clean and professional. '
         'The car is a FICTIONAL design that must not resemble any existing manufacturer or model (no recognizable grille, '
         'headlight or body shape of a real brand); realistic, believable, modern. No brand logos, badges or emblems, '
         'license plate blank white with no characters. No people, no hands, no phones in the frame. ')
ACILAR = [
    'Front three-quarter view of the car, full car visible, lower third of the frame free.',
    'NEW photo of the exact same car from a DIFFERENT camera position: the camera stands at the car\'s left side, '
    'perpendicular to it, showing the full side profile (both wheels on the same side). Do not repeat the front view.',
    'NEW photo inside the exact same car: from the back seat looking at the dashboard, steering wheel and center console, '
    'screens dark or showing simple graphics without text.',
    'NEW photo of the exact same car from BEHIND: rear three-quarter view showing the tail lights and trunk, full car visible.',
]

ARACLAR = [
    {'ad': 'suv', 'tarif': 'a white compact SUV, modern design, alloy wheels', 'sablon': 'dinamik', 'seslendirme': 1, 'ses': 'Charon',
     'kanca': 'Bu temizlikte SUV az bulunur',
     'basliklar': ['', 'Değişensiz', 'Bakımları tam', 'Otomatik vites'],
     'metin': '2021 model, beyaz kompakt SUV. Sadece 48 bin kilometrede, değişeni yok, bakımları zamanında yapılmış. '
              'Dizel motor ve otomatik vitesle şehirde de yolda da çok rahat. Fiyatı 1 milyon 150 bin lira. '
              'Görmek için galerimize bekleriz.',
     'arac': {'baslik': '2021 Kompakt SUV 1.5 Dizel', 'fiyat': '1.150.000 TL',
              'ozellikler': [['Model yılı', '2021'], ['Kilometre', '48.000'], ['Yakıt', 'Dizel'], ['Vites', 'Otomatik']]},
     'renk': {'vurgu': '#d7261e', 'ana': '#1c1f24'}},
    {'ad': 'hatchback', 'tarif': 'a red compact hatchback, sporty but practical, five doors', 'sablon': 'dinamik', 'seslendirme': 0,
     'kanca': 'İlk araba için tam aradığınız',
     'basliklar': ['', 'Ekonomik', 'Bakımlı', 'Kredi uygun'],
     'metin': '2019 model kırmızı hatchback. 72 bin kilometrede, benzinli ve manuel. Az yakar, bakımları yapılmış. '
              'Krediye ve takasa uygun. 685 bin lira.',
     'arac': {'baslik': '2019 Hatchback 1.4 Benzin', 'fiyat': '685.000 TL',
              'ozellikler': [['Model yılı', '2019'], ['Kilometre', '72.000'], ['Yakıt', 'Benzin'], ['Vites', 'Manuel']]},
     'renk': {'vurgu': '#e0a100', 'ana': '#1c1f24'}},
    {'ad': 'sedan', 'tarif': 'a dark navy blue mid-size sedan, elegant, chrome window trim', 'sablon': 'sinematik', 'seslendirme': 1, 'ses': 'Kore',
     'kanca': 'Hibrit, sessiz, ekonomik',
     'basliklar': ['', 'Tramer kaydı yok', 'Garantisi sürüyor', 'Ferah iç mekân'],
     'metin': '2022 model lacivert hibrit sedan. 31 bin kilometrede, tramer kaydı yok, üretici garantisi sürüyor. '
              'Şehir içinde neredeyse sessiz, yakıtı çok az. Fiyatı 1 milyon 480 bin lira. '
              'Randevu için vitrinimizden bize ulaşın.',
     'arac': {'baslik': '2022 Sedan 1.8 Hibrit', 'fiyat': '1.480.000 TL',
              'ozellikler': [['Model yılı', '2022'], ['Kilometre', '31.000'], ['Yakıt', 'Hibrit'], ['Vites', 'Otomatik']]},
     'renk': {'vurgu': '#2f6fe4', 'ana': '#141a2b'}},
]


def gorsel(istem, referans=None):
    """Gemini görsel modeli: PNG/JPEG bayt döner. Modeller sırayla denenir."""
    parcalar = [{'text': istem}]
    if referans:
        parcalar.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(referans).decode()}})
    son = None
    for model in MODELLER:
        for deneme in range(3):
            govde = {'contents': [{'parts': parcalar}],
                     'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '9:16'}}}
            try:
                rq = urllib.request.Request(ADRES.format(model), json.dumps(govde).encode(),
                                            {'x-goog-api-key': ANAHTAR, 'Content-Type': 'application/json'})
                with urllib.request.urlopen(rq, timeout=240) as r:
                    y = json.loads(r.read())
                for p in y['candidates'][0]['content']['parts']:
                    v = p.get('inlineData') or p.get('inline_data')
                    if v:
                        print(f'  görsel: {model}')
                        return base64.b64decode(v['data'])
                son = f'{model}: görsel dönmedi'
            except urllib.error.HTTPError as e:
                son = f'{model}: HTTP {e.code} {e.read()[:200]!r}'
                if e.code in (400, 403, 404):
                    break   # bu model yok / izin yok: sıradakine geç
            except Exception as e:  # noqa: BLE001
                son = f'{model}: {e}'
            time.sleep(6 * (deneme + 1))
    raise RuntimeError(son or 'görsel üretilemedi')


def main():
    if not ANAHTAR:
        print('GEMINI_API_KEY yok', file=sys.stderr); return 2
    klasor = os.path.join(KOK, 'ornek'); cikti = os.path.join(KOK, 'cikti')
    os.makedirs(klasor, exist_ok=True); os.makedirs(cikti, exist_ok=True)
    sadece = os.environ.get('SADECE', '').strip()
    for a in ARACLAR:
        if sadece and a['ad'] != sadece:
            continue
        print(f"{a['ad']}: görseller")
        dosyalar, ilk = [], None
        for i, aci in enumerate(ACILAR):
            png = gorsel(ORTAK + 'The car: ' + a['tarif'] + '. ' + aci + (' Keep the car identical to the reference photo.' if ilk else ''), ilk)
            ilk = ilk or png
            ad = f"{a['ad']}-{i + 1}.png"
            with open(os.path.join(klasor, ad), 'wb') as f:
                f.write(png)
            dosyalar.append(ad)
            subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', os.path.join(klasor, ad), '-q:v', '3', os.path.join(cikti, ad.replace('.png', '.jpg'))], check=False)
        is_ = {'fotolar': dosyalar, 'seslendirme': a['seslendirme'], 'ses': a.get('ses', 'Charon'), 'sablon': a['sablon'],
               'kanca': a['kanca'], 'basliklar': a['basliklar'], 'metin': a['metin'], 'galeri': GALERI, 'arac': a['arac'], 'renk': a['renk'],
               'stil': 'Bir araç galerisinin Instagram videosu için seslendir: enerjik, samimi ve net bir Türkçe ile, ne çok hızlı ne yavaş oku.'}
        yol = os.path.join(klasor, a['ad'] + '.json')
        with open(yol, 'w', encoding='utf-8') as f:
            json.dump({'is': is_}, f, ensure_ascii=False)
        print(f"{a['ad']}: video")
        subprocess.run([sys.executable, os.path.join(KOK, 'render.py')], check=True,
                       env={**os.environ, 'IS_DOSYA': yol, 'CIKTI_KLASOR': cikti})
    return 0


if __name__ == '__main__':
    sys.exit(main())
