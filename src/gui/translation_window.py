"""
Prozor koji prikazuje preveden chat u BOJI originalnog reda (ista boja
koju smo ocitali sa ekrana), najnoviji red na dnu.

Promovisano iz src/tests/translation_window_test.py (gde je vec potvrdjeno
da radi na stvarnom testu), uz JEDNU dopunu u odnosu na test verziju:
signal "closed" - emituje se kad korisnik zatvori BAS OVAJ prozor (klik na
X). MainWindow (glavna aplikacija) se na njega prijavljuje da bi, ako
korisnik zatvori prozor sa prevodom direktno (a ne preko STOP dugmeta u
glavnom prozoru), isto tako zaustavio hvatanje/OCR/prevod petlju - inace
bi ta petlja nastavila da radi u pozadini bez ikakvog prikaza, sto nema
smisla.
"""

import html

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMainWindow, QTextBrowser


class TranslationWindow(QMainWindow):

    closed = Signal()

    def __init__(self, font_size=13):
        super().__init__()
        # Naslov na ENGLESKOM - dosledno ostatku interfejsa (dugmad,
        # padajuci meni...), koji je vec na Engleskom BEZ obzira na
        # izabrani CILJNI jezik prevoda (korisnik je primetio ovu
        # nedoslednost na stvarnom testu i pitao da li je predvidjeno -
        # NIJE bilo, ovo je ta ispravka). Namerno se NE prevodi naslov
        # prozora prema self.language izboru u MainWindow-u - to bi
        # zahtevalo da ovaj prozor zna za taj izbor (dodatno spregnut
        # kod), za veoma malu korist (samo naslov prozora, ne i sam
        # sadrzaj/prevod). Ako se ikad doda puna lokalizacija interfejsa,
        # ovo bi trebalo revidirati zajedno sa svim ostalim UI tekstom.
        self.setWindowTitle("BitCraft - Chat Translation")
        self.resize(650, 750)

        self.text_view = QTextBrowser()
        self.text_view.setOpenExternalLinks(False)
        # font_size - korisnikov zahtev (padajuci meni "Translation font
        # size" u MainWindow-u, vidi gui/main_window.py) - podrazumevanih
        # 13 zadrzava dosadasnju fiksnu vrednost za nikog ko ovo ne dira.
        self.text_view.setStyleSheet(f"background-color: #1e1e1e; font-size: {font_size}pt;")
        self.setCentralWidget(self.text_view)

    def append_line(self, hex_color, text):
        # html.escape sprecava da chat tekst (koji moze da sadrzi "<",
        # ">", "&") slucajno pokvari HTML formatiranje.
        safe_text = html.escape(text)
        self.text_view.append(f'<span style="color:#{hex_color};">{safe_text}</span>')

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)
