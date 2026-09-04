"""
Test skript: hvatanje BitCraft prozora DIREKTNO preko njegovog "window
handle"-a (PrintWindow), umesto hvatanja "sta god trenutno vizuelno
stoji" na odredjenim koordinatama ekrana (ImageGrab, kao do sad).

ZASTO: trenutni nacin hvatanja (ImageGrab.grab(bbox=...)) fotografise
DOSLOVNO ono sto se TRENUTNO vidi na tim koordinatama ekrana - kome god
pripadali ti pikseli. Kad budemo dodali prozor sa prevedenim tekstom
koji stoji BAS preko chat oblasti u igri (poenta je da zameni original,
u boji, na istom mestu), na JEDNOM monitoru bi sledeci snimak uhvatio
NAS SOPSTVENI prozor sa prevodom umesto igre ispod njega - petlja gde
program "prevodi svoj sopstveni prevod".

PrintWindow resava ovo: trazimo od samog Windows-a da nam preda sadrzaj
BitCraft prozora DIREKTNO, po njegovom handle-u, bez obzira sta trenutno
vizuelno stoji preko njega na ekranu. Ovo bi trebalo da radi identicno i
na jednom i na vise monitora, cak i kad nas buduci prozor sa prevodom
stoji tacno preko chata.

Sta ovaj skript radi (SAMO testira hvatanje, JOS BEZ OCR-a - hocemo prvo
da potvrdimo da sam mehanizam hvatanja radi, pre nego sto ga spojimo sa
ostatkom pipeline-a):
    1. Pronalazi BitCraft prozor po naslovu (podrzava delimicno
       poklapanje - "bitcraft" bilo gde u naslovu, bez obzira na velika/
       mala slova). Ako ne nadje, ispisuje SVE vidljive prozore da mi
       posaljes tacan naziv.
    2. Otvara isti selektor oblasti kao i ostali test skriptovi (prevuci
       misem preko chat oblasti NA EKRANU, kao i do sad - ovo se ne
       menja iz ugla korisnika).
    3. Pretvara tu selekciju iz EKRANSKIH koordinata u koordinate
       RELATIVNE u odnosu na BitCraft prozor (ScreenToClient) - ovo je
       kljucno, jer PrintWindow hvata prozor u NJEGOVIM sopstvenim
       koordinatama, ne u koordinatama ekrana, pa moramo znati GDE se
       nasa selekcija nalazi UNUTAR prozora.
    4. Hvata CEO BitCraft prozor direktno (PrintWindow), pa isece samo
       tu (sad relativnu) oblast.
    5. Cuva rezultat kao window_capture_test.png (i ceo prozor kao
       window_capture_full.png, radi provere).

VAZNA PROVERA koju vredi uraditi RUCNO posle ovoga (ovo je cela poenta
testa): prevuci NEKI DRUGI prozor (npr. Notepad) da fizicki PREKRIJE
chat oblast na ekranu, pa pokreni skript ponovo (ne moras ponovo da
selektujes oblast rucno - ali za sada skript i dalje trazi selekciju
svaki put, pa samo ponovo povuci isti pravougaonik) - ako hvatanje i
dalje uspesno prikaze tekst chata (a ne Notepad), to potvrdjuje da
PrintWindow zaista "vidi kroz" ono sto trenutno prekriva prozor na
ekranu, tacno ono sto nam treba za resenje sa jednim monitorom.

NAPOMENA: ovaj skript koristi Windows-specificne biblioteke (pywin32),
pa sam mogao da proverim samo da nema sintaksnih gresaka - sam mehanizam
hvatanja (PrintWindow) nisam mogao da testiram kod sebe (nemam Windows/
BitCraft ovde). Ovo je standardan, dobro poznat nacin hvatanja prozora u
Windows svetu, ali svakako testiraj pazljivo.

Pre pokretanja, u aktiviranom venv-u instaliraj:
    pip install pywin32

Pa pokreni:
    python src/tests/window_capture_test.py
"""

import os
import sys
from ctypes import windll

import win32gui
import win32ui
from PIL import Image
from PySide6.QtWidgets import QApplication, QDialog

# Isti razlog kao u ostalim test skriptovima - "src" folder mora biti prvi
# u sys.path da bi import-i unutar projekta (npr. "gui...") radili bez
# obzira odakle se skripta pokrene.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gui.area_selector import AreaSelector

# Deo naslova prozora po kom ga trazimo (malim slovima, poredimo bez
# obzira na velika/mala slova). Ako ne nadje BitCraft, skript ispisuje
# SVE vidljive prozore - proveri tacan naziv i javi mi ako treba da se
# promeni.
WINDOW_TITLE_SUBSTRING = "bitcraft"

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002


def find_bitcraft_window():
    """Trazi prozor cija naslovna linija sadrzi WINDOW_TITLE_SUBSTRING.
    Vraca (hwnd, title) ili None. Ako ne nadje (ili nadje vise), ispisuje
    sve vidljive prozore sa naslovom da bi se lakse pronaslo tacno ime."""
    candidates = []

    def enum_handler(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if title and WINDOW_TITLE_SUBSTRING in title.lower():
            candidates.append((hwnd, title))

    win32gui.EnumWindows(enum_handler, None)

    if len(candidates) == 1:
        return candidates[0]

    if len(candidates) > 1:
        print(f"Nadjeno je vise prozora ciji naslov sadrzi '{WINDOW_TITLE_SUBSTRING}':")
        for hwnd, title in candidates:
            print(f"  - {title!r} (hwnd={hwnd})")
        print("Koristim prvi u listi.")
        return candidates[0]

    print(f"Nije pronadjen nijedan prozor sa '{WINDOW_TITLE_SUBSTRING}' u naslovu.")
    print("Evo SVIH trenutno vidljivih prozora sa naslovom - pronadji tacan naziv BitCraft prozora i javi mi:")

    def enum_all(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if title:
            print(f"  - {title!r}")

    win32gui.EnumWindows(enum_all, None)
    return None


def capture_window(hwnd):
    """Hvata CEO klijentski deo prozora (bez naslovne trake i ivica)
    direktno preko PrintWindow-a, bez obzira sta trenutno vizuelno stoji
    preko njega na ekranu."""
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    width, height = right - left, bottom - top

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()

    save_bitmap = win32ui.CreateBitmap()
    save_bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(save_bitmap)

    result = windll.user32.PrintWindow(
        hwnd, save_dc.GetSafeHdc(), PW_CLIENTONLY | PW_RENDERFULLCONTENT
    )

    bmp_info = save_bitmap.GetInfo()
    bmp_bits = save_bitmap.GetBitmapBits(True)

    image = Image.frombuffer(
        "RGB",
        (bmp_info["bmWidth"], bmp_info["bmHeight"]),
        bmp_bits, "raw", "BGRX", 0, 1,
    )

    win32gui.DeleteObject(save_bitmap.GetHandle())
    save_dc.DeleteDC()
    mfc_dc.DeleteDC()
    win32gui.ReleaseDC(hwnd, hwnd_dc)

    if result != 1:
        print(f"NAPOMENA: PrintWindow je vratio {result} (ocekivano 1) - snimak mozda nije potpun.")

    return image


def main():
    app = QApplication(sys.argv)

    found = find_bitcraft_window()
    if found is None:
        print("Ne mogu da nastavim bez pronadjenog prozora - vidi listu iznad i javi mi tacan naslov.")
        return

    hwnd, title = found
    print(f"Koristim prozor: {title!r} (hwnd={hwnd})")

    print("Prevuci misem preko chat oblasti NA EKRANU (kao i do sad). ESC za otkazivanje.")
    selector = AreaSelector()
    if selector.exec() != QDialog.Accepted or selector.selected_rect is None:
        print("Selekcija otkazana.")
        return

    rect = selector.selected_rect
    if rect.width() < 5 or rect.height() < 5:
        print("Oblast je premala - pokusaj ponovo i povuci veci pravougaonik.")
        return

    # Ekranske koordinate (kao i do sad) -> koordinate RELATIVNE u odnosu
    # na BitCraft prozor. PrintWindow hvata prozor u NJEGOVIM koordinatama,
    # pa moramo da znamo GDE se nasa selekcija nalazi UNUTAR tog prozora,
    # ne na ekranu uopste.
    top_left = win32gui.ScreenToClient(hwnd, (rect.x(), rect.y()))
    bottom_right = win32gui.ScreenToClient(hwnd, (rect.x() + rect.width(), rect.y() + rect.height()))
    rel_box = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])

    print(f"Selekcija u koordinatama prozora: {rel_box}")

    window_image = capture_window(hwnd)
    window_image.save("window_capture_full.png")

    cropped = window_image.crop(rel_box)
    cropped.save("window_capture_test.png")

    print("Sacuvano: window_capture_full.png (ceo prozor) i window_capture_test.png (samo izabrana oblast).")
    print("Proveri da li window_capture_test.png prikazuje tacno chat oblast koju si selektovao.")
    print()
    print("SLEDECE (najvazniji deo testa): prevuci neki drugi prozor (npr. Notepad) preko chat")
    print("oblasti NA EKRANU, pa pokreni skript ponovo i selektuj istu oblast - ako i dalje")
    print("uhvati tekst chata (a ne Notepad), PrintWindow radi tacno kako treba.")


if __name__ == "__main__":
    main()
