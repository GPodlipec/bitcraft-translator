import sys

from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow


def _lower_process_priority():
    """Spustamo prioritet OVOG procesa (prevodioca) na Windows-ov
    'Below Normal' nivo - NE menja NISTA u tacnosti OCR-a/prevoda, samo
    govori OS planeru da IGRA dobije prednost kad oba procesa istovremeno
    traze CPU. Bez ovoga, prevodilac (koji svaka POLL_INTERVAL_SECONDS
    pokrece TRI puna, nezavisna OCR prolaza - vidi
    ocr/multi_recognizer.py::MultiScriptOCR._recognize_full_triple) ume
    da "otme" CPU vreme od same igre bas u trenutku hvatanja/OCR-a, sto
    se oseca kao kratko zamrzavanje/kocenje igre - potvrdjeno na
    korisnikovom stvarnom testu. BELOW_NORMAL (ne IDLE) je namerno
    izabran - prevodilac i dalje dobija dovoljno CPU vremena da ostane
    brz kad je CPU inace slobodan, samo se povlaci kad zatreba igri.

    Druga mera za ISTI problem (ogranicenje broja CPU niti po OCR prolazu)
    zivi u ocr/multi_recognizer.py (DEFAULT_INTRA_OP_NUM_THREADS/
    DEFAULT_INTER_OP_NUM_THREADS) - NAPOMENA (azurirano): cirilicno
    prepoznavanje je NAMERNO UVEK ukljuceno (korisnikov izricit izbor,
    puna tacnost pre brzine - vidi napomenu uz UKLONJEN "Recognize
    Cyrillic text" cekboks u gui/main_window.py), nije vise opciona
    brzinska mera. Treca mera (podprocesu za hvatanje ekrana se sada
    EKSPLICITNO daje ISTI, nizi OS prioritet - vidi
    _BELOW_NORMAL_PRIORITY_CLASS u capture/window_capture.py) - sve tri
    mere se ne preklapaju, pa se bezbedno kombinuju.

    Koristi pywin32 (win32api/win32process - vec zavisnost projekta, isti
    paket koriscen i u capture/window_capture.py). Bezbedno se preskace
    (samo se nastavlja normalno pokretanje, bez ove OS mere) ako pywin32
    iz bilo kog razloga nije dostupan ili poziv ne uspe - npr. ako
    aplikacija ikad zaposedne ne-Windows platformu."""
    try:
        import win32api
        import win32process

        handle = win32api.GetCurrentProcess()
        win32process.SetPriorityClass(handle, win32process.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


_lower_process_priority()

app = QApplication(sys.argv)

window = MainWindow()
window.show()

sys.exit(app.exec())