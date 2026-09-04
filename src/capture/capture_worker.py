"""
Pomocni skript (NAMERNO bez PySide6/Qt) koji radi STVARNO hvatanje preko
Windows.Graphics.Capture, pokrenut kao ODVOJEN OS PROCES iz
window_capture.py (Qt/WinRT COM sukob - detaljno objasnjeno tamo).

Ovo je "prava" (promovisana) verzija src/tests/capture_worker.py - bez
dijagnostickog crvenog pravougaonika (taj deo je odradio svoj posao u
src/tests/ tokom trazenja tacnih koordinata i vise nije potreban ovde;
ostaje dostupan u src/tests/capture_worker.py ako ikad zatreba ponovna
dijagnostika).

Poziva se kao (automatski, iz window_capture.py):
    python capture_worker.py <hwnd> <x0> <y0> <x1> <y1> <izlazni_fajl.png>

gde su x0,y0,x1,y1 koordinate isecanja RELATIVNE u odnosu na
DWMWA_EXTENDED_FRAME_BOUNDS prozora (vec izracunate u window_capture.py).

NAPOMENA (dodato posle testa sa watcher_test.py): posto window_capture.py
pokrece POTPUNO NOVU WGC sesiju hvatanja SVAKI put (svaka 3 sekunde, ne
jednu trajnu sesiju koja radi u pozadini), PRVI frejm(ovi) koje jedna
sveze pokrenuta sesija isporuci mogu biti "nestabilni" - poznat kvirk kod
Windows.Graphics.Capture, gde frame pool ume da isporuci frejm uhvacen
USRED kompozitorskog azuriranja. Zato preskacemo prvih FRAMES_TO_SKIP
frejmova i koristimo tek sledeci.

ISPROBAN I ODBACEN pristup: "cekaj dok se sadrzaj ne stabilizuje"
(porede se uzastopni frejmovi, koristi se tek kad je razlika ispod
praga). Ovo NIJE radilo dobro - chat panel u BitCraft-u je providan, a
pozadina iza njega (teren, senke, talasi) je SAMA PO SEBI stalno blago
animirana, pa piksel-razlika izmedju uzastopnih frejmova skoro nikad nije
padala ispod praga - u praksi bi se UVEK cekalo do sigurnosne granice,
sto je usporilo svaki ciklus (i otezalo prekidanje sa Ctrl+C) bez ikakve
stvarne koristi. Vraceno na jednostavniji fiksni broj preskocenih
frejmova - "razmazani"/pomesani snimci koji ipak prodju kroz ovo se sad
hvataju na nivou dedup logike u watcher_test.py (vidi napomenu tamo:
MISMATCH_CONFIRM_COUNT), ne ovde.
"""

import sys

from PIL import Image
from windows_capture import WindowsCapture

FRAMES_TO_SKIP = 2


def main():
    if len(sys.argv) != 7:
        print("Upotreba: capture_worker.py <hwnd> <x0> <y0> <x1> <y1> <izlazni_fajl>")
        sys.exit(1)

    hwnd = int(sys.argv[1])
    x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
    output_path = sys.argv[6]

    capture = WindowsCapture(cursor_capture=False, window_hwnd=hwnd)
    result = {}
    frame_count = {"n": 0}

    @capture.event
    def on_frame_arrived(frame, capture_control):
        frame_count["n"] += 1
        if frame_count["n"] <= FRAMES_TO_SKIP:
            return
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

    cx0, cx1 = max(0, x0), min(image.width, x1)
    cy0, cy1 = max(0, y0), min(image.height, y1)

    # DRUGA GRESKA U capture_worker.py, NADJENA POSLE KORISNIKOVOG
    # IZVESTAJA (log je pokazao "ValueError: Coordinate 'right' is less
    # than 'left'" iz image.crop() ispod, sa punim Python tracebackom u
    # konzoli): FIKSNA, JEDNOM izabrana chat-oblast (u APSOLUTNIM ekranskim
    # koordinatama, iz AreaSelector-a) se u window_capture.py preracunava
    # u koordinate RELATIVNE u odnosu na TRENUTNU poziciju prozora igre
    # (DWMWA_EXTENDED_FRAME_BOUNDS), SVAKI ciklus iznova. Ako korisnik u
    # medjuvremenu POMERI ili SMANJI prozor igre tako da ta fiksna oblast
    # vise uopste ne upada u trenutne granice prozora, rezultujuce (rel)
    # koordinate mogu ispasti van uhvacene slike u meri da posle klemovanja
    # (max/min iznad) desna ivica ispadne LEVO od leve (ili donja IZNAD
    # gornje) - image.crop() to ispravno odbija kao nevazeci region, ALI sa
    # PUNIM Python tracebackom, iako se ovaj neuspeh VEC bezbedno hvata
    # jedan nivo iznad (window_capture.py::capture_region -
    # CaptureFailedError, main_window.py preskace TAJ ciklus i nastavlja).
    #
    # Ispravka menja SAMO KAKO se ova (vec ocekivana, vec bezbedno
    # obradjena) greska prijavljuje - kratka, jasna poruka na stdout i
    # tacan izlazni kod, umesto pune traceback dump. PONASANJE (ciklus se
    # preskace, program nastavlja) OSTAJE POTPUNO ISTO - ovo NIJE pokusaj
    # da se pogodi/ispravi prava geometrija (nemamo dovoljno dokaza KADA se
    # prozor tacno pomerio/promenio velicinu da bismo to pouzdano
    # nadoknadili), samo cist, ocekivano-izgledajuci neuspeh umesto
    # neocekivano-izgledajuceg pada.
    if cx1 <= cx0 or cy1 <= cy0:
        print(
            "GRESKA: izabrana oblast chat-a vise ne upada u trenutne granice "
            "prozora igre (verovatno pomeren ili promenjene velicine prozor "
            f"od kad je oblast izabrana) - isecanje ({cx0}, {cy0})-({cx1}, "
            f"{cy1}) u uhvacenoj slici {image.width}x{image.height} nije "
            "validno."
        )
        sys.exit(3)

    cropped = image.crop((cx0, cy0, cx1, cy1))
    cropped.save(output_path)


if __name__ == "__main__":
    main()