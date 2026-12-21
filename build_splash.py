"""
Regenerise assets/splash.png sa TRENUTNOM verzijom (citano iz
src/version.py - APP_VERSION) - da bi startni "loading" ekran (prikazan
od momenta pokretanja .exe-a, pre nego sto Python/Qt uopste stigne da se
ucita - vidi PyInstaller-ov --splash mehanizam u BUILD.md) uvek pokazivao
ISTU verziju koju pokazuje i sam glavni prozor aplikacije.

STA JE BIO PROBLEM (korisnikov stvaran test, posle v1.2.0/v1.2.1 build-a):
glavni prozor je ispravno pokazivao novu verziju (ona se cita iz
src/version.py DIREKTNO pri svakom pokretanju), ali splash ekran je i
dalje pokazivao staru verziju - jer je assets/splash.png OBICNA, STATICNA
slika (PNG) sacuvana u repozitorijumu, sa verzijom VEC "upecenom" u
piksele teksta jos od trenutka kad je prvi put napravljena. Dok god se ta
slika rucno ne regenerise (ovom skriptom) i NANOVO ne commit-uje, ona
ostaje zamrznuta na verziji koja je vazila kad je poslednji put
napravljena - bez obzira koliko puta src/version.py posle toga promeni.
Originalna skripta koja je ovo radila je izgubljena u ranijem resetu
okruzenja - ovo je njena zamena.

KAKO SE KORISTI: pokreni IZ KORENA projekta, istim .venv-om kojim
pokrecese app (Pillow mu je vec dostupan - koristi ga rapidocr/OCR deo
aplikacije, vidi requirements.txt):

    python build_splash.py

Posle ovoga OBAVEZNO ponovo pokreni PyInstaller build - sama slika na
disku ne utice ni na jedan VEC izgradjen .exe (PyInstaller je --splash
sliku ugradio U SAM .exe u trenutku build-a - vidi BUILD.md), pa dok se
build ne ponovi, .exe ce i dalje sadrzati STARU, prethodno ugradjenu
sliku, cak i ako je fajl na disku vec ispravan.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from version import APP_VERSION  # noqa: E402

WIDTH, HEIGHT = 480, 270

# Boje PRECIZNO ocitane (piksel po piksel) sa POSTOJECE slike pre ove
# izmene - namerno IDENTICAN izgled kao do sada, menja se SAMO broj
# verzije u donjem desnom uglu.
BG_COLOR = (24, 24, 28)
ACCENT_COLOR = (90, 160, 255)
TITLE_COLOR = (235, 235, 240)
SUBTITLE_COLOR = (150, 150, 158)
VERSION_COLOR = (120, 120, 128)

TITLE_TEXT = "BitCraft Translator"
SUBTITLE_TEXT = "Starting..."

# Vise kandidata za bold/obican font, u redosledu: Windows (Segoe UI -
# ODAVDE ce se skripta NAJCESCE i pokretati, u korisnikovom .venv-u), pa
# Linux/Mac uobicajene putanje (za slucaj da se ikad pokrene odatle), pa
# na kraju Pillow-ov UGRADJEN font (uvek postoji, samo grublji/sitniji
# izgled) - skripta NIKAD ne puca samo zato sto "lep" font nije nadjen na
# datom racunaru.
_BOLD_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]
_REGULAR_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]


def _load_font(candidates, size):
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_centered_text(draw, text, font, y, color):
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    x = (WIDTH - text_width) // 2
    draw.text((x, y), text, font=font, fill=color)


def main():
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, WIDTH, 5], fill=ACCENT_COLOR)

    title_font = _load_font(_BOLD_FONT_CANDIDATES, 32)
    subtitle_font = _load_font(_REGULAR_FONT_CANDIDATES, 15)
    version_font = _load_font(_REGULAR_FONT_CANDIDATES, 13)

    _draw_centered_text(draw, TITLE_TEXT, title_font, 92, TITLE_COLOR)
    _draw_centered_text(draw, SUBTITLE_TEXT, subtitle_font, 142, SUBTITLE_COLOR)

    version_text = f"v{APP_VERSION}"
    bbox = draw.textbbox((0, 0), version_text, font=version_font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    draw.text(
        (WIDTH - text_width - 14, HEIGHT - text_height - 16),
        version_text,
        font=version_font,
        fill=VERSION_COLOR,
    )

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "splash.png")
    img.save(out_path)
    print(f"Napisano: {out_path} (verzija {APP_VERSION})")


if __name__ == "__main__":
    main()
