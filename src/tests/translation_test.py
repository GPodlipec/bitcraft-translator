"""
Test skript za novi modul src/translation/translator.py - NE koristi jos
hvatanje/OCR (to je vec potvrdjeno da radi) - testiramo SAMO logiku
prevoda, na rucno pripremljenim primerima redova (uzeti iz stvarnih
snimaka chata koje smo do sad videli u testiranju), da potvrdimo:

    1. Da li se metapodaci (vreme/kanal/posiljalac) tacno cuvaju
       netaknuti.
    2. Da li se zagrade USRED poruke (npr. link na predmet) tacno cuvaju
       (ne prevode se, ostaju na svom mestu).
    3. Da li red koji je VEC na ciljnom jeziku (srpski) ostaje
       (priblizno) nepromenjen.
    4. Da li ceo mehanizam radi na "normalnim" engleskim recenicama.

VAZNO: ovo zahteva internet konekciju (Google Translate preko
deep-translator biblioteke). Instaliraj prvo:

    pip install deep-translator

Pa pokreni:
    python src/tests/translation_test.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from translation.translator import ChatTranslator

# Primeri redova - kombinacija stvarnih formata koje smo vec videli u
# testiranju (obican kanal, whisper poslat/primljen, red sa zagradama
# USRED poruke, i red koji je vec na ciljnom jeziku).
SAMPLE_LINES = [
    "[06.51] [Solo] [Lipec] How are you? Need any help?",
    "[06.49] [Solo] [Sorachii] added 1.1k t2 flowers to the settlement",
    "[07.24] To [SonGokuBlack] thnx for info - what is his price?",
    "[07.26] [SonGokuBlack] whispers nw, it's 20 per map",
    "[11.49] [Solo] [Lipec] [Crab Rolls]",
    "[07.58] [Solo] [EreckDragonflame] im not doing too bad, just stocking up dragonspire. hbu?",
    "[09.40] [Local] [Lipec] testiramo za šdčćž i ostale karaktere",
    "[08.01] [Solo] [Artameful] mainly cuz im pretty busy with classes and irl, check my [Iron Pickaxe] though",
]


def main():
    print("Pokrecem ChatTranslator (ciljni jezik: sr)...")
    translator = ChatTranslator(target_language="sr")

    print("-----------------------------")
    for line in SAMPLE_LINES:
        translated = translator.translate_line(line)
        print(f"ORIGINAL:  {line}")
        print(f"PREVOD:    {translated}")
        print()


if __name__ == "__main__":
    main()