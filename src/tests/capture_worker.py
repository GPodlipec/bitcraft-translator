"""
Pomocni skript (NAMERNO bez PySide6/Qt) koji radi STVARNO hvatanje preko
Windows.Graphics.Capture, pokrenut kao ODVOJEN PROCES iz
wgc_capture_test.py.

ZASTO ODVOJEN PROCES: wgc_minimal_test.py je potvrdio da WGC hvatanje
radi savrseno kad se pokrene BEZ Qt-a u procesu, ali puca sa "Failed to
initialize WinRT" kad se pokrene U ISTOM procesu kao PySide6
QApplication - Qt inicijalizuje COM u jednom rezimu (STA), a WinRT (koji
windows-capture koristi iznutra) u drugom (MTA), pa dolazi do sukoba.
Pokretanjem hvatanja u POTPUNO ODVOJENOM OS procesu (ne samo niti -
proces), izbegavamo deljeno COM stanje sa Qt-om.

Poziva se kao (automatski, iz wgc_capture_test.py):
    python capture_worker.py <hwnd> <x0> <y0> <x1> <y1> <izlazni_fajl.png>

gde su x0,y0,x1,y1 koordinate isecanja RELATIVNE u odnosu na prozor
(vec izracunate u wgc_capture_test.py preko GetWindowRect aritmetike).

DIJAGNOSTICKI DODATAK: posle dva pokusaja (DPI teorija - oborena
merenjem; GetWindowRect aritmetika - i dalje pogresan rezultat, sad
pomeren na dole), umesto da opet nagadjamo koordinatni sistem,
crtamo CRVENI pravougaonik TACNO tamo gde skript MISLI da treba da
isece sliku - direktno na kopiji CELE uhvacene slike (ne na isecenom
rezultatu). Cuvamo to kao "..._debug.png". Time vizuelno vidimo TACNO
koliko i u kom pravcu treba pomeriti koordinate, umesto da nagadjamo
brojeve iz teorije.
"""

import sys

from PIL import Image, ImageDraw
from windows_capture import WindowsCapture


def main():
    if len(sys.argv) != 7:
        print("Upotreba: capture_worker.py <hwnd> <x0> <y0> <x1> <y1> <izlazni_fajl>")
        sys.exit(1)

    hwnd = int(sys.argv[1])
    x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
    output_path = sys.argv[6]

    capture = WindowsCapture(cursor_capture=False, window_hwnd=hwnd)
    result = {}

    @capture.event
    def on_frame_arrived(frame, capture_control):
        result["buffer"] = frame.frame_buffer.copy()
        capture_control.stop()

    @capture.event
    def on_closed():
        pass

    capture.start()

    buffer = result.get("buffer")
    if buffer is None:
        print("GRESKA: nije uspelo hvatanje frejma.")
        sys.exit(2)

    # frame_buffer je BGRA (height, width, 4) -> RGB.
    image = Image.fromarray(buffer[:, :, [2, 1, 0]], "RGB")

    full_path = output_path[:-4] + "_full.png" if output_path.endswith(".png") else output_path + "_full.png"
    image.save(full_path)

    cx0, cx1 = max(0, x0), min(image.width, x1)
    cy0, cy1 = max(0, y0), min(image.height, y1)
    cropped = image.crop((cx0, cy0, cx1, cy1))
    cropped.save(output_path)

    # Dijagnostika: crtamo TACNO onu oblast koju smo upravo isekli (cx0,cy0,cx1,cy1)
    # kao crveni pravougaonik na kopiji CELE uhvacene slike. Poredjenjem ovog
    # pravougaonika sa mestom gde se STVARNO nalazi zeljeni sadrzaj (npr. chat)
    # na debug_full slici, vidimo tacno koliko i u kom pravcu (gore/dole/levo/desno)
    # treba pomeriti koordinate - umesto da nagadjamo iz teorije o koordinatnim
    # sistemima koja se dva puta pokazala pogresnom.
    debug_path = output_path[:-4] + "_debug.png" if output_path.endswith(".png") else output_path + "_debug.png"
    debug_image = image.copy()
    draw = ImageDraw.Draw(debug_image)
    draw.rectangle((cx0, cy0, cx1, cy1), outline=(255, 0, 0), width=4)
    debug_image.save(debug_path)

    print(f"OK: sacuvano {output_path} (ceo prozor: {full_path}, dijagnostika: {debug_path})")
    print(f"[dijagnostika] Isecena oblast (u koordinatama CELE uhvacene slike): ({cx0}, {cy0}) - ({cx1}, {cy1})")
    print(f"[dijagnostika] Velicina cele uhvacene slike: {image.width}x{image.height}")


if __name__ == "__main__":
    main()