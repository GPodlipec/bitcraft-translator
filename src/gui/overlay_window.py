"""
Overlay prozor - prevod ispisan DIREKTNO PREKO chat oblasti u igri, na
istom mestu, umesto u posebnom prozoru pored igre (TranslationWindow).

KAKO OVO NE PRAVI BESKONACNU PETLJU ("program prevodi svoj sopstveni
prevod"): hvatanje ekrana (capture.window_capture.capture_region) koristi
Windows.Graphics.Capture (WGC) DIREKTNO preko hwnd-a BitCraft prozora, sto
"vidi kroz" sta god trenutno vizuelno stoji PREKO njega na ekranu -
POTVRDJENO ranije stvarnim testom sa Notepad-om prekrivenim preko chat
oblasti (hvatanje je i dalje ispravno prikazalo chat tekst igre, ne
Notepad) - vidi napomenu na vrhu capture/window_capture.py. Isti princip
vazi i za OVAJ overlay prozor - hvatanje ce i dalje "videti" STVARNI chat
igre ispod overlay-a, nikad NAS SOPSTVENI prevod.

POZICIONIRANJE: overlay se postavlja TACNO preko oblasti koju je korisnik
selektovao (isti QRect koji AreaSelector vrati - GLOBALNE, LOGICKE
ekranske koordinate, isti koordinatni sistem u kom Qt vec pozicionira
obicne prozore, bez potrebe za DPI konverzijom - vidi gui/area_selector.py).

POZNATO OGRANICENJE (isto kao i za samo hvatanje): ako se prozor igre
POMERI ili PROMENI VELICINU POSLE selekcije, overlay (kao i samo
hvatanje, koje koristi FIKSAN phys_box od trenutka selekcije) ostaje na
STAROJ poziciji - korisnik bi u tom slucaju trebalo da klikne STOP pa
ponovo izabere oblast i klikne START.

KLIK-KROZ (click-through) I FOKUS - POTVRDJENO NA STVARNOM TESTU: korisnik
je potvrdio da klik-kroz radi ispravno u igri (nema otimanja fokusa, nema
blokiranja klika/tastera) - kombinacija ispod (sastavljena na osnovu
Qt/PySide dokumentacije/foruma PRE prvog stvarnog testa) je time zvanicno
potvrdjena, ne samo teorijski ispravna:

    - Qt.WA_TranslucentBackground + Qt.WA_TransparentForMouseEvents -
      cini prozor "providnim" za misa (klikovi prolaze KROZ njega do
      igre ispod). NAMERNO NIJE koriscen Qt.WindowTransparentForInput
      (window flag, ne widget atribut) - dokumentacija/forumi navode da
      on na Windows-u propusta dogadjaje SAMO ka drugom prozoru ISTE
      Qt aplikacije, ne ka spoljnoj igri.
    - Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool - ISTA
      kombinacija koja je vec POTVRDJENO RADI u ovom projektu (vidi
      gui/area_selector.py) za "providan prozor preko cele igre bez
      title bar-a i bez ulaska u taskbar". Qt.Tool ovde dodatno pomaze
      da overlay ne otima tastaturni fokus od igre kad se prikaze -
      Qt.WindowDoesNotAcceptFocus flag je poznato NEPOUZDAN bas na
      Windows-u (dokumentovan Qt bug), Qt.Tool se u praksi pokazao kao
      pouzdaniji nacin za isti cilj.
    - Qt.WA_ShowWithoutActivating - dodatna, uobicajeno preporucena mera
      da show() ne aktivira (ne "ukrade" fokus) prozor pri pojavljivanju.

Ako se ORDER podesavanja pokaze bitan (nadjeno u jednom izvoru da
setAttribute POSLE setWindowFlags moze da ne "upali") - ovde su namerno
prvo postavljeni atributi, pa tek onda flags/geometry/show, kao dodatna
mera opreza.

IZGLED POZADINE (boja + providnost) - korisnik bira u MainWindow-u (dugmad
"Black"/"White"/"Custom..." i klizac za providnost, vidi
gui/main_window.py), OverlayWindow samo PRIMENJUJE te vrednosti preko
background_rgb/opacity_percent parametara. BOJA TEKSTA se NE bira rucno -
racuna se AUTOMATSKI na osnovu SVETLINE izabrane pozadinske boje (vidi
_contrasting_text_color ispod), da tekst ostane citljiv bez obzira koju
pozadinu korisnik izabere (npr. tamni tekst na beloj pozadini, svetli
tekst na crnoj) - bez ovoga bi npr. izbor bele pozadine ucinio postojeci
svetlo-sivi tekst skoro nevidljivim.

SLOJEVI POZADINE I TEKSTA - DRUGA (KONACNA) ISPRAVKA, POSLE PRVOG
NEUSPESNOG POKUSAJA:

Prvi pokusaj (odbacen) je stavljao providnu rgba() boju DIREKTNO kao
"background-color" QTextBrowser-a koji i crta tekst - rezultat: CEO
overlay (i pozadina I tekst) je vizuelno bledeo zajedno.

Drugi pokusaj (TAKODJE odbacen - korisnik ga je uzivo testirao i
potvrdio da i dalje ne radi: tekst i dalje izgleda providno) je pokusao
da razdvoji slojeve tako sto je pozadina crtana rucno u
OverlayWindow.paintEvent, a tekst je i dalje crtao ZASEBAN DETE-widget
(QTextBrowser sa "transparentnom" sopstvenom pozadinom preko
QPalette/WA_TranslucentBackground/QSS). PRETPOSTAVLJENI UZROK KVARA
(korisnikova hipoteza, verovatno tacna): QTextBrowser je zaseban widget
sa SOPSTVENIM unutrasnjim "viewport" widgetom koji se crta u SVOM
paintEvent-u, POSLE roditeljevog paintEvent-a, ali na Windows-u sa
Qt.WA_TranslucentBackground postavljenim NA CELOM prozoru, kompozitovanje
izmedju roditeljevog rucno nacrtanog ARGB sloja i deteta koje TAKODJE ima
sopstveni WA_TranslucentBackground/providnu paletu nije pouzdano - Qt/
Windows tu, po svemu sudeci, na kraju ipak izmesa alfa kanal deteta sa
alfa kanalom roditelja, pa tekst ispadne providan zajedno sa pozadinom
iza njega, iako je SVAKI POJEDINACNI sloj, posmatran izolovano, bio
"ispravno" podesen. Ovo poklapa se i sa korisnikovom sopstvenom sumnjom
("sve odmah nacrtas, pa tek onda dodelis transparentnost").

KONACNA ISPRAVKA (ova verzija): potpuno UKLANJAMO poseban QTextBrowser
dete-widget. Umesto toga, CEO tekst se sada crta RUCNO, unutar OVOG ISTOG
OverlayWindow.paintEvent-a, koriscenjem QTextDocument-a (samo za HTML
layout/wrap/boje) i JEDNOG istog QPainter objekta koji prvo crta pozadinu.
Time vise NE POSTOJI drugi widget/drugi paintEvent/druga
providna-alfa-povrsina koja bi mogla da se pomesa sa pozadinom - sve se
desava u TACNO JEDNOM prolazu crtanja:

    1. painter.fillRect(...) sa alfa bojom (self._opacity_percent) -
       JEDINO mesto gde providnost ucestvuje.
    2. ODMAH POSLE, ISTIM painter-om (bez ikakve promene njegove
       opacity/alpha vrednosti), self._document.drawContents(painter) -
       QTextDocument HTML sadrzaj (boje pojedinacnih redova iz
       append_line) crta se PUNOM neprovidnoscu, jer painter.setOpacity
       NIKADA nije pozvan (podrazumevano 1.0), a boje teksta u HTML-u su
       vec pune (#rrggbb, bez alfa kanala).

Ovim vise ne postoji nijedan "drugi widget" cija bi sopstvena
providnost/kompozitovanje mogla da "pokvari" tekst - jedini nosilac
providnosti u celom overlay-u je fillRect poziv u koraku 1, iznad kog se
tekst crta kao potpuno odvojena, naknadna operacija u ISTOM painter
kontekstu.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextCursor, QTextDocument
from PySide6.QtWidgets import QWidget

from gui.line_rendering import render_translated_line_html

# NAPOMENA O SKROLOVANJU: ranije (dok je tekst crtao QTextBrowser) je
# vertikalni klizac EKSPLICITNO iskljucivan (Qt.ScrollBarAlwaysOff), jer je
# CEO ovaj prozor namerno klik-krozan (Qt.WA_TransparentForMouseEvents) pa
# klizac fizicki nije mogao da se koristi (potvrdjeno na stvarnom testu -
# klizac se video, ali nije reagovao ni na kakav klik). Sada kad tekst vise
# NE crta QTextBrowser nego rucno self._document.drawContents u
# paintEvent-u, klizac uopste ne postoji kao widget - pitanje "iskljuciti
# klizac" vise ni ne vazi. Tekst i dalje automatski "prati dno" (vidi
# paintEvent: ako je dokument visi od prozora, crtanje se pomera tako da se
# vidi POSLEDNJI/najnoviji deo), pa je najnoviji prevod uvek vidljiv - za
# citanje STARIJEG teksta koji je "promakao", vidi
# MainWindow._show_overlay_review_window() u gui/main_window.py: kad se
# klikne STOP, cela istorija prevoda iz te overlay sesije se prikazuje u
# JEDNOM NORMALNOM, skrolabilnom prozoru (TranslationWindow).

_DOCUMENT_MARGIN = 6


def _contrasting_text_color(rgb):
    """Vraca svetao ili taman hex tekst-boju, u zavisnosti od SVETLINE
    (luminance) date pozadinske boje - standardna, jednostavna formula
    (ista tezinska kombinacija R/G/B kao u utils/chat_processing.py
    get_line_color, radi doslednosti u projektu). Prag 150 (od 255) je
    namerno malo iznad sredine skale - blago favorizuje svetao tekst
    (citljiviji na VECINI tamnih/zasicenih boja igre), a prelazi na taman
    tekst tek kad je pozadina jasno svetla (npr. bela, svetlo siva)."""
    r, g, b = rgb
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "#1a1a1a" if luminance > 150 else "#eeeeee"


class OverlayWindow(QWidget):

    closed = Signal()

    def __init__(self, geometry, background_rgb=(15, 15, 15), opacity_percent=75, bold=False, font_size=12):
        super().__init__()

        # Cuvamo za paintEvent (vidi napomenu u docstringu klase "SLOJEVI
        # POZADINE I TEKSTA") - JEDINO mesto gde se providnost primenjuje.
        self._background_rgb = background_rgb
        self._opacity_percent = opacity_percent
        self._text_color = _contrasting_text_color(background_rgb)
        # Cuvamo font_size (PEDESETPRVA GRESKA) - append_line ispod ga
        # koristi da izracuna manju velicinu za oznaku izvornog jezika,
        # relativno u odnosu na OVU (glavnu) velicinu teksta.
        self._font_size = font_size

        # Atributi PRE flags/geometry/show - vidi napomenu u docstringu
        # klase (red o "ORDER").
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )

        self.setGeometry(geometry)

        # QTextDocument koristimo SAMO kao "layout engine" za HTML
        # (word-wrap, boje po redu iz append_line) - NIKAD se ne prikazuje
        # kroz sopstveni widget/paintEvent (npr. QTextBrowser); umesto toga
        # ga rucno "iscrtavamo" u OverlayWindow.paintEvent ispod, u ISTOM
        # painter prolazu kao i pozadina - vidi objasnjenje u docstringu
        # klase "SLOJEVI POZADINE I TEKSTA - DRUGA (KONACNA) ISPRAVKA".
        self._document = QTextDocument()
        self._document.setDocumentMargin(_DOCUMENT_MARGIN)
        font = QFont()
        # font_size - korisnikov zahtev (padajuci meni "Translation font
        # size" u MainWindow-u, vidi gui/main_window.py) - podrazumevanih
        # 12 zadrzava dosadasnji fiksni izgled za nikog ko ovo ne dira.
        font.setPointSize(font_size)
        # bold - EKSPERIMENT trazen od korisnika (vidi razgovor): da li
        # zadebljan tekst poboljsava citljivost overlay-a preko sarene/
        # promenljive pozadine same igre. Postavljeno na NIVOU FONTA
        # celog dokumenta (ne po-redovnog HTML style-a u append_line) -
        # jednostavnije i primenjuje se dosledno na SVAKI red, ukljucujuci
        # i one dodate PRE ove izmene bile bi (da je ovo zivo prebacivanje
        # umesto podesavanja pri kreiranju prozora).
        font.setBold(bold)
        self._document.setDefaultFont(font)
        # Fallback boja teksta (kontrastna prema pozadini) za slucaj da
        # neki red iz nekog razloga ne bi imao sopstvenu boju iz
        # append_line - u praksi append_line UVEK dodaje eksplicitnu boju
        # po redu (vidi ispod), ovo je samo odbrambena mera.
        self._document.setDefaultStyleSheet(
            f"body {{ color: {self._text_color}; }}"
        )
        self._document.setTextWidth(max(1, self.width()))

    def resizeEvent(self, event):
        self._document.setTextWidth(max(1, self.width()))
        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)

        # 1. Pozadina - JEDINO mesto gde providnost (self._opacity_percent)
        # ucestvuje. Namerno NE menjamo painter.setOpacity ovde niti bilo
        # gde kasnije - "opacity" ostaje podrazumevanih 1.0 do kraja
        # funkcije, sto garantuje da nista naknadno nacrtano (tekst, korak
        # 2) ne moze slucajno "naslediti" providnost ovog fillRect poziva.
        r, g, b = self._background_rgb
        alpha = round(max(0, min(100, self._opacity_percent)) / 100 * 255)
        painter.fillRect(self.rect(), QColor(r, g, b, alpha))

        # 2. Tekst - ISTIM painter-om, ODMAH POSLE pozadine, PUNOM
        # neprovidnoscu (boje u HTML-u iz append_line su pune #rrggbb, bez
        # alfa kanala, a painter.setOpacity nikad nije pozvan) - vidi
        # docstring klase za detaljno objasnjenje zasto je ovo, za razliku
        # od prethodnog pokusaja sa zasebnim QTextBrowser dete-widgetom,
        # pouzdano.
        painter.setClipRect(self.rect())
        doc_height = self._document.size().height()
        offset_y = min(0, self.height() - doc_height)
        painter.translate(0, offset_y)
        self._document.drawContents(painter)

        painter.end()

    def append_line(self, hex_color, text, source_language=None):
        # gui/line_rendering.py - deljena logika sa TranslationWindow.append_line
        # (isti izgled na oba mesta - vidi napomenu tamo). source_language
        # (PEDESETPRVA GRESKA) - puno ime izvornog jezika (npr. "English"),
        # ili None (izostavlja oznaku) - vidi translation/translator.py::
        # _source_language_label za tacne uslove.
        html_line = render_translated_line_html(hex_color, text, source_language, self._font_size)

        cursor = QTextCursor(self._document)
        cursor.movePosition(QTextCursor.End)
        if not self._document.isEmpty():
            cursor.insertBlock()
        cursor.insertHtml(html_line)

        self.update()

    def closeEvent(self, event):
        # NAPOMENA: korisnik NEMA nacin da direktno klikne/zatvori OVAJ
        # prozor (nema title bar, klik-krozan je) - ovaj signal ce se u
        # praksi emitovati samo kad MainWindow.stop_translator() pozove
        # close() programski. Zadrzano radi ISTOG interfejsa kao
        # TranslationWindow (MainWindow ne mora da zna koji je od ta dva
        # trenutno aktivan).
        self.closed.emit()
        super().closeEvent(event)
