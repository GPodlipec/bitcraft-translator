"""
Test skript: hvatanje BitCraft prozora preko Windows.Graphics.Capture
(WGC) API-ja, umesto PrintWindow-a (koji nije uspeo - vrati crn ekran za
GPU-renderovan sadrzaj igre).

ISTORIJA (dve stvari smo naucili testiranjem, obe ugradjene ovde):

1. PrintWindow (GDI-baziran) ne "vidi" sadrzaj koji igre crtaju direktno
   preko graficke kartice (DirectX/OpenGL/Vulkan) - zato je vratio crn
   ekran. Windows.Graphics.Capture (WGC) je noviji API koji hvata prozor
   DIREKTNO iz sistema za sastavljanje ekrana (DWM) - ista tehnologija
   koju koriste OBS/Discord/Xbox Game Bar za snimanje igara - i RADI sa
   GPU-renderovanim sadrzajem (potvrdjeno u wgc_minimal_test.py).

2. WGC hvatanje puca sa "Failed to initialize WinRT" AKO se pokrene u
   ISTOM procesu kao PySide6 (Qt) QApplication - Qt inicijalizuje COM u
   jednom rezimu (STA), WinRT u drugom (MTA), pa dolazi do sukoba
   (potvrdjeno - isti kod je radio SAVRSENO u wgc_minimal_test.py, koji
   namerno NE koristi Qt). Zato ovaj skript pokrece STVARNO hvatanje u
   ODVOJENOM OS procesu (src/tests/capture_worker.py, bez Qt-a), a ovaj
   glavni skript (koji KORISTI Qt za selektor oblasti) samo poziva taj
   pomocni skript kao subprocess i cita njegov rezultat.

Takodje ispravlja gresku sa pronalazenjem prozora (VS Code i Notepad su
imali "BitCraft" u naslovu, jer im je otvoren fajl/folder sa tim imenom)
- sad prvo trazimo TACNO poklapanje naslova ("BitCraft"), pa tek ako ne
nadjemo, padamo na delimicno poklapanje.

3. Selekcija je i dalje "sekla" pogresan deo, cak i posle prelaska sa
   ScreenToClient na GetWindowRect-relativne koordinate. Vizuelnom
   dijagnostikom (crveni pravougaonik nacrtan na CELOJ uhvacenoj slici,
   pa izmereno TACNO gde se nalaze prave ivice chat panela u pikselima)
   utvrdjeno je: fizicke koordinate selekcije (bez IKAKVE korekcije) su
   se TACNO poklapale sa pravim ivicama panela - problem je bio sto je
   kod DODAVAO nepotrebnih 8 piksela i na x i na y osu.

   Stvaran uzrok: GetWindowRect ukljucuje nevidljivu DWM ivicu za
   promenu velicine (~8px) sa SVE CETIRI strane (ne samo levo/desno/dole,
   kako je ranije pretpostavljeno na osnovu opste poznatih "pravila" -
   gore takodje, po stvarnom merenju). WGC hvata prozor poravnat sa
   VIDLJIVIM okvirom (bez te nevidljive ivice) - to je tacno ono sto
   Windows API zove DWMWA_EXTENDED_FRAME_BOUNDS (preko
   DwmGetWindowAttribute). Ispravka: koordinate sad racunamo relativno u
   odnosu na taj "prosireni okvir" (extended frame bounds), NE vise
   GetWindowRect - to je pouzdan API poziv, ne hardkodovan broj 8.

Kako radi ovaj test:
    1. Pronalazi BitCraft prozor (TACNO poklapanje naslova prvo).
    2. Otvara selektor oblasti (isto kao i do sad, na ekranu).
    3. Pretvara Qt-ovu selekciju u koordinate RELATIVNE u odnosu na CEO
       prozor (GetWindowRect gornji levi ugao) - isti koordinatni
       pocetak kao i uhvacena WGC slika.
    4. Pokrece capture_worker.py kao ODVOJEN proces (bez Qt-a), koji
       radi stvarno WGC hvatanje i cuva rezultat.
    5. Ispisuje gde su sacuvane slike, plus dijagnosticke podatke.

Pre pokretanja, u aktiviranom venv-u instaliraj:
    pip install windows-capture

Pa pokreni:
    python src/tests/wgc_capture_test.py
"""

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes

import win32gui
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog

# Isti razlog kao u ostalim test skriptovima - "src" folder mora biti prvi
# u sys.path da bi import-i unutar projekta (npr. "gui...") radili bez
# obzira odakle se skripta pokrene.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gui.area_selector import AreaSelector

WINDOW_TITLE_SUBSTRING = "bitcraft"

CAPTURE_WORKER_PATH = os.path.join(os.path.dirname(__file__), "capture_worker.py")
OUTPUT_PATH = "wgc_capture_test.png"

DWMWA_EXTENDED_FRAME_BOUNDS = 9


def get_extended_frame_bounds(hwnd):
    """Vraca (left, top, right, bottom) "vidljivog" okvira prozora, u
    ekranskim/fizickim pikselima - BEZ nevidljive DWM ivice za promenu
    velicine koju GetWindowRect ukljucuje. Ovo je isti "koordinatni
    pocetak" koji WGC koristi za uhvacenu sliku (potvrdjeno merenjem -
    vidi napomenu #3 na vrhu fajla). Vraca None ako poziv ne uspe (npr.
    stariji Windows bez DWM) - tada se pada nazad na GetWindowRect."""
    rect = wintypes.RECT()
    hresult = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if hresult != 0:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def find_bitcraft_window():
    """Prvo trazi TACNO poklapanje naslova (bez obzira na velika/mala
    slova), pa tek ako ne nadje, pada na DELIMICNO poklapanje - vidi
    napomenu na vrhu fajla zasto (VS Code/Notepad su imali "BitCraft" u
    naslovu zbog otvorenog fajla/foldera sa tim imenom)."""
    exact_matches = []
    partial_matches = []

    def enum_handler(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        lowered = title.lower()
        if lowered == WINDOW_TITLE_SUBSTRING:
            exact_matches.append((hwnd, title))
        elif WINDOW_TITLE_SUBSTRING in lowered:
            partial_matches.append((hwnd, title))

    win32gui.EnumWindows(enum_handler, None)

    if exact_matches:
        return exact_matches[0]

    if len(partial_matches) == 1:
        return partial_matches[0]

    if partial_matches:
        print(f"Nema TACNOG poklapanja, a ima vise DELIMICNIH poklapanja za '{WINDOW_TITLE_SUBSTRING}':")
        for hwnd, title in partial_matches:
            print(f"  - {title!r} (hwnd={hwnd})")
        print("Koristim prvi u listi (moze biti pogresan).")
        return partial_matches[0]

    print(f"Nije pronadjen nijedan prozor sa '{WINDOW_TITLE_SUBSTRING}' u naslovu.")
    print("Evo SVIH trenutno vidljivih prozora sa naslovom - pronadji tacan naziv i javi mi:")

    def enum_all(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if title:
            print(f"  - {title!r}")

    win32gui.EnumWindows(enum_all, None)
    return None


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

    # DPI/skaliranje - vidi napomenu na vrhu fajla. Qt vraca LOGICKE
    # piksele; ScreenToClient i WGC slika rade u FIZICKIM pikselima.
    # devicePixelRatio ekrana na kom je selekcija napravljena je faktor
    # kojim to pretvaramo.
    screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0

    phys_x1 = round(rect.x() * dpr)
    phys_y1 = round(rect.y() * dpr)
    phys_x2 = round((rect.x() + rect.width()) * dpr)
    phys_y2 = round((rect.y() + rect.height()) * dpr)

    # --- Dijagnostika ---
    win_rect = win32gui.GetWindowRect(hwnd)
    client_rect = win32gui.GetClientRect(hwnd)
    ext_bounds = get_extended_frame_bounds(hwnd)
    print(f"[dijagnostika] devicePixelRatio ekrana: {dpr}")
    print(f"[dijagnostika] Qt selekcija (logicki pikseli): x={rect.x()}, y={rect.y()}, w={rect.width()}, h={rect.height()}")
    print(f"[dijagnostika] Selekcija posle DPI konverzije (fizicki pikseli): ({phys_x1}, {phys_y1}) - ({phys_x2}, {phys_y2})")
    print(f"[dijagnostika] GetWindowRect(hwnd) (ceo prozor, UKLJUCUJE nevidljivu DWM ivicu): {win_rect}")
    print(f"[dijagnostika] GetClientRect(hwnd) (klijent oblast, 0,0-zasnovano): {client_rect}")
    print(f"[dijagnostika] DWMWA_EXTENDED_FRAME_BOUNDS (vidljiv okvir, BEZ nevidljive ivice): {ext_bounds}")
    # ---------------------------------------------------------------

    if ext_bounds is None:
        # Rezervni plan ako DwmGetWindowAttribute ne uspe (npr. vrlo star
        # Windows) - GetWindowRect je netacan za oko 8px po strani (vidi
        # napomenu #3 na vrhu fajla), ali bolje nego nista.
        print("UPOZORENJE: DwmGetWindowAttribute nije uspeo, koristim GetWindowRect (moze biti ~8px netacno).")
        ext_left, ext_top, ext_right, ext_bottom = win_rect
    else:
        ext_left, ext_top, ext_right, ext_bottom = ext_bounds

    # Fizicke ekranske koordinate selekcije -> koordinate RELATIVNE u
    # odnosu na VIDLJIV okvir prozora (DWMWA_EXTENDED_FRAME_BOUNDS gornji
    # levi ugao) - ISTI koordinatni pocetak koji koristi i slika koju WGC
    # vraca (potvrdjeno vizuelnom dijagnostikom - crveni pravougaonik na
    # celoj uhvacenoj slici se TACNO poklopio sa pravim ivicama panela
    # kad smo koristili fizicke koordinate BEZ GetWindowRect-ove
    # nevidljive ivice od ~8px).
    rel_box = (
        phys_x1 - ext_left, phys_y1 - ext_top,
        phys_x2 - ext_left, phys_y2 - ext_top,
    )
    print(f"Selekcija u koordinatama prozora (u odnosu na EXTENDED_FRAME_BOUNDS): {rel_box}")

    print("Pokrecem capture_worker.py (odvojen proces, bez Qt-a) za stvarno hvatanje...")
    x0, y0, x1, y1 = rel_box
    completed = subprocess.run(
        [
            sys.executable, CAPTURE_WORKER_PATH,
            str(hwnd), str(x0), str(y0), str(x1), str(y1), OUTPUT_PATH,
        ],
        capture_output=True, text=True,
    )

    if completed.stdout:
        print(completed.stdout.strip())
    if completed.stderr:
        print("STDERR:", completed.stderr.strip())

    if completed.returncode != 0:
        print(f"capture_worker.py je zavrsio sa greskom (kod {completed.returncode}).")
        return

    print(f"Proveri da li {OUTPUT_PATH} prikazuje chat (ne crno).")
    print()
    print("Ako ovo profunkcionise, sledeci korak je: prekrij chat NEKIM DRUGIM prozorom")
    print("(npr. Notepad) i probaj ponovo - hvatanje bi i dalje trebalo da prikaze chat,")
    print("ne Notepad.")


if __name__ == "__main__":
    main()