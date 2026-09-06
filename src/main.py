import sys


class _NullWriter:
    """Prazan "fajl-nalik" objekat koji tiho ignorise svaki pokusaj
    pisanja/flush-a - vidi _fix_stdio_for_windowed_build() ispod za
    ceo razlog zasto ovo postoji."""

    def write(self, *args, **kwargs):
        pass

    def flush(self, *args, **kwargs):
        pass

    def isatty(self):
        return False


def _fix_stdio_for_windowed_build():
    """PEDESETA GRESKA (korisnikov izvestaj sa PRVOG PRAVOG testa na
    tudjoj masini bez unapred preuzetih OCR modela): "Error loading OCR
    model - 'NoneType' object has no attribute 'write'".

    UZROK: aplikacija se pakuje sa "--windowed" (vidi BUILD.md) - bez
    konzole. PyInstaster-ov bootloader u tom rezimu postavlja
    sys.stdout/sys.stderr na None (nema konzole na koju bi se pisalo).
    ensure_patched_script_model() u ocr/multi_recognizer.py, PRI PRVOM
    pokretanju na masini bez vec preuzetih modela, preuzima fajlove preko
    huggingface_hub.hf_hub_download() - koji automatski prikazuje
    progress-bar preko tqdm biblioteke, a tqdm pokusava da PISE taj
    progress-bar direktno u sys.stderr.write(...). Kad je sys.stderr None,
    to puca bas sa ovom tacnom greskom - i to UNUTAR
    MultiScriptOCR.__init__, sto ModelLoaderThread.run() (gui/main_window.py)
    hvata i prikazuje kao "Error loading OCR model - ...", ostavljajuci
    START trajno onemoguceno (namerno - vidi _on_models_failed).

    OVO SE NIKAD NIJE POJAVILO NA RAZVOJNOJ MASINI jer su modeli tamo VEC
    bili preuzeti/kesirani (preko ranijeg pokretanja iz izvora, `python
    src/main.py`, gde STVARNA konzola postoji) - ensure_patched_script_model
    se u tom slucaju odmah vraca (if os.path.exists(patched_model_path):
    return ...) i hf_hub_download/tqdm se uopste ne pozivaju. Bag je zato
    ostao neotkriven sve do PRVOG PRAVOG testa na tudjoj, "cistoj" masini.

    OVO NIJE SAMO OCR-DOWNLOAD PROBLEM: gui/main_window.py ima jos NEKOLIKO
    print() poziva (dijagnostika, "Translator stopped" i slicno) koji bi U
    ISTOM windowed buildu PUKLI na ISTI nacin cim se izvrse - neki od njih
    (npr. onaj u stop_translator()) NISU unutar zasticenog try/except bloka,
    sto bi znacilo pravi pad cele aplikacije na STOP, ne samo neuspelo
    ucitavanje modela.

    ISPRAVKA: umesto da se zakrpi SAMO ocr/multi_recognizer.py (uskа
    zakrpa za jedno mesto), popravljamo koren problema OVDE, PRE bilo
    kog drugog koda - ako su sys.stdout/sys.stderr None (windowed build,
    bilo glavni proces ILI --capture-worker podproces - oba prolaze kroz
    main() ispod), zamenjujemo ih _NullWriter-om, koji tiho guta svaki
    write()/flush() poziv umesto da baci AttributeError. Ovo resava
    PROBLEM ZA SVAKI trenutni i buduci print()/progress-bar/logging poziv
    u celoj aplikaciji (ukljucujuci bilo koju biblioteku koju koristimo),
    ne samo za hf_hub_download/tqdm slucaj koji je ovaj konkretan izvestaj
    otkrio. Bezopasno je i kad konzola POSTOJI (npr. pokretanje iz izvora)
    - tada su sys.stdout/sys.stderr vec ispravni file objekti (nisu None),
    pa se ovde nista ne dira."""
    if sys.stdout is None:
        sys.stdout = _NullWriter()
    if sys.stderr is None:
        sys.stderr = _NullWriter()


_fix_stdio_for_windowed_build()


def _run_as_capture_worker():
    """CETRDESETPETA GRESKA (nadjena na PyInstaller .exe testu - korisnikov
    izvestaj: posle klika na START, pojavi se DRUGA, sasvim nova kopija
    prozora aplikacije - stoji prazna na "Ready for START" - dok PRVA
    (originalna) kopija ostaje zaglavljena u "STOP" stanju i nijedan
    prevod se nikad ne pojavi).

    UZROK: capture/window_capture.py::capture_region() hvatanje ekrana
    (Windows.Graphics.Capture) MORA da radi u ODVOJENOM OS procesu (Qt
    inicijalizuje COM u STA rezimu, sto se kosi sa WinRT-om koji
    "windows-capture" paket koristi iznutra - vidi opsiran komentar na
    vrhu window_capture.py) - taj odvojen proces se dosad pokretao kao
    `subprocess.run([sys.executable, "putanja/do/capture_worker.py", ...])`.

    U OBICNOM (ne-frozen) pokretanju (`python src/main.py`) ovo radi jer
    je sys.executable STVARNI python.exe koji zna da pokrene proizvoljan
    .py fajl kao skriptu, a capture_worker.py stvarno POSTOJI kao fajl na
    disku.

    U PyInstaller "--onefile" .exe-u NIJEDNO od ta dva vise ne vazi:
    capture_worker.py je spakovan kao bajtkod UNUTAR samog .exe-a (ne
    postoji kao poseban .py fajl na disku), a sys.executable pokazuje na
    SAM BitCraftTranslator.exe, ne na python.exe. Pokretanje
    `subprocess.run([sys.executable, "<putanja koja ne postoji>", ...])`
    je zato u frozen .exe-u NENAMERNO pokretalo DRUGU, POTPUNO NOVU
    kopiju CELE aplikacije (ovaj fajl, main.py, ne zna nista o tim
    argumentima za hvatanje ekrana, pa ih prosto ignorise i normalno
    pokrece GUI) - ta druga kopija ostaje da stoji prazna, dok PRVA
    (originalna) kopija ostaje zaglavljena u subprocess.run() cekajuci
    podproces koji se nikad sam ne zavrsava. Otud tacno ono sto je
    korisnik prijavio.

    ISPRAVKA: window_capture.py sada, SAMO kad je frozen (getattr(sys,
    "frozen", False)), pokrece [sys.executable, "--capture-worker",
    <isti argumenti kao pre>] - tj. ponovo pokrece ISTI .exe, ali sa ovim
    posebnim flagom. Ovde ga hvatamo NAJPRE, PRE bilo kakvog Qt/PySide6
    importa (namerno - vidi napomenu u main() ispod ZASTO je bitno da se
    ovo desi pre Qt-a), i prosledjujemo direktno capture_worker.py-jevom
    main()-u, uklanjajuci SAMO sam "--capture-worker" flag iz sys.argv
    (capture_worker.main() ocekuje TACNO 6 argumenata posle imena
    skripte/programa - vidi tamo).

    CETRDESETSESTA GRESKA (nadovezuje se na CETRDESETPETA GRESKA iznad -
    korisnikov izvestaj da je prevod, posle te ispravke, POCEO da radi ali
    "deluje sporo/kasni"): PyInstaller "--splash" ekran (dodat da resi
    ODVOJEN problem - 10-15 sekundi tisine pri PRVOM pokretanju .exe-a,
    vidi napomenu u main() ispod) prikazuje se automatski pri SVAKOM
    pokretanju .exe-a, bez izuzetka - ukljucujuci i OVAJ, "--capture-worker"
    poziv, koji se ponavlja svaka ~3 sekunde tokom prevodjenja. Zatvaramo
    ga OVDE, kao BAS PRVU liniju, da bi eventualni bljesak splash ekrana
    za ovaj kratkotrajni poziv bio sto krace primetan (u praksi, uz
    "--onedir" pakovanje umesto "--onefile" - vidi BUILD.md - i samo
    pokretanje .exe-a je brzo, pa se ovo svodi na zanemarljivo kratak
    trenutak, ne na vidljivo treperenje svaka 3 sekunde). Vidi
    _close_splash_screen() ispod za detalje samog mehanizma."""
    _close_splash_screen()

    from capture.capture_worker import main as capture_worker_main

    sys.argv = [sys.argv[0]] + sys.argv[2:]
    capture_worker_main()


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


def _close_splash_screen():
    """CETRDESETSESTA GRESKA (korisnikov izvestaj: posle pokretanja .exe-a,
    10-15 sekundi nema NIKAKVE naznake da se program pokrenuo - PyInstaller
    "--onefile" u tom vremenu raspakuje ceo, par stotina MB veliki paket u
    privremeni folder, PRE nego sto ijedna linija Python koda uopste pocne
    da se izvrsava, pa taj deo ne moze da se "popravi" iz same aplikacije -
    vidi BUILD.md za pravi koren-uzrok fix, "--onedir" pakovanje umesto
    "--onefile", koje raspakivanje izbegava u potpunosti).

    Za deo koji I DALJE ostaje (uvoz PySide6/onnxruntime posle pokretanja),
    koristimo PyInstaller-ov ugradjen "--splash" mehanizam (vidi BUILD.md) -
    bootloader prikaze splash.png sliku SKORO ODMAH, jos pre nego sto ovaj
    fajl uopste pocne da se izvrsava, i ostaje prikazan sve dok mu eksplicitno
    ne kazemo da se zatvori (ovde, netom pre window.show()).

    "pyi_splash" modul POSTOJI samo kad je aplikacija upakovana SA "--splash"
    flagom - u obicnom pokretanju iz izvora (`python src/main.py`), kao i u
    .exe buildu BEZ tog flaga, import ovde jednostavno ne uspe i tiho
    nastavljamo dalje (bez ikakvog vidljivog efekta) - zato je bezbedno da
    ovaj poziv UVEK bude na istom mestu, bez potrebe da main.py uopste zna
    da li je splash konfigurisan."""
    try:
        import pyi_splash

        pyi_splash.close()
    except Exception:
        pass


def main():
    # MORA da bude PRVA provera u main(), PRE svakog Qt/PySide6 importa -
    # vidi opsiran komentar u _run_as_capture_worker() iznad. Ako bismo
    # PySide6 uvezli PRE ove provere, sam import bi mogao da inicijalizuje
    # Qt/COM kao nusprodukt, bas ono sto odvajanje u poseban proces treba
    # da izbegne (vidi napomenu #2 na vrhu window_capture.py).
    if len(sys.argv) > 1 and sys.argv[1] == "--capture-worker":
        _run_as_capture_worker()
        return

    _lower_process_priority()

    from PySide6.QtWidgets import QApplication

    from gui.main_window import MainWindow

    app = QApplication(sys.argv)

    window = MainWindow()
    window.show()

    # Splash ekran (ako je konfigurisan - vidi _close_splash_screen) se
    # zatvara TEK OVDE, netom posto je stvarni GUI prozor spreman da se
    # prikaze - ostaje vidljiv kroz CEO period uvoza PySide6/onnxruntime i
    # konstrukcije MainWindow-a, tacno period koji je korisnik prijavio kao
    # "tih" period bez ikakve naznake da se nesto desava.
    _close_splash_screen()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
