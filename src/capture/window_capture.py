"""
Pravi modul (promovisan iz src/tests/wgc_capture_test.py + capture_worker.py,
posle uspesnog testiranja) za hvatanje BitCraft prozora preko Windows.Graphics.Capture
(WGC) API-ja - DIREKTNO preko window handle-a (hwnd), umesto
ImageGrab.grab(bbox=...) koji hvata "sta god trenutno vizuelno stoji" na
odredjenim koordinatama EKRANA (kome god ti pikseli trenutno pripadali).

ZASTO JE OVO VAZNO (originalna motivacija): kad budemo dodali prozor sa
prevedenim tekstom koji stoji BAS preko chat oblasti u igri (poenta je da
zameni original, u boji, na istom mestu), na jednom monitoru bi
ImageGrab-zasnovano hvatanje uhvatilo NAS SOPSTVENI prozor sa prevodom
umesto igre ispod njega - petlja gde program "prevodi svoj sopstveni
prevod". Hvatanje preko hwnd-a "vidi kroz" sta god trenutno prekriva
BitCraft prozor na ekranu - POTVRDJENO stvarnim testom sa Notepad-om
prekrivenim preko chat oblasti (hvatanje je i dalje ispravno prikazalo
chat teskt igre, ne Notepad).

ISTORIJA / NAUCENE LEKCIJE (detaljno u src/tests/wgc_capture_test.py i
src/tests/wgc_minimal_test.py - ovde samo sazetak):

1. PrintWindow (GDI-baziran) ne "vidi" GPU-renderovan sadrzaj igre
   (DirectX/OpenGL/Vulkan) - vraca crn ekran. WGC hvata DIREKTNO iz DWM
   kompozitora (ista tehnologija kao OBS/Discord/Xbox Game Bar) i RADI sa
   GPU-renderovanim sadrzajem.

2. WGC hvatanje puca sa "Failed to initialize WinRT" AKO se pokrene u
   ISTOM OS procesu kao PySide6 (Qt) QApplication - Qt inicijalizuje COM
   u STA rezimu, WinRT (koji windows-capture koristi iznutra) u drugom,
   pa dolazi do sukoba. Zato se stvarno hvatanje UVEK pokrece u ODVOJENOM
   OS procesu (capture_worker.py, bez ikakvog Qt importa).

3. Koordinate isecanja MORAJU biti relativne u odnosu na
   DWMWA_EXTENDED_FRAME_BOUNDS (vidljiv okvir prozora, dobijen preko
   DwmGetWindowAttribute) - NE GetWindowRect, koji ukljucuje ~8px
   nevidljive DWM ivice za promenu velicine SA SVE CETIRI strane
   (potvrdjeno vizuelnom dijagnostikom - crveni pravougaonik nacrtan na
   uhvacenoj slici, upredjen sa stvarnim ivicama chat panela). Koriscenje
   GetWindowRect je davalo isecanje pomereno za ~8px na obe ose.

Koristi:
    hwnd, title = find_window_by_title("bitcraft")
    image = capture_region(hwnd, (x0, y0, x1, y1))  # fizicki ekranski pikseli
"""

import ctypes
import os
import subprocess
import sys
import tempfile
from ctypes import wintypes

import win32gui
from PIL import Image

CAPTURE_WORKER_PATH = os.path.join(os.path.dirname(__file__), "capture_worker.py")

DWMWA_EXTENDED_FRAME_BOUNDS = 9

# Kad se capture_worker.py pokrene kao podproces preko subprocess.run BEZ
# ovoga, on po difoltu deli ISTU konzolnu "process group" sa glavnim
# programom - pa Windows CTRL+C signal iz konzole stize OBEMA. windows-capture
# (Rust biblioteka koju capture_worker.py koristi iznutra) ocigledno ima
# sopstveni handler za taj signal koji ga "proguta" bez da izadje, pa glavni
# Python program ostaje zaglavljen cekajuci podproces koji se nikad sam ne
# zavrsava (potvrdjeno testom - CTRL+C u watcher_test.py nije reagovao
# uopste). CREATE_NEW_PROCESS_GROUP izoluje podproces u SOPSTVENU grupu, tako
# da CTRL+C iz konzole stize SAMO glavnom programu.
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

# PRVA GRESKA U window_capture.py, NADJENA POSLE KORISNIKOVOG IZVESTAJA O
# "ozbiljnom uticaju na lag u igri" dok je program pokrenut: src/main.py
# vec spusta prioritet GLAVNOG procesa (_lower_process_priority, vidi tamo)
# na BELOW_NORMAL bas zbog ovog istog problema - ALI capture_worker.py se
# ovde pokrece kao SASVIM NOV, ODVOJEN OS proces (subprocess.run), na SVAKOM
# POLL_INTERVAL_SECONDS ciklusu (podrazumevano svaka 3 sekunde), i on
# obavlja STVARNO hvatanje ekrana (Windows.Graphics.Capture, GPU-dodirna
# operacija) - Windows NE garantuje da ce nov podproces automatski nasledi
# BELOW_NORMAL prioritet svog roditelja osim ako se to EKSPLICITNO zatrazi
# preko creationflags pri pokretanju (isto vazi i za CREATE_NEW_PROCESS_GROUP
# iznad - da nije eksplicitno naveden, podproces bi delio process group sa
# roditeljem). Bez ovoga, bas deo posla koji NAJVISE dodiruje GPU (hvatanje
# frejma) je mogao da radi na OBICNOM (NORMAL) prioritetu, direktno
# konkurisuci igri za GPU/CPU vreme SVAKA 3 sekunde - uprkos tome sto je
# glavni proces vec ispravno spusten. Dodajemo ISTI BELOW_NORMAL_PRIORITY_CLASS
# i ovde, iz istog razloga i na isti nacin kao u src/main.py.
_BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


class WindowNotFoundError(Exception):
    """Prozor sa datim hwnd-om vise ne postoji (npr. igra je zatvorena)."""


class CaptureFailedError(Exception):
    """capture_worker.py (odvojen proces) nije uspeo da uhvati frejm."""


def find_window_by_title(title_substring):
    """Trazi vidljiv prozor po naslovu: prvo TACNO poklapanje (bez obzira
    na velika/mala slova), pa tek ako ne nadje, DELIMICNO poklapanje.

    Zasto ovim redosledom: "BitCraft" se moze pojaviti i u naslovu VS
    Code-a ili Notepad-a (npr. "ocr_test.py - BitCraft Translator - ...")
    jer je i sam projekat/folder nazvan "BitCraft Translator" - tacno
    poklapanje ("BitCraft") ispravno izbegava tu zabunu.

    Vraca (hwnd, title) ili None ako nista nije nadjeno."""
    lowered_target = title_substring.lower()
    exact_matches = []
    partial_matches = []

    def enum_handler(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        lowered = title.lower()
        if lowered == lowered_target:
            exact_matches.append((hwnd, title))
        elif lowered_target in lowered:
            partial_matches.append((hwnd, title))

    win32gui.EnumWindows(enum_handler, None)

    if exact_matches:
        return exact_matches[0]
    if partial_matches:
        return partial_matches[0]
    return None


def get_extended_frame_bounds(hwnd):
    """Vraca (left, top, right, bottom) VIDLJIVOG okvira prozora (fizicki
    ekranski pikseli), BEZ nevidljive DWM ivice za promenu velicine koju
    GetWindowRect ukljucuje - ovo je koordinatni pocetak koji WGC koristi
    za uhvacenu sliku (vidi napomenu #3 na vrhu fajla). Vraca None ako
    poziv ne uspe (npr. vrlo star Windows bez DWM podrske)."""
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


def capture_region(hwnd, phys_box):
    """Hvata sadrzaj prozora (preko hwnd) DIREKTNO - bez obzira sta
    trenutno vizuelno stoji preko njega na ekranu - i isece region zadat
    sa phys_box=(x0, y0, x1, y1) u FIZICKIM EKRANSKIM koordinatama (isti
    koordinatni sistem u kom AreaSelector vraca selekciju posle DPI
    konverzije preko devicePixelRatio).

    Vraca PIL.Image (RGB). Baca WindowNotFoundError ako prozor vise ne
    postoji, ili CaptureFailedError ako odvojen proces (capture_worker.py)
    ne uspe da uhvati frejm."""
    if not win32gui.IsWindow(hwnd):
        raise WindowNotFoundError(f"Prozor sa hwnd={hwnd} vise ne postoji.")

    ext_bounds = get_extended_frame_bounds(hwnd)
    if ext_bounds is None:
        # Rezervni plan - GetWindowRect je netacan za ~8px po strani (vidi
        # napomenu #3 na vrhu fajla), ali bolje nego nista.
        ext_bounds = win32gui.GetWindowRect(hwnd)

    ext_left, ext_top, _ext_right, _ext_bottom = ext_bounds
    x0, y0, x1, y1 = phys_box
    rel_box = (x0 - ext_left, y0 - ext_top, x1 - ext_left, y1 - ext_top)

    with tempfile.TemporaryDirectory(prefix="bitcraft_wgc_") as tmp_dir:
        output_path = os.path.join(tmp_dir, "capture.png")
        rx0, ry0, rx1, ry1 = rel_box

        # CETRDESETPETA GRESKA (nadjena na PyInstaller .exe testu - vidi
        # opsiran komentar u main.py::_run_as_capture_worker za pun
        # kontekst). U OBICNOM pokretanju iz izvora, capture_worker.py
        # POSTOJI kao poseban .py fajl na disku i sys.executable je pravi
        # python.exe koji zna da ga pokrene - CAPTURE_WORKER_PATH grana
        # ispod i dalje radi identicno kao pre za taj slucaj. ALI u
        # PyInstaller "--onefile" .exe-u, capture_worker.py NE postoji kao
        # poseban fajl (spakovan je kao bajtkod unutar .exe-a), a
        # sys.executable pokazuje na SAM .exe, ne na python.exe - zato
        # SAMO kad je aplikacija frozen (getattr(sys, "frozen", False),
        # standardan PyInstaller nacin provere), ponovo pokrecemo ISTI
        # .exe sa "--capture-worker" flagom umesto da pokusamo da pokazemo
        # na nepostojeci .py fajl - main.py hvata taj flag PRE bilo kakvog
        # Qt koda i dispatch-uje direktno na capture_worker.main().
        if getattr(sys, "frozen", False):
            worker_args = [
                sys.executable, "--capture-worker",
                str(hwnd), str(rx0), str(ry0), str(rx1), str(ry1), output_path,
            ]
        else:
            worker_args = [
                sys.executable, CAPTURE_WORKER_PATH,
                str(hwnd), str(rx0), str(ry0), str(rx1), str(ry1), output_path,
            ]

        completed = subprocess.run(
            worker_args,
            capture_output=True, text=True,
            # PRVA GRESKA - vidi napomena uz _BELOW_NORMAL_PRIORITY_CLASS
            # iznad: podproces se sada pokrece SA ISTIM (nizim) OS
            # prioritetom kao glavni proces, da ne bi konkurisao igri za
            # GPU/CPU bas tokom hvatanja ekrana.
            creationflags=_CREATE_NEW_PROCESS_GROUP | _BELOW_NORMAL_PRIORITY_CLASS,
        )

        if completed.returncode != 0:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise CaptureFailedError(
                f"capture_worker.py je zavrsio sa greskom (kod {completed.returncode}): {detail}"
            )

        if not os.path.exists(output_path):
            raise CaptureFailedError("capture_worker.py nije sacuvao izlazni fajl.")

        # Ucitavamo sliku U MEMORIJU (image.load()) PRE nego sto se
        # privremeni folder obrise na izlazu iz "with" bloka - inace bi
        # PIL "lenjo" citao fajl sa diska kasnije, kad vise ne postoji.
        image = Image.open(output_path).convert("RGB")
        image.load()
        return image
