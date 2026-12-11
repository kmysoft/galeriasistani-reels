#!/usr/bin/env python3
"""
Galeri Asistanı · Araç Reels render (v3.91)

Galeri Asistanı işi repository_dispatch ile başlatır; client_payload.is = iş adresi (…/reels-is?t=KOD).
  1. İş bilgisini ve fotoğrafları iş adresinden alır.
  2. Seslendirmeyi Gemini TTS ile üretir (GEMINI_API_KEY gizli değişkeni).
  3. 1080 × 1920, 30 fps, H.264 + AAC video hazırlar (ffmpeg): her fotoğraf yavaş yakınlaşma,
     altyazı, galeri adı; sonda galeri kartı (logo, fiyat, telefon, vitrin adresi).
  4. MP4'ü aynı adrese POST eder. Hata olursa hata metnini gönderir (galerici "yeniden dene" görür).

Ortam değişkenleri: IS_ADRESI (zorunlu), GEMINI_API_KEY (zorunlu),
  GEMINI_ADRES (test için), REELS_HIZLI=1 (test: küçük çözünürlük), MUZIK (isteğe bağlı müzik dosyası; varsayılan muzik.mp3 varsa).
Yalnızca Python standart kütüphanesi + Pillow + ffmpeg gerekir.
"""
import base64, io, json, math, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request, uuid, wave

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

KOK = os.path.dirname(os.path.abspath(__file__))
HIZLI = os.environ.get('REELS_HIZLI') == '1'
OLCEK = 0.25 if HIZLI else 1.0
W, H = int(1080 * OLCEK) // 2 * 2, int(1920 * OLCEK) // 2 * 2
FPS = 15 if HIZLI else 30
GECIS = 0.4          # sahneler arası yumuşak geçiş (sn)
SON_KART = 3.6       # galeri kartı süresi (sn)
SAHNE_EN_AZ = 2.0
YAKIN = 0.07         # sahne boyunca yakınlaşma oranı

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


# ------------------------------------------------------------------ ağ

def istek(url, veri=None, basliklar=None, zaman=60):
    r = urllib.request.Request(url, data=veri, headers=basliklar or {'User-Agent': 'galeri-reels/1'})
    with urllib.request.urlopen(r, timeout=zaman) as y:
        return y.read()


def gonder(url, alanlar, dosya=None):
    sinir = uuid.uuid4().hex
    govde = io.BytesIO()
    for k, v in alanlar.items():
        govde.write(f'--{sinir}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    if dosya:
        govde.write(f'--{sinir}\r\nContent-Disposition: form-data; name="video"; filename="reels.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode())
        with open(dosya, 'rb') as f:
            govde.write(f.read())
        govde.write(b'\r\n')
    govde.write(f'--{sinir}--\r\n'.encode())
    return istek(url, govde.getvalue(), {'Content-Type': f'multipart/form-data; boundary={sinir}', 'User-Agent': 'galeri-reels/1'}, 300)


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

def kapla(img, w, h):
    return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=(0.5, 0.5))


def sahne_zemin(foto, w, h):
    """Bulanık, koyulaştırılmış fotoğraf zemin + ortada fotoğrafın tamamı (yatay araç fotoğrafları kesilmesin)."""
    foto = ImageOps.exif_transpose(foto).convert('RGB')
    zemin = kapla(foto, w // 4, h // 4).filter(ImageFilter.GaussianBlur(max(2, w // 60))).resize((w, h), Image.BILINEAR)
    zemin = Image.blend(zemin, Image.new('RGB', (w, h), (12, 12, 14)), 0.45)
    oran = foto.width / foto.height
    if oran >= 0.8:                      # yatay ya da kareye yakın: tam genişlik, dikeyde ortada
        fw = w; fh = int(w / oran)
        if fh > h * 0.55:
            fh = int(h * 0.55); fw = int(fh * oran)
    else:                                # dikey fotoğraf: ekranı kaplasın
        return kapla(foto, w, h)
    on = foto.resize((fw, fh), Image.LANCZOS)
    zemin.paste(on, ((w - fw) // 2, max(int(h * 0.12), int(h * 0.36 - fh / 2))))   # altyazıya yer kalsın
    return zemin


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


def golgeli_yazi(katman, xy, metin, fnt, renk=(255, 255, 255, 255), golge=0.55):
    g = Image.new('RGBA', katman.size, (0, 0, 0, 0))
    ImageDraw.Draw(g).text((xy[0], xy[1] + px(3)), metin, font=fnt, fill=(0, 0, 0, int(255 * golge)))
    g = g.filter(ImageFilter.GaussianBlur(px(6)))
    katman.alpha_composite(g)
    ImageDraw.Draw(katman).text(xy, metin, font=fnt, fill=renk)


def ust_rozet(katman, galeri_ad, logo):
    """Sol üstte galeri adı (ve logo): Instagram üst çubuğunun altında, her sahnede aynı."""
    ciz = ImageDraw.Draw(katman)
    f = font(FONT_ORTA, 34)
    x, y = px(64), px(150)
    yuk = px(76)
    lw = 0
    if logo is not None:
        lg = ImageOps.contain(logo.convert('RGBA'), (px(150), yuk - px(20)))
        lw = lg.width + px(14)
    tw = int(ciz.textlength(galeri_ad, font=f)) if galeri_ad else 0
    if not (lw or tw):
        return
    ciz.rounded_rectangle((x, y, x + px(28) + lw + tw + px(4), y + yuk), radius=yuk // 2, fill=(255, 255, 255, 235))
    if logo is not None:
        katman.alpha_composite(lg, (x + px(18), y + (yuk - lg.height) // 2))
    if tw:
        ciz.text((x + px(16) + lw, y + yuk // 2), galeri_ad, font=f, fill=(20, 22, 26, 255), anchor='lm')


def yazi_katmani(baslik, ust, alt, galeri_ad, logo):
    """Sahnenin üzerindeki şeffaf katman: üstte galeri, altta (Instagram düğmelerinin üstünde) altyazı."""
    k = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ciz = ImageDraw.Draw(k)
    sol, gen = px(64), W - px(64) - px(170)       # sağda Instagram düğmeleri için boşluk
    y_alt = px(1500)                               # altta açıklama ve ses çubuğu alanı boş kalsın
    blok = []
    if ust:
        blok.append((ust, font(FONT_ORTA, 40), (255, 255, 255, 230), px(10)))
    if baslik:
        fb = font(FONT_KALIN, 84)
        for s in satirla(baslik, fb, gen, ciz)[:3]:
            blok.append((s, fb, (255, 255, 255, 255), px(4)))
    if alt:
        blok.append((alt, font(FONT_ORTA, 40), (255, 255, 255, 230), 0))
    if not blok:
        ust_rozet(k, galeri_ad, logo)
        return k
    yukseklik = sum((ciz.textbbox((0, 0), m, font=f)[3] + ara) for m, f, _, ara in blok) + px(10) * (len(blok) - 1)
    y = y_alt - yukseklik
    # okunurluk için alttan yukarı hafif karartma
    kar = Image.new('L', (1, 256))
    for i in range(256):
        kar.putpixel((0, i), int(170 * (i / 255) ** 1.6))
    kar = kar.resize((W, H - (y - px(260))))
    golge = Image.new('RGBA', kar.size, (0, 0, 0, 0)); golge.putalpha(kar)
    k.alpha_composite(golge, (0, y - px(260)))
    ust_rozet(k, galeri_ad, logo)
    for m, f, renk, ara in blok:
        golgeli_yazi(k, (sol, y), m, f, renk)
        y += ciz.textbbox((0, 0), m, font=f)[3] + ara + px(10)
    return k


def son_kart(is_, son_foto, logo):
    g, a = is_.get('galeri', {}), is_.get('arac', {})
    zemin = kapla(ImageOps.exif_transpose(son_foto).convert('RGB'), W // 6, H // 6).filter(ImageFilter.GaussianBlur(max(2, W // 90)))
    zemin = Image.blend(zemin.resize((W, H), Image.BILINEAR), Image.new('RGB', (W, H), (14, 15, 18)), 0.72).convert('RGBA')
    ciz = ImageDraw.Draw(zemin)
    y = px(560)
    if logo is not None:
        lg = ImageOps.contain(logo.convert('RGBA'), (px(420), px(220)))
        plaka = Image.new('RGBA', (lg.width + px(64), lg.height + px(48)), (0, 0, 0, 0))
        ImageDraw.Draw(plaka).rounded_rectangle((0, 0, plaka.width - 1, plaka.height - 1), radius=px(28), fill=(255, 255, 255, 245))
        plaka.alpha_composite(lg, (px(32), px(24)))
        zemin.alpha_composite(plaka, ((W - plaka.width) // 2, y))
        y += plaka.height + px(56)
    fb = font(FONT_KALIN, 72)
    for s in satirla(g.get('ad', ''), fb, W - px(160), ciz)[:2]:
        ciz.text((W // 2, y), s, font=fb, fill=(255, 255, 255, 255), anchor='mt'); y += px(88)
    y += px(24)
    if a.get('baslik'):
        ciz.text((W // 2, y), a['baslik'], font=font(FONT_ORTA, 42), fill=(255, 255, 255, 215), anchor='mt'); y += px(66)
    if a.get('fiyat'):
        ff = font(FONT_KALIN, 60)
        tw = ciz.textlength(a['fiyat'], font=ff)
        ciz.rounded_rectangle((W // 2 - tw / 2 - px(36), y, W // 2 + tw / 2 + px(36), y + px(100)), radius=px(50), fill=(255, 255, 255, 255))
        ciz.text((W // 2, y + px(50)), a['fiyat'], font=ff, fill=(16, 18, 22, 255), anchor='mm'); y += px(150)
    if g.get('telefon'):
        ciz.text((W // 2, y), g['telefon'], font=font(FONT_KALIN, 64), fill=(255, 255, 255, 255), anchor='mt'); y += px(96)
    if g.get('vitrin'):
        v = re.sub(r'^https?://(www\.)?', '', g['vitrin'])
        ciz.text((W // 2, y), v, font=font(FONT_ORTA, 36), fill=(255, 255, 255, 190), anchor='mt')
    return zemin.convert('RGB')


# ------------------------------------------------------------------ ffmpeg

def ffmpeg(arg):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y'] + arg, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError('ffmpeg: ' + (p.stderr.strip().splitlines() or ['bilinmeyen hata'])[-1][:160])


def sahne_klip(zemin_png, katman_png, sure, cikti, yon):
    n = max(2, int(round(sure * FPS)))
    # zoompan titremesin diye kaynak 1,5 kat büyük çizilir; çıktı W × H
    x = "iw/2-(iw/zoom/2)" if yon == 0 else f"(iw-iw/zoom)*(on/{n})"
    z = f"1+{YAKIN}*on/{n}"
    filtre = (f"[0:v]zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},setsar=1[a];"
              f"[1:v]format=rgba,fade=in:st=0.25:d=0.35:alpha=1[y];[a][y]overlay=0:0:format=auto,format=yuv420p[v]")
    ffmpeg(['-loop', '1', '-framerate', str(FPS), '-t', f'{n / FPS:.3f}', '-i', zemin_png,
            '-loop', '1', '-framerate', str(FPS), '-t', f'{n / FPS:.3f}', '-i', katman_png,
            '-filter_complex', filtre, '-map', '[v]', '-frames:v', str(n), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-r', str(FPS), cikti])
    return n / FPS


def birlestir(klipler, sureler, ses, toplam, cikti, muzik):
    girdiler, filtre = [], []
    for k in klipler:
        girdiler += ['-i', k]
    son, ofset = '[0:v]', 0.0
    for i in range(1, len(klipler)):
        ofset += sureler[i - 1] - GECIS
        etiket = f'[x{i}]'
        filtre.append(f"{son}[{i}:v]xfade=transition=fade:duration={GECIS}:offset={ofset:.3f}{etiket}")
        son = etiket
    filtre.append(f"{son}format=yuv420p[v]")
    si = len(klipler)
    girdiler += ['-i', ses]
    filtre.append(f"[{si}:a]aresample=48000,adelay=400|400,loudnorm=I=-15:TP=-1.5:LRA=9,apad,atrim=0:{toplam:.3f}[konusma]")
    if muzik:
        girdiler += ['-stream_loop', '-1', '-i', muzik]
        filtre.append(f"[{si + 1}:a]aresample=48000,volume=0.11,atrim=0:{toplam:.3f},afade=t=out:st={max(0, toplam - 1.5):.3f}:d=1.5[muzik];"
                      f"[konusma][muzik]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        filtre.append("[konusma]anull[a]")
    ffmpeg(girdiler + ['-filter_complex', ';'.join(filtre), '-map', '[v]', '-map', '[a]', '-t', f'{toplam:.3f}',
                       '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-r', str(FPS),
                       '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-movflags', '+faststart', cikti])


# ------------------------------------------------------------------ ana akış

def calis(is_adresi, gecici):
    is_ = json.loads(istek(is_adresi))['is']
    fotolar = [Image.open(io.BytesIO(istek(urllib.parse.urljoin(is_adresi, u)))) for u in is_['fotolar']]
    if len(fotolar) < 2:
        raise RuntimeError('fotoğraf yok')
    logo = None
    if is_.get('logo'):
        try:
            logo = Image.open(io.BytesIO(istek(urllib.parse.urljoin(is_adresi, is_['logo']))))
        except Exception:  # noqa: BLE001  logo yoksa video yine hazırlanır
            logo = None

    ses = os.path.join(gecici, 'ses.wav')
    konusma = seslendir(is_, ses)

    n = len(fotolar)
    toplam = max(konusma + 0.4 + 0.5, n * SAHNE_EN_AZ + SON_KART - n * GECIS)
    sahne = (toplam - SON_KART + n * GECIS) / n
    g, a = is_.get('galeri', {}), is_.get('arac', {})
    basliklar = (is_.get('basliklar') or []) + [''] * n

    klipler, sureler = [], []
    for i, foto in enumerate(fotolar):
        zw, zh = int(W * 1.5) // 2 * 2, int(H * 1.5) // 2 * 2
        zp = os.path.join(gecici, f'z{i}.png'); kp = os.path.join(gecici, f'k{i}.png')
        sahne_zemin(foto, zw, zh).save(zp)
        if i == 0:
            katman = yazi_katmani(a.get('baslik', ''), None, ' · '.join(x for x in [a.get('ozet'), a.get('fiyat')] if x), g.get('ad', ''), logo)
        else:
            katman = yazi_katmani(basliklar[i], None, None, g.get('ad', ''), logo)
        katman.save(kp)
        cp = os.path.join(gecici, f'c{i}.mp4')
        sureler.append(sahne_klip(zp, kp, sahne, cp, i % 2))
        klipler.append(cp)
    sp = os.path.join(gecici, 'son.png')
    son_kart(is_, fotolar[-1], logo).save(sp)
    bos = os.path.join(gecici, 'bos.png'); Image.new('RGBA', (W, H), (0, 0, 0, 0)).save(bos)
    cp = os.path.join(gecici, 'cson.mp4')
    gercek_son = toplam - (sum(sureler) - n * GECIS)
    sureler.append(sahne_klip(sp, bos, max(1.0, gercek_son), cp, 0))
    klipler.append(cp)

    muzik = os.environ.get('MUZIK') or os.path.join(KOK, 'muzik.mp3')
    cikti = os.path.join(gecici, 'reels.mp4')
    birlestir(klipler, sureler, ses, toplam, cikti, muzik if os.path.isfile(muzik) else None)
    return cikti, toplam


def main():
    is_adresi = os.environ.get('IS_ADRESI', '').strip()
    if not is_adresi.startswith(('http://', 'https://')):
        print('IS_ADRESI eksik', file=sys.stderr); return 2
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        print(f'::add-mask::{is_adresi}')      # iş adresi kayıtlarda görünmesin
    bas = time.time()
    with tempfile.TemporaryDirectory() as gecici:
        try:
            cikti, sure = calis(is_adresi, gecici)
            gonder(is_adresi, {'sure': f'{sure:.1f}'}, cikti)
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
