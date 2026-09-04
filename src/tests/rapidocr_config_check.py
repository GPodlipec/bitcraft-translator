"""
Dijagnosticki skript - NE menja nista, samo ispisuje kako je tvoja
instalirana verzija paketa 'rapidocr_onnxruntime' podesena (config.yaml
fajl(ovi) koji su deo paketa).

Zasto ovo radimo: da bismo dodali podrsku za srpska slova (sdjccz/SDJCCZ)
i druge jezike, moramo da zamenimo model za PREPOZNAVANJE teksta (rec) sa
podrazumevanog kineskog/engleskog modela na model koji podrzava "latin"
skup slova (koji, prema zvanicnoj PaddleOCR dokumentaciji, pokriva i
srpski - latinica). To se radi izmenom config.yaml fajla unutar paketa,
ali tacna imena polja (model_path, keys_path i sl.) mogu se razlikovati
izmedju verzija paketa - zato prvo proveravamo TVOJ stvarni fajl, umesto
da nagadjamo (isto kao sto smo ranije naucili iz "KeyError: model_path"
greske).

Pokreni ovo iz aktiviranog venv-a:
    python src/tests/rapidocr_config_check.py

I posalji mi kompletan ispis.
"""

import os

import rapidocr_onnxruntime


def main():
    pkg_dir = os.path.dirname(rapidocr_onnxruntime.__file__)
    print(f"Paket 'rapidocr_onnxruntime' se nalazi u:\n  {pkg_dir}\n")

    try:
        import importlib.metadata as importlib_metadata
        version = importlib_metadata.version("rapidocr_onnxruntime")
        print(f"Instalirana verzija: {version}\n")
    except Exception as exc:
        print(f"(Nisam uspeo da ocitam verziju: {exc})\n")

    found_any = False
    for root, dirs, files in os.walk(pkg_dir):
        for fname in files:
            if fname == "config.yaml":
                found_any = True
                path = os.path.join(root, fname)
                print(f"=== {path} ===")
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        print(fh.read())
                except Exception as exc:
                    print(f"(Ne mogu da procitam fajl: {exc})")
                print()

    if not found_any:
        print("Nije pronadjen nijedan config.yaml fajl unutar paketa.")

    print("Struktura foldera paketa (samo imena, radi orijentacije):")
    for root, dirs, files in os.walk(pkg_dir):
        depth = root[len(pkg_dir):].count(os.sep)
        indent = "  " * depth
        print(f"{indent}{os.path.basename(root) or root}/")
        for fname in files:
            print(f"{indent}  {fname}")


if __name__ == "__main__":
    main()
