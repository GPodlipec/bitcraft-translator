"""
DIJAGNOSTICKI skript (NIJE deo aplikacije, ne dira nista, samo ISPISUJE
informacije) - pokreni ga OVDE, u istom venv-u, jednom, i posalji mi ceo
izlaz.

ZASTO: OCR trenutno pokrece CEO pipeline (detekcija + prepoznavanje) TRI
PUTA zaredom za svaki snimak (podrazumevani + latin + cirilicni model -
vidi ocr/multi_recognizer.py) - iako je DETEKCIJA (gde se tekst nalazi na
slici) ISTA sva tri puta, samo PREPOZNAVANJE (koja slova su to) razlikuje
modele. Kad bi mogli da izvucemo iz rapidocr_onnxruntime paketa detekciju
kao ODVOJEN korak i pokrenemo je SAMO JEDNOM, a prepoznavanje i dalje tri
puta (na vec pronadjenim, ISECENIM delovima slike, sto je MNOGO jeftinije
od detekcije na celoj slici) - to bi moglo ozbiljno da smanji CPU
opterecenje (i samim tim "kocenje" igre) bez gubitka tacnosti.

PROBLEM: nacin na koji je rapidocr_onnxruntime paket iznutra sastavljen
(imena atributa/metoda) NIJE zvanicno garantovan izmedju verzija paketa -
za razliku od intra_op_num_threads/inter_op_num_threads (to JESU
dokumentovani, javni parametri, vec bezbedno koriscena) - zato ovaj
skript PRVO proverava STVARNO INSTALIRANU verziju na TVOJOJ masini, pre
nego sto bilo sta menjamo, da ne bismo pogodili pogresno ime i time
SLOMILI OCR koji trenutno radi.

Ne treba da razumes izlaz - samo pokreni i posalji mi ga celog:

    python diagnose_rapidocr.py
"""

import inspect


def main():
    try:
        import rapidocr_onnxruntime
    except Exception as exc:
        print(f"NIJE USPELO da se ucita rapidocr_onnxruntime: {exc!r}")
        return

    print("rapidocr_onnxruntime fajl:", getattr(rapidocr_onnxruntime, "__file__", "?"))
    version = getattr(rapidocr_onnxruntime, "__version__", None)
    print("rapidocr_onnxruntime verzija (ako je dostupna):", version)

    from rapidocr_onnxruntime import RapidOCR

    print()
    print("--- RapidOCR.__init__ signatura ---")
    try:
        print(inspect.signature(RapidOCR.__init__))
    except Exception as exc:
        print("(nije uspelo):", exc)

    print()
    print("--- RapidOCR.__call__ signatura ---")
    try:
        print(inspect.signature(RapidOCR.__call__))
    except Exception as exc:
        print("(nije uspelo):", exc)

    print()
    print("--- Pravimo JEDNU probnu instancu (ovo ce ucitati modele - par sekundi) ---")
    engine = RapidOCR()

    print()
    print("--- SVI atributi instance koji NE pocinju sa '_' ---")
    for name in sorted(dir(engine)):
        if name.startswith("_"):
            continue
        try:
            value = getattr(engine, name)
        except Exception as exc:
            value = f"<greska pri citanju: {exc!r}>"
        print(f"  {name}: {type(value)} = {value!r}"[:200])

    print()
    print("--- Trazimo poznata imena za detekciju/klasifikaciju/prepoznavanje ---")
    candidates = [
        "text_det", "text_detector", "text_detection",
        "text_cls", "text_classifier",
        "text_rec", "text_recognizer", "text_recognition",
    ]
    for name in candidates:
        present = hasattr(engine, name)
        print(f"  hasattr(engine, {name!r}) = {present}")

    print()
    print("--- Izvorni kod __call__ metode (da vidimo TACAN redosled poziva) ---")
    try:
        print(inspect.getsource(RapidOCR.__call__))
    except Exception as exc:
        print("(nije uspelo):", exc)

    print()
    print("GOTOVO - posalji mi CEO ovaj izlaz.")


if __name__ == "__main__":
    main()
