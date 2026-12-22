#!/usr/bin/env python3
"""
Galeri Asistanı · Araç Reels render (v3.103: seslendirmesiz mod ve yerel örnek işler; v3.97.3 sesle eşleşen altyazı)

Galeri Asistanı işi repository_dispatch ile başlatır; client_payload.is = iş adresi (…/reels-is?t=KOD).
  1. İş bilgisini, fotoğrafları ve logoyu iş adresinden alır.
  2. Seslendirmeyi Gemini TTS ile üretir (GEMINI_API_KEY gizli değişkeni).
  3. 1080 × 1920, 30 fps video hazırlar:
       · açılış: dikkat çeken kısa cümle (kanca) satır satır belirir
       · fotoğraflar: tam ekran kaydırma ya da kart görünümünde yakınlaşma, sahneler arası hareketli geçişler
       · özellik kartları (yıl, km, yakıt, vites) sırayla kayarak gelir
       · seslendirmeyle eş zamanlı, öne çıkan kelimesi renkli altyazı
       · fiyat sahnesi (rakam sayarak gelir) ve galeri kartı (logo, telefon, vitrin adresi)
       · galerinin kendi renkleri, üstte ilerleme çubuğu, geçişlerde hafif ses efekti
  4. MP4'ü ve kapak görselini aynı adrese POST eder. Hata olursa hata metnini gönderir.

Ortam değişkenleri: IS_ADRESI, GEMINI_API_KEY (zorunlu) · GEMINI_ADRES (test), REELS_HIZLI=1 (küçük, hızlı deneme),
MUZIK (isteğe bağlı müzik dosyası; varsayılan depodaki muzik.mp3).  Gerekenler: Python 3.9+, Pillow, ffmpeg.
"""
import base64, io, json, math, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request, uuid, wave

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

KOK = os.path.dirname(os.path.abspath(__file__))
HIZLI = os.environ.get('REELS_HIZLI') == '1'
OLCEK = 0.25 if HIZLI else 1.0
W, H = int(1080 * OLCEK) // 2 * 2, int(1920 * OLCEK) // 2 * 2
FPS = 15 if HIZLI else 30
SON_KART = 3.4
FIYAT_SAHNE = 2.4
SAHNE_EN_AZ = 2.3

SABLON = {
    # gecisler: ffmpeg xfade adları, sırayla dönülür
    'dinamik':   {'gecis': 0.35, 'gecisler': ['slideleft', 'smoothup', 'circleopen', 'slideright', 'zoomin', 'smoothleft'], 'yakin': 0.09, 'serit': False, 'efekt': True},
    'sinematik': {'gecis': 0.6,  'gecisler': ['fade', 'fadeblack', 'dissolve'],                                       'yakin': 0.05, 'serit': True,  'efekt': False},
}

FONT_KALIN = [os.path.join(KOK, 'fonts', 'InterDisplay-ExtraBold.otf'), '/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf',
              '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
FONT_ORTA = [os.path.join(KOK, 'fonts', 'Inter-SemiBold.otf'), '/usr/share/fonts/opentype/inter/Inter-SemiBold.otf',
             '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']


def font(liste, boy):
    for yol in liste:
        if os.path.isfile(yol):
            return ImageFont.truetype(yol, max(8, int(boy * OLCEK)))
    return ImageFont.load_default()


def px(v):
    return int(round(v * OLCEK))


def renk(hexs, varsayilan=(214, 40, 40)):
    m = re.fullmatch(r'#?([0-9a-fA-F]{6})', str(hexs or ''))
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else varsayilan


def ustyazi(c):
    """Renkli zeminde okunacak yazı rengi"""
    l = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    return (20, 22, 26) if l > 150 else (255, 255, 255)


# ------------------------------------------------------------------ ağ

def istek(url, veri=None, basliklar=None, zaman=60):
    r = urllib.request.Request(url, data=veri, headers=basliklar or {'User-Agent': 'galeri-reels/1'})
    with urllib.request.urlopen(r, timeout=zaman) as y:
        return y.read()


# ------------------------------------------------------------------ seslendirme

def seslendir(is_, hedef):
    anahtar = os.environ.get('GEMINI_API_KEY', '').strip()
    if not anahtar:
        raise RuntimeError('GEMINI_API_KEY tanımlı değil')
    adres = os.environ.get('GEMINI_ADRES', 'https://generativelanguage.googleapis.com').rstrip('/')
    model = is_.get('tts_model') or 'gemini-3.1-flash-tts-preview'
    govde = {'contents': [{'parts': [{'text': f"{is_.get('stil', '')}\n\n{is_['metin']}"}]}],
             'generationConfig': {'responseModalities': ['AUDIO'],
                                  'speechConfig': {'voiceConfig': {'prebuiltVoiceConfig': {'voiceName': is_.get('ses') or 'Charon'}}}}}
    son = None
    for deneme in range(3):
        try:
            y = json.loads(istek(f'{adres}/v1beta/models/{urllib.parse.quote(model)}:generateContent', json.dumps(govde).encode(),
                                 {'x-goog-api-key': anahtar, 'Content-Type': 'application/json'}, 180))
            parca = next(p['inlineData'] for p in y['candidates'][0]['content']['parts'] if 'inlineData' in p)
            pcm = base64.b64decode(parca['data'])
            m = re.search(r'rate=(\d+)', parca.get('mimeType', ''))
            hiz = int(m.group(1)) if m else 24000
            with wave.open(hedef, 'wb') as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(hiz); w.writeframes(pcm)
            return len(pcm) / 2 / hiz
        except urllib.error.HTTPError as e:
            son = f'Gemini TTS HTTP {e.code}'
            if e.code not in (429, 500, 503):
                break
        except Exception as e:  # noqa: BLE001
            son = f'Gemini TTS: {e}'
        time.sleep(8 * (deneme + 1))
    raise RuntimeError(son or 'seslendirme üretilemedi')


# ------------------------------------------------------------------ görseller


def gonder(url, alanlar, dosyalar=None):
    """dosyalar: {alan: (yol, dosya adı, tür)}"""
    sinir = uuid.uuid4().hex
    govde = io.BytesIO()
    for k, v in alanlar.items():
        govde.write(f'--{sinir}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for alan, (yol, ad, tur) in (dosyalar or {}).items():
        govde.write(f'--{sinir}\r\nContent-Disposition: form-data; name="{alan}"; filename="{ad}"\r\nContent-Type: {tur}\r\n\r\n'.encode())
        with open(yol, 'rb') as f:
            govde.write(f.read())
        govde.write(b'\r\n')
    govde.write(f'--{sinir}--\r\n'.encode())
    return istek(url, govde.getvalue(), {'Content-Type': f'multipart/form-data; boundary={sinir}', 'User-Agent': 'galeri-reels/2'}, 300)


# ------------------------------------------------------------------ altyazı zamanlaması

# ------------------------------------------------------------------ altyazı zamanlaması
# Seslendirme hızı sabit değil: cümle aralarında duraklar, başta ve sonda sessizlik var, "1.250.000 TL" yazıda kısa ama
# okunuşu uzun. Eski yöntem süreyi harf sayısına göre dağıttığı için yazılar sesin önüne geçiyordu. Şimdi:
#   1) ffmpeg silencedetect ile sesin gerçekten konuşulan aralıkları bulunur (sessizlikte altyazı ilerlemez),
#   2) her kelimenin okunuş uzunluğu hece sayısıyla tahmin edilir (sayılar, TL, km, % okunuşlarıyla açılır),
#   3) noktalama sonrası duraklar bulunan sessizliklere oturtulur.

BIRLER = ['', 'bir', 'iki', 'üç', 'dört', 'beş', 'altı', 'yedi', 'sekiz', 'dokuz']
ONLAR = ['', 'on', 'yirmi', 'otuz', 'kırk', 'elli', 'altmış', 'yetmiş', 'seksen', 'doksan']


def sayi_oku(n):
    """Tam sayının Türkçe okunuşu (1250000 → 'bir milyon iki yüz elli bin')."""
    if n == 0:
        return 'sıfır'
    parcalar = []
    for deger, ad in ((10 ** 9, 'milyar'), (10 ** 6, 'milyon'), (1000, 'bin'), (1, '')):
        k, n = divmod(n, deger)
        if not k:
            continue
        y, kalan = divmod(k, 100)
        o, b = divmod(kalan, 10)
        uc = ((BIRLER[y] + ' ' if y > 1 else '') + ('yüz ' if y else '') + ONLAR[o] + ' ' + BIRLER[b]).split()
        if ad == 'bin' and k == 1:
            uc = []
        parcalar += uc + ([ad] if ad else [])
    return ' '.join(parcalar)


KISALTMA = {'tl': 'lira', 'km': 'kilometre', 'hp': 'beygir', 'bg': 'beygir', 'cc': 'santimetreküp', 'dsg': 'de se ge',
            'tdi': 'te de i', 'tsi': 'te se i', 'cvt': 'ce ve te', 'abs': 'a be se', 'suv': 'es yu vi'}


def okunus(kelime):
    """Kelimenin okunduğu hâli (yalnızca süre tahmini için)."""
    k = kelime.lower().strip('"\'“”‘’()[]')
    k = re.sub(r'[.!?…:;,]+$', '', k)
    cikti = []
    for p in re.findall(r'%|\d[\d.]*(?:,\d+)?|[^\W\d_]+', k):
        if p == '%':
            cikti.append('yüzde')
        elif p[0].isdigit():
            tam, _, kesir = p.partition(',')
            if re.fullmatch(r'\d{1,3}(\.\d{3})+', tam):
                tam = tam.replace('.', '')
            elif '.' in tam:                       # 1.6 gibi: "bir nokta altı"
                a, _, b = tam.partition('.')
                cikti += [sayi_oku(int(a or 0)), 'nokta', sayi_oku(int(b or 0))]
                continue
            cikti.append(sayi_oku(int(tam[:15] or 0)))
            if kesir:
                cikti += ['virgül', sayi_oku(int(kesir[:6]))]
        else:
            cikti.append(KISALTMA.get(p, p))
    return ' '.join(cikti) or k


def hece(kelime):
    return max(1, len(re.findall(r'[aeıioöuüâîû]', okunus(kelime))))


def konusma_araliklari(wav, sure):
    """Sesin konuşulan aralıkları [(bas, bit)]; bulunamazsa tamamı."""
    try:
        e = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', wav, '-af', 'silencedetect=noise=-38dB:d=0.14', '-f', 'null', '-'],
                           capture_output=True, text=True, timeout=60).stderr
    except Exception:  # noqa: BLE001
        return [(0.0, sure)]
    sessiz, bas = [], None
    for m in re.finditer(r'silence_(start|end): ([\d.]+)', e):
        if m.group(1) == 'start':
            bas = float(m.group(2))
        elif bas is not None:
            sessiz.append((bas, float(m.group(2)))); bas = None
    if bas is not None:
        sessiz.append((bas, sure))
    aralik, t = [], 0.0
    for a, b in sessiz:
        if a - t > 0.05:
            aralik.append((t, a))
        t = max(t, b)
    if sure - t > 0.05:
        aralik.append((t, sure))
    return aralik or [(0.0, sure)]


def kelime_zamanlari(kelimeler, aralik):
    """Her kelimenin başlangıç ve bitişi. Kelimeler konuşma aralıklarına hece ağırlığıyla yayılır;
    noktalamada biten kelimeden sonraki kelime, yakındaki bir sessizliğin bitişine (yeni nefese) oturtulur."""
    agirlik = [hece(k) + 0.6 for k in kelimeler]
    durak = [bool(re.search(r'[.!?…:;,]["”’)]*$', k)) for k in kelimeler]
    konus = sum(b - a for a, b in aralik) or 1.0
    top = sum(agirlik) or 1.0

    def gercek(z):                              # konuşma süresindeki z noktası → gerçek zaman (sessizlikler atlanır)
        for a, b in aralik:
            if z <= b - a:
                return a + z
            z -= b - a
        return aralik[-1][1]

    bas_l, z = [], 0.0
    for w in agirlik:
        bas_l.append(gercek(z)); z += konus * w / top
    yeni_nefes = [a for a, _ in aralik]          # konuşmanın yeniden başladığı anlar
    for i in range(1, len(kelimeler)):
        if durak[i - 1]:
            yakin = min(yeni_nefes, key=lambda x: abs(x - bas_l[i]))
            if abs(yakin - bas_l[i]) < 0.9:
                bas_l[i] = yakin
    for i in range(1, len(bas_l)):                # sıralı kalsın
        bas_l[i] = max(bas_l[i], bas_l[i - 1] + 0.05)
    bit_l = bas_l[1:] + [aralik[-1][1]]
    return list(zip(bas_l, bit_l))


def altyazi_parcalari(metin, sure, bas=0.4, wav=None):
    """Seslendirmeyi 1–4 kelimelik parçalara böler ve her parçayı kendi kelimelerinin okunduğu ana yerleştirir.
    Döner: [(metin, başlangıç, bitiş, vurgulu_kelime_sirasi)]"""
    kelimeler = metin.split()
    if not kelimeler:
        return []
    parcalar, simdi = [], []
    for i, k in enumerate(kelimeler):
        simdi.append(i)
        uzun = sum(len(kelimeler[x]) for x in simdi) + len(simdi) - 1
        if re.search(r'[.!?…:;,]["”’)]*$', k) or len(simdi) >= 4 or uzun >= 18:
            parcalar.append(simdi); simdi = []
    if simdi:
        parcalar.append(simdi)
    aralik = konusma_araliklari(wav, sure) if wav else [(0.0, sure)]
    zaman = kelime_zamanlari(kelimeler, aralik)
    cikti = []
    for j, p in enumerate(parcalar):
        a = zaman[p[0]][0]
        b = zaman[parcalar[j + 1][0]][0] if j + 1 < len(parcalar) else zaman[p[-1]][1]
        sozcuk = [kelimeler[i] for i in p]
        # vurgu: rakam içeren kelime, yoksa en uzun kelime (5 harften uzunsa)
        vur = next((i for i, x in enumerate(sozcuk) if re.search(r'\d', x)), None)
        if vur is None:
            uz = max(range(len(sozcuk)), key=lambda i: len(re.sub(r'\W', '', sozcuk[i])))
            vur = uz if len(re.sub(r'\W', '', sozcuk[uz])) > 5 else None
        # yazı sesten bir an önce belirsin (okuma payı), ama kelime söylenmeden en fazla 0.08 sn önce
        cikti.append((' '.join(sozcuk), bas + max(0.0, a - 0.08), bas + b, vur))
    return cikti


# ------------------------------------------------------------------ görseller

def kapla(img, w, h, merkez=(0.5, 0.5)):
    return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=merkez)


def kart_zemin(foto, w, h):
    """Bulanık, koyulaştırılmış fotoğraf zemin + ortada fotoğrafın tamamı (yatay araç kesilmesin)."""
    zemin = kapla(foto, w // 4, h // 4).filter(ImageFilter.GaussianBlur(max(2, w // 60))).resize((w, h), Image.BILINEAR)
    zemin = Image.blend(zemin, Image.new('RGB', (w, h), (12, 12, 14)), 0.5)
    oran = foto.width / foto.height
    if oran < 0.8:
        return kapla(foto, w, h)
    fw = w; fh = int(w / oran)
    if fh > h * 0.55:
        fh = int(h * 0.55); fw = int(fh * oran)
    on = foto.resize((fw, fh), Image.LANCZOS)
    golge = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(golge).rounded_rectangle(((w - fw) // 2, int(h * 0.36 - fh / 2) + px(30), (w + fw) // 2, int(h * 0.36 + fh / 2) + px(30)), radius=px(30), fill=(0, 0, 0, 150))
    zemin = zemin.convert('RGBA'); zemin.alpha_composite(golge.filter(ImageFilter.GaussianBlur(px(40))))
    zemin.paste(on, ((w - fw) // 2, max(int(h * 0.12), int(h * 0.36 - fh / 2))))
    return zemin.convert('RGB')


def tam_zemin(foto, w, h, pay=1.0):
    """Fotoğraf ekranı tamamen kaplar; yatay fotoğrafta sahne boyunca yana kaydırılır (genişlik > w)."""
    yuk = int(h * 1.04)
    gen = max(int(w * 1.08), int(foto.width * yuk / foto.height))
    gen = min(gen, int(w * 2.6))                  # çok geniş panoramada kaydırma abartılı olmasın
    return kapla(foto, gen, yuk)


def satirla(metin, fnt, genislik, ciz):
    kelimeler, satirlar, s = metin.split(), [], ''
    for k in kelimeler:
        dene = (s + ' ' + k).strip()
        if ciz.textlength(dene, font=fnt) <= genislik or not s:
            s = dene
        else:
            satirlar.append(s); s = k
    if s:
        satirlar.append(s)
    return satirlar


def golge_yaz(katman, xy, metin, fnt, renk_=(255, 255, 255, 255), golge=0.6, cizgi=0, anchor='la'):
    g = Image.new('RGBA', katman.size, (0, 0, 0, 0))
    ImageDraw.Draw(g).text((xy[0], xy[1] + px(4)), metin, font=fnt, fill=(0, 0, 0, int(255 * golge)), anchor=anchor)
    katman.alpha_composite(g.filter(ImageFilter.GaussianBlur(px(7))))
    ImageDraw.Draw(katman).text(xy, metin, font=fnt, fill=renk_, anchor=anchor,
                                stroke_width=cizgi, stroke_fill=(0, 0, 0, 200) if cizgi else None)


def bos():
    return Image.new('RGBA', (W, H), (0, 0, 0, 0))


def kirp_kutu(k):
    """Katmanın dolu kısmı: (resim, x, y) — overlay daha az piksel taşısın"""
    b = k.getbbox()
    if not b:
        return Image.new('RGBA', (2, 2), (0, 0, 0, 0)), 0, 0
    return k.crop(b), b[0], b[1]


def rozet_katmani(galeri_ad, logo):
    """Sol üstte galeri adı ve logosu (her sahnede)"""
    k = bos(); ciz = ImageDraw.Draw(k)
    f = font(FONT_ORTA, 34)
    x, y, yuk = px(56), px(150), px(78)
    lw = 0; lg = None
    if logo is not None:
        lg = ImageOps.contain(logo.convert('RGBA'), (px(160), yuk - px(22)))
        lw = lg.width + px(14)
    tw = int(ciz.textlength(galeri_ad, font=f)) if galeri_ad else 0
    if not (lw or tw):
        return k
    sol = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sol).rounded_rectangle((x, y + px(6), x + px(30) + lw + tw, y + yuk + px(6)), radius=yuk // 2, fill=(0, 0, 0, 90))
    k.alpha_composite(sol.filter(ImageFilter.GaussianBlur(px(10))))
    ciz.rounded_rectangle((x, y, x + px(30) + lw + tw, y + yuk), radius=yuk // 2, fill=(255, 255, 255, 240))
    if lg is not None:
        k.alpha_composite(lg, (x + px(18), y + (yuk - lg.height) // 2))
    if tw:
        ciz.text((x + px(16) + lw, y + yuk // 2), galeri_ad, font=f, fill=(20, 22, 26, 255), anchor='lm')
    return k


def etiket_png(metin, vurgu, yol):
    """Sahne etiketi: vurgu renginde hap + kalın yazı (sol üst, rozetin altı)"""
    f = font(FONT_KALIN, 50)
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    tw = int(tmp.textlength(metin, font=f))
    w, h = tw + px(64), px(92)
    k = Image.new('RGBA', (w + px(20), h + px(20)), (0, 0, 0, 0))
    ImageDraw.Draw(k).rounded_rectangle((0, px(8), w, h + px(8)), radius=px(18), fill=(0, 0, 0, 110))
    k = k.filter(ImageFilter.GaussianBlur(px(8)))
    ciz = ImageDraw.Draw(k)
    ciz.rounded_rectangle((0, 0, w, h), radius=px(18), fill=vurgu + (255,))
    ciz.text((px(32), h // 2), metin, font=f, fill=ustyazi(vurgu) + (255,), anchor='lm')
    k.save(yol)
    return k.size


def kanca_pngleri(metin, vurgu, klasor):
    """Açılış cümlesi: her satır ayrı PNG (sırayla kayarak gelir). Döner [(yol, x, y)]"""
    f = font(FONT_KALIN, 112)
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    satirlar = satirla(metin, f, W - px(150), tmp)[:3]
    yuk = px(128)
    y0 = int(H * 0.5) - len(satirlar) * yuk // 2 - px(40)
    cikti = []
    for i, s in enumerate(satirlar):
        tw = int(tmp.textlength(s, font=f))
        k = Image.new('RGBA', (tw + px(60), yuk + px(50)), (0, 0, 0, 0))
        vurgulu = i == len(satirlar) - 1 and len(satirlar) > 1
        if vurgulu:   # son satır renkli şeritte
            ImageDraw.Draw(k).rounded_rectangle((px(6), px(10), tw + px(54), yuk + px(22)), radius=px(14), fill=vurgu + (255,))
            ImageDraw.Draw(k).text((px(30), px(14)), s, font=f, fill=ustyazi(vurgu) + (255,))
        else:
            golge_yaz(k, (px(30), px(10)), s, f, golge=0.8)
        yol = os.path.join(klasor, f'kanca{i}.png'); k.save(yol)
        cikti.append((yol, (W - k.width) // 2, y0 + i * (yuk + px(12))))
    return cikti


def ozellik_pngleri(ozellikler, vurgu, klasor):
    """Özellik kartları (2 × 2): etiket küçük, değer büyük. Döner [(yol, x, y)]"""
    cikti = []
    fe, fd = font(FONT_ORTA, 30), font(FONT_KALIN, 54)
    kw, kh = px(440), px(150)
    x0, y0 = (W - 2 * kw - px(24)) // 2, int(H * 0.50)
    for i, (etk, deger) in enumerate(ozellikler[:4]):
        k = Image.new('RGBA', (kw + px(24), kh + px(24)), (0, 0, 0, 0))
        ImageDraw.Draw(k).rounded_rectangle((px(6), px(14), kw, kh + px(8)), radius=px(26), fill=(0, 0, 0, 120))
        k = k.filter(ImageFilter.GaussianBlur(px(10)))
        ciz = ImageDraw.Draw(k)
        ciz.rounded_rectangle((0, 0, kw, kh), radius=px(26), fill=(255, 255, 255, 236))
        ciz.rounded_rectangle((0, 0, px(12), kh), radius=px(6), fill=vurgu + (255,))
        ciz.text((px(40), px(26)), str(etk), font=fe, fill=(95, 99, 108, 255))
        ciz.text((px(40), px(66)), str(deger), font=fd, fill=(18, 20, 24, 255))
        yol = os.path.join(klasor, f'oz{i}.png'); k.save(yol)
        cikti.append((yol, x0 + (i % 2) * (kw + px(24)), y0 + (i // 2) * (kh + px(24))))
    return cikti


def altyazi_png(metin, vur, vurgu, yol):
    f = font(FONT_KALIN, 76)
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    kelimeler = metin.split()
    satirlar = satirla(metin, f, W - px(160), tmp)[:2]
    yuk = px(92)
    k = Image.new('RGBA', (W, len(satirlar) * yuk + px(40)), (0, 0, 0, 0))
    sira = 0
    for si, s in enumerate(satirlar):
        sk = s.split()
        tw = tmp.textlength(s, font=f)
        x = (W - tw) / 2
        for kel in sk:
            renk_ = vurgu + (255,) if vur is not None and sira == vur else (255, 255, 255, 255)
            golge_yaz(k, (x, px(10) + si * yuk), kel, f, renk_=renk_, golge=0.85, cizgi=px(5))
            x += tmp.textlength(kel + ' ', font=f)
            sira += 1
    k.save(yol)
    return k.size


def fiyat_kareleri(fiyat_yazi, vurgu, klasor, kare_sayisi):
    """Fiyat sayarak gelir: rakamlar %72'den gerçeğe yükselir (yumuşak yavaşlama)."""
    rakam = int(re.sub(r'\D', '', fiyat_yazi) or 0)
    f = font(FONT_KALIN, 150)
    fe = font(FONT_ORTA, 40)
    yollar = []
    for i in range(kare_sayisi):
        p = i / max(1, kare_sayisi - 1)
        e = 1 - (1 - p) ** 3
        deger = int(rakam * (0.72 + 0.28 * e)) if i < kare_sayisi - 1 else rakam
        if deger > 10000:
            deger = deger // 1000 * 1000 if i < kare_sayisi - 1 else rakam
        yazi = f"{deger:,}".replace(',', '.') + ' TL'
        k = bos(); ciz = ImageDraw.Draw(k)
        ciz.text((W // 2, int(H * 0.40)), 'Fiyatı', font=fe, fill=(255, 255, 255, 210), anchor='mm')
        golge_yaz(k, (W // 2, int(H * 0.47)), yazi, f, golge=0.8, anchor='mm')
        cizgi = int((W - px(300)) * e)
        ciz.rounded_rectangle(((W - cizgi) // 2, int(H * 0.535), (W + cizgi) // 2, int(H * 0.535) + px(12)), radius=px(6), fill=vurgu + (255,))
        yol = os.path.join(klasor, f'fiyat{i:03d}.png'); k.save(yol); yollar.append(yol)
    return os.path.join(klasor, 'fiyat%03d.png')


def son_kart(is_, son_foto, logo, vurgu, ana):
    g, a = is_.get('galeri', {}), is_.get('arac', {})
    zemin = kapla(son_foto, W // 6, H // 6).filter(ImageFilter.GaussianBlur(max(2, W // 90)))
    zemin = Image.blend(zemin.resize((W, H), Image.BILINEAR), Image.new('RGB', (W, H), tuple(max(0, c // 4) for c in ana)), 0.78).convert('RGBA')
    ciz = ImageDraw.Draw(zemin)
    y = px(470)
    if logo is not None:
        lg = ImageOps.contain(logo.convert('RGBA'), (px(440), px(230)))
        plaka = Image.new('RGBA', (lg.width + px(70), lg.height + px(52)), (0, 0, 0, 0))
        ImageDraw.Draw(plaka).rounded_rectangle((0, 0, plaka.width - 1, plaka.height - 1), radius=px(30), fill=(255, 255, 255, 245))
        plaka.alpha_composite(lg, (px(35), px(26)))
        zemin.alpha_composite(plaka, ((W - plaka.width) // 2, y))
        y += plaka.height + px(60)
    fb = font(FONT_KALIN, 76)
    for s in satirla(g.get('ad', ''), fb, W - px(160), ciz)[:2]:
        ciz.text((W // 2, y), s, font=fb, fill=(255, 255, 255, 255), anchor='mt'); y += px(92)
    y += px(18)
    if a.get('baslik'):
        ciz.text((W // 2, y), a['baslik'], font=font(FONT_ORTA, 42), fill=(255, 255, 255, 210), anchor='mt'); y += px(70)
    if a.get('fiyat'):
        ff = font(FONT_KALIN, 62); tw = ciz.textlength(a['fiyat'], font=ff)
        ciz.rounded_rectangle((W // 2 - tw / 2 - px(40), y, W // 2 + tw / 2 + px(40), y + px(106)), radius=px(53), fill=(255, 255, 255, 255))
        ciz.text((W // 2, y + px(53)), a['fiyat'], font=ff, fill=(16, 18, 22, 255), anchor='mm'); y += px(160)
    if g.get('telefon'):
        ft = font(FONT_KALIN, 60); yazi = 'Ara: ' + g['telefon']; tw = ciz.textlength(yazi, font=ft)
        ciz.rounded_rectangle((W // 2 - tw / 2 - px(50), y, W // 2 + tw / 2 + px(50), y + px(120)), radius=px(60), fill=vurgu + (255,))
        ciz.text((W // 2, y + px(60)), yazi, font=ft, fill=ustyazi(vurgu) + (255,), anchor='mm'); y += px(170)
    if g.get('vitrin'):
        v = re.sub(r'^https?://(www\.)?', '', g['vitrin'])
        fv = font(FONT_ORTA, 34)
        while ciz.textlength(v, font=fv) > W - px(120) and len(v) > 20:
            v = v[:-2]
        ciz.text((W // 2, y), v, font=fv, fill=(255, 255, 255, 190), anchor='mt')
    return zemin.convert('RGB')


# ------------------------------------------------------------------ ffmpeg

def ffmpeg(arg):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y'] + arg, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError('ffmpeg: ' + (p.stderr.strip().splitlines() or ['bilinmeyen hata'])[-1][:160])


def kayan(x, y, bas, sure=0.35, dx=0, dy=0):
    """overlay için x/y ifadesi: bas anında (dx,dy) uzaktan yumuşakça yerine gelir"""
    e = f"(1-pow(1-min(1,max(0,(t-{bas:.3f})/{sure})),3))"
    return f"{x}+{dx}*(1-{e})", f"{y}+{dy}*(1-{e})"


def sahne_klip(zemin, tur, sure, cikti, yakin, yon, katmanlar, gecici, ad, video=None):
    """tur: 'tam' (yana kaydırma) | 'kart' (yakınlaşma) | 'video' (galericinin videosundan bir bölüm).
    video: (dosya, başlangıç, dikey, döngü). katmanlar: [(png, x, y, bas, dx, dy)] kayarak ve belirerek gelir"""
    n = max(2, int(round(sure * FPS)))
    if video:
        dosya, ss, dikey, dongu = video
        girdiler = (['-stream_loop', '-1'] if dongu else []) + ['-ss', f'{ss:.3f}', '-t', f'{n / FPS + 0.2:.3f}', '-i', dosya]
    else:
        zp = os.path.join(gecici, f'{ad}_z.png'); zemin.save(zp)
        girdiler = ['-loop', '1', '-framerate', str(FPS), '-t', f'{n / FPS:.3f}', '-i', zp]
    if video and dikey:
        f = f"[0:v]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,format=yuv420p[a0]"
    elif video:
        kw, kh = W // 4 // 2 * 2, H // 4 // 2 * 2
        f = (f"[0:v]fps={FPS},split[va][vb];[va]scale={kw}:{kh}:force_original_aspect_ratio=increase,crop={kw}:{kh},boxblur=6:2,"
             f"scale={W}:{H},eq=brightness=-0.13[bg];[vb]scale={W}:-2[fg];[bg][fg]overlay=0:'{H}*0.38-h/2',setsar=1,format=yuv420p[a0]")
    elif tur == 'tam':
        ileri = f"(iw-{W})*t/{n / FPS:.3f}"
        x = ileri if yon == 0 else f"(iw-{W})-{ileri}"
        f = f"[0:v]crop={W}:{H}:x='{x}':y='(ih-{H})/2',setsar=1,format=yuv420p[a0]"
    else:
        z = f"1+{yakin}*on/{n}"
        f = f"[0:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p[a0]"
    son = '[a0]'
    for i, (png, x, y, bas, dx, dy) in enumerate(katmanlar):
        girdiler += ['-loop', '1', '-framerate', str(FPS), '-t', f'{n / FPS:.3f}', '-i', png]
        xe, ye = kayan(x, y, bas, dx=dx, dy=dy)
        f += f";[{i + 1}:v]format=rgba,fade=in:st={bas:.3f}:d=0.3:alpha=1[k{i}];{son}[k{i}]overlay=x='{xe}':y='{ye}':format=auto[a{i + 1}]"
        son = f'[a{i + 1}]'
    f += f";{son}format=yuv420p[v]"
    ffmpeg(girdiler + ['-filter_complex', f, '-map', '[v]', '-frames:v', str(n), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-r', str(FPS), cikti])
    return n / FPS


def fiyat_klip(zemin, desen, sure, cikti, kare_sayisi):
    n = max(2, int(round(sure * FPS)))
    girdiler = ['-loop', '1', '-framerate', str(FPS), '-t', f'{n / FPS:.3f}', '-i', zemin,
                '-framerate', str(FPS), '-i', desen]
    f = (f"[0:v]zoompan=z='1+0.04*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},setsar=1[a];"
         f"[1:v]format=rgba,tpad=stop_mode=clone:stop_duration={sure},fade=in:st=0:d=0.25:alpha=1[f];"
         f"[a][f]overlay=0:0:format=auto,format=yuv420p[v]")
    ffmpeg(girdiler + ['-filter_complex', f, '-map', '[v]', '-frames:v', str(n), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-r', str(FPS), cikti])
    return n / FPS


def birlestir(klipler, sureler, gecisler, gecis, ses, toplam, cikti, muzik, rozet, altyazilar, vurgu, serit, efekt, ortam=None):
    """Sahneleri geçişlerle birleştirir; rozet, ilerleme çubuğu, altyazılar ve ses burada eklenir."""
    girdiler, f = [], []
    for k in klipler:
        girdiler += ['-i', k]
    son, ofset, gecis_anlari = '[0:v]', 0.0, []
    for i in range(1, len(klipler)):
        ofset += sureler[i - 1] - gecis
        gecis_anlari.append(ofset)
        f.append(f"{son}[{i}:v]xfade=transition={gecisler[(i - 1) % len(gecisler)]}:duration={gecis}:offset={ofset:.3f}[x{i}]")
        son = f'[x{i}]'
    ni = len(klipler)
    # rozet (son karta kadar)
    girdiler += ['-loop', '1', '-framerate', str(FPS), '-t', f'{toplam:.3f}', '-i', rozet]
    rozet_bitis = toplam - SON_KART + gecis
    f.append(f"[{ni}:v]format=rgba[roz];{son}[roz]overlay=0:0:enable='lt(t,{rozet_bitis:.3f})':format=auto[r0]")
    son = '[r0]'; ni += 1
    # sinematik: üst ve alt siyah şerit
    if serit:
        f.append(f"{son}drawbox=x=0:y=0:w=iw:h={px(110)}:color=black@1:t=fill,drawbox=x=0:y=ih-{px(110)}:w=iw:h={px(110)}:color=black@1:t=fill[s0]")
        son = '[s0]'
    # ilerleme çubuğu
    hx = '0x%02X%02X%02X' % vurgu
    f.append(f"{son}drawbox=x=0:y=0:w=iw:h={max(2, px(10))}:color=white@0.25:t=fill,"
             f"drawbox=x=0:y=0:w='iw*t/{toplam:.3f}':h={max(2, px(10))}:color={hx}@1:t=fill[p0]")
    son = '[p0]'
    # altyazılar
    for j, (png, a, b, yy) in enumerate(altyazilar):
        girdiler += ['-loop', '1', '-framerate', str(FPS), '-t', f'{b - a + 0.05:.3f}', '-itsoffset', f'{a:.3f}', '-i', png]
        xe, ye = kayan('0', str(yy), a, sure=0.14, dy=px(26))
        f.append(f"[{ni}:v]format=rgba,fade=in:st={a:.3f}:d=0.1:alpha=1[t{j}];{son}[t{j}]overlay=x='{xe}':y='{ye}':eof_action=pass:repeatlast=0:enable='between(t,{a:.3f},{b:.3f})':format=auto[o{j}]")
        son = f'[o{j}]'; ni += 1
    f.append(f"{son}format=yuv420p[v]")
    # ses: konuşma + geçiş efektleri + (varsa) müzik, konuşma sırasında müzik kısılır
    girdiler += ['-i', ses]; si = ni; ni += 1
    f.append(f"[{si}:a]aresample=48000,adelay=400|400,loudnorm=I=-15:TP=-1.5:LRA=9,apad,atrim=0:{toplam:.3f},asplit=3[konus][anahtar][anahtar2]")
    karisim = ['[konus]']
    if efekt and gecis_anlari:
        for j, an in enumerate(gecis_anlari):
            girdiler += ['-f', 'lavfi', '-t', '0.45', '-i', 'anoisesrc=c=pink:a=0.35:r=48000']
            ms = max(0, int((an - 0.12) * 1000))
            f.append(f"[{ni}:a]highpass=f=700,lowpass=f=7000,afade=t=in:d=0.18,afade=t=out:st=0.18:d=0.27,volume=0.22,adelay={ms}|{ms}[w{j}]")
            karisim.append(f'[w{j}]'); ni += 1
    if muzik:
        girdiler += ['-stream_loop', '-1', '-i', muzik]
        f.append(f"[{ni}:a]aresample=48000,volume=0.20,atrim=0:{toplam:.3f},afade=t=out:st={max(0, toplam - 1.8):.3f}:d=1.8[mz];"
                 f"[mz][anahtar]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=350[mzk]")
        karisim.append('[mzk]'); ni += 1
    else:
        f.append("[anahtar]anullsink")
    # galericinin videosunun kendi sesi (motor, ortam): kısık; konuşurken daha da kısılır
    if ortam:
        etiketler = []
        for j, w in enumerate(ortam):
            girdiler += ['-i', w]
            f.append(f"[{ni}:a]aresample=48000,aformat=channel_layouts=stereo[or{j}]"); etiketler.append(f'[or{j}]'); ni += 1
        son_a = etiketler[0]
        for j in range(1, len(etiketler)):
            f.append(f"{son_a}{etiketler[j]}acrossfade=d={gecis}:c1=tri:c2=tri[oc{j}]"); son_a = f'[oc{j}]'
        f.append(f"{son_a}volume=0.45,apad,atrim=0:{toplam:.3f}[ort];[ort][anahtar2]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=400[ortd]")
        karisim.append('[ortd]')
    else:
        f.append("[anahtar2]anullsink")
    f.append(f"{''.join(karisim)}amix=inputs={len(karisim)}:duration=first:normalize=0,atrim=0:{toplam:.3f}[a]")
    ffmpeg(girdiler + ['-filter_complex', ';'.join(f), '-map', '[v]', '-map', '[a]', '-t', f'{toplam:.3f}',
                       '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', str(FPS),
                       '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-movflags', '+faststart', cikti])


# ------------------------------------------------------------------ galericinin videosu (v3.94)

def indir(url, yol):
    r = urllib.request.Request(url, headers={'User-Agent': 'galeri-reels/2'})
    with urllib.request.urlopen(r, timeout=600) as y, open(yol, 'wb') as f:
        while True:
            b = y.read(1 << 20)
            if not b:
                break
            f.write(b)


def video_bilgi(yol):
    p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', yol], capture_output=True, text=True)
    j = json.loads(p.stdout or '{}')
    sure = float((j.get('format') or {}).get('duration') or 0)
    ses = any(st.get('codec_type') == 'audio' for st in j.get('streams', []))
    if sure <= 0.3:
        raise RuntimeError('video okunamadı')
    return sure, ses


def video_kare(yol, t, cikti):
    ffmpeg(['-ss', f'{t:.2f}', '-i', yol, '-frames:v', '1', cikti])   # ffmpeg telefonun döndürme bilgisini uygular
    return Image.open(cikti).convert('RGB')


def ses_bolum(dosya, ss, sure, dongu, ses_var, cikti):
    if ses_var:
        ffmpeg((['-stream_loop', '-1'] if dongu else []) + ['-ss', f'{ss:.3f}', '-t', f'{sure:.3f}', '-i', dosya, '-vn', '-ac', '2', '-ar', '48000',
                '-af', f'apad,atrim=0:{sure:.3f},afade=t=in:d=0.08,afade=t=out:st={max(0, sure - 0.1):.3f}:d=0.1', cikti])
    else:
        sessiz(sure, cikti)


def sessiz(sure, cikti):
    ffmpeg(['-f', 'lavfi', '-t', f'{sure:.3f}', '-i', 'anullsrc=r=48000:cl=stereo', cikti])


def video_bolumleri(kaynaklar, adet, uzun):
    """Bölümleri videolara süreleriyle orantılı dağıtır; her videoda başından sonuna eşit aralıklı.
    Döner [(kaynak_sira, başlangıç, döngü)]"""
    top = sum(k['sure'] for k in kaynaklar)
    pay = [max(1, round(adet * k['sure'] / top)) for k in kaynaklar]
    while sum(pay) > adet and max(pay) > 1:
        pay[pay.index(max(pay))] -= 1
    while sum(pay) < adet:
        pay[pay.index(max(pay, key=lambda x: x))] += 1
    cikti = []
    for i, (k, m) in enumerate(zip(kaynaklar, pay)):
        d = k['sure']
        if d <= uzun + 0.3:
            for _ in range(m):
                cikti.append((i, 0.0, d < uzun))
        else:
            for j in range(m):
                cikti.append((i, (d - uzun) * (j + 0.5) / m, False))
    return cikti


# ------------------------------------------------------------------ ana akış

def kaynak_oku(is_adresi, u):
    """İş adresine göreli dosya; yerel işte (IS_DOSYA) dosya yolu"""
    if not is_adresi.startswith(('http://', 'https://')):
        with open(os.path.join(os.path.dirname(is_adresi), u), 'rb') as f:
            return f.read()
    return istek(urllib.parse.urljoin(is_adresi, u))


def calis(is_adresi, gecici):
    if not is_adresi.startswith(('http://', 'https://')):
        with open(is_adresi, encoding='utf-8') as f:
            is_ = json.load(f)['is']
    else:
        is_ = json.loads(istek(is_adresi))['is']
    kaynaklar = []
    if is_.get('kaynak') == 'video':
        for i, u in enumerate(is_.get('videolar') or []):
            yol = os.path.join(gecici, f'kaynak{i}.video'); indir(urllib.parse.urljoin(is_adresi, u), yol)
            sure, ses_var = video_bilgi(yol)
            kare = video_kare(yol, min(1.0, sure / 3), os.path.join(gecici, f'kare{i}.png'))
            kaynaklar.append({'yol': yol, 'sure': sure, 'ses': ses_var, 'dikey': kare.height > kare.width, 'kare': kare})
        if not kaynaklar:
            raise RuntimeError('video yok')
        fotolar = [k['kare'] for k in kaynaklar]
    else:
        fotolar = [ImageOps.exif_transpose(Image.open(io.BytesIO(kaynak_oku(is_adresi, u)))).convert('RGB') for u in is_['fotolar']]
        if len(fotolar) < 2:
            raise RuntimeError('fotoğraf yok')
    logo = None
    if is_.get('logo'):
        try:
            logo = Image.open(io.BytesIO(kaynak_oku(is_adresi, is_['logo'])))
        except Exception:  # noqa: BLE001
            logo = None
    sb = SABLON.get(is_.get('sablon') or 'dinamik', SABLON['dinamik'])
    rk = is_.get('renk') or {}
    vurgu, ana = renk(rk.get('vurgu')), renk(rk.get('ana'), (20, 24, 32))
    g, a = is_.get('galeri', {}), is_.get('arac', {})

    ses = os.path.join(gecici, 'ses.wav')
    sesli = str(is_.get('seslendirme', 1)) not in ('0', 'False', 'false', '')
    if sesli:
        konusma = seslendir(is_, ses)
    else:   # v3.103 seslendirmesiz (Vitrin paketi): altyazı metnin uzunluğuna göre akar, ses yok (müzik Instagram'da eklenir)
        konusma = max(len(fotolar) * 2.4, min(24.0, len(is_.get('metin', '').split()) * 0.42))
        sessiz(konusma + 1.2, ses)

    fiyat_var = bool(a.get('fiyat'))
    gecis = sb['gecis']
    sabit = (FIYAT_SAHNE if fiyat_var else 0) + SON_KART
    if kaynaklar:   # videodan: ~3 sn'lik bölümler; video kısaysa seslendirme kadar
        ana_sure = konusma + 1.1 - sabit
        n = max(2, min(9, round(ana_sure / 3.0)))
    else:
        n = len(fotolar)
    parca = n + (1 if fiyat_var else 0) + 1
    toplam = max(konusma + 0.4 + 0.7, n * SAHNE_EN_AZ + sabit - (parca - 1) * gecis)
    sahne = (toplam - sabit + (parca - 1) * gecis) / n
    bolumler = video_bolumleri(kaynaklar, n, sahne + 0.2) if kaynaklar else []
    ortam = [] if (kaynaklar and int(is_.get('orijinal_ses', 1))) else None
    basliklar = (is_.get('basliklar') or []) + [''] * n

    klipler, sureler = [], []
    for i in range(n):
        foto = fotolar[i % len(fotolar)]
        vid = None
        if kaynaklar:
            ks, ss, dongu = bolumler[i]
            k = kaynaklar[ks]
            vid = (k['yol'], ss, k['dikey'], dongu)
            if ortam is not None:
                w = os.path.join(gecici, f'or{i}.wav'); ses_bolum(k['yol'], ss, sahne, dongu, k['ses'], w); ortam.append(w)
        tur = 'tam' if (i % 2 == 0 or sb['serit']) else 'kart'
        if vid:
            zemin = None
        elif tur == 'tam':
            zemin = tam_zemin(foto, W, H)
            zemin = Image.blend(zemin, Image.new('RGB', zemin.size, (0, 0, 0)), 0.12)
        else:
            zemin = kart_zemin(foto, int(W * 1.4) // 2 * 2, int(H * 1.4) // 2 * 2)
        katmanlar = []
        if i == 0 and (is_.get('kanca') or '').strip():
            for j, (yol, x, y) in enumerate(kanca_pngleri(is_['kanca'].strip(), vurgu, gecici)):
                katmanlar.append((yol, x, y, 0.15 + 0.22 * j, 0, px(60)))
        elif basliklar[i % len(basliklar)].strip() if kaynaklar else basliklar[i].strip():
            yol = os.path.join(gecici, f'etk{i}.png'); etiket_png(basliklar[i % len(basliklar)].strip(), vurgu, yol)
            katmanlar.append((yol, px(56), px(262), 0.25, -px(80), 0))
        if i == 1 or (n == 1 and i == 0):
            for j, (yol, x, y) in enumerate(ozellik_pngleri(a.get('ozellikler') or [], vurgu, gecici)):
                katmanlar.append((yol, x, y, 0.45 + 0.14 * j, 0, px(70)))
        cp = os.path.join(gecici, f'c{i}.mp4')
        sureler.append(sahne_klip(zemin, tur, sahne, cp, sb['yakin'], i % 2, katmanlar, gecici, f's{i}', video=vid))
        klipler.append(cp)

    if fiyat_var:
        fz = kapla(fotolar[0], W, H).filter(ImageFilter.GaussianBlur(px(18)))
        fz = Image.blend(fz, Image.new('RGB', (W, H), tuple(max(0, c // 4) for c in ana)), 0.72)
        fzp = os.path.join(gecici, 'fz.png'); fz.save(fzp)
        desen = fiyat_kareleri(a['fiyat'], vurgu, gecici, max(6, int(FPS * 0.9)))
        cp = os.path.join(gecici, 'cfiyat.mp4')
        sureler.append(fiyat_klip(fzp, desen, FIYAT_SAHNE, cp, max(6, int(FPS * 0.9))))
        klipler.append(cp)
        if ortam is not None:
            w = os.path.join(gecici, 'or_fiyat.wav'); sessiz(sureler[-1], w); ortam.append(w)

    sp = os.path.join(gecici, 'son.png'); son_kart(is_, fotolar[-1], logo, vurgu, ana).save(sp)
    bosp = os.path.join(gecici, 'bos.png'); bos().save(bosp)
    cp = os.path.join(gecici, 'cson.mp4')
    gercek_son = toplam - (sum(sureler) - (len(sureler)) * gecis)
    sureler.append(sahne_klip(Image.open(sp), 'kart', max(1.2, gercek_son), cp, 0.03, 0, [], gecici, 'son'))
    klipler.append(cp)
    if ortam is not None:
        w = os.path.join(gecici, 'or_son.wav'); sessiz(sureler[-1], w); ortam.append(w)

    rozet = os.path.join(gecici, 'rozet.png'); rozet_katmani(g.get('ad', ''), logo).save(rozet)
    altyazilar = []
    for j, (m, a0, b0, vur) in enumerate(altyazi_parcalari(is_['metin'], konusma, wav=ses if sesli else None)):
        yol = os.path.join(gecici, f'alt{j}.png'); _, hh = altyazi_png(m, vur, vurgu, yol)
        altyazilar.append((yol, a0, min(b0, toplam - 0.05), int(H * 0.74) - hh // 2))

    muzik = os.environ.get('MUZIK') or os.path.join(KOK, 'muzik.mp3')
    cikti = os.path.join(gecici, 'reels.mp4')
    birlestir(klipler, sureler, sb['gecisler'], gecis, ses, toplam, cikti, muzik if os.path.isfile(muzik) else None,
              rozet, altyazilar, vurgu, sb['serit'], sb['efekt'], ortam=ortam)

    # kapak: açılış sahnesi + kanca + rozet (Instagram ve YouTube kapağı için)
    kapak = tam_zemin(fotolar[0], W, H).crop((0, 0, W, H)).convert('RGBA')
    kapak = Image.blend(kapak, Image.new('RGBA', (W, H), (0, 0, 0, 255)), 0.15)
    kapak.alpha_composite(Image.open(rozet))
    for yol, x, y in kanca_pngleri((is_.get('kanca') or a.get('baslik') or '').strip() or ' ', vurgu, gecici):
        kapak.alpha_composite(Image.open(yol), (x, y))
    kapak_yol = os.path.join(gecici, 'kapak.jpg'); kapak.convert('RGB').save(kapak_yol, quality=86)
    return cikti, toplam, kapak_yol


def main():
    if os.environ.get('IS_DOSYA'):   # yerel iş (örnek videolar): sonuç CIKTI_KLASOR'e yazılır
        import shutil
        klasor = os.environ.get('CIKTI_KLASOR', 'cikti'); os.makedirs(klasor, exist_ok=True)
        ad = os.path.splitext(os.path.basename(os.environ['IS_DOSYA']))[0]
        with tempfile.TemporaryDirectory() as gecici:
            cikti, sure, kapak = calis(os.path.abspath(os.environ['IS_DOSYA']), gecici)
            shutil.copy(cikti, os.path.join(klasor, ad + '.mp4')); shutil.copy(kapak, os.path.join(klasor, ad + '.jpg'))
            print(f'{ad}: {sure:.1f} sn')
        return 0
    is_adresi = os.environ.get('IS_ADRESI', '').strip()
    if not is_adresi.startswith(('http://', 'https://')):
        print('IS_ADRESI eksik', file=sys.stderr); return 2
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        print(f'::add-mask::{is_adresi}')      # iş adresi kayıtlarda görünmesin
    bas = time.time()
    with tempfile.TemporaryDirectory() as gecici:
        try:
            cikti, sure, kapak = calis(is_adresi, gecici)
            gonder(is_adresi, {'sure': f'{sure:.1f}'}, {'video': (cikti, 'reels.mp4', 'video/mp4'), 'kapak': (kapak, 'kapak.jpg', 'image/jpeg')})
            print(f'Video gönderildi: {sure:.1f} sn, {os.path.getsize(cikti) / 1e6:.1f} MB, {time.time() - bas:.0f} sn sürdü')
            return 0
        except Exception as e:  # noqa: BLE001
            print(f'Hata: {e}', file=sys.stderr)
            try:
                gonder(is_adresi, {'hata': str(e)[:200]})
            except Exception as e2:  # noqa: BLE001
                print(f'Hata bildirilemedi: {e2}', file=sys.stderr)
            return 1


if __name__ == '__main__':
    sys.exit(main())
