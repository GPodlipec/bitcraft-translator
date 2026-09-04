"""
DIJAGNOSTICKI test - namerno NE koristi PySide6/Qt uopste (za razliku od
wgc_capture_test.py). Cilj: potvrditi da li "Failed to initialize WinRT"
greska dolazi od sukoba sa Qt-om (koji inicijalizuje COM u jednom rezimu
kad se napravi QApplication), ili je uzrok nesto sasvim drugo.

Takodje ispravlja gresku iz prethodnog testa gde je pronadjen POGRESAN
prozor (VS Code, jer njegov naslov TAKODJE sadrzi "BitCraft" - naziv
foldera projekta!) - sad prvo trazimo TACNO poklapanje naslova
("BitCraft"), pa tek ako ne nadjemo, padamo na delimicno poklapanje.

Ovaj test NEMA selektor oblasti (namerno - da ostane sto jednostavniji
za samu dijagnozu) - hvata i cuva CEO BitCraft prozor kao
wgc_minimal_test.png.

Pre pokretanja:
    pip install windows-capture   (ako vec nije instalirano)

Pa pokreni:
    python src/tests/wgc_minimal_test.py
"""

import win32gui
from windows_capture import WindowsCapture

WINDOW_TITLE_SUBSTRING = "bitcraft"


def find_bitcraft_window():
    """Prvo trazi TACNO poklapanje naslova (bez obzira na velika/mala
    slova), pa tek ako ne nadje, pada na DELIMICNO poklapanje - ovo
    izbegava gresku iz proslog testa gde je "BitCraft" u naslovu VS
    Code-a (naziv foldera projekta) pogresno pobedio pravi 'BitCraft'
    prozor igre."""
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
        print("Koristim prvi u listi (moze biti pogresan - proveri ispis ispod).")
        return partial_matches[0]

    print(f"Nije pronadjen nijedan prozor sa '{WINDOW_TITLE_SUBSTRING}' u naslovu.")
    return None


def main():
    found = find_bitcraft_window()
    if found is None:
        print("Ne mogu da nastavim bez pronadjenog prozora.")
        return

    hwnd, title = found
    print(f"Koristim prozor: {title!r} (hwnd={hwnd})")

    capture = WindowsCapture(
        cursor_capture=False,
        window_hwnd=hwnd,
    )

    result = {}

    @capture.event
    def on_frame_arrived(frame, capture_control):
        result["buffer"] = frame.frame_buffer.copy()
        capture_control.stop()

    @capture.event
    def on_closed():
        pass

    print("Hvatam jedan frejm preko Windows.Graphics.Capture (bez Qt-a)...")
    capture.start()

    buffer = result.get("buffer")
    if buffer is None:
        print("Nije uspelo hvatanje frejma.")
        return

    print(f"Uhvacen frejm, oblik (visina, sirina, kanali): {buffer.shape}")

    from PIL import Image
    image = Image.fromarray(buffer[:, :, [2, 1, 0]], "RGB")
    image.save("wgc_minimal_test.png")
    print("Sacuvano: wgc_minimal_test.png - proveri da li prikazuje BitCraft (ne crno).")


if __name__ == "__main__":
    main()
