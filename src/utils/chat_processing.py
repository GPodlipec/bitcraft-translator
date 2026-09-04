"""
Deljena logika za obradu OCR rezultata chata - izdvajanje boje reda i
"dedup" (izbegavanje ponovnog ispisivanja vec vidjenih redova). Ovo je
ISTA logika koja je vec potvrdjena zivim testiranjem u
src/tests/watcher_test.py, src/tests/ocr_test.py i
src/tests/translation_window_test.py - ovde je IZDVOJENA u zajednicki
modul da se prava aplikacija (src/gui/main_window.py) ne bi oslanjala na
kod iz test skripti, i da se ista logika ne bi cetvrti put kopirala.
"""

import difflib
import re
from collections import Counter

import numpy as np

from ocr.timestamp_tracker import LOOSE_TIMESTAMP_RE, _resolve_digits

# Koliko uzastopnih "potpunih promasaja" (0% preklapanja sa prethodnim
# redovima) mora da se desi pre nego sto se prihvati kao STVARNA velika
# promena (npr. chat je ocisc/scroll-ovan) - vidi src/tests/watcher_test.py
# za punu istoriju zasto je ovo potrebno (jedan los OCR snimak inace moze
# trajno da "otruje" dedup osnovu - videli smo ovo uzivo na testu).
MISMATCH_CONFIRM_COUNT = 2

# Prag slicnosti (0-1) iznad kog se dva reda smatraju "istim" redom -
# nije potrebno 100% poklapanje jer OCR moze da procita isti red malo
# drugacije iz snimka u snimak (npr. jedno slovo).
SIMILARITY_THRESHOLD = 0.82

# Koliki DEO preklapajuceg prozora (0-1) sme da "promasi" fuzzy poklapanje
# (vidi _similar/SIMILARITY_THRESHOLD gore) a da se ceo prozor I DALJE
# prihvati kao ISPRAVNO poravnanje (isti vec vidjeni redovi, samo par
# ocitano sa vise OCR suma u ovom konkretnom snimku) - vidi
# find_new_start_index ispod za punu pricu zasto je ovo dodato NAKON
# testiranja u OBICNOJ (ne namerno otezanoj) upotrebi: kod duzeg,
# vecinski nepromenjenog chata (17+ vidljivih redova), i SAMO JEDAN
# nepoklopljen red je rusio poklapanje CELOG prozora (stari kod je
# zahtevao 100% poklapanje SVIH redova u prozoru odjednom) - sto je
# dovodilo do toga da se CEO taj blok tretira kao "sasvim nova"
# sadrzaja i ponovo ispisuje kao [NOVO], iako je vec bio ispisan
# (potvrdjeno na stvarnom testu - isti blok od ~17 redova se ponovo
# ispisao kao [NOVO] po 5-6 puta zaredom).
MAX_WINDOW_MISMATCH_RATIO = 0.25

# Oblik "pravog" pocetka chat poruke u ovoj igri - vreme, pa kanal, pa
# ime posiljaoca, sve u zagradama, zaredom (npr. "[16.53] [Region]
# [Lipec] poruka..."). Koristi se u merge_wrapped_lines ispod da se
# odbaci UI sum koji slucajno pocinje necim nalik vremenskoj oznaci, ali
# nema ostatak prave strukture - vidi napomenu tamo za punu pricu.
#
# TRECA (igrac) grupa NAMERNO ne dozvoljava razmak unutra (za razliku od
# prve dve) - potvrdjeno na stvarnom testu: kad OCR PROMASI zatvorenu
# zagradu posle imena igraca I usput negde dalje u tekstu poruke
# pogresno procita neki karakter kao "]" (npr. "with" -> "wit]"), regex
# bi inace "pohlepno" protegao TRECU grupu preko CELE poruke (jer
# "[^\[\]]*" dozvoljava razmake), pa bi cela poruka zavrsila UNUTAR
# imena igraca - ostajuci bez ikakvog tela poruke za prevod (prikazuje
# se sirov, neprevedeni tekst). Poznata imena igraca u ovoj igri nemaju
# razmake (BenderOver, CarissaTheEvil, Sorachii, ...) - poznata imena
# KANALA ponekad IMAJU (npr. "AFK Legends", "Looking For Group"), zato
# je ogranicenje SAMO na trecoj grupi.
_CHAT_HEADER_RE = re.compile(r"^\s*\[[^\[\]]*\]\s*\[[^\[\]]*\]\s*\[[^\[\]\s]*\]")

# MINIMALNO zaglavlje - SAMO dve zagrade zaredom (npr. "[Region] [Lipec]"
# BEZ vremena, ili "[16.53] [Wisp]" - vidi "SESTA GRESKA" ispod za Wisp
# slucaj) - korisnikov zahtev posle stvarnog testa gde je OCR region
# povremeno "video kroz" pozadinu chat prozora u UI panele igre (tooltip
# predmeta, listu clanova gilde, tajmer za sakupljanje) koji NEMAJU NIKAKVU
# zagradu na pocetku (npr. "management", "Tree", "Lipec" kao samostalan,
# plutajuci red) - takvi redovi NIKAD ne smeju da postanu (ili da se
# nalepe na) "prava" poruka. Vreme je NAMERNO opciono ovde (za razliku od
# _CHAT_HEADER_RE iznad, koje trazi SVE TRI) - dovoljno je da OCR uhvati
# BAR kanal+ime (ili kanal+"Wisp" telo poruke) da bismo red racunali kao
# poruku, cak i kad je vreme u potpunosti izgubljeno.
#
# SEDAMNAESTA GRESKA (korisnikov terminalski izvestaj - SVAKA poruka u
# kanalu "AFK Legends" je NESTAJALA u potpunosti, bez ijednog traga u
# izlazu - ni [NOVO], ni obicno, ni ijedna DIJAGNOSTIKA linija - iako je
# OCR ocigledno ISPRAVNO citao te redove, vidi screenshot stvarnog chata
# nasuprot praznom overlay-u): DRUGA grupa ispod (koja u ovom
# DVO-zagradnom obliku moze predstavljati ILI kanal ILI ime, zavisno da
# li je vreme uhvaceno) je NAMERNO iskljucivala razmake
# (`[^\[\]\s]*`) - ispravno za IME (nikad nema razmak), ali POGRESNO za
# KANAL: fajl VEC pominje (napomena uz TRECA grupu u _CHAT_HEADER_RE
# iznad) da neki NAZIVI KANALA imaju razmak - "AFK Legends", "Looking
# For Group" - ali ta napomena se odnosila SAMO na _CHAT_HEADER_RE
# (koji ispravno dozvoljava razmak u SVOJOJ drugoj/kanal grupi, `[^\[\]]*`
# bez `\s` iskljucenja). _MIN_CHAT_HEADER_RE ovde je greskom kopirao
# ogranicenje sa TRECE (ime) grupe umesto da prati DRUGU (kanal) grupu.
# Rezultat: red "[06.37] [AFK Legends] [Lipec] ..." NIKAD ne pogadja ni
# vreme+kanal (razmak u "AFK Legends" prekida DRUGU grupu), pa
# has_min_header ostaje False za SVAKU poruku u ovom (i svakom drugom
# kanalu sa razmakom u imenu) - merge_wrapped_lines je onda BEZBEDNO, ali
# POGRESNO, odbacuje u potpunosti (isti mehanizam kao SESNAESTA GRESKA,
# drugi uzrok).
#
# Ispravka: DRUGA grupa sada dozvoljava razmake kao i PRVA (`[^\[\]]*`),
# ALI NEGRAMZIVO (`*?`, "lazy") umesto gramzivo - ovo je BITNA razlika
# (ne samo kozmeticka): ova grupa je POSLEDNJA u samom regex-u (nista je
# ne "sidri" sa desne strane, za razliku od DRUGE grupe u _CHAT_HEADER_RE
# koju sidri TRECA grupa iza nje) - grAMZIVO `*` bi pokusalo da potrosi
# SVE do POSLEDNJE "]" bilo gde dalje u celom redu (ukljucujuci slucajno
# pogresno procitano "]" duboko unutar SAME poruke), pogresno
# protezuci "kanal" preko cele poruke. Negramzivo `*?` proba
# NAJKRACI mogusi sadrzaj prvo (tacno do PRVE sledece "]"), sto je
# tacno zeljeno ponasanje - isto pouzdano kao i pre za obicna imena bez
# razmaka (npr. "Lipec"), a SADA ispravno radi i za nazive kanala sa
# razmakom.
_MIN_CHAT_HEADER_RE = re.compile(r"^\s*\[[^\[\]]*\]\s*\[[^\[\]]*?\]")

# SESNAESTA GRESKA (korisnikov terminalski izvestaj - "ty" od Lipec-a
# dosledno NEDOSTAJE iz prevoda, uprkos ponovljenim "[DIJAGNOSTIKA
# granicni ...]" ispisima koji pokazuju da je OCR SKORO uhvatio ceo red
# svaki put): stvaran uzrok je zatvorena uglasta zagrada "]" koju OCR
# POVREMENO pogresno procita kao drugi karakter, umesto da je uopste ne
# vidi. Potvrdjeno na VISE stvarnih primera u razlicitim ciklusima ZA
# ISTI red ("[12.16][Solo][Lipec] ty"):
#   '[12. 161[solo1[lipec]y'   - "]" -> "1" (DVA puta u istom redu)
#   '[12 16] [solol [Lipec] ty' - "]" -> "l" (nalepljeno na "solo")
#   '[12.16][Solol[Lipec] ty'   - "]" -> "l" (isto, bez razmaka)
# i na DRUGOM redu u istom izvestaju:
#   '[12. 40] [Regioni[starzy] o/' - "]" -> "i" (nalepljeno na "Region")
# Otvorena zagrada "[" je u SVIM ovim primerima (i u celoj dosadasnjoj
# istoriji testiranja) procitana TACNO - problem je ISKLJUCIVO kod "]".
# Zajednicko svim ovim gresno procitanim karakterima (1, l, i, j - videno
# u razlicitim ciklusima, verovatno jos ima) je da imaju tanku,
# uglavnom vertikalnu crtu slicnu obliku "]" kad se OCR-uje na malom,
# antialiasovanom tekstu igre - GREEDY zamena karaktera, ne gubitak.
#
# Kako STROGI _MIN_CHAT_HEADER_RE iznad zahteva BUKVALNO "]", ovakav red
# NIKAD ne pogodi zaglavlje - a merge_wrapped_lines ispod, kad zaglavlje
# ne pogodi NISTA (ni ovo, ni whisper oblik), red NEMA NA STA da se
# nadoveze (merged_texts moze biti prazan u tom trenutku ciklusa) i
# BEZBEDNO ga odbacuje u potpunosti - poruka NIKAD ne stigne do korisnika,
# BEZ IKAKVOG traga u izlazu (ni [NOVO], ni obicno) - otuda "tiho"
# nestajanje kratkih poruka.
#
# Odbrana: _MIN_CHAT_HEADER_RE_LOOSE ispod je IDENTICNA strukturna
# provera (dve zagrade zaredom), ALI dozvoljava da GRANICA (karakter koji
# zatvara zagradu) bude BILO "]" BILO jedan od poznatih "]"-nalik
# karaktera (_BRACKET_CLOSE_LOOKALIKES) - SAMO ako se ta granica nalazi
# TACNO tamo gde bi prava zatvorena zagrada morala biti (neposredno pre
# sledece otvorene "[", uz opcioni razmak) - regex motor ovo prirodno
# osigurava (backtracking nad `[^\[\]]*` grupom bira TACNO tu poziciju
# jer PATTERN mora uspesno da se nastavi do sledeceg "["). Ovo je
# NAMERNO probano TEK kao rezervna opcija KAD strogi _MIN_CHAT_HEADER_RE
# vec NIJE pogodio (vidi has_min_header u merge_wrapped_lines ispod) - da
# normalne, ispravno OCR-ovane poruke ostanu potpuno nepromenjene, bez
# ikakvog dodatnog rizika. Otvorena "[" OSTAJE strogo bukvalna (nikad
# nije zabelezena pogresno procitana ni na jednom stvarnom testu do sada)
# - sirimo toleranciju SAMO tamo gde stvarno postoji dokazan problem.
#
# REGRESIJA, NADJENA NA SLEDECEM STVARNOM TESTU POSLE PRVE VERZIJE OVOG
# FIKSA (korisnikov terminalski izvestaj - "Solo" se pretvorio u "So]o"
# u VISE redova, npr. "[12.16] [so]o [Durinar] Imam neke mape"): prva
# verzija ovog regexa NIJE zahtevala da ]-nalik karakter bude NA KRAJU
# reci (samo da ga NEKAD prati sledeca "[" - ali to ne mora biti ODMAH).
# Kad je STVARNA zatvorena zagrada iza "Solo" u potpunosti IZGUBLJENA
# (ne pogresno procitana KAO nesto, nego je NEMA NIGDE), regex je
# backtrack-ovao UNUTAR same reci "Solo" i "pronasao" slovo "l" (koje je
# TU sasvim obicno slovo, deo imena kanala, ne pokusaj OCR-a da napise
# zagradu) kao "granicu", jer nista u prvoj verziji nije sprecavalo
# granicu da bude USRED reci. Ispravka: ]-nalik karakter (NE i bukvalno
# "]", koje ostaje bezuslovno prihvaceno kao i do sada) se prihvata SAMO
# kad ga ODMAH (bez razmaka izmedju) prati razmak, "[" ili kraj reda -
# tj. SAMO kad stvarno zavrsava "rec", ne kad je usred nje. _BOUNDARY_RE
# ispod ovo izrazava kao (?:doslovno "]" | ]-nalik SA lookahead-om).
# Svi stvarni primeri koji su naveli na OVAJ fiks i dalje uspesno
# pogadjaju (granica im je uvek odmah pred "[" ili razmakom - videno na
# testu), a "So"+"l"+"o [Durinar]" sada VISE NE pogadja (posle "l" ide
# obicno slovo "o", ne razmak/[/kraj) - red se vraca na STARO, bezbedno
# ponasanje (odbacuje se, kao i pre celog ovog fiksa) umesto da se
# pogresno iskrivi.
#
# Grupe (koriste se u _normalize_bracket_lookalikes ispod da se labavo
# pogodjeno zaglavlje VRATI u ISPRAVAN oblik pre nego sto krene dalje kroz
# ostatak programa - extract_channel_name/get_channel_color/_split_header_message/
# translator.py svi ocekuju BUKVALNO "]", ne "]"-nalik karakter):
#   1 = sve DO granice prve zagrade (npr. "[12. 16")
#   2 = sama granica prve zagrade ("]" ili nalik)
#   3 = razmak + otvorena druga zagrada + sadrzaj (npr. " [solo")
#   4 = sama granica druge zagrade
#
# SEDAMNAESTA GRESKA - vidi napomena uz _MIN_CHAT_HEADER_RE iznad (ISTI
# uzrok/ispravka, samo za labavu ]-nalik verziju): treca grupa ispod
# (sadrzaj DRUGE zagrade - kanal ili ime) sada isto dozvoljava razmake,
# NEGRAMZIVO (`*?`), da bi nazivi kanala sa razmakom (npr. "AFK Legends")
# ispravno pogodili i kad je USTO njihova zatvorena zagrada OCR-ovana kao
# "]"-nalik karakter, ne samo kad je to jedini problem.
_BRACKET_CLOSE_LOOKALIKES = "1lij"
_BOUNDARY_RE_PART = (
    r"(?:\]|[" + _BRACKET_CLOSE_LOOKALIKES + r"](?=[\s\[]|$))"
)

# TRIDESETA GRESKA (korisnikov terminalski izvestaj - ista stvarna poruka
# "[X.XX][Region][Lipec] 'ello o/" jednom prikazana kao "'ello o/", drugi
# put (razlicit OCR prolaz) kao POGRESNO SADRZANA "'it o/" - Google je
# dekontekstualizovan fragment "'ello" transliterisao u SASVIM DRUGU rec):
# stvaran tekst je bio "[12.13][Region][Lipeci'ello o/" - "]" posle imena
# procitano kao "i" (poznat fenomen, DVADESETCETVRTA GRESKA), ALI ovog
# puta OCR NIJE uhvatio razmak izmedju imena i poruke ("Lipeci'ello", ne
# "Lipeci 'ello") - obican _BOUNDARY_RE_PART iznad NAMERNO zahteva da
# ]-nalik karakter bude ODMAH ispred razmaka/[ /kraja reda (SESNAESTA
# GRESKA regresija - sprecava da se obicno SLOVO usred reci pogresno
# prepozna kao granica) - "i" u "Lipeci'ello" NE ispunjava taj uslov (posle
# njega ide "'", ne razmak), pa _CHAT_HEADER_RE_LOOSE ne pogodi TRECU
# (imensku) granicu uopste - _split_header_message onda pada na labaviji
# _MIN_CHAT_HEADER_RE (samo vreme+kanal), ostavljajuci "[Lipeci'ello o/"
# CEO kao "poruka" za poredjenje - dva OCR prolaza ISTE stvarne poruke sa
# RAZLICITIM osteceenjem imena (Lipeci'ello vs Lipec]'ello) tako vise
# uopste NEMAJU uporedivo zaglavlje, pa dedup ne moze da ih prepozna kao
# istu poruku - otuda i duplikat I (kao posledica slanja "[Lipeci'ello" u
# CELOSTI, bez konteksta imena, na prevod) nepouzdan/pogresan prevod.
#
# Ovo je RAZLICITO od DVADESETCETVRTA GRESKA slucaja ("[Lipeci'elld" BEZ
# ikakvog razmaka NIGDE u ostatku) - tamo "nema razmaka nigde" pouzdano
# znaci da je OCR verovatno izgubio I ostatak poruke, pa je bezbedno
# odbaciti CELU poruku (merge_wrapped_lines nivo). OVDE poruka IMA razmak
# KASNIJE (npr. "'ello o/" - razmak pre "o/") - dokaz da je OCR uhvatio
# STVARNE reci poruke, samo je razmak IZMEDJU IMENA I PRVE RECI izgubljen
# - potpuno drugaciji, ranije nepokriven slucaj (dedup/poredjenje nivo, ne
# prihvatanje/odbacivanje nivo).
#
# Ispravka: NOVA, ODVOJENA granica-varijanta SAMO za TRECU (imensku)
# granicu u _CHAT_HEADER_RE_LOOSE - dodaje apostrof kao DODATNI dozvoljen
# karakter NEPOSREDNO posle ]-nalik karaktera (uz postojece razmak/[ /kraj
# reda). NAMERNO odvojena od _BOUNDARY_RE_PART (koji ostaje NEPROMENJEN i
# i dalje se koristi za PRVE DVE granice I za _THIRD_BRACKET_ANY_CLOSE_RE
# DVADESETCETVRTA GRESKA proveru) - da se NE oslabi ta odvojena, vec
# dokazano korisna zastita (koja NAMERNO zahteva "bar negde razmak" da bi
# prihvatila poruku uopste). _CHAT_HEADER_RE_LOOSE se koristi ISKLJUCIVO u
# _split_header_message, koji se ISKLJUCIVO koristi u _lines_match/
# _dedup_near_miss_ratio (potvrdjeno grep-om) - siguran, lokalizovan domet
# ove izmene, bez uticaja na prihvatanje/odbacivanje poruka.
_BOUNDARY_RE_PART_NAME_CLOSE = (
    r"(?:\]|[" + _BRACKET_CLOSE_LOOKALIKES + r"](?=[\s\['" + r"]|$))"
)

_MIN_CHAT_HEADER_RE_LOOSE = re.compile(
    r"^(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*\[[^\[\]]*?)(" + _BOUNDARY_RE_PART + r")"
)


# DVADESETDRUGA GRESKA (korisnikov stvaran terminalski izvestaj - ISTA
# poruka prikazana i prevedena DVA (pa i TRI) puta): korisnik je poslao
# jednu poruku od dva reda ("my screen was frozen... / was frozen lol").
# Prvi OCR prolaz je uhvatio SAMO prvi red i ISPRAVNO zatvorenu trecu
# (ime) zagradu - "[18.06][solo] [lipec] my screen was frozen...". Drugi
# prolaz je uhvatio OBA reda, ALI je ovog puta zatvorena zagrada posle
# imena OCR-ovana kao slovo "l" nalepljeno na ime (SESNAESTA/SEDAMNAESTA
# GRESKA fenomen, ISTI uzrok, ALI ovde na TRECOJ, ne prvoj/drugoj granici)
# - "[18.06] [solo][Lipecl my screen was frozen...". Isti fenomen
# potvrdjen i na "T3 flowers done" od igraca Feory (prikazano/prevedeno
# DVA puta, sa "[Feory]" pa "[Feoryl").
#
# STA SE DESAVA: _split_header_message ispod PRVO proba _CHAT_HEADER_RE
# (zahteva SVE TRI zagrade doslovno zatvorene) - kad TRECA zagrada nije
# doslovno zatvorena (nas slucaj), taj pokusaj promasi u potpunosti, pa
# se PRE ovog fiksa odmah palo na _MIN_CHAT_HEADER_RE (SAMO DVE zagrade) -
# sto znaci da se "zaglavlje" za poredjenje odjednom skratilo sa "[vreme]
# [kanal] [ime]" na SAMO "[vreme] [kanal]", dok se CEO ostatak (ukljucujuci
# NEDOVRSENO "[ime" sa nalepljenim "l") preselio u "poruku". Kad se
# _lines_match onda uporedi PRVI (puno zaglavlje) i DRUGI (skraceno
# zaglavlje + "[ime" u telu) prolaz - ZAGLAVLJA vise NISU dovoljno slicna
# (jedno ima "[lipec]" na kraju, drugo ga NEMA), pa cela provera VRACA
# False PRE nego sto uopste stigne do "produzeni/osteceni nastavak"
# provere ispod - koja bi, DA joj se dalo prilike, ISPRAVNO prepoznala
# duzu verziju kao vec vidjenu.
#
# Ispravka: _CHAT_HEADER_RE_LOOSE ispod je ISTA (tri zagrade, imenska
# grupa i dalje bez razmaka) struktura kao _CHAT_HEADER_RE, samo sa ISTOM
# ]-nalik tolerancijom (_BOUNDARY_RE_PART/_BRACKET_CLOSE_LOOKALIKES) koju
# _MIN_CHAT_HEADER_RE_LOOSE vec koristi za PRVE dve granice, sada
# PROSIRENA i na TRECU (ime) granicu. _split_header_message ispod je
# probava ODMAH POSLE strogog _CHAT_HEADER_RE, PRE _MIN_CHAT_HEADER_RE -
# tako da SVE TRI zagrade i dalje ulaze u "zaglavlje" za poredjenje cak i
# kad je bas TRECA granica ]-nalik karakter, ne bukvalno "]" - obe verzije
# gorenavedenog primera sada daju SKORO IDENTICNO zaglavlje ("[18.06]
# [solo] [lipec]" vs "[18.06] [solo][Lipecl", razlika ~14%, iznad praga) i
# ISPRAVNO odvojeno telo poruke, pa se drugi (duzi) prolaz sada ispravno
# prepoznaje kao VEC VIDJENA poruka umesto da se prikazuje (i prevodi) po
# drugi/treci put. NAPOMENA: ako TRECA zagrada NEMA nikakvu granicu
# (ni "]" ni ]-nalik karakter - OCR u potpunosti izgubio ime BEZ ijednog
# tragа, npr. "[19.06][Solo][Feory" bez iceg posle) - ovaj regex je i
# dalje NAMERNO ne pogadja (nema se sta "labavo" prepoznati), taj oblik je
# poseban, jos neresen slucaj (vidi razgovor).
#
# DVADESETSEDMA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - VISE poruka prikazano/prevedeno PO DVA PUTA: "want to sell 2
# epic woven sets" jednom kao "[Region] /camecam66l ..." i ponovo kao
# "[Regionllcamecam66] ..."; "can wear up to t5" jednom kao "[Region]
# istevenbelmontl ..." i ponovo kao "[Regionl/stevenbelmont] ..."; "where
# is the nearest desert..." jednom kao "[Region] ENasiLemak] ..." i
# ponovo kao "[Region] [Nasil.emak] ..."): DOSADASNJA ]-nalik tolerancija
# (SESNAESTA/SEDAMNAESTA/DVADESETDRUGA GRESKA iznad) je pokrivala SAMO
# ZATVORENU granicu svake zagrade - OTVORENA "[" TRECE (ime) zagrade je i
# dalje bila strogo bukvalna (namerno, vidi napomena iznad - do OVOG testa
# NIKAD nije bila zabelezena kao pogresno procitana). Stvaran test SADA
# direktno pokazuje suprotno, na VISE nezavisnih primera: "L" ("LTale]",
# "Lcamecam66]", "Lstevenbelmont]", "LGamecam66l", "LDaras]"), malo "l"
# ("lcamecam66]", nalepljeno odmah uz vec ]-nalik "l" DRUGE zagrade -
# "Regionllcamecam66"), i "/" ("/camecam66l", "Regionl/stevenbelmont") -
# sva tri dosledno na ISTOM mestu (tacno gde TRECA zagrada pocinje), nikad
# usred imena. Kad se OVA (otvorena) granica ne prepozna, _split_header_message
# uopste ne pogodi CEO oblik sa tri zagrade za taj prolaz - "zaglavlje" za
# poredjenje ispadne SKRACENO (samo vreme+kanal, vidi DVADESETDRUGA GRESKA
# iznad za identican mehanizam, ovde na SUPROTNOM kraju iste zagrade), pa
# se ISTA poruka (uhvacena JEDNOM sa ispravno procitanom "[", DRUGI put sa
# ovakvim "["-nalik karakterom) vise ne prepoznaje kao ista - prikaze se
# (i prevede) po drugi put.
#
# Ispravka: TRECA (ime) zagrada u ovom labavom regexu sada, POTPUNO ISTIM
# principom kao vec dokazana ]-nalik tolerancija, dozvoljava i "["-nalik
# karakter (_BRACKET_OPEN_LOOKALIKES) na SVOM mestu, umesto SAMO bukvalne
# "[". Za razliku od zatvorene granice (_BOUNDARY_RE_PART), OVDE NIJE
# potreban dodatni lookahead/granica-provere: pozicija otvorene zagrade je
# vec POTPUNO odredjena strukturom regexa (tacno posle razmaka koji sledi
# DRUGU granicu) - regex motor ovde NE backtrack-uje unutar imena trazeci
# je (za razliku od SESNAESTA GRESKA regresije sa zatvorenom granicom), pa
# nema rizika da se karakter USRED imena pogresno protumaci kao otvorena
# zagrada. PRVE DVE zagrade OSTAJU strogo bukvalne (dokazano pouzdano, bez
# ijednog zabelezenog problema do sada) - sirimo toleranciju SAMO tamo gde
# stvarno postoji dokazan problem, isti princip kao svuda u ovom fajlu.
#
# DVADESETDEVETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - "[LucasR] morning" prikazano DVA PUTA): jedan OCR prolaz je
# procitao "[06.48] [Region]iLucasR] morning" - "i" TACNO na mestu TRECE
# (otvorene) zagrade, isti "tanka vertikalna crta" fenomen kao L/l//, samo
# jos jedan karakter iz iste porodice, dosad neviden na OVOJ (otvorenoj)
# granici. Potvrdjeno testom: cp._lines_match('[06.48] [Region]iLucasR]
# morning', '[06.48] [Region] [LucasR] morning') vracalo False PRE ove
# ispravke (razdvojeno zaglavlje '[06.48] [Region]' + telo 'iLucasR]
# morning' - trece ime uopste nije prepoznato). Isti "i" karakter VEC
# postoji u _BRACKET_CLOSE_LOOKALIKES (SESNAESTA GRESKA) za ZATVORENU
# granicu - ovo ga samo dodaje i na OTVORENU, gde je (kao i za L/l/) rizik
# zanemarljiv iz istog razloga objasnjenog iznad (pozicija strukturno
# fiksirana, bez backtracking-a).
#
# TRIDESETOSMA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj, VISE stvarnih primera ("(Lipec]", "(Xistencel", "(Xistence]"):
# OCR ponekad procita otvorenu uglastu zagradu "[" kao OBICNU malu zagradu
# "(" - vizuelno slicna forma (obe su "kriva vertikalna linija"). Dodato
# ovde ("(") iz istog razloga kao "L/l/i" iznad - VAZNO: ovo SAMO cini da
# _CHAT_HEADER_RE_LOOSE PREPOZNA granicu; STVARNA zamena "(" sa pravom "["
# se desava u _normalize_full_header_bracket_lookalikes ispod (mora
# EKSPLICITNO da zameni karakter, ne samo da ga ostavi - translator.py
# prepoznaje ISKLJUCIVO doslovnu "[", nikad "(").
_BRACKET_OPEN_LOOKALIKES = "L/li("
_CHAT_HEADER_RE_LOOSE = re.compile(
    r"^(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*\[[^\[\]]*?)(" + _BOUNDARY_RE_PART + r")"
    # TRIDESETA GRESKA - vidi napomena uz _BOUNDARY_RE_PART_NAME_CLOSE na
    # vrhu fajla: SAMO ova, TRECA (imenska) granica dodatno dozvoljava
    # apostrof odmah posle ]-nalik karaktera (bez razmaka) - PRVE DVE
    # granice iznad OSTAJU na originalnom _BOUNDARY_RE_PART, nepromenjene.
    r"(\s*[\[" + re.escape(_BRACKET_OPEN_LOOKALIKES) + r"][^\[\]\s]*)(" + _BOUNDARY_RE_PART_NAME_CLOSE + r")"
)


def _normalize_bracket_lookalikes(text):
    """Vidi SESNAESTA GRESKA iznad. Ako strogi _MIN_CHAT_HEADER_RE VEC
    pogadja (nema sta da se popravlja) ili ni labavi _MIN_CHAT_HEADER_RE_LOOSE
    ne pogadja, vraca text NEPROMENJEN. Inace, vraca text sa OBE granice
    zaglavlja (uhvacene u grupama 2 i 4 labavog regexa) zamenjenim
    stvarnim "]" - iskljucivo UNUTAR pogodjenog zaglavlja, NIKAD u
    ostatku poruke (koji moze legitimno sadrzati "1"/"l"/"i"/"j" kao
    obican tekst)."""
    if _MIN_CHAT_HEADER_RE.match(text):
        return text
    match = _MIN_CHAT_HEADER_RE_LOOSE.match(text)
    if not match:
        return text
    return (
        match.group(1) + "]" + match.group(3) + "]" + text[match.end():]
    )


# TRIDESETPETA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj: SEDAM stvarnih primera u JEDNOM logu gde je BAS TRECA (imenska)
# zatvorena zagrada procitana kao ]-nalik karakter ("1"/"l"/"i"/"j") - dok
# su PRVE DVE zagrade (vreme, kanal) OSTALE ispravno procitane, sa pravim
# "]" - npr. "[09.49][solo][Dialotl thats just 1 stafion",
# "[09.46][Local][chibiwolfi think theyr'e just broken",
# "[08.48][solo][sorachil slapping roofs is easy". _normalize_bracket_lookalikes
# iznad VEC resava OVAJ TACAN oblik greske - ALI SAMO kad NEMA STVARNE
# vremenske zagrade ispred (2-zagradni oblik, "[kanal][ime]" - vidi SEDMA
# GRESKA), jer proverava STROGO/LABAVO SAMO na "_MIN_CHAT_HEADER_RE(_LOOSE)"
# (2 zagrade). Ovde IMAMO stvarnu vremensku zagradu ispred (3-zagradni
# oblik) - _normalize_bracket_lookalikes se NIKAD ne pogodi jer prva
# "zagrada" koju bi ona videla je STVARNO vreme, ne kanal - imenska zagrada
# (treca) ostaje potpuno nedirana.
#
# Posledica (ISTA kao TRIDESETCETVRTA GRESKA iznad, drugi mehanizam istog
# ishoda): translator.py::split_message() ne pronalazi STVARNU zatvorenu
# zagradu imena NIGDE dalje u kratkoj poruci, pa cela imenska zagrada
# ZAJEDNO sa porukom zavrsi poslata na Google prevod kao jedna celina -
# ime se ili iskrivi transliteracijom (stvaran primer iz ranijeg izvestaja,
# "chibiwolfi" -> "chibivolfi") ili jednostavno ostane zalepljeno na
# pocetku prevedenog teksta.
#
# Ispravka: ISTI princip kao _normalize_bracket_lookalikes iznad, samo za
# 3-zagradni (vreme+kanal+ime) oblik - koristi VEC POSTOJECU, VEC
# DOKAZANU (mesecima u produkciji, za dedup - vidi DVADESETDRUGA/TRIDESETA
# GRESKA) _CHAT_HEADER_RE_LOOSE masineriju, umesto da se izmislja nova.
# _CHAT_HEADER_RE (strogi) prvo proverava "nema sta da se popravlja" - ako
# VEC pogadja, text se vraca NEPROMENJEN (iste dve prve zagrade OSTAJU
# stroge - ako je BAS vremenska ili kanalska zagrada ostecena, to je
# DRUGI, odvojeno-resavan slucaj, npr. translator.py::fix_channel_brackets
# za kanal). Rizik identican vec prihvacenom riziku _CHAT_HEADER_RE_LOOSE
# (ista, ne nova, ]-nalik tolerancija) - ovde ga samo PRIMENJUJEMO na sam
# tekst, ne samo na dedup-poredjenje.
def _normalize_full_header_bracket_lookalikes(text):
    """Vidi TRIDESETPETA GRESKA iznad. Ako strogi _CHAT_HEADER_RE (3
    zagrade, vreme+kanal+ime, sve sa pravim "]") VEC pogadja, vraca text
    nepromenjen. Inace, vraca text sa SVE TRI granice zaglavlja (uhvacene
    labavim _CHAT_HEADER_RE_LOOSE) zamenjenim stvarnim "]" - iskljucivo
    UNUTAR pogodjenog zaglavlja."""
    if _CHAT_HEADER_RE.match(text):
        return text
    match = _CHAT_HEADER_RE_LOOSE.match(text)
    if not match:
        return text
    # TRIDESETOSMA GRESKA - vidi napomena uz _BRACKET_OPEN_LOOKALIKES
    # iznad: match.group(5) pocinje sa (opcionom belinom pa) SAMIM
    # otvorenim karakterom koji je _CHAT_HEADER_RE_LOOSE prihvatio -
    # doslovna "[" ili neki od L/l/i/( lookalike-a. Ako je vec doslovna
    # "[", ovo ne menja nista (zamena je isti karakter). Ako NIJE (npr.
    # "("), MORA se eksplicitno zameniti pravom "[" - translator.py dalje
    # niz lanac prepoznaje ISKLJUCIVO doslovnu "[" (LEADING_METADATA_RE),
    # nikad lookalike karakter - da ostane neizmenjeno, ime bi i dalje
    # procurilo u prevod uprkos ovoj "popravci".
    name_part = match.group(5)
    stripped_name_part = name_part.lstrip()
    leading_ws = name_part[: len(name_part) - len(stripped_name_part)]
    name_part = leading_ws + "[" + stripped_name_part[1:]
    return (
        match.group(1) + "]" + match.group(3) + "]" + name_part + "]" + text[match.end():]
    )


# TRIDESETSESTA GRESKA (chat_processing.py) - korisnikovo pojasnjenje posle
# stvarnog izvestaja ("[21.42] [Region][Cavbo same. not sure how I feel
# about the change they made" - poslato Google Translate-u KAO CELINA,
# ime "Cavbo" zalepljeno za pocetak poruke): TRIDESETPETA GRESKA iznad
# (_normalize_full_header_bracket_lookalikes/_CHAT_HEADER_RE_LOOSE) MOZE
# da popravi imensku zagradu SAMO ako OCR ostavio NEKI ]-nalik karakter
# (_BRACKET_CLOSE_LOOKALIKES) na mestu zatvorene zagrade. Ovde OCR nije
# ostavio bas NISTA - "Cavbo" se zavrsava obicnim slovom "o", zagrada je
# POTPUNO izgubljena, bez ijednog vizuelnog traga - pa ni labavi
# _CHAT_HEADER_RE_LOOSE ne pogadja treću granicu.
#
# Korisnikovo resenje: razmak NE MOZE biti deo imena igraca (isto pravilo
# vec koristi _HAS_WHITESPACE_RE/DVADESETTRECA GRESKA iznad) - zato je PRVI
# razmak posle otvorene imenske zagrade UVEK pouzdana granica kraja imena,
# BEZ OBZIRA da li je poslednji karakter pre njega ]-nalik ili sasvim
# obicno slovo. Ako JESTE ]-nalik (npr. "Cavboi "), taj karakter se
# ZAMENJUJE pravom "]" (isto kao TRIDESETPETA). Ako NIJE (npr. "Cavbo "),
# prava "]" se samo UBACUJE odmah posle - ne brise se nijedno pravo slovo
# imena.
#
# BEZBEDNOST (kljucno, da se ne bi pokvarile poruke koje POCINJU linkom na
# predmet u igri, npr. "[Fine Hardened Shell Amulet] imam ovaj"): ova,
# znatno labavija provera SME da se primeni SAMO kad je zagrada NEPOSREDNO
# ispred (ona koja bi trebalo da bude kanal) JEDAN OD VEC POZNATIH naziva
# kanala (_KNOWN_CHAT_CHANNELS) - gramatika zaglavlja (vidi DVADESETTRECA
# GRESKA) garantuje da posle poznatog kanala UVEK sledi ime, NIKAD odmah
# telo poruke - isti princip vec koriscen kao ograda u TRIDESETCETVRTA
# GRESKA (_STRAY_CHAR_AFTER_CHANNEL_BRACKET_RE) iznad.
_THIRD_BRACKET_LOST_CLOSE_RE = re.compile(
    r"^(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*[\[" + re.escape(_BRACKET_OPEN_LOOKALIKES) + r"][^\[\]\s]+)(?=\s)"
)


def _normalize_third_bracket_lost_close(text):
    """Vidi TRIDESETSESTA GRESKA iznad. Ako strogi _CHAT_HEADER_RE ili
    labavi _CHAT_HEADER_RE_LOOSE VEC pogadjaju (nema sta da se popravlja,
    ili je vec popravljeno iznad), vraca text nepromenjen. Inace, SAMO ako
    je druga zagrada POZNAT naziv kanala, zatvara trecu (imensku) zagradu
    na prvom razmaku posle nje."""
    if _CHAT_HEADER_RE.match(text):
        return text
    if _CHAT_HEADER_RE_LOOSE.match(text):
        return text
    match = _THIRD_BRACKET_LOST_CLOSE_RE.match(text)
    if not match:
        return text
    channel_text = match.group(3).strip().lstrip("[").strip()
    if channel_text.lower() not in (c.lower() for c in _KNOWN_CHAT_CHANNELS):
        return text
    name_part = match.group(5)
    if name_part[-1] in _BRACKET_CLOSE_LOOKALIKES:
        name_part = name_part[:-1]
    return (
        match.group(1) + "]" + match.group(3) + "]" + name_part + "]" + text[match.end():]
    )


# ---------------------------------------------------------------------------
# DEVETNAESTA GRESKA (korisnikov terminalski izvestaj - ISTI ":O" smajlic
# od ISTOG igraca [Choconut] prikazan DVA PUTA - jednom procitan kao ':o'
# (slovo), jednom kao ':0' (cifra), umesto JEDNOM): normalizacija OVIH
# poznatih OCR "lookalike" varijanti dva smajlica (mahanje "o/" i
# iznenadjenje ":O") je PRVOBITNO zivela SAMO u translation/translator.py
# (DVANAESTA/TRINAESTA GRESKA tamo) - ispravno je RESAVALA nedosledan
# IZGLED prikazane poruke, ALI je stizala PREKASNO da resi i DUPLIKAT:
# translate_line() se poziva TEK POSLE find_new_lines() dedup provere
# (vidi main_window.py:PollWorker.run) - u trenutku dedup-a, ':o' i ':0'
# su JOS UVEK dva RAZLICITA stringa. Kratke poruke ovog tipa (svega 2
# karaktera) su POSEBNO osetljive na ovo: fuzzy poredjenje (_similar,
# SIMILARITY_THRESHOLD) racuna ':o' naspram ':0' kao SVEGA ~50% slicno (1
# od 2 karaktera se poklapa) - daleko ispod praga potrebnog da se prepoznaju
# kao ISTA, vec vidjena poruka - pa se ista fizicka poruka prikazuje kao DVA
# odvojena reda.
#
# Ispravka: ISTE dve normalizacione funkcije sada zive OVDE (u
# utils/chat_processing.py, "nizem" sloju OCR-obrade KROZ koji SVAKI red
# prolazi PRE dedup-a) i primenjuju se na SVAKI red na SAMOM POCETKU
# merge_wrapped_lines petlje ispod - dakle PRE has_min_header provere, PRE
# merge/odbacivanje odluka, i (bitno) PRE find_new_lines dedup-a koji sledi
# u main_window.py. translation/translator.py i dalje IMA svoje kopije ovih
# poziva (sada UVEZENE odavde umesto duplirane definicije - vidi tamo) kao
# odbrana u dubinu (idempotentno, bezopasno ako se pozovu i drugi put na
# vec normalizovan tekst) - za slucaj da translate_line() ikad bude pozvan
# mimo ovog pipeline-a (npr. direktno u testovima).
#
# GRANICA PROSIRENA U ODNOSU NA PRVOBITNU (translation/translator.py)
# VERZIJU - NADJENO BAS NA OVOM PREMESTANJU (test PRE puste na uredjaj je
# otkrio): translator.py je OVE regexe pozivao TEK POSLE split_message()
# (koji vec ODVAJA zaglavlje od poruke) - pa je smajlic gotovo uvek bio na
# SAMOM POCETKU stringa (leva "granica" je bila prazan pocetak). OVDE, u
# chat_processing.py, radimo na CELOM, JOS NEODVOJENOM redu - a stvaran
# test log pokazuje da smajlic CESTO stoji ODMAH uz "]" bez razmaka (npr.
# "[Artameful]o/", "[choconut]:o") - "]" NIJE belina, pa prvobitna
# `(?<![^\s])` (samo belina/pocetak) NE bi prepoznala ni jedan od ovih
# stvarnih slucajeva. "]" je, kao i belina, UVEK legitimna granica u ovoj
# igri (nikad deo prave reci) - zato leva granica ovde DODATNO dozvoljava
# i "]" (`(?<![^\s\]])` = "NIJE karakter koji NIJE ni belina ni ]").
_WAVE_EMOTE_OCR_FIX_RE = re.compile(r"(?<![^\s\]])[oO0оО][/\]](?![^\s])")
_SURPRISED_EMOTE_OCR_FIX_RE = re.compile(r"(?<![^\s\]]):[oO0](?![^\s])")


def _fix_wave_emote_ocr_variants(text):
    """Normalizuje SVE izolovane OCR varijante "o/" (mahanje) smajlica
    (npr. "0]", "o]", "0/") na ispravno "o/" - ostatak teksta netaknut.
    Vidi DEVETNAESTA GRESKA iznad."""
    return _WAVE_EMOTE_OCR_FIX_RE.sub("o/", text)


def _fix_surprised_emote_ocr_variants(text):
    """Normalizuje SVE izolovane OCR varijante ":O" (iznenadjenje)
    smajlica (":o", ":0") na JEDAN kanonican oblik ":O" - ostatak teksta
    netaknut. Vidi DEVETNAESTA GRESKA iznad."""
    return _SURPRISED_EMOTE_OCR_FIX_RE.sub(":O", text)


# TRIDESETTRECA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj: ISTI stvaran igrac ("Chibiwolf"/"chibiwolf"/"ChibiWolf" - u sve
# tri pojave razlicito procitana velicina slova imena) je pozdravni "o7"
# smajlic prikazao TRI PUTA umesto jednom. Dva DIJAGNOSTIKA "dedup blizak
# promasaj" reda (vidi DVADESETSESTA GRESKA ispod) su ovo direktno
# potvrdila: omer=0.667 za telo poruke, ISPOD SIMILARITY_THRESHOLD=0.82,
# dok su zaglavlja (vreme+kanal+ime) VEC prosla _content_match proveru
# (fuzzy poredjenje "chibiwolf" naspram "Chibiwolf" - razlika u SVEGA
# jednom karakteru od devet - ratio ~0.89, i dalje iznad praga). Drugim
# recima: RAZLIKA U VELICINI SLOVA IMENA VEC SE TOLERISE (postojecim,
# nepromenjenim fuzzy poredjenjem zaglavlja) - stvaran, dokazan uzrok
# duplikata je ISKLJUCIVO to sto je sam "o7" smajlic procitan kao TRI
# tekstualno razlicita, ali VIZUELNO gotovo identicna token: "o7" (ispravno,
# slovo "o"), "07" (cifra nula umesto slova) i "о7" (cirilicno "о", U+043E -
# izgleda IDENTICNO latinicnom "o" na ekranu, ali je programski sasvim
# drugi karakter). Isti fuzzy-poredjenje problem kao DEVETNAESTA GRESKA
# (":o"/":0" smajlic) i DVADESETOSMA GRESKA (razmak oko "o/") - kratka
# (svega 2 karaktera) poruka nema "prostora" da apsorbuje ijednu razliku a
# da ostane iznad praga.
#
# VAZNO, NAMERNO IZBEGNUTO resenje - case-insensitive poredjenje IMENA ili
# TELA poruke: DVADESETA GRESKA (iznad) je vec pokazala, na stvarnom testu,
# da case-insensitive poredjenje TELA poruke pogresno spaja STVARNO
# razlicite poruke ("CHEATERs!" vs "CheaTers!") - i ovde nema potrebe da se
# ista greska ponovi, jer (kao gore pokazano) postojece fuzzy poredjenje
# zaglavlja VEC toleriše ovu KONKRETNU razliku velicine slova imena bez
# ikakve nove case-insensitive logike. Ispravka ispod je zato NAMERNO uska:
# CISTO karakter-supstitucija (isti princip kao vec postojeci
# _fix_wave_emote_ocr_variants/_fix_surprised_emote_ocr_variants ispravka
# za "o/"/":O" iznad) - prepoznaje SAMO izolovan, granicama omedjen token
# oblika [o/O/0/о/О]+"7" i normalizuje ga na kanonican "o7" - ne dira
# NIJEDNO drugo poredjenje niti prag.
#
# Isto kao DEVETNAESTA GRESKA: ova normalizacija MORA da se desi OVDE (u
# merge_wrapped_lines ispod, PRE find_new_lines dedup-a), ne samo u
# translation/translator.py (gde je takodje pozvana, ISPOD, kao odbrana u
# dubinu) - inace bi dedup i dalje video tri RAZLICITA sirova stringa, iako
# bi KONACAN prikaz (posle prevoda) bio dosledno normalizovan.
_FAREWELL_EMOTE_OCR_FIX_RE = re.compile(r"(?<![^\s\]])[oO0оО]7(?![^\s])")


def _fix_farewell_emote_ocr_variants(text):
    """Normalizuje SVE izolovane OCR varijante "o7" (pozdravni/oprostajni
    smajlic) - cifru "0" ili vizuelno identicno cirilicno "о"/"О" (Cyrillic
    U+043E/U+041E) umesto slova "o" - na JEDAN kanonican oblik "o7".
    Vidi TRIDESETTRECA GRESKA (chat_processing.py) iznad."""
    return _FAREWELL_EMOTE_OCR_FIX_RE.sub("o7", text)


# Poznata, FIKSNA imena kanala u ovoj igri (isti spisak koji je RANIJE
# zivi ISKLJUCIVO u translation/translator.py - fix_channel_brackets tamo -
# SADA premesten OVDE, iz istog razloga kao DEVETNAESTA GRESKA
# [emotikoni]: TRIDESETCETVRTA GRESKA ispod treba OVAJ isti spisak PRE
# dedup-a, ne samo pre prevoda - jedan izvor istine, translator.py ga
# uvozi odavde umesto da drzi svoju kopiju.
_KNOWN_CHAT_CHANNELS = [
    "Region",
    "Solo",
    "Local",
    "Trade",
    "World",
    "Guild",
    "Party",
    "AFK Legends",
    "Looking For Group",
    "Wisp",
]


# TRIDESETCETVRTA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj: PET stvarnih primera u JEDNOJ sesiji gde se izmedju ISPRAVNO
# zatvorene zagrade POZNATOG kanala (npr. "[Local]", vec sa pravim "]") i
# SLEDECE, imenske zagrade ("[Ime]") pojavio JEDAN visak karakter ("j" ili
# "l") koji OCR ubaci niotkuda - npr. "[Local]j [Phantomoonlight]",
# "[Local]l[Airam]", "[local]j [Roujin]". Ovo je OGLEDALO postojece
# fix_channel_brackets ispravke (translator.py) - TAMO je zatvorena
# zagrada KANALA pogresno PROCITANA kao slovo (npr. "[Regioni [Lipec]" -
# nema STVARNE "]" uopste); OVDE je zatvorena zagrada kanala PRAVILNO
# procitana (STVARNA "]" postoji), a visak karakter se pojavljuje NAKON
# nje, PRE sledece zagrade.
#
# Zasto ovo NIJE bezopasno, samo kozmeticki visak karakter: translator.py
# split_message() (LEADING_METADATA_RE) izdvaja "metapodatke" (vreme+kanal
# +ime, koji se NIKAD ne prevode) tako sto UZASTOPNO "guta" kompletne
# "[...]" grupe sa pocetka reda - ali STAJE cim naidje na BILO STA sto NIJE
# ni "[...]" ni "To" (pa ni jedan visak slovo kao "j"/"l"). Rezultat: kad
# se ovaj visak karakter nadje IZMEDJU kanala i imena, "metapodaci" se
# zavrse KANALOM - a imenska zagrada ("[Phantomoonlight]") OSTAJE deo
# "poruke" koja ide na Google prevod. Iako _protect_brackets tamo IPAK
# zasticuje samu zagradu od doslovnog prevodjenja, ona ostaje ZALEPLJENA
# NA POGRESNOM MESTU u konacnom prikazu (npr. "[Local]j [Phantomoonlight]
# Pretpostavljam..." umesto "[Local] [Phantomoonlight] pretpostavljam...")
# - a u par slucajeva (kad NEMA razmaka izmedju vremena/kanala i imena, pa
# LEADING_METADATA_RE stane JOS RANIJE) cak i samo IME zavrsi zalepljeno
# NA POCETKU teksta poslatog na prevod i vrati se transliterisano/iskvareno
# (stvaran primer iz DRUGOG dela istog izvestaja - "chibiwolfi" -> Google
# transliteracija -> "chibivolfi", VAN dometa OVE ispravke jer tamo
# zatvorena zagrada IMENA, ne kanala, uopste NIJE procitana - ostavljeno
# kao odvojeno, jos nedovoljno dokazano [samo 1x vidjeno] zapazanje).
#
# Ispravka (isti bezbednosni princip kao fix_channel_brackets - SAMO
# poznato, fiksno ime kanala iz _KNOWN_CHAT_CHANNELS, NIKAD proizvoljan
# tekst poruke): kad se NEPOSREDNO posle vec ispravno zatvorene zagrade
# POZNATOG kanala nadje 1-2 karaktera koja NISU zagrada NITI belina, PA TEK
# ONDA sledeca zagrada - ti karakteri se brisu. Case-insensitive (za
# razliku od fix_channel_brackets, koji je ostao case-sensitive - OVDE
# imamo i stvaran primer sa malim slovom "[local]j" pa je case-
# insensitive poredjenje kanala NAMERNO dodato, isti princip kao vec
# case-insensitive get_channel_color). Mora da se desi OVDE (PRE
# find_new_lines dedup-a, PRE translate_line) - isti razlog kao za sve
# ostale normalizacije u ovom bloku.
_STRAY_CHAR_AFTER_CHANNEL_BRACKET_RE = re.compile(
    r"(\[(?:" + "|".join(re.escape(c) for c in _KNOWN_CHAT_CHANNELS) + r")\])"
    r"[^\[\]\s]{1,2}(?=\s*\[)",
    re.IGNORECASE,
)


def _fix_stray_char_after_channel_bracket(text):
    """Uklanja 1-2 visak karaktera koje OCR ubaci IZMEDJU vec ispravno
    zatvorene zagrade POZNATOG kanala i sledece (imenske) zagrade - vidi
    TRIDESETCETVRTA GRESKA (chat_processing.py) iznad. Zagrada kanala
    OSTAJE potpuno netaknuta (ista velicina slova kao u originalu) - brise
    se SAMO visak izmedju nje i sledece zagrade."""
    return _STRAY_CHAR_AFTER_CHANNEL_BRACKET_RE.sub(r"\1", text)


# TRIDESETSEDMA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj, VISE stvarnih primera u JEDNOJ sesiji ("[Regionilxistence]",
# "[RegionlLAzurerite]", "[RegionjAzurerite]", "[Region7Azurerite]",
# "[Regionl Xisience]", "[RegionilTopherTheCopher]"): TRIDESETCETVRTA
# GRESKA iznad (_fix_stray_char_after_channel_bracket) uklanja visak
# karaktera IZMEDJU vec ispravno ZATVORENE zagrade kanala i SLEDECE
# (imenske) zagrade - ali ovde OCR nije izgubio samo karaktere IZMEDJU
# zagrada, izgubio je i SAME granice - i zatvorenu zagradu kanala I
# otvorenu zagradu imena, obe zamenjene sa 1-2 nasumicna karaktera (slovo,
# cifra, ponekad cak i razmak usred njih). Rezultat: ceo "[kanalXXime]"
# blok izgleda kao JEDNA zagrada sa svim slovima zalepljenim, umesto DVE.
#
# Ispravka: poznat naziv kanala (isti spisak, isto case-insensitive
# poredjenje kao TRIDESETCETVRTA iznad) NEPOSREDNO posle prve (vremenske)
# zagrade je dovoljno pouzdan signal - ako ga ODMAH prate 1-2 karaktera
# koja NISU zagrada niti pripadaju vec formiranoj granici (znaci NISU vec
# ispravno zatvorena "]" - takav slucaj bi VEC pogodio strogi/labavi
# header regex iznad i ovde se ne bi ni stiglo), pa ime (bez razmaka ili
# sa NAJVISE jednim razmakom unutar samog razdvajanja, vidi "Regionl
# Xisience"), pa validna granica (prava ili ]-nalik "]") - to je BEZ
# SUMNJE "[kanal][ime]" sa izgubljenim granicama, ne slucajna poklapanje.
#
# KOLIKO KARAKTERA (1 ili 2) JE STVARNO IZGUBLJENO: nemoguce sa
# sigurnoscu znati (i "j" (1 karakter) i "lL" (2 karaktera) su podjednako
# uverljivi kao "sve sto je izmedju poznatog kanala i imena"). Da bismo
# IZBEGLI da pojedemo pravo slovo imena (npr. "RegionjAzurerite" ->
# pogresno "zurerite" da smo uvek pohlepno uzeli 2), DRUGI karakter se
# uzima KAO DEO otpada SAMO ako je i on sam neki od vec poznatih
# OTVORENIH ]-nalik karaktera (_BRACKET_OPEN_LOOKALIKES - "L/li(", isti
# spisak kao za izgubljenu OTVORENU imensku zagradu iznad) - logika: prvi
# otpadni karakter je (bilo sta) izgubljena ZATVORENA zagrada kanala,
# drugi (ako uopste postoji I izgleda kao otvorena zagrada) je izgubljena
# OTVORENA zagrada imena. Ako drugi karakter NE izgleda kao otvorena
# zagrada (npr. obicno slovo imena poput "A" u "Azurerite"), NIJE deo
# otpada - ostaje deo imena. Potvrdjeno da ispravno razlikuje SVIH SEST
# stvarnih primera iz izvestaja (test_tridesetsedma_osma_chatproc.py).
#
# BEZBEDNOST: zahteva TACNO POZNAT naziv kanala (isti razlog kao
# TRIDESETCETVRTA/TRIDESETSESTA iznad) - ovo iskljucuje da ijedna vec
# ispravno formirana poruka (koja bi VEC pogodila _CHAT_HEADER_RE ili
# _CHAT_HEADER_RE_LOOSE i vratila se NEPROMENJENA pre nego sto se uopste
# stigne do ove provere) bude pogresno tretirana.
_CHANNEL_NAME_MERGED_BOUNDARY_RE = re.compile(
    r"^(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*\[(?:" + "|".join(re.escape(c) for c in _KNOWN_CHAT_CHANNELS) + r"))"
    r"[^\[\]\s](?:[" + re.escape(_BRACKET_OPEN_LOOKALIKES) + r"])?\s*"
    r"([^\[\]\s]+)"
    r"(" + _BOUNDARY_RE_PART + r")",
    re.IGNORECASE,
)


def _normalize_channel_name_merged_boundary(text):
    """Vidi TRIDESETSEDMA GRESKA iznad. Ako strogi _CHAT_HEADER_RE ili
    labavi _CHAT_HEADER_RE_LOOSE VEC pogadjaju, vraca text nepromenjen.
    Inace, SAMO ako je zagrada odmah posle vremena POZNAT naziv kanala,
    rekonstruise IZGUBLJENU granicu izmedju kanala i imena kao "][", i
    zatvara ime na kraju (prava ili ]-nalik granica)."""
    if _CHAT_HEADER_RE.match(text):
        return text
    if _CHAT_HEADER_RE_LOOSE.match(text):
        return text
    match = _CHANNEL_NAME_MERGED_BOUNDARY_RE.match(text)
    if not match:
        return text
    return (
        match.group(1) + "]" + match.group(3) + "]"
        + "[" + match.group(4) + "]" + text[match.end():]
    )


# TRIDESETDEVETA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj, DVA stvarna primera u JEDNOJ sesiji ("[16.55][Region]Threems]
# oh i googled if", "[16.55] [Region]Artameful] desire sensor is a
# popular term..."): TRIDESETSEDMA GRESKA iznad pokriva slucaj kad su
# IZMEDJU kanala i imena ostala 1-2 nasumicna karaktera (izgubljene OBE
# granice, ali NESTO je ostalo na njihovom mestu). Ovde je kanal VEC
# POTPUNO ispravno zatvoren (prava "]"), a imenska zagrada NEMA BAS
# NIJEDAN trag otvorene strane - ni pravi "[" ni ijedan lookalike karakter
# - dok joj je ZATVORENA strana prava "]". Nula karaktera izmedju, ne 1-2
# - TRIDESETSEDMA GRESKA regex NE pogadja ovde (zahteva BAR JEDAN otpadni
# karakter), pa treba posebna, uza provera.
#
# Ispravka: poznat naziv kanala VEC ispravno zatvoren, ODMAH (uz opcionu
# belinu) sledi JEDNA "rec" (bez razmaka/zagrada) pa PRAVA (ili ]-nalik)
# granica - to je ime kome je otvorena zagrada u potpunosti izgubljena.
# Ubacuje se "[" na mesto gde je bila.
#
# BEZBEDNOST: ista ograda kao TRIDESETSEDMA/TRIDESETSESTA iznad (POZNAT
# naziv kanala) - dodatno, ime se ogranicava na JEDNU rec (bez razmaka),
# sto iskljucuje da ovo pogodi poruku koja pocinije visereckim linkom na
# predmet (npr. "Fine Hardened Shell Amulet]") ako bi joj slucajno ime I
# zagrade bile u potpunosti izgubljene.
_NAME_OPEN_LOST_AFTER_CHANNEL_RE = re.compile(
    r"^(\s*\[[^\[\]]*)(" + _BOUNDARY_RE_PART + r")"
    r"(\s*\[(?:" + "|".join(re.escape(c) for c in _KNOWN_CHAT_CHANNELS) + r")\])"
    r"(\s*)"
    r"([^\[\]\s]+)"
    r"(" + _BOUNDARY_RE_PART + r")",
    re.IGNORECASE,
)


def _normalize_name_open_lost_after_channel(text):
    """Vidi TRIDESETDEVETA GRESKA iznad. Ako strogi _CHAT_HEADER_RE ili
    labavi _CHAT_HEADER_RE_LOOSE VEC pogadjaju, vraca text nepromenjen.
    Inace, SAMO ako je kanal VEC ispravno zatvoren i ODMAH posle njega
    sledi jedna rec pa validna granica, ubacuje izgubljenu otvorenu "["
    imena."""
    if _CHAT_HEADER_RE.match(text):
        return text
    if _CHAT_HEADER_RE_LOOSE.match(text):
        return text
    match = _NAME_OPEN_LOST_AFTER_CHANNEL_RE.match(text)
    if not match:
        return text
    return (
        match.group(1) + "]" + match.group(3) + match.group(4)
        + "[" + match.group(5) + "]" + text[match.end():]
    )


# SEDMA GRESKA, NADJENA POSLE KORISNIKOVOG PITANJA (jos nije potvrdjena na
# stvarnom testu, ali logicki sigurno tacna): _MIN_CHAT_HEADER_RE iznad
# zahteva DVE zagrade ZAREDOM, ali "[Wisp]" (sistemski kanal - nema treci
# deo/ime NIKAD, vidi napomenu iznad) ima SAMO JEDNU zagradu kad je
# prikaz vremena u chatu iskljucen (korisnikova opcija u samoj igri,
# nezavisna od ove aplikacije) - u tom slucaju red izgleda kao "[Wisp] The
# [Vault]... is preparing..." (JEDNA zagrada, pa PRAZAN prostor bez
# zagrade, tek onda zagrade UNUTAR tela poruke). Takav red bi:
#   1. LAZNO pogodio LOOSE_TIMESTAMP_RE (koji ne proverava da su karakteri
#      STVARNO cifre vec samo njihov broj/raspored - "Wi"+"sp" prolazi kao
#      "sat"+"minut" oblik iako nijedno nije broj) - has_timestamp=True,
#   2. NE bi pogodio _MIN_CHAT_HEADER_RE (druga zagrada NIJE odmah do
#      prve - izmedju je "The " itd.) - has_min_header=False,
#   3. sto bi ga odbacilo kao "izolovana lazna vremenska oznaka" (prva
#      provera u merge_wrapped_lines ispod), IAKO je prava poruka.
# Kako je "Wisp" POZNATO, FIKSNO ime kanala (ne proizvoljan tekst kao kod
# ostalog UI suma) - bezbedno je posebno prepoznati BAS OVAJ oblik, bez
# da se otvara vrata za slucajno prihvatanje DRUGOG UI suma koji pocinje
# jednom zagradom. Ako se otkrije jos ovakvih "sistemskih, kanal-samo"
# kanala na buducem testu, dodati ih ovde.
_SYSTEM_CHANNELS_NO_NAME = ["Wisp"]

_SYSTEM_HEADER_RE = re.compile(
    r"^\s*\[(" + "|".join(re.escape(c) for c in _SYSTEM_CHANNELS_NO_NAME) + r")\]",
    re.IGNORECASE,
)

# OSMA GRESKA - "whisper" poruke (korisnikov zahtev, ISPRAVLJENO posle
# korisnikovog dodatnog pojasnjenja - PRVA verzija je pogresno pretpostavila
# da ime igraca NIJE u zagradi): za razliku od SVIH ostalih kanala, prave
# privatne poruke ("whispers") u ovoj igri NEMAJU uobicajenu "[kanal][ime]"
# strukturu (DVE zagrade zaredom) - izgledaju kao:
#   - poslato: "To [ImeIgraca] poruka..."       (ime JESTE u zagradi, ali
#   - primljeno: "[ImeIgraca] whispers poruka..." NIJE odmah druga zagrada
#                                                  zaredom - "To " ili
#                                                  " whispers" stoje IZMEDJU)
# Kako ovo NIJE isti oblik kao normalno zaglavlje, moglo bi lazno da se
# poklopi sa OBICNOM porukom cije telo SLUCAJNO pocinje recju "whispers"
# (npr. igrac u [Region] kanalu doslovno napise "whispers je ok kad..."),
# ZATO se ova dva regexa PROVERAVAJU TEK KAD _MIN_CHAT_HEADER_RE i
# _SYSTEM_HEADER_RE VEC NISU pogodili (vidi redosled provera u
# merge_wrapped_lines ispod) - "[Region][Lipec] whispers je ok" IMA
# normalno zaglavlje (2 zagrade ZAREDOM), pa se prepoznaje kao obicna
# Region poruka MNOGO PRE nego sto bi se ovi whisper regexi uopste probali.
# Primljeni oblik "[ImeIgraca] whispers..." ima SAMO JEDNU zagradu (ne dve
# zaredom - iza nje ide " whispers", ne odmah "["), pa NIKAD ne pogadja
# _MIN_CHAT_HEADER_RE ni slucajno.
#
# NAPOMENA: posto ime igraca sada MORA biti u zagradi (ne vise "veliko
# slovo" heuristika), i ranije pretpostavljeno OGRANICENJE (lazno
# poklapanje na "To Infinity and beyond!") vise NE VAZI - obicna recenica
# koja pocinje sa "To " ne pise ime SLEDECE reci u uglastim zagradama.
#
# DESETA GRESKA (korisnikov stvaran primer, screenshot): whisperi IPAK
# prikazuju vreme kad je korisnik to ukljucio u igri - potvrdjeno:
#   - poslato: "[10.48] To [Deran] E pozdrav"
#   - primljeno: "[10.49] [Deran] whispers Pozdrav, kako je?"
# POSLATI oblik SA vremenom nije nejednoznacan (izmedju vremenske zagrade i
# "To [Ime]" uvek stoji "To ", pa se NIKAD ne poklapa sa _MIN_CHAT_HEADER_RE)
# - _WHISPER_OUTGOING_RE ispod prosto dozvoljava opcionu zagradu ispred.
#
# PRIMLJENI oblik SA vremenom ("[vreme][Ime] whispers...") JESTE nejednoznacan
# - ima DVE zagrade ZAREDOM, IDENTICNO kao pravo "[vreme][Kanal]..."
# zaglavlje (koje ne trazi obavezno i trecu zagradu, vidi _MIN_CHAT_HEADER_RE)
# - _WHISPER_INCOMING_RE ispod NAMERNO i dalje pokriva SAMO oblik BEZ vremena
# (jedna zagrada); slucaj SA vremenom se hvata ODVOJENO u extract_channel_name/
# get_channel_color ispod, koji nakon sto prepoznaju "[vreme][Ime]" oblik
# PROVERAVAJU da li SMESTA posle druge zagrade sledi rec "whispers" - ako
# da, "Ime" NIJE naziv kanala vec whisper posiljalac.
_WHISPER_OUTGOING_RE = re.compile(
    r"^\s*(?:\[[^\[\]]*\]\s*)?To\s+\[[^\[\]]*\]", re.IGNORECASE
)
_WHISPER_INCOMING_RE = re.compile(r"^\s*\[[^\[\]]*\]\s*whispers\b", re.IGNORECASE)

# DVADESETPRVA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - "[19.14][solo][lipec]" prikazano korisniku kao potpuno prazna
# "poruka" [NOVO], ODMAH pored slicnih redova koje je OSAMNAESTA GRESKA
# iznad VEC ispravno odbacila - npr. "[18.06][S0l0]"). Isti fenomen (OCR
# procitao ZAGLAVLJE ali NIJEDNU rec stvarnog teksta poruke posle njega),
# ali OSAMNAESTA GRESKA proverava SAMO da li je text[header_match.end():]
# PRAZAN - a ovde header_match (preko _MIN_CHAT_HEADER_RE) staje POSLE
# DRUGE zagrade (vreme+kanal), dok OCR ovog puta JOS UVEK cita i TRECU
# zagradu (ime govornika, "[lipec]") - text[header_match.end():] je zato
# "[lipec]", NEPRAZAN string, iako i TO nije nista vise od imena bez
# ijedne reci stvarne poruke iza njega. Ova regex hvata BAS taj oblik:
# "jos tacno jedna zagrada (ime), pa NISTA POSLE NJE" - koristi se ODMAH
# uz OSAMNAESTA GRESKA proveru ispod, ne umesto nje.
_TRAILING_LONE_BRACKET_RE = re.compile(r"^\s*\[[^\[\]]*\]\s*$")

# DVADESETTRECA GRESKA (korisnikovo pojasnjenje gramatike zaglavlja, posle
# DVADESETDRUGA GRESKA iznad - korisnik je precizirao TACNO pravilo kad je
# TRECA zagrada, ime igraca, OBAVEZNA):
#   - AKO prva zagrada STVARNO sadrzi vreme (i druga zagrada NIJE "Wisp",
#     _SYSTEM_CHANNELS_NO_NAME iznad) - druga zagrada je naziv KANALA (sme
#     imati razmak), a TRECA zagrada MORA postojati, MORA biti ime igraca
#     (bez razmaka) i MORA se zavrsiti pravom (ili ]-nalik, vidi
#     DVADESETDRUGA GRESKA) zagradom.
#   - AKO prva zagrada NIJE vreme (i nije Wisp/whisper) - PRVA zagrada je
#     VEC naziv kanala, DRUGA je VEC ime igraca - dve zagrade su TADA
#     kompletno zaglavlje, nista trece nije obavezno.
# Ovo daje POUZDAN nacin da se prepozna slucaj kao stvaran "[19.06][Solo]
# [Feory" iz korisnikovog terminalskog izvestaja: vreme+kanal ("Solo",
# nije Wisp) znaci da TRECA zagrada MORA postojati i zavrsiti se granicom -
# ovde se ONA OTVARA ("[Feory") ali se NIKAD ne zatvara (ni doslovno "]"
# ni poznat ]-nalik karakter, vidi _BRACKET_CLOSE_LOOKALIKES) i NISTA vise
# ne sledi do kraja teksta - OCR je dakle izgubio i granicu I CEO tekst
# poruke. Bezbedno se odbacuje, ISTI princip kao OSAMNAESTA/DVADESETPRVA
# GRESKA iznad (ista vrsta OCR promasaja, samo na TRECOJ poziciji umesto
# na DRUGOJ).
#
# VAZNO: mora se razlikovati od DVADESETDRUGA GRESKA slucaja iznad (treca
# zagrada IMA granicu, samo ]-nalik umesto doslovne "]") - taj slucaj NIJE
# "nezatvoren", vec normalna poruka koja treba da PRODJE ovde nedirnuta
# (DVADESETDRUGA GRESKA se brine o njoj KASNIJE, u dedup fazi).
# _THIRD_BRACKET_ANY_CLOSE_RE ispod prepoznaje BILO KOJU validnu granicu
# (doslovnu ILI ]-nalik, isti _BOUNDARY_RE_PART) - SAMO kad NIJEDNA od njih
# nije pronadjena NIGDE do kraja teksta se tretira kao stvarno nezatvorena.
_THIRD_BRACKET_ANY_CLOSE_RE = re.compile(r"^\s*\[[^\[\]]*?" + _BOUNDARY_RE_PART)
_OPENS_BRACKET_RE = re.compile(r"^\s*\[")

# DVADESETCETVRTA GRESKA, NADJENA NA STVARNOM TESTU ODMAH POSLE
# DVADESETTRECA GRESKA iznad (korisnikov terminalski izvestaj -
# "'morning o/" od igraca Lipec u [Region] kanalu je NESTAJALA, DESETINE
# PUTA ZAREDOM, iako je poruka STVARNA i OCR je stvarno uhvatio i ime I
# telo poruke): stvaran tekst je bio "[0? .48] [Region][Lipeci'morning
# o/" - OCR je izgubio zatvorenu zagradu posle imena "Lipec" (procitao
# "i" umesto "]", ISTI fenomen kao DVADESETDRUGA GRESKA), ALI ovde
# NEMA RAZMAKA izmedju "i" i pocetka poruke ("'morning") - poruka
# pocinje direktno apostrofom, bez razmaka (igra ovo ponekad prikazuje
# bas tako). _BOUNDARY_RE_PART (koriscen i u _THIRD_BRACKET_ANY_CLOSE_RE
# iznad) NAMERNO zahteva da ]-nalik karakter bude ODMAH ispred razmaka/[
# /kraja reda (SESNAESTA GRESKA regresija - da se ne bi lazno prepoznao
# obican SLOVO usred reci kao granica) - "i" u "Lipeci" ovde NE ispunjava
# taj uslov (posle njega ide "'", ne razmak), pa DVADESETTRECA GRESKA
# provera ispod ZAKLJUCUJE (pogresno) da treca zagrada NEMA NIKAKVU
# granicu nigde - isti "potpis" kao stvarno prazna poruka ("[Feory" bez
# icega posle) - i BEZBEDNO (ali POGRESNO ovog puta) je odbacuje.
#
# Razlika izmedju ova dva slucaja: "[Feory" NEMA NIJEDAN razmak nigde u
# ostatku (jer NISTA ne postoji posle imena) - "[Lipeci'morning o/" IMA
# razmak (izmedju "morning" i "o/") - to je pouzdan znak da OCR IPAK
# uhvatio STVARNE reci poruke (igra NIKAD ne prikazuje ime igraca duze od
# jedne "reci" bez razmaka - vidi korisnikovo pravilo uz DVADESETTRECA
# GRESKA), samo zalepljene za osteceno ime bez razmaka. Ispravka:
# DVADESETTRECA GRESKA provera ispod SADA odbacuje SAMO kad NEMA NIJEDAN
# razmak NIGDE u ostatku (uz vec postojece uslove) - "[Lipeci'morning o/"
# se sada NE odbacuje (dedup/prevod je i dalje "best effort" prikazuje sa
# donekle iskrivljenim imenom, kao i za sve ostale slicne slucajeve u ovom
# fajlu - vidi DVADESETDRUGA GRESKA), dok "[Feory" i dalje ISPRAVNO ostaje
# odbaceno.
_HAS_WHITESPACE_RE = re.compile(r"\s")


def _bracket1_is_real_time(text):
    """Da li PRVA zagrada u tekstu STVARNO sadrzi vreme (cifre, sat
    0-23) - ne samo OBLIK koji LOOSE_TIMESTAMP_RE prihvata bez provere
    cifara (vidi DEVETA GRESKA uz extract_channel_name ispod - ISTI
    princip, ovde izdvojen u pomocnu funkciju za DVADESETTRECA GRESKA)."""
    time_match = LOOSE_TIMESTAMP_RE.match(text)
    if not time_match:
        return False
    hour = _resolve_digits(time_match.group(1))
    return hour is not None and hour.isdigit() and 0 <= int(hour) <= 23

# Rec "whispers" ODMAH posle zaglavlja od dve zagrade ("[vreme][Ime]
# whispers...") - koristi se u extract_channel_name/get_channel_color
# ispod da prepoznaju PRIMLJEN whisper SA vremenom (vidi DESETA GRESKA
# iznad).
_WHISPER_WORD_AFTER_RE = re.compile(r"^\s*whispers\b", re.IGNORECASE)

# Dve uzastopne zagrade na pocetku reda ("[X][Y]...") - koristi se u
# extract_channel_name ispod da izvuce SAMO naziv kanala (ne i ime
# igraca/vreme) iz vec potvrdjenog zaglavlja. Namerno odvojeno od
# _MIN_CHAT_HEADER_RE (koje samo POTVRDJUJE da zaglavlje postoji, bez
# hvatanja grupa) da se ne bi menjalo ponasanje te, vec proverene, regexa.
_TWO_BRACKETS_RE = re.compile(r"^\s*\[([^\[\]]*)\]\s*\[([^\[\]]*)\]")

# Fiksne boje teksta po kanalu (korisnikov zahtev - boja OCR-om ocitana
# piksel-po-piksel iz SVAKE poruke se na stvarnom testu pokazala nepouzdana:
# ISTI igrac u ISTOM [Region] kanalu je jednom procitan kao skoro bela
# #fffee8, drugi put kao tamno plava #0065ab - vidi razgovor). Ovo se
# koristi SAMO za KONACAN prikaz u overlay-u (main_window.py) - NE menja
# get_line_color/_colors_similar iznad, koji i dalje ispravno sluze svojoj
# IZVORNOJ svrsi (prepoznavanje nastavka prelomljene poruke unutar istog
# OCR snimka, gde je piksel-boja lokalno dosledna).
#
# Kljucevi su MALIM slovima (poredjenje u get_channel_color ispod je
# case-insensitive, jer OCR cesto menja velicinu slova - "Region"/"region").
CHANNEL_COLORS = {
    "local": "147ab9",
    "region": "0080ce",
    "looking for group": "c77400",
    "trade": "c2478b",
    "wisp": "b69811",
}

# Boja za privatne "whisper" poruke (odvojena kategorija od [Wisp]
# sistemskog kanala - vidi OSMA GRESKA iznad).
WHISPER_COLOR = "905ec9"

# Boja za SVE OSTALE ("custom") kanale koji nisu ni na CHANNEL_COLORS
# listi ni whisper (npr. [Solo], [AFK Legends], i bilo koji drugi naziv
# koji korisnici sami prave u ovoj igri) - deljena, jedinstvena boja.
DEFAULT_CHANNEL_COLOR = "55c120"


def _is_whisper(text):
    """Da li tekst odgovara BILO KOM whisper obliku - poslat/primljen, SA
    ili BEZ prikazanog vremena (vidi OSMA/DESETA GRESKA iznad)."""
    if _WHISPER_OUTGOING_RE.match(text) or _WHISPER_INCOMING_RE.match(text):
        return True

    # Primljen whisper SA vremenom ("[vreme][Ime] whispers...") - vidi
    # DESETA GRESKA: ima isti OBLIK (dve zagrade zaredom) kao pravo
    # zaglavlje, pa se prepoznaje po tome da SMESTA posle druge zagrade
    # sledi rec "whispers" - ALI TEK ako je PRVA zagrada STVARNO vreme
    # (isti _resolve_digits provera kao u extract_channel_name - vidi
    # DEVETA GRESKA). Bez ove provere bi SVAKA obicna dvo-zagradna poruka
    # cije telo pocinje sa "whispers" (npr. "[Region][Durinar] whispers je
    # ok kad...") bila lazno prepoznata kao whisper - bas ono na sta je
    # korisnik upozorio kad je prvi put trazio ovu funkciju.
    match = _TWO_BRACKETS_RE.match(text)
    if match and _WHISPER_WORD_AFTER_RE.match(text[match.end():]):
        time_match = LOOSE_TIMESTAMP_RE.match(text)
        if time_match:
            hour = _resolve_digits(time_match.group(1))
            if hour is not None and hour.isdigit() and 0 <= int(hour) <= 23:
                return True

    return False


def extract_channel_name(text):
    """Vraca naziv kanala (bez vremena/imena) iz zaglavlja poruke, ili
    None ako tekst nema PREPOZNATLJIVO zaglavlje kanala (whisper ili
    headerless fragment - proveriti odvojeno, vidi get_channel_color
    ispod).

    DEVETA GRESKA (nadjena PRE stvarnog testa, testom ove funkcije): PRVI
    pokusaj je koristio "bool(LOOSE_TIMESTAMP_RE.match(text))" da odluci da
    li je PRVA zagrada vreme - ali LOOSE_TIMESTAMP_RE (namerno, za SVOJU
    izvornu namenu - vidi napomenu uz nju u ocr/timestamp_tracker.py) SAMO
    proverava OBLIK "[XX?YY]" bez provere da su karakteri STVARNO cifre.
    Rezultat: kratka imena kanala kao "[Region]" ("Re"+"gi" izgleda kao
    sat+minut) ili "[Solo]" ("So"+"lo") su LAZNO prepoznavana kao vreme, pa
    je funkcija vracala DRUGU zagradu (ime igraca, npr. "Durinar"/"Lipec")
    UMESTO naziva kanala. Ispravka: koristimo _resolve_digits (isto sto i
    TimestampTracker.fix_line) da PROVERIMO da li se sadrzaj STVARNO
    prevodi u validan sat (0-23), ne samo da li OBLIK odgovara."""
    # DESETA GRESKA: prvo iskljucujemo whisper (i SA i BEZ vremena) - vidi
    # _is_whisper iznad - da "[vreme][Ime] whispers..." ne bi zavrsio ovde
    # protumacen kao da je "Ime" naziv kanala.
    if _is_whisper(text):
        return None

    time_match = LOOSE_TIMESTAMP_RE.match(text)
    is_real_time = False
    if time_match:
        hour = _resolve_digits(time_match.group(1))
        is_real_time = hour is not None and hour.isdigit() and 0 <= int(hour) <= 23

    match = _TWO_BRACKETS_RE.match(text)
    if match:
        first, second = match.group(1), match.group(2)
        # Ako je PRVA zagrada STVARNO vreme (npr. "[16.53][Region][Lipec]"),
        # kanal je DRUGA zagrada, ne prva.
        if is_real_time:
            return second
        return first

    system_match = _SYSTEM_HEADER_RE.match(text)
    if system_match:
        return system_match.group(1)

    return None


# CETRDESETA GRESKA (chat_processing.py) - korisnikov terminalski
# izvestaj, DVA stvarna primera u DVE sesije ("[Regi0n]" - slovo "o"
# procitano kao cifra "0", "[Trdde]" - slovo "a" procitano kao "d"):
# get_channel_color ispod je do sada trazio SAMO TACNO poklapanje (posle
# lowercase) sa CHANNEL_COLORS kljucevima - kad OCR pogresno procita JEDNO
# slovo u inace ISPRAVNO PREPOZNATOM (zagrade su bile ispravne, sam naziv
# kanala nije) nazivu kanala, poruka i dalje ispravno prikazuje ime/telo,
# ali dobija POGRESNU boju (DEFAULT_CHANNEL_COLOR - ista boja kao [Solo] i
# svi ostali "custom" kanali - umesto stvarne boje tog kanala).
#
# VAZNO: ovo NE dira SADRZAJ poruke niti STRUKTURU zaglavlja (za razliku
# od TRIDESETSEDMA/TRIDESETDEVETA iznad) - iskljucivo bira KOJU boju
# get_channel_color vraca. Zato je bezbedno primeniti SAMO KAD tacno
# poklapanje ne uspe (nikad ne menja vec ispravno poklapanje).
_CHANNEL_COLOR_FUZZY_MAX_DISTANCE = 1


def _levenshtein_distance(a, b):
    """Standardna Levenshtein editing-distanca (ubacivanje/brisanje/zamena
    po jedan karakter). Koristi se ISKLJUCIVO za fazno poredjenje NAZIVA
    KANALA (_fuzzy_channel_color ispod) - NIKAD za poredjenje sadrzaja
    poruka (za to vec postoji SequenceMatcher-zasnovan omer u dedup
    logici, sa svojom vec kalibrisanom, odvojenom logikom)."""
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def _fuzzy_channel_color(channel_key):
    """Vidi CETRDESETA GRESKA iznad. Trazi TACNO JEDAN CHANNEL_COLORS
    kljuc na Levenshtein-rastojanju <= _CHANNEL_COLOR_FUZZY_MAX_DISTANCE
    od channel_key. Ako ih ima VISE (podjednako ili razlicito blizu, bez
    jasnog najblizeg) ili NIJEDAN, vraca None - NE nagadja kad je
    dvosmisleno (pozivalac se tada vraca na DEFAULT_CHANNEL_COLOR, isto
    kao i do sada)."""
    candidates = []
    for known, color in CHANNEL_COLORS.items():
        if abs(len(channel_key) - len(known)) > _CHANNEL_COLOR_FUZZY_MAX_DISTANCE:
            continue
        distance = _levenshtein_distance(channel_key, known)
        if distance <= _CHANNEL_COLOR_FUZZY_MAX_DISTANCE:
            candidates.append((distance, color))
    if not candidates:
        return None
    candidates.sort(key=lambda c: c[0])
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None
    return candidates[0][1]


def get_channel_color(text):
    """Vraca hex boju (bez '#') za KONACAN prikaz poruke u overlay-u, na
    osnovu naziva kanala izvucenog iz teksta (vidi CHANNEL_COLORS iznad),
    ili WHISPER_COLOR ako tekst odgovara whisper obliku (vidi OSMA/DESETA
    GRESKA iznad - whisper se proverava PRE/NEZAVISNO od zaglavlja, vidi
    _is_whisper). Vraca None ako se ne prepoznaje nijedan poznat oblik
    (pozivalac tada treba da se osloni na staro, piksel-zasnovano
    ocitavanje kao rezervni plan)."""
    if _is_whisper(text):
        return WHISPER_COLOR

    channel = extract_channel_name(text)
    if channel is not None:
        key = channel.strip().lower()
        if key in CHANNEL_COLORS:
            return CHANNEL_COLORS[key]
        # CETRDESETA GRESKA - vidi napomena iznad.
        fuzzy_color = _fuzzy_channel_color(key)
        if fuzzy_color is not None:
            return fuzzy_color
        return DEFAULT_CHANNEL_COLOR

    return None

# ZASTITA OD "IZGUBLJENOG ZAGLAVLJA" (dodato posle stvarnog testa -
# potvrdjen konkretan slucaj): povremeno OCR NE PROCITA vremensku oznaku
# NIJEDNOG dela reda nove poruke (ne samo delimicno pogresno, vec je u
# potpunosti izostavi) - takav red onda izgleda IDENTICNO kao pravi
# nastavak prelomljene poruke (nema "[HH.MM]" na pocetku), pa se
# merge_wrapped_lines ispod normalno "zalepi" na kraj PRETHODNE, sasvim
# NEPOVEZANE poruke. Potvrdjeno na stvarnom testu: opis OVE aplikacije
# (koju je Lipec objasnjavao u chatu) se ovako zalepio na kraj poruke
# igraca CarissaTheEvil o njegovom "novom drugu koji koristi prevodilac"
# - ispalo je kao da je CarissaTheEvil izgovorila i to, sto NIJE tacno.
#
# Ne postoji 100% pouzdan nacin da se ovo razlikuje od STVARNOG nastavka
# (obe situacije izgledaju identicno - red bez vremenske oznake) - zato
# ovde koristimo DVA nezavisna, namerno KONZERVATIVNA heuristicka
# "alarma" (dovoljno je da SAMO JEDAN okine da se red odbaci umesto
# zalepi) - kalibrisana da NE odbacuju stvarne, kratke nastavke
# (potvrdjeno primerom iz docstringa merge_wrapped_lines - "mrkva ne
# raspušča?", ~19 karaktera):
#
#   1. DUZINA - stvaran nastavak prelomljene poruke je obicno KRATAK
#      (ostatak recenice koja nije stala u jedan red uskog chat panela).
#      Red duzi od MAX_CONTINUATION_LENGTH karaktera je vrlo verovatno
#      CELA, SAMOSTALNA poruka (kao u potvrdjenom slucaju - ceo pasus o
#      ovoj aplikaciji), ne ostatak recenice.
#   2. BOJA - sve linije u ISTOM OCR snimku (merge_wrapped_lines se
#      poziva JEDNOM po snimku) su medjusobno uporedive, pa STVARAN
#      nastavak iste poruke ima gotovo IDENTICNU boju kao njen prvi deo
#      (mala kvantizaciona buka).
#
#      PETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
#      izvestaj sa ukljucenom dijagnostikom): prag je PRVOBITNO bio 60,
#      ali je stvaran test pokazao da OCR region povremeno "vidi kroz"
#      pozadinu chat prozora u UI elemente igre koji NISU chat (tooltip
#      predmeta - "Dried Boots", tajmer sakupljanja - "Time left: 3m",
#      lista clanova gilde - "management", "FaeFiona"...) - ti elementi su
#      TAKODJE cesto skoro bele/svetle boje, ISTO kao obican chat tekst,
#      pa je boja_razlika izmedju njih i STVARNE, ali NEPOVEZANE poruke na
#      koju su se "zalepili" cesto BILA ISPOD 60 (vidjeno 0.0-55.7 u
#      desetinama pogresno prihvacenih spajanja na tom testu). Podignut
#      prag ne bi pomogao (rizik je vec ISPOD granice) - SPUSTEN prag na
#      15 (iznad izmerene buke STVARNOG nastavka iz ranijeg testa, ~4-9)
#      makar odseca gornji deo tog opsega. NAPOMENA: ovo NE resava sve -
#      deo pogresnih spajanja ima boja_razlika blizu 0 (ista bela boja),
#      sto se ne moze razlikovati SAMO bojom - vidi _MIN_CHAT_HEADER_RE
#      iznad za glavnu odbranu (zahteva bar 2 zagrade da bi red uopste
#      bio "nova poruka"; za spajanje na POSTOJECU poruku boja i duzina
#      ostaju najbolji dostupan, iako nesavrsen, filter).
MAX_CONTINUATION_LENGTH = 80
COLOR_CONTINUATION_MAX_DISTANCE = 15

# DVANAESTA GRESKA (vidi napomena u merge_wrapped_lines ispod) - koliko
# PUTA vecu vertikalnu razdaljinu od "tipicnog" razmaka izmedju uzastopnih
# redova (izracunatog PO SNIMKU) dozvoljavamo pre nego sto posumnjamo da
# red NIJE stvaran, neposredan nastavak. Originalno 1.8x - NAMERNO
# POCETNA, "konzervativna" vrednost bez stvarnih podataka za kalibraciju
# (vidi stari komentar ispod za rezonovanje "otprilike 2x = jedan
# izgubljen red, ispod 3x = dva izgubljena reda").
#
# DVADESETPETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - poruka "Lipec: ok. Is the list... (mainly Glyphs)?" je
# izgubila svoj drugi red "Glyphs)?" jer se on ZALEPIO na SASVIM DRUGU,
# ranije poruku "Drifa: ok" iz ISTOG kanala): dokazano stvarnim razmakom
# od TACNO 1.8x tipicnog - bas na granici starog praga. Uzrok: OCR je (u
# SVA TRI pocetna prolaza, verovatno isti staticki kadar) izgubio CEO
# prvi red Lipecove poruke ("ok. Is the list... (mainly"), pa je
# "Glyphs)?" ostao kao siroce sa razmakom od ~2 reda do sledeceg
# PREZIVELOG reda iznad (Drifa: ok) - TACNO onaj "jedan izgubljen red"
# scenario za koji je 1.8x namerno bio popustljiv. Boja ovde NIJE mogla
# da pomogne (Drifa i Lipec su u ISTOM kanalu, ista boja - vidi napomena
# uz COLOR_CONTINUATION_MAX_DISTANCE), a stale_fragment/phrase_echo ne
# vaze jer je "Glyphs)?" ovde vidjeno PRVI put. Kljucno: NIJEDAN stvaran
# nastavak zabelezen u SVA dosadasnja tri stvarna testa (ukljucujuci ovaj)
# nije imao razmak preko ~0.9x tipicnog - stariji "dozvoli do 2x/3x"
# rezon je bio teorijski, NIKAD potvrdjen stvarnim podatkom. Kako
# napomena iznad "ZASTITA OD IZGUBLJENOG ZAGLAVLJA" izricito kaze da je
# gubljenje fragmenta MANJA steta od pogresnog lepljenja, prag se sada
# spusta na 1.2x - i dalje bezbedno iznad SVAKOG stvarno-potvrdjenog
# nastavka (~0.7-0.9x, dovoljno mesta za normalan OCR jitter), ali VISE
# NE dozvoljava razmak od "izgubljen ceo red drugog igraca" da prodje kao
# navodni nastavak. Ako se sledecim testom pokaze stvaran nastavak sa
# razmakom izmedju 1.2x i 1.8x, prag treba ponovo razmotriti - ali dok se
# to ne dokaze, biramo bezbedniju (manju) vrednost.
POSITION_GAP_MULTIPLIER = 1.2

# TRINAESTA GRESKA (vidi napomena u merge_wrapped_lines ispod) - najkraca
# duzina bezglavog odlomka za koju uopste proveravamo da li je "stari
# odjek" (podniz) neke vec prikazane poruke. Kratki, generacki odlomci
# (npr. "0]", "xD") bi se SLUCAJNO poklopili sa komadom skoro bilo cega
# da nema donje granice - 6 karaktera je dovoljno specificno da retko
# slucajno pogodi, a dovoljno nisko da uhvati kratke "repove" kao "shop".
MIN_STALE_FRAGMENT_LENGTH = 6

# PETNAESTA GRESKA (korisnikov terminalski izvestaj - "Wisp" sistemske
# poruke o otkljucavanju sefa: "...je 1 sat." i "priprema za otkljucavanje
# za 15 minuta." zalepljeni u JEDNU liniju, iako su to DVA ODVOJENA
# sistemska javljanja poslata u razlicito vreme). Ovo je ISTA porodica
# problema kao TRINAESTA GRESKA iznad ("izgubljeno zaglavlje") - igra ovu
# vrstu poruke ponavlja VISE PUTA (1 sat / 15 minuta / 5 minuta pre
# otkljucavanja), svaki put sa SOPSTVENIM punim zaglavljem, ali OCR
# povremeno POTPUNO izgubi to zaglavlje jednog od ponavljanja - ostaje
# samo bezglavo telo ("preparing to unlock in 15 minutes."), koje boja/
# duzina/pozicija provere iznad SLOBODNO prihvate kao "stvaran nastavak"
# poruke koja se GRADI (jer JESU istog kanala/boje i na ocekivanom
# rastojanju) - iako je u pitanju POTPUNO NOVO javljanje.
#
# TRINAESTA GRESKA (stale_fragment) ovo ne hvata jer trazi DOSLOVNO
# poklapanje sa vec PRIKAZANOM (seen_lines) porukom - ali ovde tekst NIJE
# identican necem ranije prikazanom, vec SAMO VRLO SLICAN repu poruke
# koja se BAS SAD gradi (merged_texts[-1]) - "preparing to unlock in 15
# minutes." deli skoro celu frazu sa "preparing to unlock in 1 hour."
# koje je TEK zalepljeno, razlikuju se samo u brojci/reci za vreme.
#
# Odbrana: PHRASE_ECHO_SIMILARITY_THRESHOLD proverava fuzzy slicnost
# izmedju kandidata (text) i REPA (tail) onoga sto je vec zalepljeno na
# merged_texts[-1], duzine text+slack - ne cele poruke (razlika u duzini
# bi vestacki spustila ocenu, kao kod _is_prefix_extension). Stvarni
# nastavci recenice (npr. "preparing to unlock in 1 hour." nalepljeno na
# zaglavlje koje se zavrsava sa "...is") imaju NISKU slicnost sa repom
# (~0.2-0.3, testirano i na izmisljenim I na stvarnim primerima iz ovog
# izvestaja) jer nastavljaju NOVU misao, dok PONOVLJENO javljanje (ista
# fraza, druga brojka) ima VISOKU slicnost (~0.68-0.87). Prag 0.55 je
# izabran na sredini, sa udobnom marginom na obe strane. Kao i kod
# stale_fragment, primenjuje se samo za dovoljno duge odlomke
# (MIN_STALE_FRAGMENT_LENGTH) da kratki, generacki repovi ne "pogode"
# slucajno.
PHRASE_ECHO_SIMILARITY_THRESHOLD = 0.55


def _colors_similar(c1, c2, max_distance=COLOR_CONTINUATION_MAX_DISTANCE):
    """Euklidsko rastojanje u RGB prostoru - vidi napomenu uz
    COLOR_CONTINUATION_MAX_DISTANCE iznad. Nepoznata boja (get_line_color()
    povremeno vrati None) se NE racuna kao dokaz PROTIV nastavka - vraca
    True (ne odbacuje na osnovu boje ako je ne znamo)."""
    if c1 is None or c2 is None:
        return True
    r1, g1, b1 = c1
    r2, g2, b2 = c2
    distance = ((r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2) ** 0.5
    return distance <= max_distance


def get_line_color(image_arr, box, quant=12, luminance_thresh=28):
    """Izdvaja dominantnu boju TEKSTA (ne pozadine) unutar kutije koju je
    OCR vratio za jedan red. Nacin na koji ovo radi:

        1. Isece se deo uvecane slike koji odgovara kutiji teksta.
        2. Racuna se "tipicna" (medijana) svetlina tog iseceka.
        3. Pikseli koji se dosta razlikuju od te tipicne svetline se
           smatraju "tekstom" (jer tekst uvek mora da ima kontrast da bi
           bio citljiv), dok ostatak smatramo pozadinom.
        4. Medju tim "tekst" pikselima trazimo najcesciju boju (posle
           grubog zaokruzivanja, da bi se ivice/antialiasing grupisale
           zajedno).

    Testirano na stvarnom screenshot-u iz igre - tacno je izdvojilo
    zelenu boju za obicne poruke i roze boju za Trade poruku."""
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]

    x0 = max(int(min(xs)), 0)
    x1 = min(int(max(xs)), image_arr.shape[1])
    y0 = max(int(min(ys)), 0)
    y1 = min(int(max(ys)), image_arr.shape[0])

    crop = image_arr[y0:y1, x0:x1]
    if crop.size == 0:
        return None

    gray = crop[:, :, 0] * 0.299 + crop[:, :, 1] * 0.587 + crop[:, :, 2] * 0.114
    median_luminance = np.median(gray)

    mask = np.abs(gray - median_luminance) > luminance_thresh
    if mask.sum() < crop.shape[0] * crop.shape[1] * 0.01:
        # ako smo prestrogi pa smo pronasli premalo piksela, popustimo prag
        mask = np.abs(gray - median_luminance) > (luminance_thresh / 2)

    if mask.sum() == 0:
        return None

    text_pixels = crop[mask]
    quantized = text_pixels // quant * quant
    keys = [tuple(p) for p in quantized]
    most_common_quant, _ = Counter(keys).most_common(1)[0]

    selection = np.all(quantized == np.array(most_common_quant), axis=1)
    r, g, b = text_pixels[selection].mean(axis=0).astype(int)

    return int(r), int(g), int(b)


def rgb_to_hex(rgb):
    if rgb is None:
        return "??????"
    r, g, b = rgb
    return f"{r:02x}{g:02x}{b:02x}"


def _similar(a, b, threshold=SIMILARITY_THRESHOLD):
    return difflib.SequenceMatcher(None, a, b).ratio() >= threshold


# "PRODUZENI/OSTECENI NASTAVAK" zastita (dodato posle stvarnog testa -
# korisnik je prijavio da se ISTA poruka povremeno pojavljuje DVA PUTA u
# istoj sesiji, drugi put ZNATNO duza i vidno iskvarena/pomesana sa tudjim
# tekstom - npr. igrac "Chargrill" je prvo prikazan sa kratkom, ispravnom
# porukom, a par ciklusa kasnije se PONOVO pojavio kao "[NOVO]" sa istim
# pocetkom (ista vremenska oznaka/kanal/ime), ali sa dosta doslovno ISTOG
# "repa" teksta koji se u MEDJUVREMENU pojavio zalepljen i na SASVIM
# DRUGU (Enelina) poruku - vidi diskusiju u main_window.py::PollWorker).
#
# STA SE DESAVA: merge_wrapped_lines (iznad) povremeno "zalepi" headerless
# red (ciji je pravi header OCR u potpunosti izgubio, vidi napomenu tamo)
# NA POGRESNU prethodnu poruku - i to RAZLICITO iz ciklusa u ciklus, jer
# se raspored VIDLJIVIH redova u svakom novom snimku malo razlikuje. Tako
# ISTA prava poruka zna da se pojavi VISE PUTA tokom iste sesije: prvi put
# kratka i cista, kasnije znatno duza (sa tudjim repom zalepljenim na
# kraj). Obican fuzzy _similar() na CELIM stringovima ovo NE hvata - kad
# je duza verzija bar ~25-30% duza od krace, SequenceMatcher.ratio() padne
# ISPOD SIMILARITY_THRESHOLD samo zbog razlike u DUZINI, iako se stvarno
# POCINJU identicno (isto zaglavlje + pocetak recenice).
#
# _is_prefix_extension proverava BAS to: da li se POCETAK duzeg kandidata
# (do duzine kraceg + mala tolerancija) fuzzy poklapa sa CELIM kracim,
# vec vidjenim redom - ako da, tretiramo duzu verziju kao "vec vidjenu"
# (isti - samo losije/duze OCR-ovan - red), umesto da je prikazujemo kao
# potpuno novu, sto bi korisniku pokazalo zbunjujuci, delimicno izmisljen
# tekst dodeljen pogresnom govorniku.
_PREFIX_EXTENSION_SLACK = 10


def _is_prefix_extension(shorter, longer, threshold=SIMILARITY_THRESHOLD):
    if len(longer) <= len(shorter):
        return False
    prefix = longer[: len(shorter) + _PREFIX_EXTENSION_SLACK]
    return _similar(shorter, prefix, threshold)


def _content_match(candidate, seen, threshold=SIMILARITY_THRESHOLD):
    """Osnovna logika poklapanja DVA STRINGA (bilo cela linija, bilo samo
    telo poruke - vidi _lines_match ispod) - IZDVOJENA iz prethodne
    _lines_match, da bi je koristila i grana koja poredi CELE redove i
    grana koja poredi SAMO tela poruka (posle izdvajanja zaglavlja). Dva
    NEZAVISNA nacina poklapanja:

        1. Klasicno fuzzy poklapanje CELIH stringova (_similar) - hvata
           slucaj kad je OCR pokupio SKORO ISTI tekst, samo malo
           drugacije procitan (par slova).
        2. _is_prefix_extension (u OBA smera, jer ne znamo unapred da li
           ce KRACA ili DUZA verzija stici prva u seen_lines) - vidi
           napomenu iznad ("PRODUZENI/OSTECENI NASTAVAK").
    """
    if _similar(candidate, seen, threshold):
        return True
    if len(candidate) > len(seen):
        return _is_prefix_extension(seen, candidate, threshold)
    if len(seen) > len(candidate):
        return _is_prefix_extension(candidate, seen, threshold)
    return False


# CETRNAESTA GRESKA (korisnikov predlog, potvrdjen citanjem koda - jos NIJE
# potvrdjena na stvarnom testu, ali logicki sigurno tacna): _lines_match je
# do sada poredila CELE redove (zaglavlje "[vreme] [kanal] [ime]" ZAJEDNO
# sa porukom) kao JEDAN string preko _content_match/difflib.SequenceMatcher.
# Problem: kad je zaglavlje dosta DUZE od same poruke (cest slucaj kod
# kratkih poruka - "ok", "o7", "y"... - narocito uz duza korisnicka imena),
# zaglavlje cini VECINU karaktera u poredjenju i DOMINIRA skorom. Dva
# STVARNO RAZLICITA kratka reda ISTOG igraca u istom (ili susednom) minutu -
# npr. "[10.00][Lipec] ok" i "[10.00][Lipec] o7" - dele skoro CEO string
# (isto vreme, isti kanal, isto ime), pa fuzzy poklapanje CELOG reda lako
# predje SIMILARITY_THRESHOLD iako su same PORUKE potpuno razlicite ("ok" vs
# "o7") - druga poruka bi bila pogresno tretirana kao "vec vidjena" (fuzzy
# duplikat prve) i tiho progutana, iako je STVARNO nova, drugacija poruka.
#
# Ispravka: kad OBA reda (candidate i seen) imaju prepoznatljivo zaglavlje
# (_split_header_message ispod), NAJPRE porede zaglavlja - SAMO ako su
# zaglavlja fuzzy slicna (isti posiljalac/kanal/priblizno vreme) dalje se
# porede SAME PORUKE (bez zaglavlja) preko iste _content_match logike, ali
# SADA nezavisno od duzine/sadrzaja zaglavlja - kratka poruka vise ne moze
# da se "izgubi" u dugackom, gotovo identicnom zaglavlju. Ako BILO KOJI od
# redova NEMA prepoznatljivo zaglavlje (npr. tesko osteceno OCR-om, ili
# whisper/sistemski oblik koji _split_header_message ne pokrije) - vracamo
# se na STARI, poredi-CEO-red nacin (bezbedno - to je tacno ponasanje koje
# je vec postojalo i dokazano radilo za te slucajeve).
#
# POZNATI, NEPROMENJEN KOMPROMIS (isti kao pre ove izmene - vidi napomenu
# uz SEEN_MEMORY_LIMIT iznad): ako igrac posalje DVA IDENTICNA kratka reda
# (npr. "y" pa opet "y") u priblizno ISTOM minutu, drugi ce I DALJE biti
# pogresno tretiran kao "vec vidjen", jer ce i zaglavlje (vreme se razlikuje
# za najvise 1-2 cifre) i poruka (identicna) fuzzy poklopiti. Ova izmena to
# NE pogorsava niti popravlja - cilja ISKLJUCIVO slucaj kad su PORUKE
# razlicite, a zaglavlja slicna.
def _split_header_message(line):
    """Pokusava da izdvoji (zaglavlje, poruka) iz reda - koristi ISTE
    regexe koje merge_wrapped_lines vec koristi da prepozna pocetak NOVE
    poruke (_CHAT_HEADER_RE/_MIN_CHAT_HEADER_RE/_SYSTEM_HEADER_RE/whisper
    regexi), redom od NAJSTROZIJEG ka NAJLABAVIJEM. Vraca None ako NIJEDAN
    ne pogodi (npr. red bez ijedne zagrade, ili tesko osteceno OCR-om
    zaglavlje) - pozivalac (_lines_match) se u tom slucaju vraca na
    poredjenje CELOG reda."""
    for pattern in (
        _CHAT_HEADER_RE,
        # DVADESETDRUGA GRESKA - vidi napomena uz _CHAT_HEADER_RE_LOOSE
        # iznad: probano ODMAH posle strogog _CHAT_HEADER_RE, PRE
        # _MIN_CHAT_HEADER_RE, da SVE TRI zagrade (uklj. imensku) ostanu
        # deo "zaglavlja" za poredjenje i kad je TRECA granica ]-nalik
        # karakter, ne bukvalno "]".
        _CHAT_HEADER_RE_LOOSE,
        _MIN_CHAT_HEADER_RE,
        _SYSTEM_HEADER_RE,
        _WHISPER_OUTGOING_RE,
        _WHISPER_INCOMING_RE,
    ):
        match = pattern.match(line)
        if match:
            return line[: match.end()], line[match.end() :]
    return None


def _lines_match(candidate, seen, threshold=SIMILARITY_THRESHOLD):
    """Da li se candidate racuna kao 'vec vidjen' u odnosu na JEDAN
    konkretan red (seen) iz memorije - vidi find_new_lines() ispod gde se
    ovo koristi. Vidi "CETRNAESTA GRESKA" iznad za punu pricu zasto se
    zaglavlje i poruka SADA porede ODVOJENO za DIREKTNO (priblizno-iste-
    duzine) poklapanje - ALI "produzeni/osteceni nastavak" (razlicite
    duzine, vidi "PRODUZENI/OSTECENI NASTAVAK" napomenu iznad) i dalje
    NAMERNO poredi CELE redove (zaglavlje + poruka zajedno): deljeno
    zaglavlje je tu LEGITIMAN dodatni dokaz da je u pitanju ISTA poruka,
    samo produzena/osteceno OCR-ovana - testirano da odvajanje zaglavlja
    OVDE (umesto na celim redovima) pokvari to prepoznavanje (kratka
    poruka + njen produzeni/osteceni oblik vise ne bi fuzzy poklopili SAMO
    na osnovu tela, jer produzeni deo cini veliki deo razlike)."""
    cand_split = _split_header_message(candidate)
    seen_split = _split_header_message(seen)

    if cand_split is not None and seen_split is not None:
        cand_header, cand_message = cand_split
        seen_header, seen_message = seen_split

        # DVADESETOSMA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
        # terminalski izvestaj - "o/" od Durinara prikazano DVA PUTA, sa
        # ISTIM vremenom/kanalom/imenom): dva OCR prolaza istog reda su se
        # razlikovala SAMO u tome GDE je razmak izmedju treceg zaglavlja i
        # tela "zalutao" - "...[Durinar] o/" (razmak PRE tela) naspram
        # "...[Durinar]o/" (razmak umesto toga posle "[19.31]"). Telo
        # poruke je onda bilo " o/" naspram "o/" - SequenceMatcher.ratio()
        # ovo racuna kao SVEGA 0.80 (2 od 5 ukupnih karaktera "visak"),
        # tik ispod SIMILARITY_THRESHOLD=0.82 - iako je razlika ciste
        # beline, bez ikakvog stvarnog znacaja. DVADESETSESTA GRESKA
        # dijagnostika (iznad) je OVO tacno i pokazala (omer=0.800) na
        # stvarnom testu - prvi konkretan, nedvosmislen slucaj otkad je
        # dodata (za razliku od "'ello" slucaja iz istog izvestaja, gde je
        # tekst STVARNO bio razlicit, ne samo razmaci - vidi tamo).
        #
        # Ispravka: telo poruke se sada poredi BEZ vodece/zavrsne beline
        # (strip()) - beline na IVICAMA tela nikad ne mogu biti stvaran
        # sadrzaj poruke (za razliku od beline USRED teksta, koju i dalje
        # NE diramo - "CHEATERs" vs "CHEATERS" regresija iz DVADESETA
        # GRESKE ostaje netaknuta, jer je ta razlika USRED reci, ne na
        # ivici tela).
        cand_message = cand_message.strip()
        seen_message = seen_message.strip()

        if not _content_match(cand_header, seen_header, threshold):
            return False

        # Direktno poklapanje - SAMO na telu poruke, bez zaglavlja (vidi
        # "CETRNAESTA GRESKA" iznad).
        #
        # DVADESETA GRESKA, POKUSANA PA VRACENA NAZAD (korisnikova
        # ispravka - VAZNA lekcija, ostavljeno kao upozorenje za ubuduce):
        # dve poruke ("[AFK Legends][Deran] pfff... CHEATERs!" i istog
        # igraca "...CheaTers!") su OVDE bile POGRESNO protumacene kao
        # ISTA poruka procitana dva puta razlicitom velicinom slova -
        # dodata je case-INSENSITIVE provera tela poruke da ih spoji.
        # Korisnik je POTVRDIO da su to bile DVE STVARNO RAZLICITE poruke
        # (jedna "CHEATERS!" mnozina, druga "CHEATER!" jednina) - sama OCR
        # citanja su slucajno ispala medjusobno slicna (i pogresno OBA sa
        # zavrsnim "s"), sto je NAS naveo na pogresan zakljucak da je u
        # pitanju isti tekst procitan dvaput. Case-insensitive provera bi
        # (i ubuduce ce) OVAKVE genuinski RAZLICITE poruke (koje se
        # slucajno razlikuju SAMO u velicini slova ili u par slova koja se
        # ionako gube u OCR sumu) POGRESNO spajala u jednu - gore od
        # prilike da se ISTA poruka povremeno prikaze dvaput. VRACENO na
        # iskljucivo case-SENSITIVE poredjenje tela poruke, kao pre ovog
        # pokusaja - vidi razgovor pre nego sto se ovo ikad ponovo proba,
        # I trazi MNOGO jaci dokaz (npr. IDENTICAN ostatak recenice oko
        # razlike) pre nego sto se case-insensitive poredjenje ponovo
        # uvede bilo gde u dedup logici.
        if _similar(cand_message, seen_message, threshold):
            return True

        # Zaglavlja se poklapaju, ali tela NISU direktno slicna - moguc je
        # "produzeni/osteceni nastavak" (razlicite duzine poruka). Ovde SE
        # VRACAMO na CELE redove (zaglavlje ukljuceno) - vidi napomenu u
        # docstring-u iznad zasto je to ovde ispravno, ne "stari bug".
        if len(candidate) > len(seen):
            return _is_prefix_extension(seen, candidate, threshold)
        if len(seen) > len(candidate):
            return _is_prefix_extension(candidate, seen, threshold)
        return False

    return _content_match(candidate, seen, threshold)


# DVADESETSESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - ISTA pozdravna poruka se pojavila kao TRI razlicita OCR
# "krnja" oblika u istoj sesiji - "'ell0 o/", "'ello 0?urinar itizen of
# RepublicofJoew", "'ell0 0" - i find_new_lines ih je sve tri prikazao kao
# odvojene, "nove" poruke): izmereno DIREKTNO ovim istim poredjenjem
# (_split_header_message + telo-telo SequenceMatcher, isto sto i
# _lines_match koristi) - prva i treca varijanta ("'ell0 o/" vs "'ell0 0")
# imaju telo-omer TACNO 0.80, tik ISPOD SIMILARITY_THRESHOLD=0.82 (blizak
# promasaj), ALI prva i druga, kao i druga i treca varijanta imaju omer
# SVEGA ~0.26-0.29 - NISU blizak promasaj, vec suprotno, potpuno razlicit
# tekst (OCR je u tom snimku pokupio sasvim drugaciji podskup karaktera iz
# iste, verovatno u igri prelomljene poruke). Ovo znaci da NIJE bezbedno
# samo spustiti SIMILARITY_THRESHOLD (pomoglo bi SAMO prvom paru, slucajno
# blizu praga - DVADESETA GRESKA iznad je vec pokazala, na stvarnom testu,
# da je labavije poredjenje ovde opasno: PRIHVATILO je dve STVARNO
# RAZLICITE poruke kao istu). Bez vise podataka (koliko je ovakvih "blizak
# promasaj" slucajeva TIPICNO, i da li bi niz prag stvarno pomogao vise
# nego sto bi stetio) ne mozemo pouzdano izabrati novu vrednost praga -
# ne nagadjamo.
#
# Ispravka (za sada): CISTO dijagnosticka dopuna (ne menja NIKAKVO
# ponasanje find_new_lines/_lines_match) - kad se red NE prepozna kao "vec
# vidjen", a ipak postoji neki seen red sa slicnim zaglavljem (isti
# sagovornik/kanal/priblizno vreme) cije se TELO poruke ipak priblizilo
# pragu, ispisujemo omer - da bismo na SLEDECEM testu imali stvarne brojeve
# za VISE ovakvih slucajeva odjednom, umesto da zakljucujemo iz jednog.
_DEDUP_NEAR_MISS_FLOOR = 0.5


def _dedup_near_miss_ratio(candidate, seen, threshold=SIMILARITY_THRESHOLD):
    """DVADESETSESTA GRESKA - vidi napomena iznad. Vraca omer TELA poruke
    (ISTA podela kao _lines_match) ako su zaglavlja dovoljno slicna da
    poredjenje tela uopste ima smisla, inace None (potpuno drugaciji
    sagovornik/kanal - nije "blizak promasaj", vec ocekivano razlicito)."""
    cand_split = _split_header_message(candidate)
    seen_split = _split_header_message(seen)
    if cand_split is None or seen_split is None:
        return None
    cand_header, cand_message = cand_split
    seen_header, seen_message = seen_split
    if not _content_match(cand_header, seen_header, threshold):
        return None
    return difflib.SequenceMatcher(None, cand_message, seen_message).ratio()


# TRIDESETPRVA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj, naslovljen "Few lines of chat so many returns" - par stvarnih
# poruka je prevedeno/prikazano PO DVA-TRI PUTA): korisnikov log pokazuje
# JEDNU poruku igraca Lipec ("almost whole lvl to it...") poslatu na
# Google prevod TRI puta zaredom, sa TRI razlicita OCR ocitavanja ISTE
# vremenske oznake: "[07.05]", "[o? -05]", "[o7- e5]" - kanal ("solo") i
# ime ("Lipec"/"lipec") su u sve tri skoro identicni, ali _lines_match
# (iznad) prvo poredi CEO header (vreme+kanal+ime ZAJEDNO, vidi
# CETRNAESTA GRESKA) - kad je BAS vremenska oznaka (dokazano najosetljiviji
# deo na OCR sum, cifre lose antialiasovane na malom tekstu) procitana
# toliko razlicito da ukupan header padne ispod SIMILARITY_THRESHOLD, cela
# provera vraca False PRE nego sto uopste stigne do poredjenja TELA poruke
# (koje je u sve tri verzije prakticno identicno) - ista pojava i za
# "so close to 60" (Sorachi, Solo) u istom logu, prikazano DVA puta.
#
# Zasto se NE moze samo "prepoznati i skinuti" vremensku zagradu proverom
# da li njen sadrzaj STVARNO izgleda kao vreme (_bracket1_is_real_time,
# vec postoji za DRUGE svrhe): upravo GORE navedeni stvarni primeri
# ("o? -05", "o7- e5") NISU validne cifre nakon OCR ostecenja - takva
# provera bi ih ignorisala i NISTA ne bi skinula, tacno promasujuci bas
# slucaj koji pokusavamo da resimo. Umesto toga, koristimo STRUKTURNI
# signal: koji PATERN (iz _split_header_message liste) je pogodio zaglavlje
# - _CHAT_HEADER_RE/_CHAT_HEADER_RE_LOOSE UVEK predstavljaju oblik
# [vreme][kanal][ime] (tri zagrade, vidi DVADESETTRECA GRESKA - kad prva
# zagrada NIJE vreme, header ima SAMO DVE zagrade i pogadja
# _MIN_CHAT_HEADER_RE umesto ovih), pa je BEZBEDNO skinuti prvu zagradu
# SVAKI PUT kad je BAS jedan od ova dva paterna pogodio - bez obzira da li
# njen (mozda osteceni) sadrzaj jos uvek lici na broj.
#
# VAZAN, NAMERNO OGRANICEN domet ove ispravke (procena rizika, vidi
# "POZNATI KOMPROMIS" napomena uz SEEN_MEMORY_LIMIT ispod - ISTI princip,
# sada prosiren): kad bismo vreme potpuno izbacili iz poredjenja SVUDA (u
# celoj SEEN_MEMORY_LIMIT=400 memoriji), igrac koji STVARNO posalje istu
# kratku poruku (npr. "gm!") dvaput u razmaku od sat-dva (ili duze) u istoj
# sesiji bi DRUGI put bio pogresno progutan kao "vec vidjen", jer bi kanal
# +ime+telo poklopili, a vreme vise ne bi ucestvovalo u proveri UOPSTE -
# to bi bilo GORE od retkog OCR duplikata koji sada resavamo. Zato je nova,
# "vreme-neosetljiva" provera (_lines_match_ignoring_time ispod) NAMERNO
# koriscena SAMO u find_new_lines, i to SAMO protiv poslednjih
# RECENT_TIME_IGNORE_WINDOW vec vidjenih redova (ne cele memorije) - dovoljno
# da uhvati BAS ovaj obrazac (isti red ponovo OCR-ovan par ciklusa kasnije,
# dok je jos vidljiv na ekranu), a suvise usko da bi progutalo poruku koja
# se STVARNO ponovi tek mnogo kasnije (posle RECENT_TIME_IGNORE_WINDOW drugih
# redova).
def _header_leading_bracket_is_time_slot(line):
    """Da li PRVA zagrada u zaglavlju reda strukturno zauzima "vremenski
    slot" (oblik [vreme][kanal][ime], TRI zagrade) - prepoznato PO TOME
    koji _split_header_message paterna pogadja CEO red (isti redosled), NE
    po tome da li sadrzaj te zagrade jos uvek lici na broj (vidi TRIDESETPRVA
    GRESKA iznad zasto je ovo BITNA razlika)."""
    return bool(_CHAT_HEADER_RE.match(line) or _CHAT_HEADER_RE_LOOSE.match(line))


def _header_identity_part(line, header):
    """Vraca deo VEC IZDVOJENOG zaglavlja (header) koji identifikuje
    POSILJAOCA (kanal+ime) - BEZ vodece vremenske zagrade kad ona postoji
    (vidi TRIDESETPRVA GRESKA). `line` je ORIGINALNI, neizdvojeni red (isti
    koji je prosledjen _split_header_message-u) - koristi se SAMO da se
    odredi da li vodeca zagrada uopste predstavlja vreme (vidi
    _header_leading_bracket_is_time_slot). Kad header NEMA vodecu vremensku
    zagradu (SVEGA dve zagrade, ili sistemski/whisper oblik), vraca header
    NEPROMENJEN - nema sta bezbedno da se skine, sve sto ima JESTE identitet."""
    if not _header_leading_bracket_is_time_slot(line):
        return header
    # _THIRD_BRACKET_ANY_CLOSE_RE (DVADESETTRECA/DVADESETCETVRTA GRESKA) je
    # OPSTA "prva zagrada + BILO KOJA validna granica (doslovna ili
    # ]-nalik)" provera - ovde je ponovo koristimo (bez izmene) da nadjemo
    # GDE se vodeca (vremenska) zagrada zavrsava, bez obzira koji tacno
    # karakter je OCR upotrebio za granicu.
    match = _THIRD_BRACKET_ANY_CLOSE_RE.match(header)
    if not match:
        return header  # ne bi trebalo da se desi - header je vec potvrdjen da pocinje zagradom
    identity = header[match.end():].lstrip()

    # TRIDESETPRVA GRESKA, DOPUNA NADJENA NA STVARNOM TESTU OVOG FIKSA
    # (test sa "[solo][lipec]" naspram "[Solo] [Lipec]" - identican
    # kanal+ime, SAMO velicina slova I razmak izmedju druge/trece zagrade
    # razliciti - omer 0.8148, TIK ispod SIMILARITY_THRESHOLD=0.82): sam
    # ovaj fajl VEC dokazuje na desetinama mesta (svi \s* u regexima iznad)
    # da razmak IZMEDJU zagrada (npr. "[Solo][Lipec]" naspram "[Solo]
    # [Lipec]") NIKAD nije semanticki znacajan, cisto OCR/prikaz sum - ali
    # SEQUENCEMATCHER ga i dalje racuna kao razliku. Uklanjamo GA (I SAMO
    # NJEGA - razmak UNUTAR sadrzaja zagrade, npr. naziv kanala "AFK
    # Legends", NIJE dirnut, jer TU razmak MOZE biti stvaran deo naziva)
    # da bi identitet ostao pouzdaniji upravo u kombinaciji sa vec
    # uklonjenom vremenskom zagradom iznad.
    return re.sub(r"\]\s+\[", "][", identity)


def _lines_match_ignoring_time(candidate, seen, threshold=SIMILARITY_THRESHOLD):
    """TRIDESETPRVA GRESKA - vidi opsirna napomena iznad. ISTA osnovna
    logika kao _lines_match (poredi IDENTITET zaglavlja, pa TELO poruke),
    OSIM sto se za identitet zaglavlja koristi _header_identity_part
    (kanal+ime, BEZ vodece vremenske zagrade kad postoji) umesto celog
    zaglavlja. NAMERNO ne sadrzi "produzeni/osteceni nastavak" (prefix-
    extension) granu koju _lines_match ima - ta zastita i dalje radi
    ISKLJUCIVO kroz _lines_match (pozvano NEZAVISNO, PRE ove funkcije, u
    find_new_lines), ova funkcija je dodatna, uza provera SAMO za direktno
    poklapanje tela poruke. Vraca False (ne None) kad se zaglavlje uopste
    ne moze izdvojiti - pozivalac (find_new_lines) ovu funkciju koristi
    SAMO kao DODATNU proveru uz vec postojecu _lines_match, nema potrebe za
    fallback-om na poredjenje celog reda ovde."""
    cand_split = _split_header_message(candidate)
    seen_split = _split_header_message(seen)
    if cand_split is None or seen_split is None:
        return False
    cand_header, cand_message = cand_split
    seen_header, seen_message = seen_split

    cand_identity = _header_identity_part(candidate, cand_header)
    seen_identity = _header_identity_part(seen, seen_header)
    if not _content_match(cand_identity, seen_identity, threshold):
        return False

    cand_message = cand_message.strip()
    seen_message = seen_message.strip()
    return _similar(cand_message, seen_message, threshold)


# ---------------------------------------------------------------------------
# NOVI (glavni) mehanizam za "vec vidjeno" prepoznavanje - find_new_lines()
# ispod. find_new_start_index() (definisano dole) je PRETHODNI pristup -
# OSTAVLJEN u fajlu radi istorije/eventualne buduce upotrebe, ali VISE SE
# NE KORISTI iz glavne aplikacije (PollWorker u gui/main_window.py) - vidi
# napomenu uz find_new_lines() zasto.
#
# STA JE BILO POGRESNO SA POZICIONIM (prozor) PRISTUPOM: find_new_start_index
# zahteva da se CEO preklapajuci prozor (dug koliko god redova se poklapa)
# poravna KAO CELINA - cak i uz MAX_WINDOW_MISMATCH_RATIO toleranciju
# (25% redova sme da "promasi"), na STVARNOM testu (dug chat, desetine
# vidljivih redova odjednom) se pokazalo da OCR sum na VECIM prozorima
# CESTO premasuje i tu toleranciju u ODREDJENOM ciklusu (nema garancije
# da je sum ravnomerno rasporedjen - ume da se "zgusne" u jednom lošem
# snimku) - kad se to desi, CEO prozor se odbaci, sto dovodi do totalnog
# promasaja i ponovnog ispisivanja CELOG vec prikazanog bloka. Na
# stvarnom testu se ovo ponavljalo DESETINAMA puta tokom jedne sesije,
# neki blokovi su se ponovo ispisali i po 10+ puta.
#
# NOVI pristup (find_new_lines) OTVORENO NAPUSTA ideju "prozora" - umesto
# da trazimo GDE se prethodni i trenutni snimak poklapaju kao dva niza,
# pamtimo (SEEN_MEMORY - vidi SEEN_MEMORY_LIMIT ispod) skup do sada VEC
# PRIKAZANIH redova (bez obzira na njihovu poziciju), i za SVAKI red iz
# NOVOG snimka pojedinacno proveravamo da li fuzzy poklapa NESTO iz te
# memorije - ako da, vec je prikazan (preskace se); ako ne, nov je
# (prikazuje se i dodaje u memoriju). Ovo je OTPORNIJE na OCR sum jer
# svaki red proverava NEZAVISNO - jedan losije procitan red vise ne moze
# da "obori" citav prozor od desetina drugih, ispravno procitanih redova.
#
# POZNATI KOMPROMIS (namerno prihvacen posle testiranja): ako igrac
# NAMERNO posalje DVA IDENTICNA (ili gotovo identicna) kratka reda u ISTOM
# minutu (npr. "kD" dva puta zaredom) - drugi ce biti pogresno tretiran
# kao "vec vidjen" i preskocen, jer memorija ne pamti POZICIJU/REDOSLED,
# samo SADRZAJ. Ovo je redak slucaj (isti igrac, isti kanal, ista minuta,
# gotovo identican tekst) naspram ranijeg problema (desetine ponovljenih
# redova u SVAKOM dužem testu) - procenjeno da je ova zamena vredna.
# ---------------------------------------------------------------------------

# Koliko NAJSKORIJIH prikazanih redova pamtimo radi poredjenja - dovoljno
# veliko da pokrije sve sto je jos vidljivo na ekranu (i malo vise), a
# ipak ograniceno da memorija/vreme poredjenja ne rastu neograniceno
# tokom vrlo duge sesije (satima).
SEEN_MEMORY_LIMIT = 400

# TRIDESETPRVA GRESKA - vidi opsirna napomena uz _lines_match_ignoring_time
# iznad: koliko NAJSKORIJIH vec vidjenih redova (NE cela SEEN_MEMORY_LIMIT
# memorija) sme da ucestvuje u "vreme-neosetljivom" poredjenju u
# find_new_lines ispod. Namerno MALO u odnosu na SEEN_MEMORY_LIMIT - dovoljno
# da pokrije isti red ponovo OCR-ovan par ciklusa kasnije dok je jos vidljiv
# na ekranu (stvaran uzrok ove ispravke), a dovoljno usko da se NE pomesa
# sa stvarno ponovljenom porukom poslatom mnogo kasnije u istoj sesiji (vidi
# "POZNATI KOMPROMIS" napomena malo iznad - ISTI kompromis, ovde SVESNO
# NE prosiren na celu memoriju).
RECENT_TIME_IGNORE_WINDOW = 25


# TRIDESETDRUGA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - poruke poput "[lipeclwe don't have..."/"[Artamefuljim
# assuming..." dosledno prikazivane vise puta, sa RAZLICITIM ]-nalik
# karakterom svaki put - korisnik je DVA PUTA izricito trazio da sacekamo
# vise dokaza pre nego sto ovo diramo, sada imamo treci konkretan primer):
# ovo je TACNO onaj oblik koji DVADESETCETVRTA GRESKA (iznad) namerno NE
# odbacuje - trecoj (imenskoj) zagradi NEDOSTAJE SVAKA granica (ni "]" ni
# ]-nalik karakter ni apostrof - OCR je zalepio PRVO SLOVO PORUKE direktno
# uz osteceni zavrsetak imena, BEZ ijednog razdvajaca), pa
# _split_header_message ne uspeva NI STROGI NI LABAVI pokusaj - vraca
# None za taj red. _lines_match (i TRIDESETPRVA GRESKA provera iznad) se
# onda vracaju na poredjenje CELIH redova (ukljucujuci vremensku oznaku) -
# kratke poruke ovog oblika onda ne predju prag cak i kad je STVARNA
# poruka identicna, jer razlika u vremenskoj oznaci PLUS jedan promenjen
# karakter imena zajedno cine prevelik deo kratkog reda.
#
# ZASTO SE NE MOZE JEDNOSTAVNO PROSIRITI _BOUNDARY_RE_PART/
# _CHAT_HEADER_RE_LOOSE da prihvati OVAJ oblik (nulta granica, bez ijednog
# razdvajaca): to bi znacilo da BILO KOJI ]-nalik karakter ("1lij") USRED
# STVARNOG imena (npr. igrac po imenu "Lila" ili "Nikita") moze slucajno
# biti pogresno protumacen kao granica zagrade - upravo regresija koju je
# SESNAESTA GRESKA vec jednom ispravila (vidi tamo). Bez pouzdanog
# razdvajaca (razmak/apostrof/otvorena zagrada, vidi
# _BOUNDARY_RE_PART_NAME_CLOSE), NEMA STRUKTURNOG nacina da se pouzdano
# odredi GDE se ime zavrsava i poruka pocinje - zato se ovaj problem NE
# resava na nivou PARSIRANJA (rizicno, dira sve buduce redove ovog
# oblika), vec SAMO na nivou DEDUP POREDJENJA (bezbednije - najgori ishod
# pogresne odluke ovde je da se poruka POKAZE dvaput, ne da neka STVARNO
# RAZLICITA poruka zauvek nestane).
#
# Ispravka: umesto da pokusamo (nemoguce, bez razdvajaca) da tacno
# odvojimo ime od poruke, poredimo SVE POSLE vremena+kanala (SAMO DVE
# zagrade, ne tri) kao JEDAN blok. _is_glued_name_corruption ispod
# prepoznaje TACNO isti oblik koji DVADESETCETVRTA GRESKA vec odlucuje da
# ZADRZI (ne ponavljamo tu odluku, samo je PONOVO KORISTIMO ovde), a
# _lines_match_glued_name onda poredi taj blok (ime+poruka zajedno - i
# dalje sadrzi osteceni karakter imena, ali TO je svega 1 karakter
# razlike) izmedju kandidata i vec vidjenog reda - bezbednije nego
# poredjenje CELIH redova, jer je vremenska oznaka (najosetljiviji, po
# TRIDESETPRVA GRESKA vec dokazano najsumljiviji deo) VEC odsecena PRE
# poredjenja. Isti kanal (case-insensitive) mora da se poklopi - razlicit
# kanal je sigurno razlicit sagovornik, cak i uz slucajno slicnu poruku.
# Isto NAMERNO OGRANICENO na RECENT_TIME_IGNORE_WINDOW (deljeno sa
# TRIDESETPRVA GRESKA) - ista logika, isti kompromis, isti razlog.
def _is_glued_name_corruption(line):
    """Da li `line` ima TACNO oblik koji DVADESETCETVRTA GRESKA namerno
    ZADRZAVA (ne odbacuje): vreme+kanal prepoznati (dve zagrade), treca
    (imenska) zagrada se OTVARA ali NEMA NIKAKVU granicu (ni "]" ni
    ]-nalik karakter) NEGDE u ostatku, ALI ostatak IPAK sadrzi razmak
    (dokaz da je OCR stvarno uhvatio reci poruke, ne samo izgubio sve)."""
    two_bracket_match = _MIN_CHAT_HEADER_RE.match(line) or _MIN_CHAT_HEADER_RE_LOOSE.match(line)
    if not two_bracket_match:
        return False
    if not _bracket1_is_real_time(line):
        return False
    brackets = _TWO_BRACKETS_RE.match(line)
    bracket2 = brackets.group(2) if brackets else ""
    if bracket2.strip().lower() in (c.lower() for c in _SYSTEM_CHANNELS_NO_NAME):
        return False
    rest = line[two_bracket_match.end():]
    if not _OPENS_BRACKET_RE.match(rest):
        return False
    if _THIRD_BRACKET_ANY_CLOSE_RE.match(rest):
        return False  # ima granicu (bukvalnu ili ]-nalik) - NIJE ovaj slucaj
    if not _HAS_WHITESPACE_RE.search(rest):
        return False  # nema NIJEDAN razmak - to je DVADESETCETVRTA GRESKA "odbaci", ne ovaj slucaj
    return True


def _lines_match_glued_name(candidate, seen, threshold=SIMILARITY_THRESHOLD):
    """TRIDESETDRUGA GRESKA - vidi opsirna napomena iznad. Probava
    poredjenje SAMO kad je KANDIDAT prepoznat kao "zalepljeno ime bez
    razdvajaca" (_is_glued_name_corruption) - u tom slucaju poredimo SVE
    POSLE vremena+kanala (ime+poruka zajedno, kao jedan blok) izmedju
    candidate i seen, umesto CELIH redova (koji bi ukljucili i
    najsumljiviju vremensku oznaku)."""
    if not _is_glued_name_corruption(candidate):
        return False

    cand_match = _MIN_CHAT_HEADER_RE.match(candidate) or _MIN_CHAT_HEADER_RE_LOOSE.match(candidate)
    seen_match = _MIN_CHAT_HEADER_RE.match(seen) or _MIN_CHAT_HEADER_RE_LOOSE.match(seen)
    if not cand_match or not seen_match:
        return False
    if not _bracket1_is_real_time(seen):
        return False

    cand_brackets = _TWO_BRACKETS_RE.match(candidate)
    seen_brackets = _TWO_BRACKETS_RE.match(seen)
    cand_channel = cand_brackets.group(2).strip().lower() if cand_brackets else ""
    seen_channel = seen_brackets.group(2).strip().lower() if seen_brackets else ""
    if cand_channel != seen_channel:
        return False

    return _similar(candidate[cand_match.end():], seen[seen_match.end():], threshold)


def find_new_lines(seen_lines, current_lines, threshold=SIMILARITY_THRESHOLD, current_colors=None):
    """Za SVAKI red iz current_lines (redom) proverava da li fuzzy
    poklapa NESTO u seen_lines (vec prikazani redovi iz ranijih ciklusa,
    ili ranije u OVOM istom pozivu). Vraca (novi_redovi, novi_boje,
    azurirana_seen_lines) - novi_redovi/novi_boje su oni koje treba
    prikazati (istim redosledom kao u current_lines), a azurirana_seen_lines
    je seen_lines + svi upravo pronadjeni novi redovi (pozivalac je treba
    sacuvati i proslediti NAZAD u sledeci poziv - i po potrebi skratiti na
    SEEN_MEMORY_LIMIT, vidi caller u gui/main_window.py).

    current_colors: opciona lista ISTE duzine kao current_lines (boja za
    svaki red, sparena po POZICIJI) - ako je data, novi_boje ce sadrzati
    odgovarajucu boju za svaki nov red (izbegava nepouzdano sparivanje
    preko recnika, koje bi pomesalo boje kad se ISTI tekst pojavi vise
    puta u istom snimku, npr. dve poruke "kD" zaredom). Ako nije data,
    novi_boje ce biti None za svaki red."""
    updated_seen = list(seen_lines)
    new_lines = []
    new_colors = []

    colors = current_colors if current_colors is not None else [None] * len(current_lines)

    for line, color in zip(current_lines, colors):
        if any(_lines_match(line, seen, threshold) for seen in updated_seen):
            continue
        # TRIDESETPRVA GRESKA - vidi opsirna napomena uz
        # _lines_match_ignoring_time/RECENT_TIME_IGNORE_WINDOW iznad: uobicajeno
        # poklapanje gore NIJE naslo nista, probaj JOS JEDNOM, SAMO protiv
        # poslednjih RECENT_TIME_IGNORE_WINDOW vec vidjenih redova, ovog puta
        # ignorisuci vodecu vremensku zagradu u poredjenju zaglavlja - cest
        # izvor laznih "novih" duplikata kad OCR nekoliko puta zaredom
        # razlicito (i sve pogresnije) procita BAS vremensku oznaku iste,
        # jos vidljive poruke.
        recent_seen = updated_seen[-RECENT_TIME_IGNORE_WINDOW:]
        if any(_lines_match_ignoring_time(line, seen, threshold) for seen in recent_seen):
            continue
        # TRIDESETDRUGA GRESKA - vidi opsirna napomena uz
        # _is_glued_name_corruption/_lines_match_glued_name iznad: JOS
        # JEDAN pokusaj, i dalje SAMO protiv poslednjih
        # RECENT_TIME_IGNORE_WINDOW vec vidjenih redova (isti kompromis
        # kao TRIDESETPRVA GRESKA iznad) - ovog puta za slucaj kad je
        # TRECA (imenska) zagrada OCR-om zalepljena direktno za pocetak
        # poruke, bez ijednog razdvajaca, pa ni obicno ni "vreme-neosetljivo"
        # poredjenje iznad nisu mogli da izdvoje zaglavlje uopste.
        if any(_lines_match_glued_name(line, seen, threshold) for seen in recent_seen):
            continue
        # DVADESETSESTA GRESKA - vidi opsirna napomena uz
        # _dedup_near_miss_ratio iznad: CISTO dijagnosticka provera (ne
        # utice na odluku iznad, koja je vec doneta) - ako je ovaj red
        # "skoro" fuzzy poklopio neki vec vidjen red, ispisujemo koliko
        # blizu, da bismo na SLEDECEM testu imali stvarne brojeve za VISE
        # ovakvih slucajeva pre nego sto diramo SIMILARITY_THRESHOLD.
        best_ratio = None
        best_seen = None
        for seen in updated_seen:
            ratio = _dedup_near_miss_ratio(line, seen, threshold)
            if ratio is not None and (best_ratio is None or ratio > best_ratio):
                best_ratio = ratio
                best_seen = seen
        if best_ratio is not None and best_ratio >= _DEDUP_NEAR_MISS_FLOOR:
            print(
                "    [DIJAGNOSTIKA dedup blizak promasaj] omer="
                f"{best_ratio:.3f} (prag={threshold}) tekst={line!r} "
                f"najblizi_vec_vidjen={best_seen!r}"
            )
        new_lines.append(line)
        new_colors.append(color)
        updated_seen.append(line)

    return new_lines, new_colors, updated_seen


def find_new_start_index(previous_lines, current_lines, threshold=SIMILARITY_THRESHOLD):
    """PRETHODNI (vise se ne koristi iz glavne aplikacije - vidi napomenu
    iznad) pristup: trazi NAJVECI moguci "rep" prethodnog snimka koji se
    poklapa sa "pocetkom" trenutnog snimka - sve POSLE te tacke su NOVI
    redovi. Vraca 0 ako nema prethodnih redova, ili ako uopste nema
    preklapanja (potpun promasaj - vidi MISMATCH_CONFIRM_COUNT gore, i
    kako se to koristi u pozivaocu, za zastitu od jednog loseg OCR
    snimka).

    TOLERANTNO poklapanje (izmena nakon testa u OBICNOJ upotrebi): prozor
    se prihvata i kad NIJE bas SVAKI red pojedinacno fuzzy poklopljen -
    dozvoljeno je da do MAX_WINDOW_MISMATCH_RATIO (25%) redova u prozoru
    "promasi" poklapanje, i dalje se racuna kao ISTI (vec vidjen) blok,
    samo procitan sa vise OCR suma na par redova u OVOM snimku. Ti
    "promaseni" redovi se NECE ponovo prikazati (nalaze se PRE granice
    koju ova funkcija vrati) - njihov tekst u previous_texts osnovi ce
    biti zamenjen svezim (ovog ciklusa) ocitavanjem, kako je vec radjeno
    i pre ove izmene. Mali prozori namerno ostaju STROGI - broj
    dozvoljenih promasaja se racuna kao ceo deo (overlap *
    MAX_WINDOW_MISMATCH_RATIO), sto je 0 za prozore manje od 4 reda, da
    bi se izbeglo da par redova "slucajno" fuzzy poklopi i lazno potvrdi
    pogresno poravnanje."""
    if not previous_lines:
        return 0

    max_overlap = min(len(previous_lines), len(current_lines))
    for overlap in range(max_overlap, 0, -1):
        prev_tail = previous_lines[-overlap:]
        curr_head = current_lines[:overlap]
        mismatches = sum(
            0 if _similar(p, c, threshold) else 1
            for p, c in zip(prev_tail, curr_head)
        )
        allowed_mismatches = int(overlap * MAX_WINDOW_MISMATCH_RATIO)
        if mismatches <= allowed_mismatches:
            return overlap

    return 0


def merge_wrapped_lines(texts, colors, positions=None, seen_lines=None):
    """Spaja OCR redove koji su VIZUELNI nastavak iste chat poruke (kad je
    poruka preduga za jedan red u igri, pa se prelama u dva ili vise reda)
    - u JEDNU logicku poruku, PRE nego sto se poredi (dedup) ili salje na
    prevod.

    Zasto je ovo bitno: bez ovoga se nastavak prelomljene poruke tretira
    kao SASVIM ODVOJENA, samostalna recenica pri prevodu - gubi se
    kontekst prve polovine, sto moze da promeni (ili potpuno pokvari)
    prevod tog dela. Potvrdjeno na stvarnom testu (translation_window_test
    faza razvoja): "ne kužim kaj se događa? Kak si si spremil da se" +
    "mrkva ne raspušča?" su bili DVA odvojena OCR reda (jedna poruka koja
    se prelomila) - i prevodila su se kao dve nepovezane recenice.

    Kako prepoznajemo nastavak: SVAKA prava (nova) chat poruka u ovoj igri
    POCINJE vremenskom oznakom "[HH.MM]" - koristimo ISTI "labav" regex
    (LOOSE_TIMESTAMP_RE) koji koristi i TimestampTracker, da bismo
    tolerisali iste OCR nesavrsenosti u citanju cifara (npr. "0" procitano
    kao "o"). Red koji NE POCINJE tako se smatra nastavkom NEPOSREDNO
    PRETHODNOG reda - nadovezuje se razmakom. Ako je BAS PRVI red u
    snimku takav (nema vremensku oznaku - npr. vrh vidljivog chata je
    zapravo nastavak poruke koja je vec "iscurela" van vidljive oblasti
    na gore) - ostaje kao sopstveni, zaseban red, jer nema na sta da se
    nadoveze unutar OVOG snimka.

    Boja spojenog reda je boja NJEGOVOG PRVOG dela - svi nastavci iste
    poruke vec dele istu boju u igri, pa ovo ne gubi informaciju.

    ODBACIVANJE UI SUMA (dodato posle testa u realnoj upotrebi): OCR
    region za chat povremeno "pokupi" i UI elemente koji NISU chat (npr.
    tooltip iznad predmeta, karticu predmeta, crafting panel, "SORT
    TRANSFER", "LOADING Ucitavanje resursa...", koordinate igraca) - ako
    takav red SLUCAJNO pocinje necim sto lici na vremensku oznaku (npr.
    izolovano "[06.04]" bez ostatka), do sada bi se to tretiralo kao
    "prava nova poruka" (LOOSE_TIMESTAMP_RE je pogodio pocetak), sto je
    ubacivalo besmislene redove u prikaz I MRSILO dedup poredjenje u
    find_new_start_index (koji ocekuje da se chat samo nadovezuje, nikad
    ne dobija "izolovane" redove usred sebe). PRAVA chat poruka u ovoj
    igri UVEK ima oblik "[vreme] [kanal] [igrac] poruka..." - tri zagrade
    zaredom. Zato ovde: red koji IMA vremensku oznaku ali NEMA odmah
    zatim (kanal)+(igrac) zagrade se u potpunosti ODBACUJE (ne dodaje se
    NI kao nova poruka NI kao nastavak prethodne - ne znamo cemu pripada,
    najbezbednije je ignorisati ga).

    ZASTITA OD "IZGUBLJENOG ZAGLAVLJA" (dodato posle stvarnog testa - vidi
    punu prica uz MAX_CONTINUATION_LENGTH/COLOR_CONTINUATION_MAX_DISTANCE
    na vrhu fajla): red BEZ vremenske oznake se i dalje SMATRA nastavkom
    prethodnog reda kao i do sada - OSIM ako je (a) NEOBICNO DUGACAK za
    "ostatak" prelomljene poruke, ili (b) boja mu se PRIMETNO razlikuje od
    boje poruke na koju bi se nadovezao - u tom slucaju ga u potpunosti
    ODBACUJEMO (ne zalepljujemo na tudju poruku, ali ga ni ne prikazujemo
    samostalno - bez pouzdanog zaglavlja ne znamo kome/kad pripada).

    SESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
    izvestaj sa dijagnostikom): pored NEPOVEZANIH poruka koje se lepe
    jedna na drugu (peta greska iznad), OCR region za chat je povremeno
    "video kroz" pozadinu chat prozora (ili kroz drugi prozor/panel igre
    koji ga je privremeno prekrio) UI elemente koji uopste NISU chat -
    tooltip predmeta ("Dried Boots", "Mature Tropical Tree"), tajmer
    sakupljanja ("Time left: 3m"), listu clanova gilde ("management",
    "FaeFiona", "Schlumpf"...). Ti redovi NEMAJU NIJEDNU zagradu na
    pocetku - stari kod ih je (POGRESNO) tretirao kao "nastavak" cim
    merged_texts NIJE bio prazan, ILI - jos gore - kao SASVIM SAMOSTALNU
    "novu poruku" BEZ ikakvog zaglavlja kad JESTE bio prazan (npr. kad je
    ovakav red slucajno bio PRVI u snimku) - vidi npr. korisnikov log:
    "Etres Lipec Lipec Lip Lipec Lipec Lipec" ili "FaeFiona menadžment
    Štrumpf" prikazani kao potpuno samostalne "poruke" bez ijedne zagrade.

    Korisnikov predlog (usvojen): SVAKA prava chat poruka u ovoj igri ima
    BAR DVE zagrade zaredom na pocetku (kanal+ime - "[Region][Lipec]",
    ili za sistemske poruke kanal+telo - "[16.53][Wisp] Neki trezor...";
    vreme je TRECA, OPCIONA zagrada ispred - "[16.53][Region][Lipec]").
    _MIN_CHAT_HEADER_RE (vrh fajla) proverava BAS to. Red koji IMA bar tu
    minimalnu strukturu se UVEK tretira kao prava, nova poruka - NIKAD kao
    nastavak, cak i kad je merged_texts prazan (ovo UZGRED ispravlja i
    "izgubljeno zaglavlje" sistemskih "[Wisp]" poruka - one nemaju treci
    deo/ime, pa stari _CHAT_HEADER_RE, koji trazi TACNO tri zagrade, njih
    NIKAD nije prepoznavao kao pravu poruku). Red BEZ te minimalne
    strukture se NIKAD ne prikazuje samostalno (ako nema sta da se nadoveze
    - merged_texts prazan - u potpunosti se odbacuje), vec se SAMO moze
    nalepiti na POSTOJECU prethodnu poruku, i to jos uvek uz duzinu/boju
    proveru ispod.

    DVANAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov konkretan
    primer - sopstvena 4-linijska poruka poslata preko SHIFT+ENTER):
    korisnik je poslao poruku razlomljenu na CETIRI vizuelna reda; OCR
    NIJE uspeo da procita SREDNJA DVA reda ni sa kakvom pouzdanoscu ni u
    jednom prolazu (izgleda da je to ogranicenje samog hvatanja/OCR-a, van
    domasaja ove funkcije), ali CETVRTI (poslednji) red JESTE procitan - i
    boja mu se slucajno poklopila sa DVE razlicite poruke u razlicitim
    ciklusima: JEDNOM ispravno (na PRAVU, iako neispravno kompletnu
    poruku), JEDNOM POGRESNO (na sasvim NEPOVEZANU, ranije poruku
    "yup, it's close to be tested by others" istog igraca u istom kanalu -
    ISTA "SOLO kanal je skoro bele boje za sve" zamka opisana iznad, samo
    sada demonstrirana na korisnikovom sopstvenom tekstu).

    Boja i duzina i dalje NISU dovoljni da ovo pouzdano razlikuju (obe
    imaju skoro identicnu boju - Solo kanal). Zato dodajemo TRECI,
    NEZAVISTAN signal: VERTIKALNA POZICIJA (Y koordinata) reda u SAMOM
    snimku (opciono prosledjena u "positions", ista duzina kao texts). Za
    STVARAN nastavak, red mora biti POSREDNO ISPOD (mala, POZITIVNA
    razlika Y koordinate) reda na koji se nadovezuje - obicno OKO JEDNE
    "tipicne" visine reda za taj konkretan snimak (racunamo medijanu
    razmaka izmedju SVIH uzastopnih redova u OVOM snimku, umesto fiksnog
    broja piksela, jer se rezolucija/DPI/velicina fonta razlikuje od
    korisnika do korisnika). Red cija je Y pozicija PREVISE daleko ispod
    (vise "linija" razmaka nego GAP_MULTIPLIER dozvoljava) ili ISPOD/ISTO
    kao prethodni (sto bi znacilo da je IZNAD njega na ekranu, nemoguce za
    stvaran nastavak) se NE lepi - cak i ako mu se boja poklapa. Ako
    "positions" nije prosledjeno (None) ili nema dovoljno redova da se
    izracuna tipican razmak, ova provera se PRESKACE (isto pravilo kao za
    nepoznatu boju iznad - nedostatak podatka NIJE dokaz PROTIV nastavka).

    NAPOMENA: ovo NAMERNO moze da odbije PRAVI nastavak ako su
    izmedjuredovi (kao sredNja dva u korisnikovom primeru) izgubljeni -
    ali to je NAMERNO: izgubiti fragment (nastavak se ne prikaze) je MANJA
    steta nego pogresno ga zalepiti na TUDJU poruku (vidi "ZASTITA OD
    IZGUBLJENOG ZAGLAVLJA" iznad za isti princip).

    PRIVREMENA DIJAGNOSTIKA (dodato da bi SLEDECI stvaran test dao
    konkretne brojeve razmaka za kalibraciju GAP_MULTIPLIER, isti
    "dodaj->skupi podatke->fino podesi->ukloni" obrazac kao za
    COLOR_CONTINUATION_MAX_DISTANCE ranije u ovoj sesiji) - ukloniti kad
    posluzi svrsi.

    TRINAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
    izvestaj - poruka "...kada igram BitCrafi" zalepljena na sasvim
    NEPOVEZANU poruku "[Region][shasier] yes... bitcraft that seems to
    cause it"): prvobitna teorija (UI element poput "Shop" dugmeta unutar
    izabrane oblasti hvatanja) je PROVERENA i ODBACENA - korisnikov snimak
    ekrana ne pokazuje nista slicno u chat oblasti. Stvaran uzrok:
    poruka koja pominje "BitCraft" je vec bila PRIKAZANA ranije u istoj
    sesiji, ali je OSTALA VIDLJIVA na ekranu dugo (kanal nije bio
    aktivan) - dok je vidljiva, OCR je nastavlja iznova citati SVAKI
    ciklus, i povremeno pouzdano procita SAMO njen zadnji deo (npr.
    "BitCrafi"), ne celu poruku. Taj kratak odlomak se NE poklapa TACNO
    sa vec zapamcenim, punim tekstom poruke (seen_lines pamti CELE
    redove, ne njihove delove) - pa deluje "novo" i prolazi kroz
    isti "da li je ovo nastavak TRENUTNE poruke" test kao stvaran
    nastavak, sa realnim rizikom da se zalepi na POGRESNU, NEPOVEZANU
    poruku koja se bas tada gradi.

    Odbrana: opcioni parametar seen_lines (liste vec PRIKAZANIH punih
    redova iz PRETHODNIH ciklusa - isti spisak koji koristi i
    find_new_lines() za dedup) - ako se bezglavi odlomak (dovoljno dugacak,
    vidi MIN_STALE_FRAGMENT_LENGTH) pojavljuje KAO PODNIZ unutar bilo koje
    vec vidjene pune poruke, tretiramo ga kao "stari odjek" i odbacujemo
    ga, NIKAD ga ne lepimo na trenutnu poruku. NAPOMENA/POZNATO
    OGRANICENJE: ovo hvata SAMO slucaj kad OCR odlomak procita IDENTICNO
    kao original (npr. oba puta "BitCrafi") - OCR sum cesto menja po
    koje slovo iz ciklusa u ciklus (videno: "BitCrafi"/"BitCraff"/
    "BifCrafi"/"BifCraff" za ISTU rec), pa varijante koje se ne poklapaju
    slovo-za-slovo I DALJE mogu proci - ovo NIJE potpuno resenje, samo
    smanjuje ucestalost bez ikakvog novog rizika za normalne poruke (ako
    seen_lines nije prosledjeno, provera se jednostavno preskace - isto
    pravilo kao i za nedostajuce boje/pozicije iznad).

    PETNAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
    izvestaj - "Wisp" poruke o otkljucavanju sefa spojene u jednu: "...za
    1 sat. priprema za otkljucavanje za 15 minuta."): ISTA porodica
    problema kao TRINAESTA GRESKA iznad (izgubljeno zaglavlje ponovljenog
    javljanja), ali seen_lines stale_fragment provera ovo nije uhvatila
    jer tekst NIJE identican necem VEC prikazanom, samo VRLO SLICAN repu
    poruke koja se BAS SAD gradi (isti "razlog" broj/rec za vreme na
    kraju). Vidi PHRASE_ECHO_SIMILARITY_THRESHOLD iznad za punu pricu -
    novi phrase_echo signal proverava fuzzy slicnost kandidata sa repom
    merged_texts[-1] (duzine text+slack, ne cele poruke), i tretira ga
    isto kao stale_fragment (odbacuje umesto lepljenja).

    Vraca (spojeni_tekstovi, spojene_boje) - iste duzine kao jedna
    drugu (kao i ulazne liste texts/colors)."""
    merged_texts = []
    merged_colors = []
    merged_positions = []

    # Tipican vertikalni razmak IZMEDJU uzastopnih redova u OVOM snimku
    # (medijana, otporna na par vec-pogresnih/nedostajucih redova) -
    # koristi se kao "jedinica" za proveru ispod (vidi DVANAESTA GRESKA).
    typical_gap = None
    if positions:
        raw_gaps = [
            b - a
            for a, b in zip(positions, positions[1:])
            if a is not None and b is not None and b > a
        ]
        if raw_gaps:
            raw_gaps.sort()
            typical_gap = raw_gaps[len(raw_gaps) // 2]

    if positions is None:
        positions = [None] * len(texts)

    for text, color, position in zip(texts, colors, positions):
        # DEVETNAESTA GRESKA - vidi napomena uz _WAVE_EMOTE_OCR_FIX_RE/
        # _SURPRISED_EMOTE_OCR_FIX_RE na vrhu fajla: normalizacija SMAJLICA
        # (ne zaglavlja) mora da se desi OVDE, SVAKOM redu, PRE bilo koje
        # druge odluke (zaglavlje/nastavak/dedup nizvodno) - ne samo unutar
        # is_new_message grane ispod - da bi i STVARNI NASTAVAK prelomljene
        # poruke (koji moze legitimno sadrzati smajlic usred/na kraju
        # nastavka) i sama dedup provera (find_new_lines, POSLE ove
        # funkcije u main_window.py) videli VEC normalizovan, dosledan
        # tekst.
        # TRIDESETPETA GRESKA (chat_processing.py) - vidi napomena uz
        # _normalize_full_header_bracket_lookalikes iznad. Namerno PRVA od
        # svih zaglavlje-popravki ispod (popravlja SAMU imensku zagradu -
        # logicki prethodi proveri "visak karaktera IZMEDJU zagrada"
        # ispod, iako se u praksi retko preklapaju na istom redu).
        text = _normalize_full_header_bracket_lookalikes(text)

        # TRIDESETSESTA GRESKA (chat_processing.py) - vidi napomena uz
        # _THIRD_BRACKET_LOST_CLOSE_RE iznad. Namerno ODMAH posle
        # TRIDESETPETA (iznad) - ista vrsta popravke (imenska zagrada),
        # samo za slucaj kad NEMA NIJEDNOG vizuelnog traga zatvorene
        # zagrade (labavi _CHAT_HEADER_RE_LOOSE iznad tu odustaje).
        text = _normalize_third_bracket_lost_close(text)

        # TRIDESETCETVRTA GRESKA (chat_processing.py) - vidi napomena uz
        # _STRAY_CHAR_AFTER_CHANNEL_BRACKET_RE iznad. Namerno PRE
        # smajlic-ispravki ispod (strukturna, zaglavlje-popravka ispravka
        # ide prva - ne zavisi od/ne utice na telo poruke).
        text = _fix_stray_char_after_channel_bracket(text)

        # TRIDESETSEDMA GRESKA (chat_processing.py) - vidi napomena uz
        # _CHANNEL_NAME_MERGED_BOUNDARY_RE iznad. Namerno ODMAH posle
        # TRIDESETCETVRTA (iznad) - ista kategorija popravke (granica
        # izmedju kanala i imena), samo za tezi slucaj (OBE granice
        # izgubljene, ne samo visak karaktera izmedju vec ispravnih).
        text = _normalize_channel_name_merged_boundary(text)

        # TRIDESETDEVETA GRESKA (chat_processing.py) - vidi napomena uz
        # _NAME_OPEN_LOST_AFTER_CHANNEL_RE iznad. Namerno ODMAH posle
        # TRIDESETSEDMA (iznad) - uzi podslucaj iste kategorije (kanal VEC
        # ispravno zatvoren, ali imenska otvorena zagrada BEZ TRAGA).
        text = _normalize_name_open_lost_after_channel(text)

        text = _fix_wave_emote_ocr_variants(text)
        text = _fix_surprised_emote_ocr_variants(text)
        # TRIDESETTRECA GRESKA (chat_processing.py) - vidi napomena uz
        # _FAREWELL_EMOTE_OCR_FIX_RE iznad. Isti princip/mesto kao dve
        # linije iznad.
        text = _fix_farewell_emote_ocr_variants(text)

        has_timestamp = bool(LOOSE_TIMESTAMP_RE.match(text))
        # "ili _SYSTEM_HEADER_RE" - vidi "SEDMA GRESKA" iznad: "[Wisp]"
        # (sistemski kanal bez imena) moze imati SAMO JEDNU zagradu kad je
        # prikaz vremena iskljucen u samoj igri - _MIN_CHAT_HEADER_RE (dve
        # zagrade ZAREDOM) to sam ne bi prepoznao.
        #
        # SESNAESTA GRESKA - vidi napomena uz _MIN_CHAT_HEADER_RE_LOOSE na
        # vrhu fajla: "]" povremeno OCR-ovan kao "1"/"l"/"i"/"j". Labavi
        # oblik se probava TEK kad strogi VEC nije pogodio (posle "or"),
        # tako da normalne, ispravno procitane poruke prolaze NEPROMENJENE
        # kroz strogi regex kao i do sada.
        has_min_header = (
            bool(_MIN_CHAT_HEADER_RE.match(text))
            or bool(_SYSTEM_HEADER_RE.match(text))
            or bool(_MIN_CHAT_HEADER_RE_LOOSE.match(text))
        )

        # OSMA GRESKA (vidi napomena uz _WHISPER_OUTGOING_RE/_WHISPER_INCOMING_RE
        # na vrhu fajla): whisper oblik ("To Ime .../Ime whispers ...") NEMA
        # zagrade uopste, pa se proverava TEK kad has_min_header VEC nije
        # pogodio - ovo je NAMERNO da bi obicna poruka cije telo SLUCAJNO
        # sadrzi rec "whispers" (ali IMA normalno zaglavlje) ostala
        # prepoznata kao obicna poruka, ne kao whisper.
        has_whisper_header = False
        if not has_min_header:
            has_whisper_header = bool(_WHISPER_OUTGOING_RE.match(text)) or bool(
                _WHISPER_INCOMING_RE.match(text)
            )

        is_new_message = has_min_header or has_whisper_header

        if has_timestamp and not is_new_message:
            # Izolovana vremenska oznaka BEZ ijedne zagrade odmah zatim -
            # skoro sigurno NIJE prava poruka, vec UI sum koji slucajno
            # pocinje necim nalik vremenskoj oznaci (vidi napomenu iznad).
            # Odbacujemo ga u potpunosti.
            continue

        if is_new_message:
            # Prava (nova) poruka - vidi "SESTA GRESKA" (zagrade) i "OSMA
            # GRESKA" (whisper) iznad. NIKAD nastavak, bez obzira da li
            # merged_texts vec ima sadrzaja.
            #
            # SESNAESTA GRESKA - vidi _normalize_bracket_lookalikes iznad:
            # ako je ovo prepoznato SAMO preko labavog fallback-a (has_min_header
            # gore), zaglavlje jos uvek sadrzi "]"-nalik karaktere umesto
            # stvarnog "]" - normalizujemo PRE nego sto krene dalje (boja/
            # dedup/prevod nizvodno svi ocekuju bukvalno "]"). Za whisper
            # oblik (has_whisper_header) ovo se ne primenjuje - taj oblik
            # uopste ne koristi dve-zagrade-zaredom strukturu.
            if has_min_header:
                text = _normalize_bracket_lookalikes(text)

            # OSAMNAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
            # terminalski izvestaj - "[09.10] [010]" prikazano korisniku
            # kao potpuno prazna "poruka" [NOVO], odmah pored ISPRAVNO
            # procitane "[09.10] [Solo] [Drifa] Lepo?]" - ocigledno isti
            # trenutak/isti red, samo je JEDAN OCR prolaz procitao CEO
            # naziv kanala ("Solo") kao besmislene cifre ("010") i pritom
            # izgubio SVE ostalo (ime + telo poruke), za razliku od
            # SESNAESTA/SEDAMNAESTA GRESKA iznad gde je promasio SAMO
            # granicni karakter (npr. "]"): ovo je DRUGA vrsta OCR
            # promasaja - ceo sadrzaj DRUGE zagrade je "citljiv" (regex
            # pogodi), ali NISTA korisno ne ostaje POSLE zaglavlja. Prava
            # poruka u ovoj igri (bilo kog oblika - obicna, sistemska
            # "[Wisp]", ili whisper) UVEK ima STVARAN tekst poruke ODMAH
            # posle zaglavlja NA ISTOM redu - igra nikad ne prikazuje
            # "prazan" chat red. Zaglavlje kome NISTA ne sledi je zato
            # skoro sigurno OVAJ isti tip OCR promasaja (samo ovog puta
            # pogodio CEO naziv kanala/imena, ne samo granicni karakter),
            # ne prava, namerno prazna poruka - bezbedno se odbacuje, isto
            # kao i ostali vec prepoznati oblici OCR suma (SESTA/PETA
            # GRESKA).
            header_match = (
                _MIN_CHAT_HEADER_RE.match(text)
                or _MIN_CHAT_HEADER_RE_LOOSE.match(text)
                or _SYSTEM_HEADER_RE.match(text)
                or _WHISPER_OUTGOING_RE.match(text)
                or _WHISPER_INCOMING_RE.match(text)
            )
            if header_match and not text[header_match.end():].strip():
                print(f"    [DIJAGNOSTIKA prazno zaglavlje ODBACENO] tekst={text!r}")
                continue

            # DVADESETPRVA GRESKA - vidi napomena uz _TRAILING_LONE_BRACKET_RE
            # na vrhu fajla: ISTI slucaj kao gore, samo kad OCR JOS UVEK
            # procita i trecu zagradu (ime govornika) pa nista posle nje.
            if header_match and _TRAILING_LONE_BRACKET_RE.match(
                text[header_match.end():]
            ):
                print(
                    f"    [DIJAGNOSTIKA prazno zaglavlje+ime ODBACENO] tekst={text!r}"
                )
                continue

            # DVADESETTRECA GRESKA - vidi napomena uz
            # _THIRD_BRACKET_ANY_CLOSE_RE/_bracket1_is_real_time na vrhu
            # fajla. Primenjuje se SAMO na "obican" dvo-zagradni oblik
            # (has_min_header, NIKAD whisper - taj nema ovu gramatiku).
            two_bracket_match = _MIN_CHAT_HEADER_RE.match(
                text
            ) or _MIN_CHAT_HEADER_RE_LOOSE.match(text)
            if two_bracket_match:
                brackets = _TWO_BRACKETS_RE.match(text)
                bracket2 = brackets.group(2) if brackets else ""
                is_wisp_channel = bracket2.strip().lower() in (
                    c.lower() for c in _SYSTEM_CHANNELS_NO_NAME
                )
                if _bracket1_is_real_time(text) and not is_wisp_channel:
                    rest = text[two_bracket_match.end():]
                    # DVADESETCETVRTA GRESKA - vidi napomena uz
                    # _HAS_WHITESPACE_RE na vrhu fajla: odbacujemo SAMO
                    # kad NEMA NIJEDAN razmak nigde u ostatku - inace je
                    # OCR skoro sigurno uhvatio STVARNE reci poruke,
                    # samo zalepljene za osteceno ime bez razmaka.
                    if (
                        _OPENS_BRACKET_RE.match(rest)
                        and not _THIRD_BRACKET_ANY_CLOSE_RE.match(rest)
                        and not _HAS_WHITESPACE_RE.search(rest)
                    ):
                        print(
                            "    [DIJAGNOSTIKA nezatvorena treca zagrada "
                            f"ODBACENO] tekst={text!r}"
                        )
                        continue

            merged_texts.append(text)
            merged_colors.append(color)
            merged_positions.append(position)
            continue

        # Od ovde: red NEMA minimalnu strukturu zaglavlja (ni vreme, ni
        # bar kanal+ime/telo) - ili je STVARAN nastavak prelomljene
        # poruke, ili je UI sum bez ijedne zagrade (vidi "SESTA GRESKA").
        # Bez merged_texts nema na sta da se nadoveze - najbezbednije je
        # odbaciti ga, NIKAD ga prikazati kao samostalnu poruku.
        if merged_texts:
            # NAPOMENA (dokazano na dva puna kruga stvarnog testiranja -
            # vidi korisnikov terminalski izvestaj): boja SAMA PO SEBI je
            # na stvarnom testu pokazala da je CHANNEL-nivoa, ne
            # SPEAKER-nivoa (svi igraci u istom kanalu imaju gotovo
            # identicnu boju teksta poruke) - sto znaci da _colors_similar
            # ne moze SAVRSENO da razlikuje "stvaran nastavak" od
            # "izgubljeno zaglavlje TUDJE poruke U ISTOM kanalu".
            # COLOR_CONTINUATION_MAX_DISTANCE=15 je izabran posle
            # dijagnostickog prikupljanja podataka kroz dva puna testa:
            # ispravna spajanja su dosledno imala rastojanje boje 0-12,
            # pogresna 40+ (cesto 150-290+) - ovaj prag ih u VELIKOJ
            # vecini slucajeva cisto razdvaja. I dalje postoji redak,
            # poznat rizik: fragment koji SLUCAJNO ima skoro identicnu
            # boju kao nepovezana prethodna poruka (rastojanje ~9-12) se
            # moze pogresno zalepiti - ovo je SVESNO prihvaceni preostali
            # rizik, ne nepoznat problem (dijagnosticki ispisi koji su
            # ovo otkrili su uklonjeni posto su vec posluzili svrsi -
            # ako ovaj rizik ponovo postane problem, vratiti ih).
            prev_color = merged_colors[-1]
            too_long = len(text) > MAX_CONTINUATION_LENGTH
            color_mismatch = not _colors_similar(color, prev_color)

            # DVANAESTA GRESKA - vidi docstring iznad: TRECI, POZICIONI
            # signal, nezavisan od boje. position_mismatch ostaje False
            # (ne odbacuje) kad nemamo dovoljno podataka (typical_gap ili
            # pojedinacna pozicija nedostaje) - isto pravilo kao nepoznata
            # boja u _colors_similar.
            position_mismatch = False
            gap_str = "?"
            if typical_gap and typical_gap > 0 and position is not None and merged_positions[-1] is not None:
                gap = position - merged_positions[-1]
                gap_str = f"{gap:.0f}px ({gap / typical_gap:.1f}x tipicnog)"
                if gap <= 0 or gap > typical_gap * POSITION_GAP_MULTIPLIER:
                    position_mismatch = True

            # TRINAESTA GRESKA - vidi docstring iznad: odlomak koji se
            # (doslovno, kao podniz) VEC pojavljuje unutar neke PUNE
            # poruke koju smo RANIJE prikazali (seen_lines) je skoro
            # sigurno "stari odjek" jos vidljive stare poruke, delimicno
            # ponovo ocitan OCR-om - NE stvaran nastavak poruke koja se
            # SAD gradi. Donja granica duzine (MIN_STALE_FRAGMENT_LENGTH)
            # sprecava da kratki, generacki odlomci slucajno "pogode"
            # podniz necega nepovezanog.
            stale_fragment = False
            if seen_lines and len(text) >= MIN_STALE_FRAGMENT_LENGTH:
                stale_fragment = any(text in seen for seen in seen_lines)

            # PETNAESTA GRESKA - vidi docstring uz PHRASE_ECHO_SIMILARITY_THRESHOLD
            # iznad: kandidat koji je fuzzy VRLO SLICAN repu onoga sto je
            # VEC zalepljeno na merged_texts[-1] (a ne celoj poruci - vidi
            # _is_prefix_extension za isti princip) je skoro sigurno NOVO
            # javljanje ciji je OCR izgubio zaglavlje (npr. ponovljena
            # sistemska poruka o odbrojavanju), ne stvaran nastavak recenice.
            phrase_echo = False
            phrase_echo_tail = ""
            if len(text) >= MIN_STALE_FRAGMENT_LENGTH:
                tail = merged_texts[-1][-(len(text) + _PREFIX_EXTENSION_SLACK):]
                if _similar(text, tail, PHRASE_ECHO_SIMILARITY_THRESHOLD):
                    phrase_echo = True
                    phrase_echo_tail = tail

            # DIJAGNOSTIKA "stari odjek ODBACENO"/"odjek fraze ODBACENO"/
            # "pozicija SAMA ODBACILA"/"pozicija PRIHVACENO" (UKLONJENA -
            # korisnikov terminalski izvestaj: dijagnostika je vec odradila
            # svoj posao (kalibracija POSITION_GAP_MULTIPLIER/PHRASE_ECHO_SIMILARITY_THRESHOLD
            # - typical_gap dosledno pokazuje 0.7-1.0x, ~39-43px za STVARNE
            # nastavke) i sada samo dosledno ponavlja ISTE poznate slucajeve
            # (npr. "ingot thing?"/"quests."/"preparing to unlock in X
            # minutes." koji ostaju vidljivi na ekranu VISE uzastopnih
            # ciklusa) bez ikakve nove informacije - puni terminal na
            # desetine puta u minuti. Vidi ista napomena uz "ispod praga"/
            # "granicni" ispise u ocr/multi_recognizer.py i gui/main_window.py,
            # isti razlog. Logika prihvatanja/odbacivanja OSTAJE POTPUNO
            # NEPROMENJENA - uklonjeni su SAMO print() pozivi.
            if too_long or color_mismatch or position_mismatch or stale_fragment or phrase_echo:
                # Vidi napomenu "ZASTITA OD IZGUBLJENOG ZAGLAVLJA" iznad -
                # ovo NIJE (pouzdano) stvaran nastavak, vec MOZDA SASVIM
                # NOVA poruka ciji je OCR izgubio CEO zaglavlje. Odbacujemo
                # je (ne zalepljujemo na prethodnu, mozda nepovezanu
                # poruku).
                continue

            merged_texts[-1] = merged_texts[-1] + " " + text
            merged_positions[-1] = position
        # else: merged_texts je prazan i red nema minimalnu strukturu
        # zaglavlja - nema na sta da se nadoveze, u potpunosti se
        # odbacuje (vidi "SESTA GRESKA" u docstringu iznad).

    return merged_texts, merged_colors
