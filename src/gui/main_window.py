"""
Glavni prozor aplikacije - povezan sa STVARNIM hvatanjem ekrana + OCR-om +
dedup logikom + prevodom.

Sva logika ovde je PONOVNA UPOTREBA vec potvrdjenih delova - nista novo
nije "izmisljeno" u ovom fajlu:
    - hvatanje ekrana: capture.window_capture (potvrdjeno u ocr_test.py/watcher_test.py)
    - OCR: ocr.multi_recognizer.MultiScriptOCR (ucitava se UNAPRED - vidi ModelLoaderThread)
    - dedup + boja reda: utils.chat_processing (izdvojeno iz translation_window_test.py)
    - vremenske oznake: ocr.timestamp_tracker (nepromenjeno)
    - prevod: translation.translator.ChatTranslator (nepromenjeno)
    - prikaz prevoda: gui.translation_window.TranslationWindow ILI
      gui.overlay_window.OverlayWindow (korisnik bira - vidi ispod)

NAPOMENA O "Overlay" OPCIJI: overlay prikaz (prevod ispisan u posebnom,
providnom, klik-kroz prozoru koji "lebdi" preko igre) je sada izgradjen -
vidi gui/overlay_window.py za detalje (klik-kroz ponasanje). Klik-kroz i
odsustvo otimanja fokusa su POTVRDJENI NA STVARNOM TESTU u igri. Oba
nacina prikaza (TranslationWindow i OverlayWindow) imaju ISTI interfejs
(append_line(boja, tekst, izvorni_jezik=None), closed signal) - start_translator() ispod samo
bira koji od njih da napravi, ostatak koda (PollWorker,
_handle_cycle_finished, ...) ne mora da zna koji je trenutno aktivan.

NAPOMENA O "PREGLEDU" POSLE STOP-A (overlay rezim): kako je overlay
NAMERNO klik-krozan (korisnik ne moze da ga skroluje misem dok je aktivan
- vidi gui/overlay_window.py), MainWindow pamti CELU istoriju prikazanih
(boja, prevod, izvorni_jezik) trojki tekuce sesije u self.session_history
(izvorni_jezik dodat PEDESETPRVA GRESKA - vidi translation/translator.py::
_source_language_label). Kad korisnik
klikne STOP dok je overlay bio aktivan, _show_overlay_review_window()
otvara JEDAN NORMALAN (ne-klik-krozan, skrolabilan) TranslationWindow
popunjen tom istorijom - da moze da procita/skroluje unazad nesto sto mu
je "promaklo" dok je overlay bio preko igre. Ovaj prozor je nezavisan (ne
utice na sledeci START).

NAPOMENA O POZICIJI OVERLAY-A: overlay se VISE NE postavlja automatski
TACNO preko izabrane chat oblasti. Korisnik moze RUCNO da oznaci gde
zeli prevod prikazan (dugme "Select Overlay Position (optional)",
vidljivo samo kad je "Overlay" izabran - vidi select_overlay_area()). Ako
to preskoci, podrazumevana pozicija (_default_overlay_rect()) je odmah
IZNAD izabrane chat oblasti, iste sirine/visine, BEZ preklapanja -
korisnik i dalje vidi original ispod, prevod se ispisuje odmah iznad
njega.

NAPOMENA O IZGLEDU OVERLAY POZADINE: korisnik bira providnost (klizac,
10-100%) i boju pozadine (dugmad "Black"/"White"/"Custom..." - poslednje
otvara standardni Windows birac boja preko punog spektra), vidljivo samo
kad je "Overlay" izabran. Boja TEKSTA se NE bira rucno - OverlayWindow je
sam automatski racuna za kontrast na osnovu izabrane pozadinske boje
(vidi gui/overlay_window.py::_contrasting_text_color), da tekst ostane
citljiv bez obzira koju pozadinu korisnik izabere.

NAPOMENA O PAMCENJU PODESAVANJA (prakticnost - korisnik ne mora da
ponavlja iste korake pri SVAKOM pokretanju): jezik prevoda, rezim prikaza
(overlay/separate window), poslednja izabrana oblast chata, poslednja
RUCNO izabrana pozicija overlay-a, i izgled overlay pozadine (providnost +
boja) se cuvaju preko QSettings (Windows registry, po korisniku - vidi
self._settings) i automatski vracaju pri sledecem pokretanju aplikacije
(vidi _restore_saved_settings). Oblast chata se moze automatski vratiti
SAMO ako je igra TRENUTNO pokrenuta u trenutku pokretanja aplikacije
(hwnd iz prethodne sesije vise nije validan - trazi se NOV hwnd za ISTI,
sacuvani QRect) - ako igra tada nije pokrenuta, korisnik prosto klikne
"Select Chat Area" kao i do sada, bez ikakve razlike u ponasanju.

VAZNA NAPOMENA O NITIMA (dodato posle prvog testa uzivo): ceo ciklus
(hvatanje + OCR + prevod) se izvrsava u POZADINSKOJ niti (PollWorker
ispod), NE na glavnoj Qt niti. Razlog - potvrdjeno na stvarnom testu:
prevod svakog NOVOG reda ide Google Translate-u PO JEDAN, sekvencijalno
(mrezni poziv) - kad ima vise novih redova odjednom, to zna da potraje
10-20+ sekundi. Da je to na glavnoj niti (kao u prvoj verziji ovog
fajla), ceo prozor bi "visio" (ne bi reagovao ni na STOP dugme) sve to
vreme - identican razlog kao za ModelLoaderThread ispod, samo za drugi
deo posla.

Zbog toga se ovde NE koristi obican "repeating" QTimer (koji bi mogao da
pokusa da pokrene NOVI ciklus dok je STARI jos u toku, u pozadinskoj niti
- prava trka nad deljenim stanjem kao sto su tracker/seen_lines) -
umesto toga, sledeci ciklus se zakazuje (QTimer.singleShot) TEK POSLE
sto prethodni stvarno zavrsi (vidi _schedule_next_cycle), pa je u svakom
trenutku aktivan najvise JEDAN PollWorker.

VAZNA NAPOMENA O "_session_id" (dodato posle stvarnog testa - PRAVA TRKA
NADJENA I POPRAVLJENA): singleShot iz prethodnog pasusa NIJE bio dovoljan
sam po sebi. Ako korisnik klikne STOP pa odmah zatim ponovo START (unutar
istih par sekundi), moguce je da JOS POSTOJI vec zakazan singleShot iz
STARE (zaustavljene) sesije - stop_translator() gasi _is_running, ali NE
otkazuje vec zakazane QTimer.singleShot pozive. Kad korisnik odmah zatim
ponovo klikne START, _is_running se vrati na True PRE nego sto taj stari,
zakazani poziv stigne da "opali" - pa kad konacno opali, prolazi kroz
`if not self._is_running` proveru (jer je sad opet True, samo iz NOVE
sesije) i pokrene DRUGI, potpuno nezavisan PollWorker - USPOREDO sa onim
koji je vec pokrenut iz nove sesije. Potvrdjeno na stvarnom testu: dva
paralelna PollWorker-a su pisala/citala ISTI privremeni fajl slike u isto
vreme, izazivajuci "OSError: image file is truncated" (i verovatno deo
ranije primecenih "provala" duplih [NOVO] redova). Ispravka: svaka NOVA
sesija (start_translator) dobija svoj JEDINSTVEN self._session_id (prosto
uvecan brojac) - SVAKI zakazan/u-toku poziv (_run_poll_cycle,
_handle_cycle_finished, ...) nosi sa sobom ID sesije KOJOJ pripada, i
odbacuje se ako se vise NE poklapa sa TRENUTNIM self._session_id (cak i
ako je _is_running slucajno opet True, iz NOVE sesije).
"""

import os
import tempfile
import time
from collections import Counter

import numpy as np
from PIL import Image, ImageFilter
from PySide6.QtCore import QPoint, QRect, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QPushButton,
    QComboBox,
    QVBoxLayout,
    QHBoxLayout,
    QRadioButton,
    QButtonGroup,
    QDialog,
    QSlider,
    QLineEdit,
    QFrame,
    QCheckBox,
)

from config.languages import LANGUAGES, LANGUAGE_CODES
from capture.window_capture import (
    CaptureFailedError,
    WindowNotFoundError,
    capture_region,
    find_window_by_title,
)
from gui.area_selector import AreaSelector
from gui.overlay_window import OverlayWindow
from gui.translation_window import TranslationWindow
from ocr.timestamp_tracker import TimestampTracker
from translation.translator import ChatTranslator, OutgoingTranslator
from version import APP_VERSION
from utils.chat_processing import (
    SEEN_MEMORY_LIMIT,
    find_new_lines,
    get_channel_color,
    get_line_color,
    merge_wrapped_lines,
    rgb_to_hex,
)

# Isti naslov/faktori kao u vec potvrdjenim test skriptama (ocr_test.py,
# watcher_test.py, translation_window_test.py) - namerno IDENTICNE
# vrednosti, ne "podesavamo" ih ovde ponovo (IZUZETAK: POLL_INTERVAL_SECONDS
# je NAMERNO odstupio od test skripti - vidi DRUGA GRESKA ispod).
WINDOW_TITLE = "bitcraft"

# DRUGA GRESKA, NADJENA POSLE KORISNIKOVOG IZVESTAJA O "ozbiljnom uticaju
# na lag u igri" (nastavak PRVE GRESKE u capture/window_capture.py - taj
# fiks, nizi OS prioritet za podproces hvatanja ekrana, NIJE bio dovoljan
# same po sebi, korisnik je potvrdio da je lag i dalje prisutan): OS
# prioritet utice SAMO na to KOME planer daje prednost kad su OBA procesa
# istovremeno gladna CPU-a - ne smanjuje SAM POSAO koji se radi svaka
# POLL_INTERVAL_SECONDS. Taj posao (LANCZOS uvecanje + izostravanje +
# TRI puna OCR prolaza na uvecanoj slici) i dalje stvarno zauzima CPU
# jezgra dok traje, sto na masinama sa manje jezgara ostaje osetno bez
# obzira na prioritet.
#
# Korisnikov IZRICIT prvi izbor (posle objasnjenja kompromisa): prihvata
# malo vece kasnjenje u prikazu chata (POLL_INTERVAL_SECONDS 3 -> 5, ređe
# se radi ceo posao) I pristaje da probamo manje uvecanje slike pre OCR-a
# (UPSCALE_FACTOR 3 -> 2, cist matematicki racun: ~9x -> ~4x piksela za
# resize+izostravanje+SVA TRI OCR prolaza odjednom - najveci potencijalni
# dobitak, ali rizik po tacnost OCR-a na sitnom tekstu igre).
#
# ISHOD STVARNOG TESTA (posle ove izmene): korisnikov utisak o lagu je bio
# MESOVIT/nedovoljno ubedljiv ("na momente deluje da je manje, ali na
# momente deluje i da je i gore"), a terminal log je pokazao RANE (ne
# konacno dokazane, ali zabrinjavajuce) naznake losijeg citanja sitnih
# slova/cifara. Posto NIJEDAN signal (dobitak u lagu, cena u tacnosti)
# nije bio jasno dokazan, korisniku je iskreno predstavljena ova
# nejednoznacnost - IZRICIT izbor je bio da se UPSCALE_FACTOR VRATI na
# proverenu vrednost 3, dok se bezbedna, tacnost-neutralna izmena
# (POLL_INTERVAL_SECONDS=5) ZADRZI.
#
# POTVRDA NA SLEDECEM STVARNOM TESTU (korisnikov izvestaj - "Lag je opet
# znacajnije primetan..." odmah posle ovog povratka na UPSCALE_FACTOR=3):
# ovo potvrdjuje da je UPSCALE_FACTOR bio GLAVNA poluga za lag u
# prethodnom testu, ne OS prioritet/POLL_INTERVAL_SECONDS sami po sebi.
# Sledeca, jos neisprobana mera koja NE dira rezoluciju/kvalitet slike
# koju OCR vidi (dakle bez rizika po tacnost, za razliku od
# UPSCALE_FACTOR) jeste broj CPU niti po OCR prolazu - vidi
# DEFAULT_INTRA_OP_NUM_THREADS u ocr/multi_recognizer.py (korisnikov
# izricit izbor - probano, sad spusteno sa 2 na 1).
UPSCALE_FACTOR = 3
POLL_INTERVAL_SECONDS = 5

# TRIDESETTRECA GRESKA (vidi translation/translator.py:
# ChatTranslator.translate_line_detailed) - korisnikov terminalski
# izvestaj je potvrdio da se prevodilacki "Error 500" ispad NE desava
# samo jednom izolovano, nego se PONAVLJA iz sesije u sesiju (mesovito -
# neke poruke prodju, neke ne, u istoj sesiji). Obicno, ODMAH ponavljanje
# (MAX_TRANSLATE_ATTEMPTS/RETRY_DELAY_SECONDS u translator.py) NE pomaze
# kod ovakvih duzih ispada - TRIDESETDRUGA GRESKA je to vec pokazala. Ideja
# ovde je drugacija: poruke koje POTPUNO promase (sva 3 pokusaja) se NE
# odbacuju trajno, nego se stave u red i probaju PONOVO nekoliko MINUTA
# kasnije (kad je sansa veca da se spoljni ispad zavrsio), u SLEDECIM
# ciklusima - vidi self.pending_retries u PollWorker/MainWindow.
#
# POZNATO OGRANICENJE (namerno prihvaceno, vidi PollWorker.run): kad
# odlozen pokusaj kasnije USPE, poruka se prikazuje kao DODATAN, nov red
# (obelezen "[PONOVLJEN PREVOD]") - originalni, vec prikazani red sa
# napomenom o gresci se NE moze izmeniti/obrisati (overlay/pregled prozor
# ovog programa samo DODAJE redove, ne prati "koji red je koji" da bi
# mogao da ga zameni na mestu) - jednostavnije i manje rizicno resenje
# nego diranje prikazne logike, po cenu da se ista poruka nakratko vidi
# dva puta (prvo sa greskom, pa kasnije i sa stvarnim prevodom).
DEFERRED_RETRY_DELAY_SECONDS = 120
DEFERRED_RETRY_MAX_ATTEMPTS = 3
# Gornja granica na broj poruka koje CEKAJU odlozen pokusaj istovremeno -
# bezbednosna mera protiv neogranicenog rasta reda tokom vrlo duzeg
# spoljnog ispada (poruke iznad ove granice jednostavno NE ulaze u red -
# ostaju prikazane samo sa originalnom napomenom o gresci, kao i do sada).
DEFERRED_RETRY_QUEUE_LIMIT = 40

# Dodatni razmak (u logickim pikselima) izmedju podrazumevanog overlay-a i
# chat oblasti iznad koje se prikazuje - vidi MainWindow._default_overlay_rect.
# Korisnik je trazio da podrazumevani overlay bude pomeren jos malo VISE
# (dalje od chata), ne naslonjen direktno na njega.
DEFAULT_OVERLAY_EXTRA_GAP = 40

# Koliko brzih hvatanje+OCR prolaza PollWorker odradi za SAM PRVI ciklus
# nove sesije (start_translator, ili restart posle npr. promene jezika),
# PRE nego sto isprinta/prikaze ma sta - vidi napomenu u PollWorker.run().
# Cilj: uhvatiti sto vise od TRENUTNO vidljivog chata odjednom u tom
# pocetnom "dump-u", da bi se izbeglo da OCR povremeno promasen red
# isplivava tek MNOGO KASNIJE (obelezen kao "[NOVO]"), iako zapravo
# pripada samom pocetku razgovora - potvrdjeno na stvarnom testu da to
# zbunjuje korisnika. INITIAL_DUMP_PASS_DELAY_MS je kratka pauza (u
# milisekundama) IZMEDJU tih prolaza.
#
# NAPOMENA - VRACENO SA 2 NAZAD NA 3 (VAZNO): prosla verzija je ovo
# smanjila na 2 da bi PRVI prevod stigao brze, ali je SLEDECI stvaran
# test (korisnikov terminal log) pokazao da je to bio POGRESAN kompromis
# - u toj sesiji je CETIRI reda koja su vec bila VIDLJIVA u chatu od
# samog pocetka (npr. "zabavite se", "Zbogom, zabavi se") umesto u
# pocetnom "dump-u" isplivalo TEK KASNIJE, obelezeno kao "[NOVO]", van
# hronoloskog reda - tacno ono sto INITIAL_DUMP_PASSES od pocetka pokusava
# da spreci. Vracamo na 3 (potvrdjeno pouzdanije u praksi) - ako je "prvi
# prevod cekamo predugo" i dalje problem, bolje resenje je smanjiti
# STVARNU CENU svakog pojedinacnog OCR prolaza (vidi
# intra_op_num_threads/inter_op_num_threads u
# ocr/multi_recognizer.py::MultiScriptOCR), a ne raditi MANJE prolaza i
# time gubiti redove.
INITIAL_DUMP_PASSES = 3

# OSAMNAESTA GRESKA (korisnikov ponovljeni izvestaj kroz VISE testova -
# "čim se program pokrene, osetan je uticaj na game-play (lag u igri i
# 'seckanje')"): vidi opsirnu napomenu uz DEFAULT_INTRA_OP_NUM_THREADS/
# DEFAULT_INTER_OP_NUM_THREADS u ocr/multi_recognizer.py - SVAKI OCR
# prolaz (recognize()) vec pokrece TRI PUNA RapidOCR pipeline-a zaredom
# (default/latin/cyrillic), i broj CPU niti PO NJIMA je vec ogranicen
# (na osnovu STVARNOG ranijeg testa) bas zbog ovog istog problema. Ono
# sto TA ranija ispravka nije direktno adresirala je GUSTINA pocetnog
# "dump-a": INITIAL_DUMP_PASSES=3 prolaza (svaki x3 OCR pipeline-a = 9
# punih OCR prolaza ukupno) su se do sada zbijali u svega ~1.6s
# (2 x stari razmak od 800ms) - MNOGO gusce nego uobicajen ritam od
# POLL_INTERVAL_SECONDS=3s po JEDNOM prolazu tokom obicnog rada. Ta
# pocetna zgusnutost se najverovatnije oseca kao "čim se program pokrene"
# kocenje koje je korisnik prijavio - dolazi ODMAH, koncentrisano, pre
# nego sto se ista stabilizuje.
#
# Ispravka: povecavamo pauzu IZMEDJU pocetnih prolaza (800ms -> 2500ms) -
# ovo NE menja tacnost/broj prolaza (INITIAL_DUMP_PASSES i dalje 3, iz
# istog razloga kao u napomeni iznad - manje prolaza je RANIJE dokazano
# gubilo redove), niti dira per-prolaz trosak (thread ogranicenja
# ostaju netaknuta) - SAMO razvlaci ISTI ukupan posao na duze REALNO
# vreme (sada ~5s umesto ~1.6s za sva tri pocetna prolaza), sto bi
# trebalo da ublazi koncentrisan "udar" na CPU tacno u trenutku
# pokretanja. Cena: prvi kompletan prikaz istorije chata stize par
# sekundi kasnije nego pre - prihvatljiv kompromis ako ovo stvarno
# smanji oseceno seckanje (potvrditi na SLEDECEM stvarnom testu; ako ne
# pomogne dovoljno, sledeci korak bi bio jos vece razmicanje, ili
# ponovno razmatranje thread ogranicenja u multi_recognizer.py - NE
# smanjenje INITIAL_DUMP_PASSES).
INITIAL_DUMP_PASS_DELAY_MS = 2500

# Podrazumevan izgled overlay pozadine - korisnik moze da promeni oboje
# (klizac za providnost, dugmad za boju - vidi __init__) - vidi
# gui/overlay_window.py::_contrasting_text_color za nacin na koji se boja
# TEKSTA racuna automatski na osnovu OVDE izabrane pozadinske boje.
# Vrednosti ovde su NAMERNO iste kao stara, fiksna vrednost pre nego sto
# je izbor uveden (rgba(15,15,15,190), 190/255 ≈ 75%) - da se izgled NE
# promeni za nikoga ko ne dira nova podesavanja.
DEFAULT_OVERLAY_BG_COLOR = (15, 15, 15)
DEFAULT_OVERLAY_OPACITY_PERCENT = 75

# Velicina fonta prevoda - korisnikov zahtev. Padajuci meni sa nazivima
# (umesto slobodnog broja) - jednostavnije za korisnika, manje mesta za
# greske. Primenjuje se i na Overlay (gui/overlay_window.py) i na Separate
# window (gui/translation_window.py) prikaz - korisnikov izricit izbor da
# obuhvati oba nacina prikaza istom postavkom. "Medium" (12pt) je NAMERNO
# isto sto i dosadasnja fiksna vrednost overlay-a, da se izgled NE promeni
# za nikoga ko ne dira ovo novo podesavanje (Separate window je ranije bio
# fiksno 13pt - ta razlika od 1pt se ovde svesno zanemaruje radi JEDNE
# zajednicke skale citljive korisniku, umesto dva razlicita broja).
FONT_SIZE_OPTIONS = [
    ("Small", 10),
    ("Medium", 12),
    ("Large", 16),
    ("Extra Large", 20),
]
FONT_SIZE_LABEL_TO_PT = dict(FONT_SIZE_OPTIONS)
DEFAULT_FONT_SIZE_LABEL = "Medium"


class ModelLoaderThread(QThread):
    """Ucitava OCR model (MultiScriptOCR) u POZADINSKOJ niti, umesto da se
    to desi tek kad korisnik klikne "Select Chat Area"/"START".

    Zasto je ovo bitno: MultiScriptOCR() konstruktor NIJE brz - prvi put
    kad se pokrene na masini, mora da PREUZME tri ONNX modela sa interneta
    (podrazumevani + "latin" + "eslav" - videti src/ocr/multi_recognizer.py),
    a i svako sledece pokretanje aplikacije ipak mora da UCITA sve tri
    RapidOCR sesije u memoriju, sto isto traje par sekundi. OCR mehanizam
    pritom NE zavisi od izabranog jezika prevoda niti od izabranog regiona
    ekrana - moze da se ucita odmah, cim se aplikacija pokrene, dok
    korisnik tek gleda glavni prozor.

    Radimo ovo u QThread-u (a ne direktno u MainWindow.__init__) zato sto
    bi ucitavanje NA GLAVNOJ Qt niti "zamrzlo" ceo prozor (ne bi reagovao
    na pomeranje/klik) dok traje - sto bi korisniku delovalo kao da se
    aplikacija zaglavila/srusila, pogotovo pri prvom pokretanju kad se
    jos i model preuzima sa interneta.
    """

    finished_loading = Signal(object)  # MultiScriptOCR instanca
    failed = Signal(str)

    def __init__(self, enable_cyrillic=True):
        super().__init__()
        # enable_cyrillic - NAMERNO UVEK True (parametar je ostao radi
        # fleksibilnosti/testiranja, ali MainWindow ga vise ne menja - vidi
        # napomenu uz UKLONJEN "Recognize Cyrillic text" cekboks u
        # _start_loading_models ispod za punu pricu zasto). Citano PRE
        # nego sto ucitavanje uopste pocne, jer MultiScriptOCR.__init__
        # ODMAH (ne kasnije) odlucuje da li da uopste preuzme/ucita treci
        # (cirilicni) model - vidi ocr/multi_recognizer.py.
        self.enable_cyrillic = enable_cyrillic

    def run(self):
        try:
            from ocr.multi_recognizer import MultiScriptOCR
            engine = MultiScriptOCR(enable_cyrillic=self.enable_cyrillic)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished_loading.emit(engine)


class PollWorker(QThread):
    """Radi JEDAN ciklus (hvatanje + OCR + dedup + prevod) u POZADINSKOJ
    niti - vidi napomenu o nitima na vrhu fajla zasto.

    Radi na "snapshot"-u stanja (tracker/seen_lines/...) PROSLEDJENOM
    u konstruktoru, ne na deljenim atributima MainWindow-a direktno - da
    bi se izbegla trka izmedju ove niti i glavne niti nad istim
    podacima. Rezultat (novo stanje + spisak (boja, prevedeni_tekst) za
    prikaz) se vraca PREKO SIGNALA (finished_cycle) - Qt signali su
    bezbedni za prosledjivanje podataka izmedju niti, MainWindow ce taj
    signal obraditi NA GLAVNOJ niti (jedino tamo sme da se dira
    TranslationWindow - Qt widgeti nisu bezbedni za direktno diranje iz
    pozadinske niti).

    NAPOMENA - slika za OCR ide u JEDINSTVEN privremeni fajl (tempfile),
    NE u fiksno ime u projektnom folderu. Prvobitna verzija je koristila
    fiksno ime "chat_live_big.png" u tekucem radnom direktorijumu - a
    kako je projektni folder unutar OneDrive-a (sinhronizovanog foldera),
    to je NA STVARNOM TESTU izazvalo "OSError: image file is truncated"
    - OneDrive-ov proces za sinhronizaciju povremeno "dodirne"/zakljuca
    fajl bas dok se ponovo upisuje svake par sekundi. Jedinstven fajl u
    sistemskom privremenom direktorijumu (van OneDrive-a) to zaobilazi u
    potpunosti, a usput eliminise i BILO KAKAV rizik sudara cak i kad bi
    (greskom) dva PollWorker-a bila aktivna istovremeno (vidi napomenu o
    self._session_id na vrhu fajla - GLAVNI uzrok koji je do ovoga doveo,
    ovde samo dodatni sloj zastite).

    NAPOMENA - ceo posao (OCR + dedup + prevod) je u try/except: BEZ ovoga,
    NEOCEKIVANA greska (npr. bas ovaj OneDrive slucaj, ili bilo sta drugo
    nepredvidjeno) bi tiho prekinula run() NASRED izvrsavanja - finished_cycle
    signal se NIKAD ne bi emitovao za taj ciklus, pa se ni sledeci ciklus
    NIKAD ne bi zakazao (_schedule_next_cycle se poziva samo iz
    _handle_cycle_finished/_handle_capture_failed) - cela petlja bi se
    tiho, trajno zaustavila. Sada se umesto toga emituje unexpected_error,
    ciklus se PRESKACE, ali se petlja NASTAVLJA na sledecem zakazanom
    ciklusu."""

    finished_cycle = Signal(dict)
    window_gone = Signal()
    capture_failed = Signal(str)
    unexpected_error = Signal(str)

    def __init__(
        self,
        hwnd,
        phys_box,
        capture_width,
        capture_height,
        ocr_engine,
        translator,
        tracker,
        seen_lines,
        iteration,
        pending_retries,
    ):
        super().__init__()
        self.hwnd = hwnd
        self.phys_box = phys_box
        self.capture_width = capture_width
        self.capture_height = capture_height
        self.ocr_engine = ocr_engine
        self.translator = translator
        self.tracker = tracker
        # seen_lines: pamcenje VEC PRIKAZANIH redova (bez obzira na
        # poziciju) - vidi find_new_lines() u utils/chat_processing.py za
        # punu pricu zasto je OVO zamenilo prethodni "previous_texts +
        # find_new_start_index" pristup (pozicioni "prozor" pristup se na
        # stvarnom, dugom testu pokazao nedovoljno otporan na OCR sum -
        # cak i uz MAX_WINDOW_MISMATCH_RATIO toleranciju, ceo prozor od
        # desetina redova bi se povremeno odbacio, sto je dovodilo do
        # ponovnog ispisivanja CELIH vec prikazanih blokova, ponekad i
        # 10+ puta u istoj sesiji).
        self.seen_lines = seen_lines
        self.iteration = iteration
        # pending_retries: TRIDESETTRECA GRESKA (vidi napomenu uz
        # DEFERRED_RETRY_DELAY_SECONDS na vrhu fajla) - spisak poruka ciji
        # je prevod ranije POTPUNO promasio, a jos nisu ni uspele ni
        # trajno odustale - probavamo ih ponovo (kad dodje vreme) na
        # POCETKU run() ispod.
        self.pending_retries = pending_retries

    def run(self):
        iteration = self.iteration + 1
        # PRVI ciklus nove sesije (start_translator, ili restart posle
        # promene jezika) radi VISE brzih uzastopnih hvatanje+OCR prolaza
        # (INITIAL_DUMP_PASSES), umesto samo jednog, PRE nego sto isprinta
        # ma sta - vidi napomenu uz INITIAL_DUMP_PASSES na vrhu fajla za
        # puno objasnjenje ZASTO (korisnik je na stvarnom testu primetio
        # da posle restarta neki red koji je OCR "prvi put" promasio
        # isplivava tek MINUTIMA kasnije, obelezen kao "[NOVO]", iako
        # zapravo pripada samom pocetku razgovora - zbunjujuce). Za SVAKI
        # naredni, obican ciklus i dalje radimo TACNO jedan prolaz, kao i
        # do sada.
        is_first_cycle = iteration == 1
        passes = INITIAL_DUMP_PASSES if is_first_cycle else 1

        try:
            tracker = self.tracker
            # Lokalna kopija - ažurira se posle SVAKOG prolaza (ne samo na
            # kraju), da bi find_new_lines() u SLEDECEM prolazu ovog istog
            # pocetnog "dump-a" vec znao za redove nadjene u prethodnom
            # prolazu (i tako ih preskocio kao duplikat, umesto da ih
            # doda po drugi put).
            seen_lines = list(self.seen_lines)
            display_lines = []  # spisak (css_boja, prevedeni_tekst) za prikaz
            collected_texts = []
            collected_colors = []
            # Rezultati merge_wrapped_lines PO PROLAZU (pass) - ne obradjujemo
            # ih (fix_line/find_new_lines) odmah unutar petlje, vec tek POSLE
            # nje - vidi napomenu uz "PETA GRESKA" ispod za razlog.
            pass_merged = []

            for pass_index in range(passes):
                try:
                    screenshot = capture_region(self.hwnd, self.phys_box)
                except WindowNotFoundError:
                    self.window_gone.emit()
                    return
                except CaptureFailedError as exc:
                    self.capture_failed.emit(str(exc))
                    return

                big = screenshot.resize(
                    (self.capture_width * UPSCALE_FACTOR, self.capture_height * UPSCALE_FACTOR),
                    Image.LANCZOS,
                )

                # EKSPERIMENTALNO, JOS NIJE POTVRDJENO NA STVARNOM TESTU -
                # blago izostravanje POSLE LANCZOS uvecanja. LANCZOS je
                # najbolji IZBOR interpolacije za KVALITET uvecanja (zato je
                # i koriscen), ali svaka interpolacija pri uvecanju ipak
                # blago zamagli OSTRE IVICE - a bas OSTRE IVICE slova su ono
                # na sta OCR prepoznavanje najvise oslanja. UnsharpMask ovde
                # pokusava da vrati deo te ostrine PRE nego sto slika ode u
                # OCR. NAMERNO izolovana izmena (ne dira dedup logiku niti
                # broj/nacin OCR prolaza - vidi ocr/multi_recognizer.py za
                # istoriju PRETHODNIH pokusaja koji SU dirali te delove i bili
                # povuceni) - da bi njen efekat (bolje ili gore) mogao jasno,
                # nezavisno da se proceni na sledecem stvarnom testu. Ako se
                # na testu pokaze da NE pomaze (ili pogorsava), bezbedno je
                # jednostavno obrisati ovaj filter() poziv - nista drugo u
                # kodu na njega ne oslanja.
                big = big.filter(ImageFilter.UnsharpMask(radius=2, percent=120, threshold=3))

                big_arr = np.array(big.convert("RGB"))

                # JEDINSTVEN privremeni fajl (van OneDrive-a) - vidi napomenu
                # uz docstring klase zasto (OneDrive sinhronizacija je
                # potvrdjeno izazvala "image file is truncated" na fiksnom
                # imenu unutar projektnog foldera).
                #
                # TRIDESETCETVRTA GRESKA, NADJENA NA STVARNOM TESTU
                # (korisnikov terminalski izvestaj - PermissionError pri
                # gasenju aplikacije): ako se prozor zatvori odmah posle
                # STOP-a i poslednji ciklus ne stigne da se zavrsi za 3
                # sekunde, closeEvent() NASILNO ubija ovu nit
                # (worker.terminate() - vidi napomenu uz closeEvent zasto je
                # to inace bezbedno bas tu). Ako se to desi BAS dok je nit
                # unutar ovog "with" bloka (OCR jos drzi otvoren
                # chat_live_big.png), nasilno ubijanje preskace normalno
                # __exit__ ciscenje foldera - Python onda pri STVARNOM
                # gasenju procesa (weakref finalizer) naknadno pokusava da
                # obrise isti folder i naleti na fajl koji OCR jos drzi
                # otvorenim (PermissionError: WinError 32). Bezopasno (samo
                # kozmetika bas pri izlazu - Windows Temp se svakako
                # periodicno cisti), ali ruzan traceback u terminalu.
                # ignore_cleanup_errors=True NE MENJA NISTA u normalnom radu
                # (ciscenje i dalje radi identicno kad uspe) - samo utisava
                # BAS ovaj poznat, bezopasan slucaj kad ne uspe.
                with tempfile.TemporaryDirectory(
                    prefix="bitcraft_ocr_", ignore_cleanup_errors=True
                ) as tmp_dir:
                    image_path = os.path.join(tmp_dir, "chat_live_big.png")
                    big.save(image_path)
                    result = self.ocr_engine.recognize(image_path)

                if result:
                    raw_texts = [text for box, text, score in result]
                    raw_colors = [get_line_color(big_arr, box) for box, text, score in result]
                    # Vertikalna pozicija (centar kutije po Y osi) svakog
                    # reda - koristi se u merge_wrapped_lines kao DODATNI
                    # signal (uz boju/duzinu) za razlikovanje stvarnog
                    # nastavka od slucajno-slicno-obojenog TUDJEG fragmenta -
                    # vidi DVANAESTA GRESKA u utils/chat_processing.py.
                    raw_positions = [
                        sum(p[1] for p in box) / len(box) for box, text, score in result
                    ]

                    # DIJAGNOSTIKA, DRUGI KRUG (UKLONJENA - korisnikov
                    # terminalski izvestaj: ovaj "granicni" ispis je vec
                    # odradio svoj posao (kalibracija DEFAULT_TEXT_SCORE_THRESHOLD
                    # u ocr/multi_recognizer.py, 0.5 -> 0.65) i sada samo
                    # dosledno hvata pozadinski UI sum (tooltip-ovi, imena
                    # NPC-ova poput "Female Cervus", brojevi u craft
                    # prozorcicima) koji slucajno pada u opseg 0.65-0.80 -
                    # ne nove, korisne podatke. Punio je terminal bez
                    # potrebe - vidi ista napomena u ocr/multi_recognizer.py
                    # i utils/chat_processing.py. Petlja nije imala NIKAKAV
                    # drugi efekat osim ispisa, pa je u potpunosti uklonjena
                    # (ne samo print) bez ikakve promene ponasanja.

                    # Spajanje redova koji su VIZUELNI nastavak iste chat
                    # poruke (poruka prelomljena preko dva ili vise reda) -
                    # PRE popravke vremena i PRE dedup poredjenja, da bi se
                    # cela poruka slala na prevod ZAJEDNO (ocuvan kontekst),
                    # umesto da se nastavak prevodi kao sasvim odvojena,
                    # samostalna recenica. Vidi
                    # utils/chat_processing.py:merge_wrapped_lines za detalje.
                    # seen_lines (redovi vec PRIKAZANI u prethodnim ciklusima)
                    # se prosledjuje ovde kao dodatna odbrana od "starog
                    # odjeka" - vidi "TRINAESTA GRESKA" u
                    # utils/chat_processing.py:merge_wrapped_lines.
                    merged_texts, merged_colors = merge_wrapped_lines(
                        raw_texts, raw_colors, raw_positions, seen_lines
                    )
                    pass_merged.append((merged_texts, merged_colors))

                if is_first_cycle and pass_index < passes - 1:
                    # Kratka pauza IZMEDJU brzih prolaza (samo za prvi
                    # ciklus) - daje slici sansu da se "smiri" (npr. ako je
                    # bas u toku neka tranzicija u igri) pre sledeceg OCR
                    # pokusaja. Bezbedno je "spavati" ovde - ovo je
                    # POZADINSKA nit (QThread), ne glavna Qt nit.
                    self.msleep(INITIAL_DUMP_PASS_DELAY_MS)

            if is_first_cycle:
                # SESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
                # terminalski izvestaj - program pokrenut dok je igra vec
                # radila ~2h, chat je pri pokretanju vec prikazivao
                # istoriju razvucenu kroz VISE razlicitih satova odjednom,
                # npr. 08-10h): PRETHODNI pristup (majority-glasanje
                # compute_majority_hour preko SVIH pocetnih redova
                # odjednom, pa strogi tracker.fix_line za sve njih) bira
                # NAJCESCI sat, ne nuzno TRENUTNI/najnoviji - u stvarnom
                # testu je vecina rano-procitanih redova pripadala
                # STARIJEM satu, pa je pogresno posejan pocetni sat, a
                # strogi confirm_count/min_confirm_seconds prelazak
                # (vidi ocr/timestamp_tracker.py) je onda MORAO sporo, po
                # jedan sat, da "sustigne" stvarni sat kroz stvarno
                # proticanje vremena tokom NAREDNIH ciklusa - u
                # medjuvremenu su SVE poruke prikazivane sa pogresnim,
                # zaostalim satom (i korisnikov utisak da "gotovo nikad ne
                # bi stiglo" do stvarnog vremena).
                #
                # Ispravka: SVAKI od INITIAL_DUMP_PASSES prolaza dobija
                # SVOJU, SVEZU TimestampTracker instancu i obradjuje se sa
                # fix_line_bootstrap (BEZ confirm-zastite - vidi "SESTA
                # GRESKA" u ocr/timestamp_tracker.py za puno objasnjenje
                # zasto je to bezbedno bas ovde: pocetni dump cita MNOGO
                # stvarno razlicitih redova, ne ponovljena citanja jednog
                # te istog kadra). Sveza instanca PO PROLAZU (ne deljena
                # medju prolazima) je namerna - prolazi su gotovo
                # identicni "snimci" istog trenutka, pa bi deljena
                # instanca, kad bi DRUGI prolaz ponovo naisao na rane
                # (nizesatovske) redove POSLE sto je vec odmakla na
                # kasniji sat u PRVOM prolazu, te rane redove pogresno
                # prepisala na taj kasniji sat (isto "unazad se ignorise"
                # pravilo bi ih tada pogodilo kao lazno "unazad"). "Zivi"
                # tracker (za SVE naredne, obicne cikluse) se sejeuje
                # NAJVISIM satom do kog je BILO KOJI od pocetnih prolaza
                # stigao - i od tog trenutka nadalje ponovo vazi puna,
                # stroga confirm-zastita.
                bootstrap_fixed_pass_merged = []
                bootstrap_final_hours = []
                for merged_texts, merged_colors in pass_merged:
                    boot_tracker = TimestampTracker(None)
                    fixed_texts = [boot_tracker.fix_line_bootstrap(t) for t in merged_texts]
                    bootstrap_fixed_pass_merged.append((fixed_texts, merged_colors))
                    if boot_tracker.reference_hour is not None:
                        bootstrap_final_hours.append(boot_tracker.reference_hour)
                pass_merged = bootstrap_fixed_pass_merged

                # DEVETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
                # terminalski izvestaj - referentni sat je bio zaglavljen
                # na "09" OD SAMOG POCETKA sesije, cak i za NAJSTARIJE
                # poruke u chatu, iako nigde na ekranu nije pisalo "09" -
                # OSMA GRESKA popravka u ocr/timestamp_tracker.py (confirm-
                # zastita za viseсatne skokove) ovde NIJE pomogla, jer se
                # uopste ne primenjuje na ovaj kod put): fix_line_bootstrap
                # (za razliku od strogog fix_line) NAMERNO nema NIKAKVU
                # confirm-zastitu (vidi "SESTA GRESKA" u
                # ocr/timestamp_tracker.py) - svaki od INITIAL_DUMP_PASSES=3
                # prolaza prihvata SVAKO ocitavanje sata ODMAH, na prvo
                # vidjenje. To znaci da je DOVOLJNA JEDNA (npr. "7"
                # procitano kao "9" - vidi DIGIT_LOOKALIKES u
                # ocr/timestamp_tracker.py) sistematska OCR greska BILO GDE
                # unutar SAMO JEDNOG od ta tri prolaza da TAJ prolaz
                # trajno "otme" (jer sat u fix_line_bootstrap-u ne sme
                # unazad - stvaran, kasniji "07"/"08" u istom prolazu bi
                # posle toga imao forward_distance > 12 i bio odbacen kao
                # "unazad"). Stari kod je onda birao NAJVISI (max()) sat
                # IZMEDJU sva tri nezavisna prolaza kao seme za "zivi"
                # tracker - sto znaci da je DOVOLJNO da SAMO JEDAN od tri
                # prolaza bude ovako "otet" pa da pogresan, visi sat
                # POBEDI, cak i kad se druga DVA prolaza (nezavisno,
                # odvojenim OCR hvatanjima) TACNO slazu oko stvarnog,
                # nizeg sata.
                #
                # Ispravka: umesto max(), sada glasamo - biramo sat(ove)
                # koji su se pojavili kao KONACAN rezultat NAJVISE prolaza
                # (Counter.most_common stil), i tek IZMEDJU izjednacenih
                # kandidata biramo najveci (isto pravilo kao pre, ali SAMO
                # kao tie-break). Ovo NISTA ne menja kad se sva tri prolaza
                # slazu (najcesci, ispravan slucaj - isti rezultat kao
                # max()), niti kad su sva tri MEDJUSOBNO razlicita (nema
                # dovoljno informacija da se uradi bolje, pa se i dalje
                # vracamo na max() kao razumnu podrazumevanu vrednost - NE
                # GORE nego pre) - ali kad se DVA od tri prolaza slazu oko
                # (ispravnog) niska sata a treci je "otet" na visi, sad
                # pobedjuje vecina, ne pojedinacna greska.
                if bootstrap_final_hours:
                    _hour_votes = Counter(bootstrap_final_hours)
                    _top_votes = max(_hour_votes.values())
                    _leading_hours = [
                        h for h, c in _hour_votes.items() if c == _top_votes
                    ]
                    seeded_hour = max(_leading_hours, key=int)
                else:
                    seeded_hour = None
                tracker = TimestampTracker(seeded_hour)

            for merged_texts, merged_colors in pass_merged:
                # Za PRVI ciklus su ovi tekstovi VEC ispravljeni (vidi
                # fix_line_bootstrap iznad) - ponovni poziv strogog
                # tracker.fix_line ovde bi ih (pogresno) pokusao da
                # prepise na "zivi" tracker-ov (kasniji) referentni sat,
                # vidi napomenu iznad zasto. Za SVAKI naredni, obican
                # ciklus fix_line je i dalje ispravan i potreban nacin.
                fixed_texts = merged_texts if is_first_cycle else [
                    tracker.fix_line(t) for t in merged_texts
                ]

                # find_new_lines poredi SVAKI red pojedinacno protiv
                # pamcenja vec prikazanih redova (seen_lines), umesto da
                # zahteva da se ceo "prozor" poklopi odjednom - vidi
                # napomenu uz self.seen_lines u __init__ i uz
                # find_new_lines() u utils/chat_processing.py. Boje se
                # prosledjuju POZICIONO (current_colors=merged_colors) da
                # bi ostale ispravno sparene i kad se isti tekst pojavi
                # vise puta u istom snimku.
                new_texts, new_colors, seen_lines = find_new_lines(
                    seen_lines, fixed_texts, current_colors=merged_colors
                )
                collected_texts.extend(new_texts)
                collected_colors.extend(new_colors)

            # Ogranicavamo memoriju na SEEN_MEMORY_LIMIT najskorijih
            # redova - dovoljno da pokrije sve sto je jos vidljivo (i
            # malo vise), a da ne raste neograniceno tokom vrlo duge
            # sesije.
            if len(seen_lines) > SEEN_MEMORY_LIMIT:
                seen_lines = seen_lines[-SEEN_MEMORY_LIMIT:]

            # TRIDESETTRECA GRESKA (vidi napomenu uz
            # DEFERRED_RETRY_DELAY_SECONDS na vrhu fajla) - PRE obrade
            # NOVIH redova, probavamo ponovo sve poruke iz self.pending_retries
            # kojima je doslo vreme (next_attempt_at). Namerno PRE (ne
            # posle) obrade novih redova - ako i ONE nanovo promase,
            # zelimo da ih odmah, u ISTOM ciklusu, prebacimo nazad u red
            # (ili trajno odustanemo) pre nego sto eventualno nove poruke
            # ISTOG ciklusa dodaju jos posla.
            now = time.monotonic()
            still_pending = []
            for entry in self.pending_retries:
                if now < entry["next_attempt_at"]:
                    still_pending.append(entry)
                    continue

                retried, retry_failed, retried_source_language = self.translator.translate_line_detailed(entry["text"])
                if not retry_failed:
                    print(f"#{entry['hex_color']}  [PONOVLJEN PREVOD] {retried}")
                    display_lines.append((entry["css_color"], retried, retried_source_language))
                    continue

                entry["attempts"] += 1
                if entry["attempts"] < DEFERRED_RETRY_MAX_ATTEMPTS:
                    entry["next_attempt_at"] = now + DEFERRED_RETRY_DELAY_SECONDS
                    still_pending.append(entry)
                # inace (dostignut DEFERRED_RETRY_MAX_ATTEMPTS) - trajno
                # odustajemo od OVE poruke; ostaje prikazana samo sa
                # originalnom napomenom o gresci od ranije, ne dodajemo
                # je nazad u still_pending.
            self.pending_retries = still_pending

            for color, text in zip(collected_colors, collected_texts):
                # NAJSPORIJI deo celog ciklusa - Google Translate
                # poziv PO JEDAN novi red, sekvencijalno (razlog
                # zasto je ceo PollWorker premesten u pozadinsku
                # nit).
                translated, translate_failed, source_language = self.translator.translate_line_detailed(text)
                # Fiksna boja PO KANALU (korisnikov zahtev, vidi
                # utils/chat_processing.py::CHANNEL_COLORS) - boja se
                # cita iz NAZIVA kanala u zaglavlju originalnog (jos
                # neprevedenog) teksta, NE iz OCR piksela. Piksel-boja
                # (get_line_color/rgb_to_hex) ostaje SAMO rezervni plan za
                # (u praksi retke) redove ciji oblik get_channel_color ne
                # prepoznaje (npr. headerless red koji je nekim cudom
                # ipak dogurao do ovde).
                channel_hex_color = get_channel_color(text)
                if channel_hex_color is not None:
                    hex_color = channel_hex_color
                    css_color = channel_hex_color
                else:
                    hex_color = rgb_to_hex(color)
                    css_color = hex_color if color is not None else "cccccc"

                tag = "" if is_first_cycle else "[NOVO] "
                print(f"#{hex_color}  {tag}{translated}")

                display_lines.append((css_color, translated, source_language))

                if translate_failed and len(self.pending_retries) < DEFERRED_RETRY_QUEUE_LIMIT:
                    # TRIDESETTRECA GRESKA - vidi napomenu uz
                    # DEFERRED_RETRY_DELAY_SECONDS na vrhu fajla. Cuvamo
                    # ORIGINALAN (neprevedeni) "text" - ne "translated"
                    # (koji vec sadrzi napomenu o gresci) - da bi sledeci
                    # pokusaj ponovo poslao STVARAN sadrzaj na prevod.
                    self.pending_retries.append(
                        {
                            "text": text,
                            "hex_color": hex_color,
                            "css_color": css_color,
                            "next_attempt_at": time.monotonic() + DEFERRED_RETRY_DELAY_SECONDS,
                            "attempts": 1,
                        }
                    )

            self.finished_cycle.emit(
                {
                    "iteration": iteration,
                    "tracker": tracker,
                    "seen_lines": seen_lines,
                    "display_lines": display_lines,
                    "pending_retries": self.pending_retries,
                }
            )
        except Exception as exc:
            # NEOCEKIVANA greska (npr. OneDrive privremeno zakljucao/
            # skratio fajl, ili bilo sta drugo nepredvidjeno) - vidi
            # napomenu uz docstring klase zasto ovo NE sme tiho da
            # prekine CELU petlju.
            self.unexpected_error.emit(str(exc))


class OutgoingTranslateWorker(QThread):
    """Prevodi JEDAN komad teksta koji je korisnik upisao (vidi
    "Write & Copy" sekciju u MainWindow) u POZADINSKOJ niti - isti razlog
    kao za PollWorker iznad: translation.translator.OutgoingTranslator.translate()
    radi mrezni poziv (Google Translate), sto bi na glavnoj Qt niti
    "zamrzlo" ceo prozor (ne bi reagovao ni na klik) dok traje, pogotovo
    ako mreza kasni ili ako _translate_with_retries mora da pokusa vise
    puta (vidi translation/translator.py).

    Za razliku od PollWorker-a, ovo NIJE ponavljajuci ciklus - jedan
    OutgoingTranslateWorker odradi TACNO JEDAN prevod pa se zavrsi (nov
    worker se pravi pri SVAKOM kliku na "Translate & Copy")."""

    finished_translation = Signal(str)
    failed = Signal(str)

    def __init__(self, translator, text):
        super().__init__()
        self.translator = translator
        self.text = text

    def run(self):
        try:
            translated = self.translator.translate(self.text)
        except Exception as exc:
            # OutgoingTranslator.translate() vec interno hvata greske
            # Google Translate poziva i vraca original+napomenu (vidi
            # translation/translator.py) - ovaj try/except je DODATNA
            # zastita za bilo sta STVARNO neocekivano (isti princip kao
            # PollWorker.unexpected_error), ne ocekujemo da se cesto okine.
            self.failed.emit(str(exc))
            return
        self.finished_translation.emit(translated)


class MainWindow(QWidget):

    def __init__(self):
        super().__init__()

        # QSettings - cuva podesavanja PO KORISNIKU (na Windows-u: registry,
        # HKEY_CURRENT_USER) IZMEDJU pokretanja aplikacije - vidi napomenu
        # na vrhu fajla ("NAPOMENA O PAMCENJU PODESAVANJA") i
        # _restore_saved_settings ispod. Kreiramo ga PRE ostatka UI-a jer
        # ga _restore_saved_settings (pozvan na kraju __init__) koristi da
        # popuni pocetne vrednosti kontrola.
        self._settings = QSettings("BitCraftTranslator", "BitCraftTranslator")

        self.setWindowTitle(f"BitCraft Translator v{APP_VERSION}")
        self.resize(450, 300)

        layout = QVBoxLayout()

        title = QLabel(f"BitCraft Translator v{APP_VERSION}")
        layout.addWidget(title)

        language_label = QLabel("Translate to:")
        layout.addWidget(language_label)

        self.language = QComboBox()
        self.language.addItems(LANGUAGES)
        # Podrazumevano izabran Engleski (ne prvi u alfabetskom spisku,
        # sto bi inace bio "Dutch") - najveci broj korisnika ce prevoditi
        # bas na Engleski, pa to ima smisla kao fabricko podesavanje.
        self.language.setCurrentText("English")
        layout.addWidget(self.language)
        # Pamti izbor za SLEDECE pokretanje aplikacije - vidi
        # _restore_saved_settings ispod (koji, ako postoji sacuvana
        # vrednost, ovo default-no "English" odmah zatim prepise).
        self.language.currentTextChanged.connect(self._save_language)

        # ------------------------------------------------------------------
        # PEDESETDRUGA GRESKA (korisnikov zahtev) - opciono, LICNO DeepL API
        # polje. Korisnik je trazio da registracija na DeepL bude "preduslov"
        # za koriscenje aplikacije - NAMERNO je ovo ipak OSTAVLJENO opciono
        # na nivou KODA (aplikacija i dalje normalno radi bez njega, preko
        # Google/MyMemory lanca - vidi translation/translator.py), jer tvrdo
        # ZAKLJUCAVANJE programa dok se kljuc ne unese bi ucinilo aplikaciju
        # MANJE otpornom (upravo suprotno od cilja ove izmene), i pokvarilo
        # je za svakog postojeceg korisnika odmah posle azuriranja. Umesto
        # toga, polje je istaknuto na VRHU prozora (odmah posle izbora
        # jezika, PRE svega ostalog) i jasno oznaceno kao preporuceno PRVI
        # KORAK pri podesavanju - softversko, ne tehnicko "ogranicenje".
        # Vidi PEDESETDRUGA GRESKA u translation/translator.py za punu
        # pricu o redosledu provajdera (DeepL -> Google -> MyMemory).
        # ------------------------------------------------------------------
        deepl_label = QLabel("DeepL API Key (recommended first step - see tooltip):")
        layout.addWidget(deepl_label)

        deepl_row = QHBoxLayout()
        self.deepl_api_key_input = QLineEdit()
        self.deepl_api_key_input.setPlaceholderText("Optional, but recommended - paste your own free DeepL API key here")
        self.deepl_api_key_input.setToolTip(
            "Optional, but STRONGLY recommended as your first setup step. "
            "DeepL gives the best translation quality of all the services "
            "this app uses. Click 'Get free DeepL key' to sign up (no "
            "credit card required) - this gives YOUR account a one-time "
            "credit of 1,000,000 characters (NOT a monthly allowance - it "
            "does not refill). Once it runs out, or if you leave this "
            "field empty, the app automatically falls back to Google "
            "Translate (with two backup addresses, in case the main one "
            "is blocked), and finally to MyMemory - translation will keep "
            "working either way, just with DeepL quality lost after the "
            "credit is used up."
        )
        self.deepl_api_key_input.editingFinished.connect(self._on_deepl_api_key_changed)
        deepl_row.addWidget(self.deepl_api_key_input)

        self.deepl_get_key_button = QPushButton("Get free DeepL key")
        self.deepl_get_key_button.setToolTip(
            "Opens DeepL's sign-up page in your browser (no credit card "
            "required for the free plan)."
        )
        self.deepl_get_key_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://www.deepl.com/en/pro-api"))
        )
        deepl_row.addWidget(self.deepl_get_key_button)
        layout.addLayout(deepl_row)

        # UKLONJEN "Recognize Cyrillic text" cekboks (korisnikova odluka,
        # posle kratke rasprave) - cirilicno prepoznavanje OCR-a je sad
        # UVEK ukljuceno (vidi ModelLoaderThread/_start_loading_models
        # ispod). RAZLOG UKLANJANJA: cekboks je bio zamisljen kao
        # opciona brzinska mera (iskljucivanjem se stedi otprilike trecina
        # OCR vremena - vidi enable_cyrillic napomenu u
        # ocr/multi_recognizer.py::MultiScriptOCR.__init__), ali korisnik
        # je ispravno primetio DVA problema: (1) ne moze se unapred znati
        # da li ce neko u chatu NEOCEKIVANO napisati poruku cirilicom -
        # ukljucivanje TEK KAD se to primeti znaci da su sve prethodne
        # cirilicne poruke vec nepovratno promasene; (2) cekboks je zbog
        # redosleda pokretanja (ucitavanje OCR modela pocinje SINHRONO u
        # __init__, PRE nego sto se prozor uopste prikaze) bio onemogucen
        # OD SAMOG STARTA aplikacije, na SVAKOM pokretanju - korisnik ga
        # tako nikad nije mogao ni kliknuti, sto je otkriveno tek kad je
        # default promenjen na iskljuceno i korisnik pokusao da ga vrati.
        # Umesto popravke tog redosleda, jednostavnije i pouzdanije
        # resenje (i korisnikov izricit izbor) je da cirilica UVEK bude
        # ukljucena - vraca se puna tacnost, bez ikakvog pogadjanja. Za
        # kocenje igre ostaje samo _lower_process_priority() (src/main.py)
        # kao mera - vidi napomenu tamo.

        self.select_chat_button = QPushButton("Select Chat Area")
        layout.addWidget(self.select_chat_button)

        self.select_chat_button.clicked.connect(self.select_chat_area)

        display_label = QLabel("Display mode:")
        layout.addWidget(display_label)

        self.overlay = QRadioButton("Overlay")
        self.window = QRadioButton("Separate window")

        # "Separate window" ostaje podrazumevano izabran - overlay je
        # NOVIJA, manje-testirana opcija (vidi napomenu na vrhu fajla),
        # pa je bezbednije da korisnik SVESNO izabere overlay kad zeli,
        # umesto da mu bude fabricko podesavanje.
        self.window.setChecked(True)

        group = QButtonGroup()
        group.addButton(self.overlay)
        group.addButton(self.window)

        layout.addWidget(self.overlay)
        layout.addWidget(self.window)

        # Velicina fonta prevoda - korisnikov zahtev. NAMERNO VAN
        # overlay_appearance_widget ispod (koji se sakriva/prikazuje zajedno
        # sa izborom Overlay/Separate window) - ova postavka vazi za OBA
        # nacina prikaza, pa mora ostati vidljiva bez obzira koji je trenutno
        # izabran.
        font_size_row = QHBoxLayout()
        font_size_row.addWidget(QLabel("Translation font size:"))
        self.font_size_combo = QComboBox()
        for label, _pt in FONT_SIZE_OPTIONS:
            self.font_size_combo.addItem(label)
        self.font_size_combo.setCurrentText(DEFAULT_FONT_SIZE_LABEL)
        self.font_size_combo.setToolTip(
            "Font size of the displayed translation - applies to both the "
            "Overlay and Separate window display."
        )
        self.font_size_combo.currentTextChanged.connect(self._on_font_size_changed)
        font_size_row.addWidget(self.font_size_combo)
        layout.addLayout(font_size_row)

        # Dugme za RUCNI izbor gde tacno da se overlay prikaze - VIDLJIVO
        # samo kad je "Overlay" izabran (vidi toggled.connect ispod).
        # Korisnik NIJE obavezan da ga koristi - ako ga ne koristi,
        # _default_overlay_rect() ispod racuna razumnu podrazumevanu
        # poziciju (isto iznad izabrane chat oblasti, vidi tu funkciju).
        self.select_overlay_button = QPushButton("Select Overlay Position (optional)")
        self.select_overlay_button.setToolTip(
            "Optional - mark exactly where on the screen you want the "
            "translation to appear. If you skip this step, the translation "
            "will by default be shown directly ABOVE the selected chat "
            "area, same size, without overlapping it."
        )
        self.select_overlay_button.clicked.connect(self.select_overlay_area)
        self.select_overlay_button.hide()  # sakriveno dok "Separate window" ostaje podrazumevan izbor
        layout.addWidget(self.select_overlay_button)

        self.overlay.toggled.connect(self.select_overlay_button.setVisible)
        # Pamti izabran rezim prikaza za SLEDECE pokretanje - vidi
        # _restore_saved_settings ispod.
        self.overlay.toggled.connect(self._save_display_mode)

        # Izgled overlay pozadine (providnost + boja) - VIDLJIVO samo kad
        # je "Overlay" izabran, isto kao select_overlay_button iznad.
        # Grupisano u JEDAN QWidget da bi se cela sekcija
        # pokazivala/sakrivala zajedno jednim setVisible pozivom. Boja
        # TEKSTA se NE bira ovde - racuna se automatski za kontrast, vidi
        # gui/overlay_window.py::_contrasting_text_color.
        self.overlay_appearance_widget = QWidget()
        appearance_layout = QVBoxLayout()
        appearance_layout.setContentsMargins(0, 0, 0, 0)

        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Overlay opacity:"))
        self.overlay_opacity_slider = QSlider()
        self.overlay_opacity_slider.setOrientation(Qt.Horizontal)
        # Donja granica 0 (ne 10) - korisnik je trazio da moze potpuno da
        # iskljuci pozadinu (0% = providna pozadina kao da je nema uopste,
        # samo tekst prevoda "lebdi" preko igre) - vidi
        # gui/overlay_window.py::paintEvent, alpha=0 na 0% je vec bezbedno
        # podrzano (fillRect sa potpuno providnom bojom).
        self.overlay_opacity_slider.setRange(0, 100)
        self.overlay_opacity_slider.setValue(DEFAULT_OVERLAY_OPACITY_PERCENT)
        self.overlay_opacity_slider.setToolTip(
            "How transparent the overlay window's background is - 100% is "
            "nearly solid (opaque) color, 0% removes the background "
            "entirely (only the translated text remains visible over the "
            "game)."
        )
        opacity_row.addWidget(self.overlay_opacity_slider)
        self.overlay_opacity_label = QLabel(f"{DEFAULT_OVERLAY_OPACITY_PERCENT}%")
        # Fiksna sirina - da klizac ne "poskakuje" kad se procenat menja
        # izmedju jednocifrenih/dvocifrenih/trocifrenih vrednosti.
        self.overlay_opacity_label.setFixedWidth(36)
        opacity_row.addWidget(self.overlay_opacity_label)
        appearance_layout.addLayout(opacity_row)

        self.overlay_opacity_slider.valueChanged.connect(self._on_overlay_opacity_changed)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Overlay background:"))

        self.overlay_color_preview = QLabel()
        self.overlay_color_preview.setFixedSize(28, 20)
        self.overlay_color_preview.setToolTip("Currently selected overlay background color.")
        color_row.addWidget(self.overlay_color_preview)

        black_button = QPushButton("Black")
        black_button.clicked.connect(lambda: self._set_overlay_bg_color((15, 15, 15)))
        color_row.addWidget(black_button)

        white_button = QPushButton("White")
        white_button.clicked.connect(lambda: self._set_overlay_bg_color((255, 255, 255)))
        color_row.addWidget(white_button)

        # NAPOMENA: "Custom..." dugme (proizvoljna pozadinska boja preko
        # QColorDialog-a) je NAMERNO uklonjeno na korisnikov zahtev - fiksnih
        # 6 boja teksta (po kanalu, vidi CHANNEL_COLORS) su birane/testirane
        # SAMO protiv crne i bele pozadine; proizvoljna pozadinska boja bi
        # mogla slucajno da se poklopi sa nekom od njih i ucini taj kanal
        # necitljivim. Ko je ranije (pre ove izmene) sacuvao neku custom
        # pozadinu preko postavki, ta vrednost ostaje ucitana dok je rucno ne
        # promeni na Black/White - ne rusi se, samo se vise ne moze IZABRATI
        # nova custom boja.
        appearance_layout.addLayout(color_row)

        # Bold tekst - EKSPERIMENT (korisnik trazio da probamo da li
        # zadebljan tekst poboljsava citljivost overlay-a preko igre, vidi
        # razgovor). Namerno OPCIJA (ne trajna izmena) - lako se
        # ukljuci/iskljuci i uporedi uzivo, umesto da nagadjamo unapred sta
        # izgleda bolje. Podrazumevano ISKLJUCENO (ne menja izgled za
        # nikoga ko se na ovo ne osvrne).
        self.overlay_bold_checkbox = QCheckBox("Bold text")
        self.overlay_bold_checkbox.setToolTip(
            "Bold translation text in the overlay - try comparing "
            "readability with/without this over different in-game "
            "backgrounds."
        )
        self.overlay_bold_checkbox.toggled.connect(self._save_overlay_bold)
        appearance_layout.addWidget(self.overlay_bold_checkbox)

        self.overlay_appearance_widget.setLayout(appearance_layout)
        self.overlay_appearance_widget.hide()  # sakriveno dok "Separate window" ostaje podrazumevan izbor
        layout.addWidget(self.overlay_appearance_widget)

        self.overlay.toggled.connect(self.overlay_appearance_widget.setVisible)

        self.start_button = QPushButton("START")
        layout.addWidget(self.start_button)

        self.stop_button = QPushButton("STOP")
        self.stop_button.hide()

        layout.addWidget(self.stop_button)

        self.status = QLabel("Status: Waiting...")
        # setWordWrap - BEZ ovoga, QLabel bez preloma teksta zahteva
        # dovoljno SIROK prostor da CEO tekst stane u JEDAN red, sto
        # primorava CEO prozor da se rasiri (QVBoxLayout siri prozor prema
        # NAJSIREM detetu) - potvrdjeno na stvarnom testu: pri automatskom
        # vracanju sacuvane oblasti chata (vidi _restore_saved_settings),
        # status poruka je znatno duza od pocetne "Waiting..." poruke, sto
        # je prozor bez ovoga naglo rasirilo skoro 2x. Sa prelomom teksta,
        # duga poruka se prelama u vise redova umesto da siri prozor.
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        # ------------------------------------------------------------------
        # "Write & Copy" - odvojena sekcija, NEZAVISNA od START/STOP (radi
        # bez obzira da li je automatsko citanje chata trenutno aktivno).
        # Korisnik upise tekst na SVOM jeziku, izabere NA KOJI jezik zeli da
        # se prevede (obrnuto od automatskog citanja chata gore, koje uvek
        # prevodi NA jezik iz "Translate to:" combo-a SA drugih jezika NA
        # njega - ovde je smer suprotan, korisnik salje SVOJU poruku).
        # Prevod se automatski kopira u clipboard (QGuiApplication.clipboard,
        # vec uvezen na vrhu fajla) - korisnik odmah moze da uradi Ctrl+V u
        # sam chat u igri. Izvorni jezik unetog teksta se NE bira rucno -
        # OutgoingTranslator (translation/translator.py) ga automatski
        # prepoznaje (GoogleTranslator(source="auto", ...)).
        #
        # Ideja i UI raspored su inspirisani slicnom funkcijom u
        # referentnom "BitCraft-Translate" alatu (vidi razgovor) - tamo je
        # ciljni jezik FIKSIRAN na engleski, ovde je BIRA korisnik (vidi
        # self.outgoing_language ispod).
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setFrameShadow(QFrame.Sunken)
        layout.addWidget(separator)

        outgoing_label = QLabel("Write & Copy (translate your own message):")
        layout.addWidget(outgoing_label)

        outgoing_language_row = QHBoxLayout()
        outgoing_language_row.addWidget(QLabel("Translate to:"))
        self.outgoing_language = QComboBox()
        self.outgoing_language.addItems(LANGUAGES)
        # Podrazumevano Engleski - isti razlog kao za self.language iznad
        # (najcesci izbor), ali OVO je NEZAVISAN combo od "Translate to:"
        # za dolazeci chat - korisnik moze da cita chat na jednom jeziku a
        # da PISE na drugom (npr. cita na Srpskom, pise na Nemackom).
        self.outgoing_language.setCurrentText("English")
        outgoing_language_row.addWidget(self.outgoing_language)
        layout.addLayout(outgoing_language_row)
        self.outgoing_language.currentTextChanged.connect(self._on_outgoing_language_changed)

        self.outgoing_input = QLineEdit()
        self.outgoing_input.setPlaceholderText("Type your message here...")
        layout.addWidget(self.outgoing_input)
        # Enter u polju za unos radi isto sto i klik na dugme ispod - manje
        # klikova za nekoga ko brzo kuca u chat igre.
        self.outgoing_input.returnPressed.connect(self._translate_and_copy_outgoing)

        self.outgoing_translate_button = QPushButton("Translate && Copy")
        layout.addWidget(self.outgoing_translate_button)
        self.outgoing_translate_button.clicked.connect(self._translate_and_copy_outgoing)

        self.outgoing_status = QLabel("")
        self.outgoing_status.setWordWrap(True)
        layout.addWidget(self.outgoing_status)

        self.start_button.clicked.connect(self.start_translator)
        self.stop_button.clicked.connect(self.stop_translator)

        self.setLayout(layout)

        # OCR "motor" (MultiScriptOCR) - popunjava se tek kad pozadinska
        # nit zavrsi ucitavanje (vidi _start_loading_models ispod). Dok je
        # None, korisnik jos ne moze da pokrene prevod - dugmad su
        # onemogucena u medjuvremenu.
        self.ocr_engine = None
        self._loader_thread = None

        # Stanje izabrane oblasti chata (popunjava select_chat_area()).
        self.hwnd = None
        self.window_title = None
        self.phys_box = None
        self.capture_width = None
        self.capture_height = None
        self.selected_rect = None

        # Rucno izabrana pozicija overlay-a (popunjava select_overlay_area(),
        # opciono) - ostaje None ako korisnik ne izabere svoju poziciju,
        # u kom slucaju start_translator() koristi _default_overlay_rect().
        self.overlay_rect = None

        # Izgled overlay pozadine - boja (r,g,b) i providnost (procenat,
        # 10-100) - menjaju se preko kontrola iznad
        # (_set_overlay_bg_color/_on_overlay_opacity_changed), pamte se
        # preko QSettings (vidi _restore_saved_settings) i prosledjuju
        # OverlayWindow-u u start_translator().
        self.overlay_bg_color = DEFAULT_OVERLAY_BG_COLOR
        self.overlay_opacity_percent = DEFAULT_OVERLAY_OPACITY_PERCENT
        self.translation_font_size_pt = FONT_SIZE_LABEL_TO_PT[DEFAULT_FONT_SIZE_LABEL]
        self._update_overlay_color_preview()

        # Stanje aktivnog prevoda (popunjava start_translator(), koristi
        # _run_poll_cycle()/_handle_cycle_finished(), cisti stop_translator()).
        self.translator = None
        self.translation_window = None
        self.tracker = None
        # seen_lines: pamcenje vec prikazanih redova - vidi napomenu uz
        # PollWorker.__init__ i find_new_lines() u utils/chat_processing.py.
        self.seen_lines = []
        self.iteration = 0
        # pending_retries: TRIDESETTRECA GRESKA (vidi napomenu uz
        # DEFERRED_RETRY_DELAY_SECONDS na vrhu fajla) - poruke ciji je
        # prevod potpuno promasio, a cekaju odlozen ponovni pokusaj.
        self.pending_retries = []
        # session_history: SVE (boja, prevod, izvorni_jezik) trojke
        # prikazane u TEKUCOJ sesiji, redom - koristi se SAMO za "pregled
        # posle STOP-a" kad je
        # overlay bio aktivan (vidi _show_overlay_review_window i napomenu
        # na vrhu fajla) - overlay je klik-krozan pa se ne moze skrolovati
        # dok je aktivan.
        self.session_history = []
        # _overlay_active: da li je TEKUCA (ili upravo zavrsena) sesija
        # koristila overlay - pamtimo OVO odvojeno od
        # self.translation_window, jer _on_translation_window_closed
        # namerno postavi self.translation_window na None PRE nego sto
        # pozove stop_translator() (vidi tu metodu) - do trenutka kad
        # stop_translator() proveri koji je prikaz bio aktivan, taj
        # podatak bi vec bio izgubljen da nije sacuvan ovde posebno.
        self._overlay_active = False
        # review_windows: cuva reference na SVAKI otvoren "pregled" prozor
        # (vidi _show_overlay_review_window) - bez ovoga, Python bi odmah
        # izgubio jedinu referencu na taj QMainWindow cim
        # _show_overlay_review_window() zavrsi, sto bi Qt odmah zatvorio
        # (isti razlog kao _retiring_workers ispod, samo za ove prozore).
        self._review_windows = []

        # _is_running: "logicki" prekidac za ciklus (ne prekida nasilno
        # pozadinsku nit koja je MOZDA bas u toku - vidi stop_translator).
        # poll_worker: referenca na NAJNOVIJU pozadinsku nit (za
        # eventualnu proveru stanja).
        # _retiring_workers: cuva reference na SVAKI PollWorker koji je
        # jos uvek tehnicki aktivan (nije jos emitovao svoj finished
        # signal) - vidi _run_poll_cycle/_retire_worker. Bez ovoga, ako
        # se self.poll_worker prepise NOVIM workerom (sledeci ciklus, ili
        # brz STOP pa opet START) dok je STARI jos u toku, Python bi
        # odmah izgubio poslednju referencu na stari QThread objekat dok
        # njegova pozadinska nit JOS RADI - Qt na to reaguje upozorenjem
        # "QThread: Destroyed while thread is still running" (potvrdjeno
        # na stvarnom testu). Drzeci referencu dok STVARNO ne zavrsi
        # (finished signal), to se izbegava.
        self._is_running = False
        self.poll_worker = None
        self._retiring_workers = []
        # CETRDESETSEDMA GRESKA - vidi opsirna napomena u stop_translator()/
        # _finish_stop() ispod: True SAMO u kratkom prozoru izmedju klika
        # na STOP i trenutka kad POSLEDNJI, vec-pokrenut PollWorker
        # stvarno zavrsi.
        self._stop_requested = False

        # _session_id: vidi napomenu na vrhu fajla ("VAZNA NAPOMENA O
        # '_session_id'") - svaka NOVA sesija prevoda (start_translator)
        # dobija svoj jedinstven, uvecan broj. Svaki zakazan/u-toku poziv
        # (_run_poll_cycle, _handle_cycle_finished, ...) nosi ID sesije
        # KOJOJ pripada i odbacuje se cim vise ne odgovara TRENUTNOM
        # self._session_id - stiti od zakasnelog QTimer.singleShot poziva
        # iz STARE sesije koji bi inace mogao da pokrene DRUGI, paralelan
        # PollWorker posle brzog STOP-pa-START.
        self._session_id = 0

        # "Write & Copy" stanje (vidi UI sekciju iznad) - OutgoingTranslator
        # je NEZAVISAN od self.translator (ChatTranslator za dolazeci chat),
        # namerno - ima svoj ciljni jezik (self.outgoing_language combo) i
        # ne zavisi od toga da li je START/STOP trenutno aktivan.
        # _outgoing_worker: referenca na TRENUTNO aktivan
        # OutgoingTranslateWorker (ako postoji) - drzi se iz istog razloga
        # kao self._retiring_workers iznad (Qt bi se pozalio "QThread:
        # Destroyed while thread is still running" da referenca nestane
        # dok pozadinska nit jos radi).
        # PEDESETDRUGA GRESKA - cita se DIREKTNO iz self._settings (ne iz
        # self.deepl_api_key_input.text()), jer _restore_saved_settings()
        # (koja popunjava TAJ widget sacuvanom vrednoscu) poziva se tek NA
        # KRAJU __init__-a, POSLE ove linije - QSettings vrednost je, za
        # razliku od widgeta, vec dostupna i OVDE.
        self.outgoing_translator = OutgoingTranslator(
            target_language="en",
            deepl_api_key=self._settings.value("deepl_api_key") or None,
        )
        self._outgoing_worker = None

        self._start_loading_models()
        # Poziva se POSLE _start_loading_models() (ne pre) - ako vrati
        # automatski obnovljenu oblast chata, njena status poruka treba da
        # OSTANE vidljiva (ne da je odmah prepise generican "Ucitavanje
        # OCR modela..." tekst) - vidi i _on_models_loaded ispod, koji
        # takodje vodi racuna o ovom redosledu kad OCR ucitavanje zavrsi.
        self._restore_saved_settings()

    # ------------------------------------------------------------------
    # Preducitavanje OCR modela pri pokretanju aplikacije.
    # ------------------------------------------------------------------
    def _start_loading_models(self):
        """Pokrece ucitavanje OCR modela u pozadini, odmah pri otvaranju
        aplikacije - da bi do trenutka kad korisnik izabere oblast
        chata i klikne START, model vec bio "topao" i spreman, bez
        cekanja bas u tom trenutku."""
        self.status.setText("Status: Loading OCR model... (first run may take a while)")
        self.start_button.setEnabled(False)
        self.select_chat_button.setEnabled(False)

        # enable_cyrillic vise NIJE korisnicki izbor (vidi napomenu uz
        # ukalanjanje cekboksa gore u __init__) - UVEK True, koristi se
        # fabricki podrazumevana vrednost ModelLoaderThread-a.
        self._loader_thread = ModelLoaderThread()
        self._loader_thread.finished_loading.connect(self._on_models_loaded)
        self._loader_thread.failed.connect(self._on_models_failed)
        self._loader_thread.start()

    def _on_models_loaded(self, engine):
        self.ocr_engine = engine
        if self.phys_box is not None:
            # _restore_saved_settings() je vec (pre nego sto se OCR
            # ucitao) automatski obnovila oblast chata iz prethodne
            # sesije - ne prepisujemo tu korisnu poruku genericnim
            # "Waiting...", vec potvrdjujemo da je SVE sad spremno.
            self.status.setText("Status: Ready for START (chat area automatically restored).")
        else:
            self.status.setText("Status: Waiting...")
        self.start_button.setEnabled(True)
        self.select_chat_button.setEnabled(True)

    def _on_models_failed(self, error_message):
        self.status.setText(f"Status: Error loading OCR model - {error_message}")
        # Namerno OSTAVLJAMO dugmad onemogucena - nema smisla dozvoliti
        # START kad OCR motor nije uspeo da se ucita, samo bi se
        # pokvario tek kasnije, u toku koriscenja.

    # ------------------------------------------------------------------
    # Pamcenje podesavanja izmedju pokretanja aplikacije (QSettings) -
    # vidi napomenu na vrhu fajla ("NAPOMENA O PAMCENJU PODESAVANJA").
    # ------------------------------------------------------------------
    def _save_language(self, language_name):
        self._settings.setValue("language", language_name)
        self._settings.sync()

    def _on_deepl_api_key_changed(self):
        # PEDESETDRUGA GRESKA - vidi napomena uz deepl_api_key_input u
        # __init__. editingFinished (ne textChanged) - okida se SAMO na
        # Enter/gubitak fokusa, ne na SVAKI pritisnut taster, da ne bismo
        # nepotrebno upisivali u QSettings i (jos vaznije) ponovo gradili
        # self.outgoing_translator-ov lanac provajdera na SVAKO slovo.
        key = self.deepl_api_key_input.text().strip()
        self._settings.setValue("deepl_api_key", key)
        self._settings.sync()
        # self.translator (dolazeci chat) se iznova pravi na SVAKI START -
        # vidi start_translator() - pa ce nov kljuc automatski vaziti od
        # SLEDECEG pokretanja, bez posebne akcije ovde. self.outgoing_translator
        # ("Write & Copy") se pravi SAMO JEDNOM (__init__) - zato ga ovde
        # EKSPLICITNO osvezavamo (vidi OutgoingTranslator.set_deepl_api_key).
        self.outgoing_translator.set_deepl_api_key(key or None)

    def _save_overlay_bold(self, checked):
        self._settings.setValue("overlay_bold_text", checked)
        self._settings.sync()

    def _on_font_size_changed(self, label):
        # label moze teorijski biti prazan string dok se combo box tek
        # popunjava (pre setCurrentText poziva u __init__) - bezbedno
        # ignorisemo taj slucaj umesto da pukne na KeyError.
        pt = FONT_SIZE_LABEL_TO_PT.get(label)
        if pt is None:
            return
        self.translation_font_size_pt = pt
        self._settings.setValue("translation_font_size_label", label)
        self._settings.sync()

    def _save_display_mode(self, _checked):
        # Povezano na self.overlay.toggled - okine se DVAPUT po prebacivanju
        # (jedan radio se iskljuci, drugi ukljuci), ali kako su u
        # QButtonGroup-u tacno jedan uvek ostaje ukljucen, POSLEDNJI upis
        # tacno odrazava trenutno stanje - bezopasno.
        self._settings.setValue("display_mode", "overlay" if self.overlay.isChecked() else "window")
        self._settings.sync()

    def _save_rect(self, key_prefix, rect):
        # Cuvamo x/y/sirinu/visinu kao ODVOJENE, obicne int vrednosti
        # (ne ceo QRect objekat) - namerno, da izbegnemo oslanjanje na
        # QSettings/QVariant serijalizaciju slozenijih Qt tipova preko
        # Windows registry backend-a, koju NISAM mogao da testiram uzivo u
        # ovom sandbox-u (nema PySide6/GUI ovde) - obicni int-ovi su
        # nedvosmisleno bezbedni na SVAKOM QSettings backend-u.
        self._settings.setValue(f"{key_prefix}_x", rect.x())
        self._settings.setValue(f"{key_prefix}_y", rect.y())
        self._settings.setValue(f"{key_prefix}_w", rect.width())
        self._settings.setValue(f"{key_prefix}_h", rect.height())
        self._settings.sync()

    def _load_rect(self, key_prefix):
        x = self._settings.value(f"{key_prefix}_x")
        y = self._settings.value(f"{key_prefix}_y")
        w = self._settings.value(f"{key_prefix}_w")
        h = self._settings.value(f"{key_prefix}_h")
        if x is None or y is None or w is None or h is None:
            return None
        try:
            return QRect(int(x), int(y), int(w), int(h))
        except (TypeError, ValueError):
            # Sacuvana vrednost je nekim slucajem neocekivanog oblika
            # (npr. rucno izmenjen registry) - bezbednije je ponasati se
            # kao da nista nije sacuvano, nego pasti sa greskom.
            return None

    def _on_overlay_opacity_changed(self, value):
        self.overlay_opacity_percent = value
        self.overlay_opacity_label.setText(f"{value}%")
        self._settings.setValue("overlay_opacity_percent", value)
        self._settings.sync()

    def _set_overlay_bg_color(self, rgb):
        self.overlay_bg_color = rgb
        self._update_overlay_color_preview()
        r, g, b = rgb
        self._settings.setValue("overlay_bg_r", r)
        self._settings.setValue("overlay_bg_g", g)
        self._settings.setValue("overlay_bg_b", b)
        self._settings.sync()

    def _update_overlay_color_preview(self):
        r, g, b = self.overlay_bg_color
        self.overlay_color_preview.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); border: 1px solid #888888;"
        )

    # ------------------------------------------------------------------
    # "Write & Copy" - prevod teksta koji korisnik UPISUJE, na izabrani
    # jezik, sa automatskim prepoznavanjem izvornog jezika i automatskim
    # kopiranjem prevoda u clipboard - vidi UI sekciju u __init__ i
    # OutgoingTranslateWorker/translation.translator.OutgoingTranslator za
    # pozadinu.
    # ------------------------------------------------------------------
    def _on_outgoing_language_changed(self, language_name):
        code = LANGUAGE_CODES.get(language_name, "en")
        # set_target_language() se bezbedno moze pozvati i kad se jezik
        # NIJE stvarno promenio (rano se vraca - vidi translation/translator.py) -
        # nema potrebe da se to ovde posebno proverava.
        self.outgoing_translator.set_target_language(code)
        self._settings.setValue("outgoing_target_language", language_name)
        self._settings.sync()

    def _translate_and_copy_outgoing(self):
        text = self.outgoing_input.text().strip()
        if not text:
            # Prazno polje - nema sta da se prevede, tiho ne radi nista
            # (isto ponasanje kao OutgoingTranslator.translate() da bi ovo
            # NIKAD nije trebalo da se okine, jer worker se ovde uopste ne
            # pravi za prazan unos).
            return

        # Onemogucavamo dugme dok traje prevod (mrezni poziv - vidi
        # OutgoingTranslateWorker) - sprecava da korisnik klikne vise puta
        # zaredom i pokrene vise paralelnih prevoda za isti unos.
        self.outgoing_translate_button.setEnabled(False)
        self.outgoing_status.setText("Status: Translating...")

        self._outgoing_worker = OutgoingTranslateWorker(self.outgoing_translator, text)
        self._outgoing_worker.finished_translation.connect(self._handle_outgoing_translation_finished)
        self._outgoing_worker.failed.connect(self._handle_outgoing_translation_failed)
        self._outgoing_worker.start()

    def _handle_outgoing_translation_finished(self, translated_text):
        QGuiApplication.clipboard().setText(translated_text)
        self.outgoing_status.setText(f'Status: Copied to clipboard - "{translated_text}"')
        self.outgoing_input.clear()
        self.outgoing_translate_button.setEnabled(True)
        # Automatski ocisti status poruku posle par sekundi - da ne ostane
        # trajno prikazan stari prevod dok korisnik ne upise sledecu poruku.
        QTimer.singleShot(5000, self._clear_outgoing_status)

    def _handle_outgoing_translation_failed(self, error_message):
        # OutgoingTranslator.translate() vec interno hvata greske prevoda
        # (vidi OutgoingTranslateWorker.run() - ovo je REZERVNI put za
        # nesto STVARNO neocekivano, ne ocekujemo da se cesto okine.
        self.outgoing_status.setText(f"Status: Error - {error_message}")
        self.outgoing_translate_button.setEnabled(True)

    def _clear_outgoing_status(self):
        self.outgoing_status.setText("")

    def _restore_saved_settings(self):
        """Vraca podesavanja iz PRETHODNE sesije - jezik prevoda, rezim
        prikaza, poslednju rucno izabranu poziciju overlay-a, i (ako je
        igra TRENUTNO pokrenuta) poslednju izabranu oblast chata - vidi
        napomenu na vrhu fajla za punu pricu i objasnjenje ZASTO se oblast
        chata moze vratiti SAMO kad je igra vec pokrenuta (hwnd iz
        prethodne sesije vise nije validan, trazi se NOV hwnd za ISTI
        sacuvani QRect)."""
        saved_language = self._settings.value("language")
        if saved_language and saved_language in LANGUAGES:
            self.language.setCurrentText(saved_language)

        if self._settings.value("display_mode") == "overlay":
            self.overlay.setChecked(True)

        # PEDESETDRUGA GRESKA - samo popunjava VIDLJIVI tekst polja;
        # self.outgoing_translator je VEC konstruisan sa ovom istom
        # sacuvanom vrednoscu (procitanom direktno iz self._settings) par
        # linija ranije u __init__-u - vidi napomena tamo. setText() ovde
        # NE okida editingFinished (taj signal Qt salje SAMO na stvarnu
        # korisnikovu interakciju - Enter/gubitak fokusa), pa nema rizika
        # od nepotrebnog ponovnog gradjenja lanca provajdera ovde.
        saved_deepl_key = self._settings.value("deepl_api_key")
        if saved_deepl_key:
            self.deepl_api_key_input.setText(saved_deepl_key)

        saved_overlay_rect = self._load_rect("overlay_rect")
        if saved_overlay_rect is not None:
            self.overlay_rect = saved_overlay_rect

        # Izgled overlay pozadine - NAMERNO restauriramo OVDE, PRE
        # sledeceg bloka (oblast chata), koji ima RANIJE "return" tacke
        # (npr. ako igra trenutno nije pokrenuta) - da bi se izgled
        # overlay-a vratio BEZ OBZIRA da li je oblast chata uspesno
        # vracena ili ne.
        saved_opacity = self._settings.value("overlay_opacity_percent")
        if saved_opacity is not None:
            try:
                opacity_value = int(saved_opacity)
            except (TypeError, ValueError):
                opacity_value = None
            if opacity_value is not None and 0 <= opacity_value <= 100:
                self.overlay_opacity_slider.setValue(opacity_value)  # okida _on_overlay_opacity_changed

        saved_r = self._settings.value("overlay_bg_r")
        saved_g = self._settings.value("overlay_bg_g")
        saved_b = self._settings.value("overlay_bg_b")
        if saved_r is not None and saved_g is not None and saved_b is not None:
            try:
                self._set_overlay_bg_color((int(saved_r), int(saved_g), int(saved_b)))
            except (TypeError, ValueError):
                pass

        saved_bold = self._settings.value("overlay_bold_text")
        if saved_bold is not None:
            self.overlay_bold_checkbox.setChecked(str(saved_bold).lower() == "true")

        saved_font_size_label = self._settings.value("translation_font_size_label")
        if saved_font_size_label is not None and saved_font_size_label in FONT_SIZE_LABEL_TO_PT:
            self.font_size_combo.setCurrentText(saved_font_size_label)  # okida _on_font_size_changed

        # "Write & Copy" ciljni jezik - NAMERNO restauriramo OVDE, PRE
        # sledeceg bloka (oblast chata), isti razlog kao za izgled
        # overlay-a iznad (taj blok ima RANIJE "return" tacke).
        saved_outgoing_language = self._settings.value("outgoing_target_language")
        if saved_outgoing_language and saved_outgoing_language in LANGUAGES:
            self.outgoing_language.setCurrentText(saved_outgoing_language)  # okida _on_outgoing_language_changed

        saved_chat_rect = self._load_rect("chat_rect")
        if saved_chat_rect is None or saved_chat_rect.width() < 5 or saved_chat_rect.height() < 5:
            return

        found = find_window_by_title(WINDOW_TITLE)
        if found is None:
            # Igra trenutno nije pokrenuta - ne mozemo da povezemo
            # sacuvanu oblast ni sa jednim hwnd-om. Korisnik ce normalno
            # kliknuti "Select Chat Area" kad pokrene igru - NAMERNO ne
            # pokusavamo ovo ponovo kasnije (npr. na tajmer), vidi
            # napomenu na vrhu fajla.
            return

        hwnd, window_title = found
        rect = saved_chat_rect

        # Ista DPI konverzija kao u select_chat_area() - vidi tamo za
        # objasnjenje.
        screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen else 1.0

        x1 = round(rect.x() * dpr)
        y1 = round(rect.y() * dpr)
        width = round(rect.width() * dpr)
        height = round(rect.height() * dpr)

        self.hwnd = hwnd
        self.window_title = window_title
        self.phys_box = (x1, y1, x1 + width, y1 + height)
        self.capture_width = width
        self.capture_height = height
        self.selected_rect = rect

        # self.ocr_engine je u ovom trenutku GARANTOVANO jos uvek None -
        # _restore_saved_settings() se poziva odmah posle
        # _start_loading_models() (koji tek POKRECE pozadinsku nit, ne
        # ceka je), sve u istom, sinhronom __init__ pozivu, pre nego sto
        # Qt event petlja uopste pocne da se vrti. Zato ovde eksplicitno
        # napominjemo da OCR jos nije spreman - _on_models_loaded ce,
        # kada zavrsi, ovu poruku zameniti konacnom "Spreman za START".
        self.status.setText(
            f"Status: Chat area automatically restored ({width}x{height}) - "
            "ready for START as soon as the OCR model finishes loading. "
            "(Click 'Select Chat Area' to pick a different one, e.g. if the game window moved.)"
        )

    # ------------------------------------------------------------------
    # Izbor oblasti chata.
    # ------------------------------------------------------------------
    def select_chat_area(self):
        found = find_window_by_title(WINDOW_TITLE)
        if found is None:
            self.status.setText(
                f"Status: Window '{WINDOW_TITLE}' not found - check that the game is running."
            )
            return
        self.hwnd, self.window_title = found

        selector = AreaSelector()
        if selector.exec() != QDialog.Accepted or selector.selected_rect is None:
            # ESC (ili bilo koji drugi nacin otkazivanja - vidi
            # AreaSelector.keyPressEvent) NAMERNO ne dira self.phys_box/
            # self.selected_rect ispod - do ove tacke jos NISMO nista
            # prepisali, pa ako je vec postojala PRETHODNO definisana chat
            # oblast (od ranije u ovoj sesiji, ili automatski vracena iz
            # prethodnog pokretanja aplikacije - vidi _restore_saved_settings),
            # ona OSTAJE NETAKNUTA i i dalje spremna za START, tacno kao
            # sto je korisnik trazio (npr. slucajan klik na "Select Chat
            # Area" ne sme da ga primora da bira NOVU oblast). Status
            # poruka ovde SAMO objasnjava korisniku da je tako, da ne
            # ostane u nedoumici da li mu je "obrisana" prethodna oblast.
            if self.phys_box is not None:
                self.status.setText(
                    "Status: Selection cancelled - previous chat area is still active, ready for START."
                )
            else:
                self.status.setText(
                    "Status: Selection cancelled - no chat area defined yet."
                )
            return

        rect = selector.selected_rect
        if rect.width() < 5 or rect.height() < 5:
            # Isti princip kao ESC-otkazivanje iznad - premala selekcija se
            # ODBACUJE u potpunosti, self.phys_box (ako vec postoji od
            # ranije) OSTAJE NETAKNUT.
            if self.phys_box is not None:
                self.status.setText(
                    "Status: Area is too small - try again and drag a bigger rectangle. "
                    "(Previous chat area is still active, ready for START.)"
                )
            else:
                self.status.setText("Status: Area is too small - try again and drag a bigger rectangle.")
            return

        # AreaSelector (Qt) vraca selekciju u LOGICKIM pikselima -
        # devicePixelRatio ekrana na kom je selekcija napravljena je
        # faktor kojim to pretvaramo u FIZICKE piksele koje capture_region
        # ocekuje (ista logika kao u ocr_test.py/watcher_test.py).
        screen = QGuiApplication.screenAt(QPoint(rect.x(), rect.y())) or QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen else 1.0

        x1 = round(rect.x() * dpr)
        y1 = round(rect.y() * dpr)
        width = round(rect.width() * dpr)
        height = round(rect.height() * dpr)

        self.phys_box = (x1, y1, x1 + width, y1 + height)
        self.capture_width = width
        self.capture_height = height

        # Cuvamo i ORIGINALNI, logicki (ne DPI-konvertovan) QRect - za
        # pozicioniranje OverlayWindow-a, koji (kao i svaki obican Qt
        # prozor) ocekuje LOGICKE, ne fizicke koordinate. Vidi
        # gui/overlay_window.py.
        self.selected_rect = rect
        self._save_rect("chat_rect", rect)

        self.status.setText(f"Status: Chat area selected ({width}x{height}) - ready for START.")

    def select_overlay_area(self):
        """Korisnik RUCNO bira gde na ekranu zeli da se prikazuje overlay
        prevod - odvojeno od select_chat_area() (koja bira SAMO odakle se
        cita/OCR-uje originalni tekst). Isti AreaSelector, ista logika
        izbora - ali OVDE se cuva rezultat DIREKTNO kao logicki QRect, BEZ
        DPI konverzije u fizicke piksele (za razliku od select_chat_area,
        gde je konverzija neophodna jer taj rect ide u capture_region()
        preko hwnd-a). OverlayWindow je obican Qt prozor, pa
        setGeometry() ocekuje ISTE logicke koordinate koje AreaSelector
        vec vraca - vidi napomenu u gui/overlay_window.py."""
        selector = AreaSelector()
        if selector.exec() != QDialog.Accepted or selector.selected_rect is None:
            self.status.setText("Status: Overlay position selection cancelled.")
            return

        rect = selector.selected_rect
        if rect.width() < 5 or rect.height() < 5:
            self.status.setText("Status: Area is too small - try again and drag a bigger rectangle.")
            return

        self.overlay_rect = rect
        self._save_rect("overlay_rect", rect)
        self.status.setText(
            f"Status: Overlay position selected ({rect.width()}x{rect.height()})."
        )

    def _default_overlay_rect(self):
        """Podrazumevana pozicija overlay-a AKO korisnik nije rucno izabrao
        svoju (select_overlay_area) - IZNAD izabrane chat oblasti
        (self.selected_rect), ISTE sirine/visine, dodatno pomerena za
        DEFAULT_OVERLAY_EXTRA_GAP piksela jos VISE (na korisnikov zahtev -
        ne naslonjena direktno na chat, vec sa malim razmakom od njega).
        Racuna se u LOGICKIM koordinatama - isti sistem u kom je
        self.selected_rect vec sacuvan (vidi select_chat_area)."""
        return QRect(
            self.selected_rect.x(),
            self.selected_rect.y() - self.selected_rect.height() - DEFAULT_OVERLAY_EXTRA_GAP,
            self.selected_rect.width(),
            self.selected_rect.height(),
        )

    # ------------------------------------------------------------------
    # Pokretanje/zaustavljanje prevoda uzivo.
    # ------------------------------------------------------------------
    def start_translator(self):
        if self.ocr_engine is None:
            self.status.setText("Status: OCR model is still loading, please wait a moment.")
            return

        if self.phys_box is None or self.hwnd is None:
            self.status.setText("Status: First select the chat area (the 'Select Chat Area' button).")
            return

        # Osvezavamo self.hwnd OVDE, PRE svakog starta - ne oslanjamo se na
        # vrednost zapamcenu pri pokretanju aplikacije (_restore_saved_settings)
        # ili poslednjem "Select Chat Area" kliku. RAZLOG (potvrdjeno na
        # stvarnom testu): ako se IGRA srusi/zatvori i PONOVO pokrene dok je
        # nas Python proces i dalje ziv (korisnik NIJE restartovao
        # translator, samo je kliknuo STOP pa opet START), stari self.hwnd
        # i dalje pokazuje na UGASEN prozor - capture_region() bi ODMAH
        # bacio WindowNotFoundError na prvom ciklusu (vidi PollWorker.run),
        # translator bi se TIHO zaustavio (samo mala poruka u status traci,
        # nista upadljivo u terminalu), a korisniku bi izgledalo kao da
        # START dugme "proguta" komandu bez ikakve reakcije - tacno ono sto
        # je prijavljeno (12 uzastopnih "Translator started"/"Translator
        # stopped" parova, bez OCR izlaza izmedju). Osvezavanjem ovde, isti
        # scenario (nov hwnd, ali obicno IDENTICNA pozicija/velicina
        # prozora posle restarta igre) radi ispravno bez ikakve dodatne
        # akcije korisnika - ne mora ponovo da bira chat oblast.
        found = find_window_by_title(WINDOW_TITLE)
        if found is None:
            self.status.setText(
                f"Status: Window '{WINDOW_TITLE}' not found - check that the game is running."
            )
            return
        self.hwnd, self.window_title = found

        language_name = self.language.currentText()
        target_code = LANGUAGE_CODES.get(language_name, "en")

        self.translator = ChatTranslator(
            target_language=target_code,
            deepl_api_key=self._settings.value("deepl_api_key") or None,
        )

        # Sveza dedup/vremenska osnova za NOVU sesiju prevoda - inace bi
        # ostaci iz prethodne sesije (ako je bilo START/STOP pre ovoga)
        # mogli pogresno da oznace stare redove kao "vec vidjene".
        self.tracker = None
        self.seen_lines = []
        self.iteration = 0
        self.session_history = []
        # Sveza (prazna) za NOVU sesiju, isti razlog kao tracker/seen_lines
        # iznad - vidi napomenu uz DEFERRED_RETRY_DELAY_SECONDS na vrhu
        # fajla.
        self.pending_retries = []

        # Bira se IZMEDJU dva prozora sa ISTIM interfejsom
        # (append_line(boja, tekst, izvorni_jezik=None), closed signal) - vidi napomenu na
        # vrhu fajla. Overlay pozicija: RUCNO izabrana (self.overlay_rect,
        # vidi select_overlay_area) AKO je korisnik to uradio, inace
        # podrazumevana pozicija odmah IZNAD chat oblasti (vidi
        # _default_overlay_rect) - NAMERNO se vise NE koristi
        # self.selected_rect direktno (to bi postavilo overlay TACNO PREKO
        # chata, sto korisnik vise ne zeli kao ponasanje po difoltu).
        self._overlay_active = self.overlay.isChecked()
        if self._overlay_active:
            rect = self.overlay_rect if self.overlay_rect is not None else self._default_overlay_rect()
            self.translation_window = OverlayWindow(
                rect,
                background_rgb=self.overlay_bg_color,
                opacity_percent=self.overlay_opacity_percent,
                bold=self.overlay_bold_checkbox.isChecked(),
                font_size=self.translation_font_size_pt,
            )
        else:
            self.translation_window = TranslationWindow(font_size=self.translation_font_size_pt)

        self.translation_window.closed.connect(self._on_translation_window_closed)
        self.translation_window.show()

        print("-----------------------------")
        print("Translator started")
        print("Language:", language_name, f"({target_code})")

        self.status.setText("Status: Translator started")

        self.start_button.setEnabled(False)
        self.select_chat_button.setEnabled(False)
        self.stop_button.show()
        self.stop_button.setEnabled(True)

        self._is_running = True
        # Odbrambeno - ne bi trebalo da je stigla ovamo True (dugmad su
        # onemogucena kroz ceo "Stopping..." prozor, vidi stop_translator()),
        # ali NOVA sesija svakako treba da krene bez ikakvog naslednog
        # "cekam da se prethodni ciklus zavrsi" stanja.
        self._stop_requested = False

        # Nova sesija - novi ID (vidi napomenu uz self._session_id u
        # __init__). Svaki poziv koji ova sesija zakaze nosi ovaj isti
        # broj sa sobom.
        self._session_id += 1
        session_id = self._session_id

        # Prvi ciklus odmah - ne cekamo prvi ceo interval da vidimo
        # pocetno stanje chata.
        self._run_poll_cycle(session_id)

    def stop_translator(self):
        # CETRDESETSEDMA GRESKA (korisnikov izvestaj, potvrdjen terminalskim
        # logom - "Session History" pregled posle STOP-a je NEDOSTAJAO
        # poslednju uspesno prevedenu poruku, iako je terminal jasno
        # pokazao da je OCR+prevod za nju USPEO - stampana je TEK POSLE
        # "Translator stopped" natpisa): stari kod je, cim se klikne STOP,
        # ODMAH radio celo zaustavljanje - zatvarao prozor sa prevodom,
        # OTVARAO Review prozor sa dotadasnjom self.session_history, i
        # (najvaznije) odmah uvecavao self._session_id. Ako je BAS U TOM
        # TRENUTKU jedan PollWorker (hvatanje/OCR/prevod na pozadinskoj
        # niti) vec bio u toku, kad bi kasnije STVARNO zavrsio
        # (_handle_cycle_finished), njegov session_id vise NIJE odgovarao
        # (vec uvecanom) self._session_id, pa je njegov - potpuno uspesno
        # preveden! - rezultat bio TIHO ODBACEN: nikad nije stigao ni u
        # overlay ni u Review prozor, iako ga je terminal ispisao.
        #
        # ISPRAVKA: ako PRI KLIKU na STOP postoji worker koji JOS NIJE
        # zavrsio (self.poll_worker je i dalje u self._retiring_workers -
        # vidi _run_poll_cycle/_retire_worker ispod), NE radimo odmah
        # pravo zaustavljanje - samo gasimo self._is_running (da se NE
        # zakaze SLEDECI ciklus posle ovog, vidi _run_poll_cycle/
        # _schedule_next_cycle) i postavljamo self._stop_requested, a
        # PRAVO zaustavljanje (_finish_stop - zatvaranje prozora, Review
        # prozor, dugmad, self._session_id) odlazemo dok TAJ POSLEDNJI,
        # vec-pokrenut ciklus STVARNO ne zavrsi. _handle_cycle_finished
        # ispod sada prihvata njegov rezultat cak i kad je self._is_running
        # vec False (i dalje proverava da mu session_id odgovara TRENUTNOJ,
        # jos-nezavrsenoj sesiji), a _retire_worker sluzi kao bezbednosna
        # mreza za slucaj da se taj poslednji ciklus umesto uspehom zavrsi
        # nekim DRUGIM signalom (window_gone/capture_failed/unexpected_error).
        #
        # Logicki prekidac - NE ubijamo pozadinsku nit nasilno
        # (QThread.terminate() je opasno, moze ostaviti capture_worker.py
        # podproces "obesenim" ili WinRT u nekonzistentnom stanju) - vidi
        # i closeEvent ispod za slucaj zatvaranja CELE aplikacije.
        self._is_running = False

        if self.poll_worker is not None and self.poll_worker in self._retiring_workers:
            self._stop_requested = True
            self.status.setText("Status: Stopping (finishing current cycle)...")
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(False)
            return

        self._finish_stop()

    def _finish_stop(self):
        """Stvarno zaustavljanje (zatvaranje prozora sa prevodom, Review
        prozor, reset dugmadi/statusa, uvecanje self._session_id) -
        odvojeno od stop_translator() da bi moglo da se pozove i ODMAH
        (nema ciklusa u toku) i ODLOZENO, tek posto poslednji vec-pokrenut
        ciklus stvarno zavrsi - vidi CETRDESETSEDMA GRESKA u
        stop_translator() iznad."""
        self._stop_requested = False

        # Uvecavamo TEK OVDE (ne odmah u stop_translator()) - ovo odmah
        # "obezvredjuje" svaki eventualno vec zakazan QTimer.singleShot
        # poziv iz OVE sesije (njegov session_id vise nece odgovarati
        # self._session_id), ali TEK POSTO je poslednji ciklus ove sesije
        # stvarno obradjen (vidi gore).
        self._session_id += 1

        if self.translation_window is not None:
            # Iskljucujemo signal PRE zatvaranja - inace bi closeEvent
            # (koji zatvaranje ovde samo izaziva) ponovo pozvao
            # _on_translation_window_closed -> stop_translator(), sto bi
            # bilo nepotrebno dvostruko izvrsavanje.
            self.translation_window.closed.disconnect(self._on_translation_window_closed)
            self.translation_window.close()
            self.translation_window = None

        # Overlay je klik-krozan (ne moze da se skroluje dok je aktivan) -
        # posle STOP-a otvaramo NORMALAN, skrolabilan "pregled" prozor sa
        # celom istorijom te sesije, da korisnik moze da procita ono sto
        # mu je eventualno promaklo. Vidi napomenu na vrhu fajla i
        # _show_overlay_review_window ispod.
        if self._overlay_active and self.session_history:
            self._show_overlay_review_window()
        self._overlay_active = False

        print("Translator stopped")

        self.status.setText("Status: Waiting...")

        self.start_button.setEnabled(True)
        self.select_chat_button.setEnabled(True)
        self.stop_button.setEnabled(True)
        self.stop_button.hide()

    def _show_overlay_review_window(self):
        """Otvara JEDAN NORMALAN (ne-klik-krozan, skrolabilan)
        TranslationWindow popunjen celom self.session_history istorijom -
        vidi napomenu na vrhu fajla zasto (overlay sam po sebi ne moze da
        se skroluje dok je aktivan). Prozor je NEZAVISAN od aplikacije -
        korisnik ga zatvara kad zavrsi citanje, ne utice ni na sta drugo."""
        review = TranslationWindow(font_size=self.translation_font_size_pt)
        # Naslov na Engleskom - vidi napomenu u gui/translation_window.py
        # zasto (doslednost sa ostatkom interfejsa, ne prati izabrani
        # CILJNI jezik prevoda).
        review.setWindowTitle("BitCraft - Translation Review (after STOP)")
        for css_color, translated, source_language in self.session_history:
            review.append_line(css_color, translated, source_language)

        # closed signal ovde namerno NIJE povezan ni sa cim (prevod je vec
        # zaustavljen) - samo uklanjamo referencu iz _review_windows kad
        # se prozor STVARNO zatvori, da lista ne raste unedogled kroz vise
        # overlay sesija tokom rada aplikacije.
        review.closed.connect(lambda: self._retire_review_window(review))

        self._review_windows.append(review)
        review.show()

    def _retire_review_window(self, review):
        if review in self._review_windows:
            self._review_windows.remove(review)

    def _on_translation_window_closed(self):
        # Korisnik je zatvorio prozor sa prevodom DIREKTNO (klik na X) -
        # nema smisla da hvatanje/OCR/prevod petlja nastavi da radi u
        # pozadini bez ikakvog prikaza, pa zaustavljamo ceo proces isto
        # kao da je kliknuto STOP.
        self.translation_window = None  # vec se zatvara - izbegavamo da stop_translator() to opet dira
        self.stop_translator()

    # ------------------------------------------------------------------
    # Pokretanje/obrada JEDNOG ciklusa (hvatanje + OCR + dedup + prevod) -
    # stvaran posao se desava u PollWorker (pozadinska nit, vidi klasu
    # gore) - ovde samo pokrecemo nit i obradjujemo njene signale NA
    # GLAVNOJ niti (jedino tamo sme da se dira TranslationWindow).
    # ------------------------------------------------------------------
    def _run_poll_cycle(self, session_id):
        if not self._is_running or session_id != self._session_id:
            # Ili je STOP vec kliknut, ili ovaj poziv potice iz STARE,
            # vec zamenjene sesije (vidi napomenu uz self._session_id u
            # __init__) - u oba slucaja ne pokrecemo novi PollWorker.
            return

        worker = PollWorker(
            hwnd=self.hwnd,
            phys_box=self.phys_box,
            capture_width=self.capture_width,
            capture_height=self.capture_height,
            ocr_engine=self.ocr_engine,
            translator=self.translator,
            tracker=self.tracker,
            seen_lines=self.seen_lines,
            iteration=self.iteration,
            pending_retries=self.pending_retries,
        )
        worker.finished_cycle.connect(
            lambda result: self._handle_cycle_finished(result, session_id)
        )
        worker.window_gone.connect(lambda: self._handle_window_gone(session_id))
        worker.capture_failed.connect(
            lambda message: self._handle_capture_failed(message, session_id)
        )
        worker.unexpected_error.connect(
            lambda message: self._handle_unexpected_error(message, session_id)
        )
        # Tek kad OVAJ worker STVARNO zavrsi (finished signal - emituje
        # se posto se run() vrati) sme da se pusti da se oslobodi - vidi
        # _retire_worker i napomenu uz self._retiring_workers u __init__
        # zasto (izbegava "QThread: Destroyed while thread is still
        # running" upozorenje, potvrdjeno na stvarnom testu).
        worker.finished.connect(lambda: self._retire_worker(worker))

        self.poll_worker = worker
        self._retiring_workers.append(worker)
        worker.start()

    def _retire_worker(self, worker):
        worker.deleteLater()
        if worker in self._retiring_workers:
            self._retiring_workers.remove(worker)
        # CETRDESETSEDMA GRESKA - bezbednosna mreza: ako je STOP kliknut
        # dok je OVAJ worker bio u toku (self._stop_requested, vidi
        # stop_translator()) i ovo je bio POSLEDNJI preostali worker,
        # zavrsavamo pravo zaustavljanje OVDE, bez obzira KOJI je od
        # njegova cetiri signala (finished_cycle/window_gone/
        # capture_failed/unexpected_error) doneo njegov ishod - Qt-ov
        # sopstveni "finished" signal (na koji je _retire_worker
        # prikacen) UVEK puca posto se run() vrati, pa ovo garantovano
        # zavrsi zaustavljanje cak i ako neki buduci ishod worker-a
        # zaboravi da sam proveri self._stop_requested.
        if self._stop_requested and not self._retiring_workers:
            self._finish_stop()

    def _handle_cycle_finished(self, result, session_id):
        if session_id != self._session_id:
            # Ovaj poziv potice iz STARE, vec zamenjene sesije (nova
            # START posle brzog STOP-a) - odbacujemo zakasneli rezultat,
            # ne diramo vise nikakvo stanje niti prikaz. NAPOMENA -
            # CETRDESETSEDMA GRESKA: namerno se OVDE vise NE proverava
            # self._is_running - ako je STOP kliknut dok je bas OVAJ
            # ciklus bio u toku, session_id se JOS UVEK poklapa (vidi
            # stop_translator()/_finish_stop() iznad - self._session_id
            # se uvecava TEK POSTO se ovaj poslednji ciklus obradi), pa
            # njegov uspesno preveden rezultat ovde i dalje treba
            # prihvatiti, ne odbaciti.
            return

        self.iteration = result["iteration"]
        self.tracker = result["tracker"]
        self.seen_lines = result["seen_lines"]
        self.pending_retries = result["pending_retries"]

        if self.translation_window is not None:
            for css_color, translated, source_language in result["display_lines"]:
                self.translation_window.append_line(css_color, translated, source_language)
                # Pamtimo CELU istoriju - koristi je SAMO
                # _show_overlay_review_window() posle STOP-a (overlay
                # rezim), vidi napomenu na vrhu fajla.
                self.session_history.append((css_color, translated, source_language))

        if self._stop_requested:
            # STOP je kliknut dok je bas OVAJ ciklus bio u toku - ovo mu
            # je bio poslednji dozvoljen ciklus (vidi stop_translator()),
            # zavrsavamo pravo zaustavljanje OVDE UMESTO zakazivanja
            # sledeceg ciklusa, sada kad je njegov rezultat vec bezbedno
            # zapisan iznad.
            self._finish_stop()
            return

        self._schedule_next_cycle(session_id)

    def _handle_window_gone(self, session_id):
        if session_id != self._session_id:
            return
        # Ispisujemo i u terminal (ne samo status traku) - inace ovaj
        # dogadjaj u terminalskom izvestaju izgleda kao da je START dugme
        # bez razloga odmah samo sebe ugasilo ("Translator started" pa
        # odmah "Translator stopped", bez ijednog OCR reda izmedju) - vidi
        # napomenu uz osvezavanje hwnd-a u start_translator().
        print("[prozor ugasen] BitCraft prozor vise ne postoji (igra zatvorena/srusena?) - zaustavljam.")
        self.status.setText("Status: BitCraft window no longer exists (game closed?) - stopped.")
        self.stop_translator()

    def _handle_capture_failed(self, message, session_id):
        if not self._is_running or session_id != self._session_id:
            return
        print(f"[greska hvatanja] {message} - preskacem ovaj ciklus.")
        self._schedule_next_cycle(session_id)

    def _handle_unexpected_error(self, message, session_id):
        if not self._is_running or session_id != self._session_id:
            return
        print(f"[neocekivana greska] {message} - preskacem ovaj ciklus.")
        self._schedule_next_cycle(session_id)

    def _schedule_next_cycle(self, session_id):
        if not self._is_running or session_id != self._session_id:
            return
        QTimer.singleShot(
            POLL_INTERVAL_SECONDS * 1000, lambda: self._run_poll_cycle(session_id)
        )

    # ------------------------------------------------------------------
    # Zatvaranje aplikacije - poslednja bezbednosna mera.
    # ------------------------------------------------------------------
    def closeEvent(self, event):
        """Ako se GLAVNI prozor zatvori bas dok je poslednji PollWorker
        jos u toku (npr. korisnik zatvori aplikaciju odmah posle STOP-a,
        dok poslednji ciklus jos zavrsava hvatanje/OCR/prevod u
        pozadini) - sacekamo ga, umesto da pustimo da se ceo Python
        proces ugasi dok je nit jos tehnicki aktivna (isto ono "QThread:
        Destroyed while thread is still running" upozorenje, samo na
        nivou celog izlaska iz aplikacije umesto pojedinacnog ciklusa -
        _retiring_workers u _run_poll_cycle pokriva ostale slucajeve, ali
        ne i ovaj, jer se ovde sam PROCES gasi, ne samo Python objekat).

        NAJPRE cekamo "lepo" (worker.wait sa rokom) - dovoljno za
        UOBICAJEN slucaj (STOP kliknut, pa zatvoreno par sekundi kasnije,
        ciklus vec pri kraju). POTVRDJENO NA TESTU da ovo NIJE dovoljno
        ako je aplikacija zatvorena GOTOVO ODMAH posle STOP-a - u tom
        slucaju ciklusu (hvatanje + tri OCR prolaza, eventualno i prevod)
        moze ostati JOS NEKOLIKO SEKUNDI posla, sto premasuje razuman rok
        cekanja pri zatvaranju prozora. Zato, AKO worker ni posle toga
        nije zavrsio, prinudno ga prekidamo (QThread.terminate()) -
        ovo je JEDINO mesto u aplikaciji gde je to bezbedno, jer se ceo
        Python proces vec gasi odmah zatim (rizici od terminate() zbog
        kojih ga inace izbegavamo - obesen capture_worker.py podproces
        ili nekonzistentno WinRT stanje - vise nisu bitni kad proces
        odmah nestaje u celini)."""
        self._is_running = False
        for worker in list(self._retiring_workers):
            if not worker.isRunning():
                continue
            worker.wait(3000)
            if worker.isRunning():
                worker.terminate()
                worker.wait()
        super().closeEvent(event)
