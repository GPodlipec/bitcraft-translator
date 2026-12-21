"""Centralizovana verzija aplikacije.

Ovo je JEDINO mesto gde se drzi trenutni broj verzije - main_window.py ga
uvozi za naslov prozora, a build/dokumentacija (BUILD.md, CHANGELOG.md)
referencira ovu vrednost rucno (projekat nema automatizovan release
proces/CI koji bi ovo sam sinhronizovao).

Sistem verzionisanja: prosto MAJOR.MINOR.PATCH (nalik semantic versioning-u,
ali bez stroge SemVer specifikacije - rucno odrzavano).

  - MAJOR se povecava za velike, "prekretnicke" izmene (npr. 1.0.0 je bila
    prva zvanicna "stabilna" verzija posle duzeg perioda ad-hoc log-analize
    i ispravki bez formalnog obelezavanja verzije).
  - MINOR se povecava kada se doda nova funkcionalnost vidljiva korisniku
    (npr. nova opcija u UI-ju).
  - PATCH se povecava za manje ispravke (npr. nova OCR-greska-ispravka u
    recniku, sitna korekcija ponasanja) koje ne dodaju novu funkcionalnost.

Vidi CHANGELOG.md (u korenu projekta) za istoriju izmena po verzijama.
"""

APP_VERSION = "1.2.2"
