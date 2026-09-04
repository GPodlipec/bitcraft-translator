"""
Ispravka vremenskih oznaka u BitCraft chatu (oblik "[HH.MM]" na pocetku
reda). Deljeni modul - koristi ga i src/tests/ocr_test.py (jednokratni
snimak) i src/tests/watcher_test.py (kontinuirano pracenje).

VAZNO (naucemo na stvarnom testu): prvi pokusaj (jedan "najcesci sat" za
CEO snimak, glasanjem) puca kad snimak obuhvata VISE razlicitih sati
odjednom (npr. poruke od 10:43 do 12:35 u istom snimku) - tada najcesci
sat "pregazi" i redove koji su vec bili TACNO procitani sa drugim satom.

Zato ovde koristimo isti pristup i za jednokratne snimke i za
kontinuirano pracenje: prolazimo redove REDOM (odozgo na dole - u chatu
sat nikad ne ide unazad unutar jednog snimka, niti izmedju dva
uzastopna), i sat azuriramo SAMO kad naidjemo na DOSLEDAN prelazak na
naredni sat (npr. 10 -> 11), umesto da glasamo za jedan sat za sve
redove odjednom. "Divlje" skokove (ocigledne OCR greske) ignorisemo i
zadrzavamo poslednji poznati sat.

DRUGA GRESKA, NADJENA POSLE TESTIRANJA sa watcher_test.py (WGC hvatanje):
prelazak na naredni sat se prihvatao NA PRVO VIDJENJE, bez ikakve
potvrde. Kako fix_line() UVEK prepisuje sat na self.reference_hour (ne na
stvarno procitani sat tog reda), dovoljna je JEDNA pogresno procitana
cifra (npr. OCR procita "11" kao "12" u samo jednom redu) da referentni
sat TRAJNO "pregazi" na pogresnu vrednost - i onda se SVI naredni redovi
(ukljucujuci one koji su ispravno procitani sa starim satom) prepisuju
na taj pogresan sat, dok se ne desi jos jedan (makar i lazan) prelazak.
Ovo je u praksi pokvarilo i dedup poredjenje u watcher_test.py (vremenske
oznake vise nisu bile iste izmedju uzastopnih snimaka istog sadrzaja).
Ispravka: prelazak na naredni sat se sada prihvata tek kad se POTVRDI
(isti novi sat vidjen CONFIRM_COUNT puta zaredom), ne na prvo vidjenje -
vidi TimestampTracker.confirm_count ispod.

SESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski izvestaj -
program pokrenut dok je igra vec radila ~2h, chat je pri pokretanju vec
prikazivao istoriju razvucenu kroz VISE razlicitih satova odjednom, npr.
08-10h): confirm_count/min_confirm_seconds zastita (TRECA/PETA GRESKA
iznad) NAMERNO zahteva da svaki prelazak na naredni sat bude potvrdjen
kroz BAR min_confirm_seconds STVARNOG (wall-clock) vremena - to je
ispravno za OBICNO, kontinuirano pracenje (gde je jedini nacin da se
"vidi" naredni sat pravo proticanje vremena u igri), ali je POGRESAN
model za POCETNI "dump" (INITIAL_DUMP_PASSES u gui/main_window.py): tamo
ne citamo isti, staticki kadar iznova - citamo MNOGO STVARNO RAZLICITIH,
vec ispisanih poruka ODJEDNOM, cije satove sasvim bezbedno mozemo da
verujemo direktno (svaka je NEZAVISAN dokaz, ne ponovljeno citanje istog
reda). Sa strogom zastitom, referentni sat je mogao da "sacekuje" prelaz
kroz SVAKI meduprelazak (08->09->10) tek posle bar min_confirm_seconds
sekundi stvarnog vremena PO prelazu - u praksi je to moglo da potraje
jako dugo (ili, ako korisnik zaustavi program pre nego sto se sve
prelaze "izredjaju", NIKAD da ne stigne do stvarnog trenutnog sata), a
sve poruke u medjuvremenu su se prikazivale sa POGRESNIM, zaostalim
satom.

Ispravka: POCETNI dump (SVAKI od INITIAL_DUMP_PASSES prolaza posebno,
vidi TimestampTracker.fix_line_bootstrap ispod i poziv u
gui/main_window.py) uopste ne prolazi kroz confirm_count/
min_confirm_seconds zastitu - svaki red unutar TOG JEDNOG prolaza se
obradjuje NEZAVISNO, sa satom kojim je red STVARNO procitan, uz jedino
pravilo da sat ne sme da ide UNAZAD (isto osnovno pravilo kao i kod
strogog reda - u chatu sat nikad ne ide unazad). Tek KAD se pocetni dump
zavrsi, "zivi" TimestampTracker (za sve NAREDNE, obicne cikluse) se
sejeuje NAJVISIM satom do kog je pocetni dump stigao - i OD TAD PA
NADALJE ponovo vazi puna, stroga confirm-zastita (jer se od tog trenutka
STVARNO radi o kontinuiranom pracenju jednog te istog, eventualno
statickog kadra iz ciklusa u ciklus - upravo scenario za koji
confirm-zastita i postoji).

TRECA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
izvestaj - poruke stvarno poslate u satu 08 su se u overlay-u prikazale
kao sat 09, iako je satu u igri i dalje bio 08): CONFIRM_COUNT="isti
naredni sat vidjen N puta ZAREDOM" je PRETPOSTAVLJALO da svako sledece
vidjenje dolazi iz NEZAVISNOG, novog trenutka - ali kad se chat NE
skroluje (ista poruka ostaje vidljiva na ekranu vise ciklusa zaredom,
vidi POLL_INTERVAL_SECONDS u gui/main_window.py), OCR zna DOSLEDNO da
pogresno procita ISTI karakter u ISTOM redu na ISTI nacin u VISE
UZASTOPNIH ciklusa - sto znaci da CONFIRM_COUNT=2 moze da se "potvrdi" za
sekundi, od DVA citanja ISTOG statickog kadra, a ne od dva STVARNO
razlicita trenutka u vremenu. Ispravka: pored brojanja vidjenja, sada se
zahteva i da izmedju PRVOG i POSLEDNJEG vidjenja "cekajuceg" sata prodje
BAR MIN_CONFIRM_SECONDS stvarnog (wall-clock) vremena - vidi
TimestampTracker.min_confirm_seconds ispod. Ovo je NAMERNO samo
POOSTRAVANJE postojece zastite (moze SAMO da spreci lazne prelaske,
nikad da dozvoli neki koji ranije NIJE prolazio) - ne moze da pokvari
neki scenario koji je ranije radio ispravno.

PETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski izvestaj -
prelazak sa sata 22 na 23 je "zaglavio" na "22.00", "22.01"... kroz VISE
STVARNO razlicitih poruka, iako je sat u igri odavno bio 23 - tek posle
desetak poruka je konacno "skoknuo" na "23.03", preskacuci "23.00"-"23.02"
koji su vec pogresno prikazani kao "22.00"-"22.02"): fix_line() se poziva
za SVAKI trenutno vidljivi red SVAKOG ciklusa (ne samo za NOVE redove -
merge_wrapped_lines/find_new_lines dedup se desava POSLE fix_line-a), a
stari redovi (sa STARIM, "trenutnim" satom) ostaju vidljivi na ekranu jos
DOSTA ciklusa posto se chat ne skroluje odmah. Grana "hour ==
self.reference_hour" (ispod) je BRISALA _pending_hour/_pending_count/
_pending_first_seen SVAKI PUT kad bi naisla na jos uvek vidljiv STARI red
- sto znaci da je _pending_first_seen bio "restartovan" na trenutni
trenutak SVAKI SLEDECI ciklus dokle god je IJEDAN stari red jos vidljiv
(uvek se procitava PRE novih redova, jer su iznad njih), pa
min_confirm_seconds uslov (TRECA GRESKA iznad) NIKAD nije mogao da se
ispuni - efektivno je cekao da SVI stari redovi potpuno nestanu sa
ekrana, ne samo par sekundi. Ispravka: vidjenje TRENUTNOG (starog) sata
vise NE brise "cekanje" na naredni sat - samo se ignorise (ni ne
povecava, ni ne resetuje pending). Cekanje se i dalje brise SAMO kad se
vidi neki TRECI, ni trenutni ni ocekivani naredni sat (prava OCR greska -
vidi granu ispod) - ta zastita ostaje netaknuta, pa ovo NE moze da
pokvari scenario koji je ranije ispravno sprecavao lazne prelaske.

SEDMA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
izvestaj - referentni sat se TRAJNO "zaglavio" na 12, iako je sat u igri
odavno bio 17): fix_line() je (posle pocetnog dump-a, van
fix_line_bootstrap) prihvatao ISKLJUCIVO hour == expected_next, tj.
TACNO reference_hour+1 - nijedan drugi sat NIKAD nije mogao da se
potvrdi, cak ni uz confirm_count/min_confirm_seconds zastitu, vec je
ODMAH tretiran kao "treci, ni trenutni ni ocekivani" slucaj (grana ispod)
i ODBACIVAN kao OCR greska. Ovo je ispravno DOK se svaki medjuprelazak
(12->13->14...) STVARNO i vidi u chatu - ali ako igra "cuti" dovoljno
dugo (nema poruka, ili sve vidljive poruke u tom periodu NEMAJU
sopstvenu vremensku oznaku - npr. spojene na prethodnu, vidi
merge_wrapped_lines u utils/chat_processing.py), aplikacija NIKAD ne vidi
"13", "14", "15", "16" pojedinacno - prvi sat koji STVARNO stigne do
fix_line() posle takve tisine je odmah "17", VISE od jednog sata unapred.
Kako "17" nikad ne moze da bude "trenutni+1" kad je trenutni jos uvek
"12", ovakav sat se ZAUVEK odbacuje kao "OCR greska", a referentni sat
ostaje zaglavljen na "12" DOK GOD program radi - sve novoprikazane poruke
(stvarno nove, ne ponovljene) dobijaju POGRESNU, staru vremensku oznaku,
sto dalje moze poremetiti dedup poredjenje u find_new_lines
(utils/chat_processing.py) ako se ista vremenska oznaka slucajno vec
pojavljivala.

Ispravka: umesto da zahteva TACNO reference_hour+1, fix_line() sada
prihvata BILO KOJI sat cija je "forward_distance" (isti obracun kao u
fix_line_bootstrap ispod - razlika unapred, sa umatanjem kroz ponoc)
IZMEDJU 1 i 12 - i dalje uz PUNU confirm_count/min_confirm_seconds
zastitu (potvrdjuje se KONKRETNO taj sat, isto kao ranije, ne "bilo koji
napredak"). Gornja granica od 12 (a ne npr. 23) je NAMERNA i IDENTICNA
granici u fix_line_bootstrap - razlikuje "sat je STVARNO odmakao dok
program nije gledao" od "OCR je pogresno pomesao dve cifre" (npr. "12"
procitano kao "21" bi bilo forward_distance=9 unazad odnosno 15 unapred
sa umatanjem - iznad granice, i dalje se ODBACUJE kao pre). Sve sto je
RANIJE prolazilo (hour == reference_hour+1) i dalje prolazi identicno
(to je SAMO poseban slucaj forward_distance==1) - ova izmena SAMO
DODAJE mogucnost da se prihvati i veci, ali i dalje razuman, skok.

OSMA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski izvestaj -
referentni sat je "skoknuo" sa 07 na 09 (forward_distance=2, unutar
SEDMA GRESKA prozora 1-12) posle svega dva citanja u kratkom razmaku, i
OSTAO trajno zaglabljen na 09 do kraja sesije - iako je stvaran sat u
igri i dalje bio 07/08, sto je korisnik potvrdio uporedjujuci sa
stvarnim chatom u igri): "7" i "9" su vizuelno dovoljno slicne cifre da
ih OCR povremeno DOSLEDNO zameni jednu za drugu na ISTOM mestu na ekranu
kroz VISE uzastopnih ciklusa (ne slucajan sum koji bi se sam ispravio,
vec SISTEMATSKA pristrasnost za taj konkretan trenutak/font/velicinu) -
sto je dovoljno da zadovolji confirm_count/min_confirm_seconds zastitu
(TRECA/SEDMA GRESKA iznad), BUDUCI da su OBE te zastite dizajnirane da
razlikuju "stvarno isti, nepromenjeni kadar" (PETA/TRECA GRESKA) od
"stvarno razlicit trenutak", ne da razlikuju "dosledna OCR pristrasnost"
od "stvarno razlicit trenutak" - to su DVA RAZLICITA problema. Kad se
ovo jednom pogresno potvrdi, STANJE POSTAJE TRAJNO: stvaran sat 08 (koji
zatim STVARNO stigne) ima forward_distance=(8-9)%24=23 u odnosu na
(pogresan) referentni sat 09 - VAN 1-12 prozora - pa se ODBACUJE kao
"OCR greska" ZAUVEK, dok god program radi (vidi SEDMA GRESKA granu
"else" iznad) - identican mehanizam kao "zaglavljivanje" opisano u
SEDMA GRESKA, samo drugi uzrok.

Ispravka: SEDMA GRESKA prozor (forward_distance 1-12) ostaje NEPROMENJEN
- i dalje se prihvata skok VECI od 1 sata, ALI SAMO onaj obican slucaj
(forward_distance==1, ubedljivo najcesci - normalan prelazak minuta u
minutima 59->00) i dalje koristi POSTOJECI, kratak min_confirm_seconds
(podrazumevano 6s) - taj slucaj je vec dokazano pouzdan i ne diramo ga.
SVAKI VECI skok (forward_distance 2-12, po definiciji redji - dolazi
SAMO iz "tisine"/gapa, vidi SEDMA GRESKA) sada zahteva ZNATNO DUZI
min_confirm_seconds_multi_hour (podrazumevano 30s, ~10 ciklusa pri
POLL_INTERVAL_SECONDS=3s) pre potvrde. Ovo NISTA ne kosta u legitimnom
"tisina" scenariju (SEDMA GRESKA) - za vreme STVARNE tisine nema poruka
koje bi bile pogresno vremenski oznacene dok se ceka duza potvrda, tako
da produzeno cekanje ne pravi nikakvu stvarnu stetu. Istovremeno,
znacajno smanjuje sansu da SVEGA par uzastopnih, blisko-u-vremenu
citanja iste (sistematski pogresne) cifre trajno "otme" referentni sat -
sistematska OCR pristrasnost bi sada morala da potraje DESET+ puta duze
(realnih sekundi) pre nego sto bi mogla da izazove isti problem.

DEVETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
izvestaj - referentni sat je bio "09" OD SAMOG POCETKA sesije, cak i za
najstarije poruke, iako sat "09" nigde nije stvarno pisao na ekranu; OSMA
GRESKA popravka iznad ovde NIJE pomogla): uzrok NIJE u ovoj klasi, vec u
tome KAKO se "zivi" tracker SEJE na kraju pocetnog dump-a (SESTA GRESKA
iznad) - fix_line_bootstrap namerno nema confirm-zastitu, pa je jedna
sistematska OCR greska u SAMO JEDNOM od tri pocetna prolaza bila dovoljna
da taj prolaz zavrsi na pogresnom, visem satu, a stari kod bi onda birao
NAJVISI (max()) sat izmedju sva tri prolaza kao seme - dozvoljavajuci
jednom "otetom" prolazu da pobedi druga dva ISPRAVNA. Puna napomena i
ispravka (glasanje/vecina umesto max()) su u gui/main_window.py, u bloku
gde se racuna seeded_hour - ova klasa (TimestampTracker) nije menjana.

DESETA GRESKA, NADJENA ODMAH POSLE DEVETE (korisnikov terminalski
izvestaj - ISTI simptom je i dalje postojao POSLE DEVETA GRESKA
popravke, i to VEC na TRECEM prikazanom redu pocetnog dump-a, posle
svega dva ispravno procitana reda): DEVETA GRESKA je popravila SAMO
neslaganje IZMEDJU tri nezavisna bootstrap prolaza (glasanje umesto
max()) - ali ako se ISTA sistematska OCR greska (npr. "7" procitano kao
"9" na jednom KONKRETNOM mestu na ekranu) ponovi IDENTICNO u sva tri
brza, skoro-istovremena prolaza (verovatno, jer je u pitanju isti,
staticki kadar ponovo ocitan - vidi OSMA GRESKA), sva tri prolaza ce se
NEZAVISNO "zaglaviti" na ISTOM pogresnom satu i glasanje nema sta da
ispravi (sva tri se SLAZU, samo su sva tri POGRESNA). Dublji uzrok je
sto fix_line_bootstrap UNUTAR JEDNOG prolaza nema NIKAKVU zastitu -
prihvata BILO KOJI forward_distance 1-12 skok ODMAH, na osnovu SVEGA
JEDNOG procitanog reda, i onda (kao i fix_line) SVAKI naredni red u
istom prolazu prepisuje na taj (moguce pogresan) sat - jedna greska u
citanju JEDNOG reda tako trajno "zarazi" SVE preostale, stvarno
razlicite redove do kraja prolaza (i, dalje, ceo ostatak sesije preko
seeded_hour).

Ispravka: fix_line_bootstrap sada, isto kao fix_line, zahteva da se
VECI skok (forward_distance 2-12) POTVRDI - ali umesto wall-clock
vremena (kog pocetni dump nema, vidi SESTA GRESKA), potvrda se meri
BROJEM UZASTOPNIH, RAZLICITIH redova unutar ISTOG prolaza koji nezavisno
prijave ISTI kandidat-sat (self.confirm_count, isto podrazumevano 2 kao
i kod fix_line) - stvaran test to potvrdjuje: prva DVA reda (stvarno
razlicite poruke) su TACNO procitana kao "07", sto znaci da se ISTA
greska NE ponavlja pouzdano na SVAKOM redu, vec (najverovatnije) samo na
jednom, konkretnom mestu OCR-a. Dok kandidat nije potvrdjen, red i dalje
dobija STARI (poslednji potvrdjeni) sat, ne pogresan novi - u NAJGOREM
slucaju (redak, stvarno legitiman visesatni skok bez druge potvrde u
istom prolazu) ovo znaci da par poslednjih redova pocetnog dump-a
zadrzava STARIJI sat dok se ne stigne do zive faze (gde ce OSMA GRESKA
mehanizam eventualno, sporije, ali BEZBEDNO nadoknaditi) - neuporedivo
bolje nego da SVI naredni redovi (moguce cela sesija) dobiju TRAJNO
pogresan sat. Obican slucaj (forward_distance==1) OSTAJE NEPROMENJEN -
prihvata se odmah, bez cekanja, kao i pre.

TRINAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
izvestaj - Wisp poruka STVARNO procitana u satu 10 ("[10.11]", potvrdjeno
uporedjivanjem sa stvarnim in-game chatom na screenshot-u) prikazana je
kao "[12.11]"; DVANAESTA GRESKA dijagnostika, dodata bas za ovaj slucaj,
pokazala je da se "cekanje" (_pending_count) VISE PUTA vratilo na
"vidjeno=1x" umesto da raste ka confirm_count=2, iako je isti kandidat-sat
(12) vidjan u vise navrata - a ipak se, u drugom delu ISTOG izvestaja,
skok NA KRAJU pogresno potvrdio): uzrok je u SAMOM OBLIKU dotadasnje
confirm-zastite u fix_line() (OSMA GRESKA iznad) - _pending_hour/
_pending_count su bili JEDAN, DELJEN "slot" za CEO tracker (ne po
kandidat-satu), i punili su se prostim BROJANJEM POZIVA fix_line() koji
prijave isti kandidat - bez ikakve provere da li ti pozivi STVARNO dolaze
iz razlicitih, novih redova, ili iz ISTOG, jos uvek vidljivog reda koji se
iznova ocitava svaki ciklus (fix_line se poziva za SVAKI vidljivi red
SVAKOG ciklusa - vidi PETA GRESKA iznad). Ovo ima DVE posledice, obe u
skladu sa stvarnim izvestajem:

1) Kad se u ISTOM ili sledecem ciklusu pojavi NEKI DRUGI red sa DRUGACIJIM
   kandidat-satom (npr. OCR sum na nekoj drugoj, nepovezanoj poruci - ili
   cak sam red van 1-12 prozora, ranije tretiran kao "prava OCR greska"),
   taj red je PREPISIVAO deljeni slot ili ga BRISAO - GUBECI dotad
   nagomilano "cekanje" za PRVI kandidat, iako on ostaje podjednako
   validan. Redosled obrade redova (odozgo na dole, svaki ciklus) postaje
   faktor "ko poslednji pise, taj pobedjuje/brise" - ne stvarna kolicina
   dokaza. Ovo je verovatan uzrok i za DEO korisnikovog izvestaja o
   propustenom 09->10 prelasku (brzo skrolovanje) - poruke van 1-12
   prozora ili sa drugim kandidat-satom su usput brisale vec zapoceto
   cekanje na "10".
2) Suprotno, i OPASNIJE: JEDAN te ISTI, staticki red (npr. Wisp poruka
   koja ostaje vidljiva na ekranu desetinama sekundi, redak/"tih" kanal)
   koji uvek iznova prijavljuje ISTI (pogresan) kandidat, MOZE SAM, BEZ
   IKAKVE nezavisne potvrde od nekog DRUGOG reda, da zadovolji i
   confirm_count (svaki ciklus je brojan kao "jos jedno vidjenje") i
   min_confirm_seconds_multi_hour (dovoljno je da red ostane vidljiv
   30+ sekundi) - identican mehanizam kao DESETA GRESKA (bootstrap), samo
   sad u "zivom" kodu, gde ga OSMA GRESKA zastita (koja meri SAMO PROTOK
   VREMENA, ne broj RAZLICITIH izvora) nije mogla da uhvati. Ovo je i
   direktan uzrok pogresne potvrde "[12.11]" u izvestaju.

Ispravka: umesto JEDNOG deljenog brojaca, self._pending_candidates sada
pamti PO KANDIDAT-SATU skup IDENTITETA redova (tekst reda BEZ vremenske
oznake - deo koji nosi kanal/igraca/sadrzaj poruke, stabilan izmedju
ciklusa za STVARNO isti, jos vidljiv red) koji su ga nezavisno prijavili.
Isti red, ponovo ocitan sledeceg ciklusa, se NE broji drugi put (isti
identitet je vec u skupu) - pravi napredak sad zahteva bar confirm_count
STVARNO RAZLICITIH redova, isti princip kao DESETA GRESKA za bootstrap,
sad prenet i na fix_line(). Kandidati za RAZLICITE sate vise NE brisu
jedni druge - svaki gradi svoj sopstveni dokaz nezavisno, pa redosled
obrade vise nije faktor. Red van 1-12 prozora (prava OCR greska) se sada
samo IGNORISE (ne dira TUDJE, vec zapocete kandidate, niti za sebe pravi
novi, jer nije u razumnom opsegu).

CETRNAESTA GRESKA, NADJENA ODMAH POSLE TRINAESTE (korisnikov terminalski
izvestaj - POSLE TRINAESTA GRESKE popravke, referentni sat je poceo
DIVLJE da osciluje 09 -> 12 -> 00 -> 09 -> 12 -> 00... umesto da mirno
napreduje, sa vidljivim ponavljanjem/preskakanjem redova kao posledicom):
ISTA poruka ("...i'm updating it pretty frequently...") je NEPOSREDNO PRE
toga TACNO procitana kao "[09.02]", ali je OCR u sledecem ciklusu istu
poruku procitao kao "[o . e2]" - izgubio je JEDNU od DVE cifre sata
(ostao SAMO JEDAN karakter "o" umesto "09"), sto se preko DIGIT_LOOKALIKES
resilo u sat "00" - vrednost koja NIKAD nije stvarno stajala na ekranu.
Sat u ovoj igri UVEK ima TACNO dve cifre ("07", "09", "12"...) - red kod
kog je CEO sat-token (pre _resolve_digits) svega JEDAN karakter je PO
DEFINICIJI nepotpuno procitan (izgubljena cifra), ne stvaran jednocifren
sat (kog igra i onako nikad ne ispisuje). Ovaj konkretan "00" je slucajno
pao TACNO na forward_distance=12 (rub SEDMA/OSMA GRESKA prozora, gde je
forward/backward podjednako verovatno) - a kako se ISTA poruka OCR-om
dosledno "kvari" na ISTI nacin u vise razlicitih ciklusa, TRINAESTA
GRESKA zastita (razliciti redovi) ga nije mogla uhvatiti, jer joj dva
RAZLICITA, ali podjednako nepotpuno procitana reda deluju kao dve
NEZAVISNE potvrde. Cim se ovako pogresno potvrdi na "00", SVAKI naredni
ispravan "09"/"12" red ima ogromnu forward_distance u odnosu na "00" i
mora da ceka novu, sporu multi-hour potvrdu - otud vidljiva oscilacija
(i, kao posledica, poruke se prikazuju vise puta, svaki put sa drugim,
tada-vazecim pogresnim satom).

Ispravka: red ciji je SIROV sat-token (pre DIGIT_LOOKALIKES) kraci od 2
karaktera se u fix_line() i fix_line_bootstrap() vise NE koristi kao
kandidat za PROMENU referentnog sata (ni za obican +1, ni za visesatni
skok) - previse je nepouzdan (izgubljena cifra se ne moze razlikovati od
stvarno jednocifrenog sata, kog ova igra nikad ne ispisuje). Red i dalje
DOBIJA vazeci (trenutni) referentni sat za prikaz - samo se ne koristi
kao DOKAZ za njegovu promenu. Kandidati za DRUGE, ispravno (dvocifreno)
procitane sate ostaju netaknuti."""

import re
import time
from collections import Counter

# JEDANAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj - vidi opsirna napomena na vrhu fajla): "?" je OVDE ranije
# mapiran na "9" (na osnovu tadasnje pretpostavke uz OSMA GRESKA da OCR
# "7" povremeno cita kao "9"). Stvaran test je sad DIREKTNO pokazao
# suprotno - sirovi tokeni "o? . 49" i "o? . 5e" (dva RAZLICITA reda)
# odgovaraju STVARNIM, sa screenshot-a potvrdjenim vremenima [07.49] i
# [07.50] - "?" ovde DOSLEDNO predstavlja pogresno procitano "7", ne
# "9". Ovo NIJE bio nasumican OCR sum (DESETA GRESKA potvrda kroz dva
# RAZLICITA reda ga je "potvrdila" bas ZATO sto je greska deterministicka
# - ISTI (pogresan) rezultat na svakom redu, pa nikakva
# kolicina potvrde preko VISE redova ne moze da je uhvati) - greska je u
# OVOJ tabeli, ne u slucajnosti OCR-a, pa se ispravlja OVDE, na izvoru.
#
# PETNAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
# izvestaj): minut procitan kao "[16, t5]" nije mogao da se razresi (minut
# mora da bude 0-59, a "t5" nije bilo cifra ni poznata zamena) - CEO red
# je zato prosao NEISPRAVLJEN (sirova, iskvarena zagrada ostala je
# prikazana korisniku). Odmah SLEDECI red u istom nizu poruka je (za istog
# sagovornika, u istom minutu razgovora) TACNO procitan kao "[16.15]" -
# "t5" je gotovo sigurno "15" (isti sat, i minut se logicki nastavlja),
# sto znaci da OCR ovde "1" povremeno cita kao "t" (verovatno stilizovano/
# ukoseno "1" u fontu igre podseca na "t"). Dodato ovde, na izvoru, po
# istom principu kao JEDANAESTA GRESKA iznad.
DIGIT_LOOKALIKES = {
    "o": "0", "O": "0", "@": "0", "e": "0",
    "l": "1", "I": "1", "t": "1",
    "g": "9", "q": "9", "Q": "9", "?": "7",
}

# CETVRTA GRESKA, NADJENA NA STVARNOM TESTU (najozbiljnija do sad -
# korisnikov terminalski izvestaj): ovaj regex je ZAHTEVAO da separator
# izmedju sata i minuta bude BAS jedna tacka ("\s*\.\s*" - razmaci oko
# tacke su opciони, ALI SAMA TACKA NIJE). Stvaran test je pokazao da OCR
# CESTO uopste NE PROCITA tu tacku (npr. "[08.38]" procitano kao "[o8 38]"
# - RAZMAK umesto tacke, ili "[o8 , 42]" - zarez umesto tacke) - kad se to
# desi, CEO ovaj regex promasi, sto znaci da merge_wrapped_lines
# (utils/chat_processing.py) taj red vise UOPSTE ne prepoznaje kao pocetak
# NOVE poruke - tretira ga kao "nastavak" prethodnog reda i LEPI GA NA
# NJEGA. Na stvarnom testu je ovo napravilo LANCANU REAKCIJU: kad JEDNOM
# ovako "nestane" tacka, SVAKA sledeca prava poruka (cak i sa ispravno
# procitanom tackom) se nastavlja lepiti na taj isti, sve veci "bale"
# teksta, dok se ne desi red koji NIJE prepoznat kao nastavak iz nekog
# DRUGOG razloga (predugacak ili razlicita boja - vidi
# MAX_CONTINUATION_LENGTH/COLOR_CONTINUATION_MAX_DISTANCE) - u
# medjuvremenu, DESETINE nepovezanih poruka razlicitih igraca zavrsile su
# spojene u JEDNU, besmislenu "recenicu".
#
# Ispravka: separator izmedju sata i minuta je sada OPCIONALAN (prihvata
# tacku, zapetu, dvotacku, ili NISTA - samo razmak) - isti princip kao
# DIGIT_LOOKALIKES za pojedinacne cifre, samo primenjen na SAM SEPARATOR.
# Bezbedno je ovo olabaviti jer dalje provere (fix_line proverava da su
# sat 0-23 i minut 0-59, merge_wrapped_lines dodatno zahteva CEO
# "[vreme] [kanal] [igrac]" oblik - vidi _CHAT_HEADER_RE) i dalje
# odbacuju sve sto STVARNO nije vremenska oznaka.
#
# VAZNO: karakter-klase ispod NE smeju da ukljuce "]", "." NITI SADA "," i
# ":" (sada mogu biti separator) - u suprotnom regex "pohlepno" pojede
# zatvorenu zagradu ili separator kao deo susedne grupe i sve pomeri za
# jedno mesto.
LOOSE_TIMESTAMP_RE = re.compile(
    r"^\[\s*([^\s\[\].,:]{1,2})\s*[.,:]?\s*([^\s\[\].,:]{1,2})\s*[\]\S]"
)


def _resolve_digits(token):
    """Pokusava da svaki karakter tokena prevede u cifru (direktno, ili
    preko DIGIT_LOOKALIKES). Vraca None ako bar jedan karakter ne
    prepoznaje ni kao cifru ni kao poznatu zamenu."""
    digits = ""
    for ch in token:
        if ch.isdigit():
            digits += ch
        elif ch in DIGIT_LOOKALIKES:
            digits += DIGIT_LOOKALIKES[ch]
        else:
            return None
    return digits.zfill(2) if digits else None


def compute_majority_hour(lines):
    """Koristi se SAMO da posejemo POCETNI sat (iz najranijih redova),
    NE za ceo snimak odjednom - vidi TimestampTracker ispod, koji dalje
    prati sat red-po-red."""
    hours = []
    for line in lines:
        match = LOOSE_TIMESTAMP_RE.match(line)
        if not match:
            continue
        hour = _resolve_digits(match.group(1))
        if hour is not None and hour.isdigit() and 0 <= int(hour) <= 23:
            hours.append(hour)
    if not hours:
        return None
    return Counter(hours).most_common(1)[0][0]


class TimestampTracker:
    """Pamti "poslednji poznati sat" i njime ispravlja svaki novi red -
    vidi objasnjenje na vrhu fajla.

    confirm_count: koliko puta ZAREDOM mora da se pojavi isti "naredni
    sat" pre nego sto ga prihvatimo kao pravi prelazak (ne na prvo
    vidjenje - vidi napomenu na vrhu fajla zasto).

    min_confirm_seconds: DODATNI uslov (vidi "TRECA GRESKA" u napomeni na
    vrhu fajla) - prelazak se prihvata SAMO ako je izmedju PRVOG i
    POSLEDNJEG vidjenja "cekajuceg" narednog sata proslo i BAR ovoliko
    STVARNOG (wall-clock) vremena, ne samo confirm_count "vidjenja" (koja
    mogu doci iz statickog, neizmenjenog kadra u razmaku od svega par
    sekundi). Podrazumevana vrednost (6s) je namerno iznad
    POLL_INTERVAL_SECONDS (3s, gui/main_window.py) - zahteva da
    potvrdjujuca vidjenja dolaze iz BAR dva stvarno odvojena ciklusa
    normalnog pracenja, a znatno je iznad INITIAL_DUMP_PASS_DELAY_MS
    (800ms) - pocetni "brzi dump" ne moze sam da zadovolji ovaj uslov.
    Primenjuje se SAMO na najcesci slucaj, forward_distance==1 - vidi
    min_confirm_seconds_multi_hour ispod za VECE skokove.

    min_confirm_seconds_multi_hour: OSMA GRESKA (vidi napomena na vrhu
    fajla) - ISTI uslov kao min_confirm_seconds, ali primenjen SAMO kad
    je forward_distance VECI od 1 (redji slucaj, po definiciji dolazi
    SAMO iz "tisine"/gapa - SEDMA GRESKA). Namerno ZNATNO duzi
    (podrazumevano 30s) - sistematska OCR pristrasnost (npr. "7"
    dosledno procitano kao "9" na istom mestu kroz par uzastopnih
    ciklusa) inace moze da zadovolji KRATAK prag jednako lako kao
    stvaran, redak visesatni skok."""

    def __init__(
        self,
        initial_hour=None,
        confirm_count=2,
        min_confirm_seconds=6,
        min_confirm_seconds_multi_hour=30,
    ):
        self.reference_hour = initial_hour
        self.confirm_count = confirm_count
        self.min_confirm_seconds = min_confirm_seconds
        self.min_confirm_seconds_multi_hour = min_confirm_seconds_multi_hour
        # TRINAESTA GRESKA - vidi napomena na vrhu fajla: PO KANDIDAT-SATU
        # (kljuc = kandidat-sat), pamti {"lines": set identiteta redova
        # koji su ga NEZAVISNO prijavili, "first_seen": kad je kandidat
        # PRVI put vidjen}. Zamenjuje raniji JEDAN deljeni
        # _pending_hour/_pending_count/_pending_first_seen slot.
        self._pending_candidates = {}
        # DESETA GRESKA - odvojeno stanje SAMO za fix_line_bootstrap
        # (vidi napomena na vrhu fajla i sama metoda ispod) - namerno
        # odvojeno od self._pending_candidates iznad (koji je SAMO za
        # strogi fix_line) da bi mesanje poziva na ISTOJ instanci ostalo
        # bezbedno, kao sto docstring fix_line_bootstrap i dalje obecava.
        self._pending_hour_bootstrap = None
        self._pending_count_bootstrap = 0

    def fix_line(self, text):
        match = LOOSE_TIMESTAMP_RE.match(text)
        if not match:
            return text

        hour = _resolve_digits(match.group(1))
        minute = _resolve_digits(match.group(2))

        if minute is None or not minute.isdigit() or not (0 <= int(minute) <= 59):
            return text

        if hour is not None and hour.isdigit() and 0 <= int(hour) <= 23:
            if self.reference_hour is None:
                self.reference_hour = hour
            elif hour == self.reference_hour:
                # Potvrdjuje TRENUTNI sat - ali vidi "PETA GRESKA" u
                # napomeni na vrhu fajla: NE brisemo eventualno vec
                # zapoceto cekanje na naredni sat samo zato sto je jos
                # neki STARI red i dalje vidljiv na ekranu (to je
                # OCEKIVANO tokom prelaznog perioda, ne znak lazne
                # greske). Prosto ignorisemo ovo vidjenje.
                pass
            elif len(match.group(1)) < 2:
                # CETRNAESTA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
                # terminalski izvestaj - referentni sat je POSLE TRINAESTA
                # GRESKE popravke poceo DIVLJE da osciluje 09 -> 12 -> 00 ->
                # 09 -> 12 -> 00... umesto da mirno napreduje): stvaran sat
                # tog trenutka je bio "09" (potvrdjeno - ISTA poruka je
                # NEPOSREDNO PRE toga TACNO procitana kao "[09.02]"), ali
                # OCR je istu poruku u SLEDECEM ciklusu procitao kao
                # "[o . e2]" - IZGUBIO je jednu od DVE cifre sata (ostao
                # SAMO JEDAN karakter "o" umesto "09"), sto se preko
                # DIGIT_LOOKALIKES resilo u "00" - sat koji NIKAD nije
                # stvarno stajao na ekranu. Sat u ovoj igri UVEK ima TACNO
                # dve cifre ("07", "09", "12"...) - red kod kog je CEO
                # sat-token (pre resolve_digits) SVEGA JEDAN karakter je
                # PO DEFINICIJI nepotpuno procitan (izgubljena cifra), ne
                # stvaran jednocifren sat. Ovakav "00" je slucajno pao TACNO
                # na forward_distance=12 (rub SEDMA/OSMA GRESKA prozora, gde
                # je forward/backward podjednako verovatno) i TRINAESTA
                # GRESKA zastita (razliciti redovi) ga NIJE mogla uhvatiti,
                # jer je dve RAZLICITE (ali podjednako nepotpuno procitane)
                # poruke dovoljno da se "00" potvrdi kao da je stvaran -
                # ipak, cim se JEDNOM ovako pogresno potvrdi, SVAKI naredni
                # ispravan "09"/"12" red ima ogromnu forward_distance u
                # odnosu na "00" i mora da ceka novu, sporu multi-hour
                # potvrdu - otud vidljiva "oscilacija".
                #
                # Ispravka: red ciji je SIROV sat-token (pre
                # DIGIT_LOOKALIKES) kraci od 2 karaktera se vise NE koristi
                # kao kandidat za PROMENU referentnog sata (ni za obican
                # +1, ni za visesatni skok) - previse je nepouzdan (izgubljena
                # cifra se ne moze razlikovati od stvarno jednocifrenog
                # sata, kog ova igra i onako nikad ne ispisuje - sat je
                # UVEK dve cifre). I dalje NE diramo eventualne vec
                # zapocete kandidate za DRUGE, ispravno (dvocifreno)
                # procitane sate - ovaj red prosto nije upotrebljiv dokaz
                # ni ZA ni PROTIV bilo kog od njih.
                pass
            else:
                # SEDMA GRESKA - vidi napomena na vrhu fajla: umesto da
                # zahteva TACNO reference_hour+1, prihvatamo BILO KOJI sat
                # cija je forward_distance (isto obracun kao u
                # fix_line_bootstrap ispod) izmedju 1 i 12 - i dalje uz
                # PUNU confirm_count/min_confirm_seconds zastitu ispod.
                forward_distance = (int(hour) - int(self.reference_hour)) % 24
                if 1 <= forward_distance <= 12:
                    now = time.time()
                    # TRINAESTA GRESKA - vidi napomena na vrhu fajla:
                    # identitet reda je tekst BEZ vremenske oznake (deo
                    # POSLE "]") - stabilan izmedju ciklusa za STVARNO
                    # isti, jos uvek vidljiv red (za razliku od sata/
                    # minuta unutar zagrade, koji OCR moze da procita
                    # drugacije iz ciklusa u ciklus). Svaki kandidat-sat
                    # ima SVOJ, nezavisan skup identiteta - drugaciji
                    # kandidat vise ne brise ovaj.
                    line_identity = text[match.end():]
                    entry = self._pending_candidates.get(hour)
                    if entry is None:
                        entry = {"lines": set(), "first_seen": now}
                        self._pending_candidates[hour] = entry
                    entry["lines"].add(line_identity)

                    count = len(entry["lines"])
                    elapsed = now - entry["first_seen"]
                    # OSMA GRESKA - vidi napomena na vrhu fajla i uz
                    # min_confirm_seconds_multi_hour u __init__: skokovi
                    # VECI od 1 sat (redji, samo iz "tisine") zahtevaju
                    # znatno duzi wall-clock razmak pre potvrde nego
                    # obican forward_distance==1 prelazak.
                    required_seconds = (
                        self.min_confirm_seconds
                        if forward_distance == 1
                        else self.min_confirm_seconds_multi_hour
                    )
                    # DVANAESTA GRESKA (u ocr/timestamp_tracker.py) -
                    # dijagnostika SAMO za redji, visesatni slucaj
                    # (forward_distance > 1) - korisnikov terminalski
                    # izvestaj je pokazao "09 -> 11"/"10 -> 12" pogresne
                    # skokove OVDE, u zivom praceniju (ne u bootstrap-u,
                    # koji je vec ispravljen DESETA/JEDANAESTA GRESKOM).
                    # TRINAESTA GRESKA je stvaran uzrok - ovaj ispis
                    # ostaje, sad pokazuje broj RAZLICITIH redova, ne
                    # sirov broj poziva.
                    if forward_distance > 1:
                        print(
                            "    [DIJAGNOSTIKA zivi sat visesatni skok "
                            f"CEKA] trenutni={self.reference_hour} "
                            f"kandidat={hour} vidjeno={count}x "
                            f"proteklo={elapsed:.1f}s/{required_seconds}s "
                            f"tekst={text!r}"
                        )
                    if count >= self.confirm_count and elapsed >= required_seconds:
                        # Naredni sat je POTVRDJEN - vidjen confirm_count
                        # puta ZAREDOM iz confirm_count RAZLICITIH redova
                        # (TRINAESTA GRESKA), I razmakom od BAR
                        # min_confirm_seconds izmedju prvog i poslednjeg
                        # vidjenja (vidi "TRECA GRESKA" u napomeni na vrhu
                        # fajla zasto je OBOJE potrebno) - tek sad ga
                        # prihvatamo.
                        if forward_distance > 1:
                            print(
                                "    [DIJAGNOSTIKA zivi sat visesatni "
                                f"skok POTVRDJEN] {self.reference_hour} "
                                f"-> {hour}"
                            )
                        self.reference_hour = hour
                        self._pending_candidates = {}
                    # inace: cekamo jos dokaza (razlicitih redova) i/ili
                    # jos vremena pre nego sto promenimo referentni sat -
                    # OSTALI kandidati (za druge sate) OSTAJU netaknuti.
                else:
                    # Ni trenutni sat, ni razuman skok unapred (forward_distance
                    # van 1-12, vidi SEDMA GRESKA iznad) - verovatno OCR
                    # greska (npr. "9" procitano kao "0", ili "12" kao "21").
                    # TRINAESTA GRESKA: ovaj red vise NE brise tudje, vec
                    # zapocete kandidate - nije dokaz ni ZA ni PROTIV bilo
                    # kog od njih, pa ga prosto ignorisemo (i ne pravimo
                    # za njega svoj kandidat, jer nije u razumnom opsegu).
                    pass

        if self.reference_hour is None:
            return text

        return f"[{self.reference_hour}.{minute}]" + text[match.end():]

    def fix_line_bootstrap(self, text):
        """Verzija fix_line BEZ wall-clock confirm zastite (min_confirm_seconds/
        min_confirm_seconds_multi_hour) - koristi se SAMO za POCETNI "dump"
        (vidi "SESTA GRESKA" u napomeni na vrhu fajla za puno objasnjenje
        zasto i gui/main_window.py za poziv). Svaki red se i dalje
        obradjuje kao deo istog, jednog prolaza kroz MNOGO stvarno
        razlicitih redova - sat ne sme da ide UNAZAD (isto osnovno
        pravilo kao fix_line).

        DESETA GRESKA (vidi napomena na vrhu fajla): za razliku od
        ranije verzije, veci skok unapred (forward_distance 2-12) se
        VISE NE prihvata na osnovu SVEGA JEDNOG procitanog reda - sad
        zahteva self.confirm_count UZASTOPNIH, RAZLICITIH redova (u
        ISTOM prolazu) koji nezavisno prijave ISTI kandidat-sat, cime se
        koristi self._pending_hour_bootstrap/_pending_count_bootstrap
        (NAMERNO odvojeno od self._pending_hour/_pending_count, koji su
        SAMO za strogi fix_line - i dalje bezbedno mesati pozive na
        ISTOJ instanci). Obican, ubedljivo najcesci slucaj
        (forward_distance==1) ostaje NEPROMENJEN - prihvata se odmah, bez
        cekanja."""
        match = LOOSE_TIMESTAMP_RE.match(text)
        if not match:
            return text

        hour = _resolve_digits(match.group(1))
        minute = _resolve_digits(match.group(2))

        if minute is None or not minute.isdigit() or not (0 <= int(minute) <= 59):
            return text

        if hour is not None and hour.isdigit() and 0 <= int(hour) <= 23:
            if self.reference_hour is None:
                self.reference_hour = hour
            elif hour == self.reference_hour:
                # Potvrdjuje TRENUTNI sat - prekida eventualno vec
                # zapoceto cekanje na drugaciji (visesatni) skok. Sledeci
                # kandidat mora ponovo da izgradi niz od pocetka - isto
                # znacenje "N puta ZAREDOM" kao svuda drugde u ovom
                # fajlu.
                self._pending_hour_bootstrap = None
                self._pending_count_bootstrap = 0
            elif len(match.group(1)) < 2:
                # CETRNAESTA GRESKA (vidi opsirna napomena uz istoimenu
                # granu u fix_line iznad, i na vrhu fajla) - i ovde red
                # ciji je sirov sat-token kraci od 2 karaktera (izgubljena
                # cifra, npr. "09" procitano kao samo "o") se ne koristi
                # kao kandidat, ni za obican +1 (koji bi se ovde ODMAH,
                # bez cekanja, prihvatio - vidi komentar ispod) ni za
                # visesatni skok. Ne diramo eventualno vec zapoceto cekanje
                # na neki DRUGI, ispravno procitan kandidat.
                pass
            else:
                # forward_distance: koliko sati UNAPRED (u krug, 0-23) je
                # "hour" u odnosu na trenutni referentni sat. Malo
                # (npr. 1, 2, 3...) znaci da je hour ISTI smer (unapred).
                # Veliko (blizu 24) znaci da je hour zapravo UNAZAD (npr.
                # sa 10 na 08 -> (8-10)%24=22) - to ignorisemo (verovatno
                # OCR greska u ovom redu), zadrzavamo trenutni referentni
                # sat.
                forward_distance = (int(hour) - int(self.reference_hour)) % 24
                if forward_distance == 1:
                    # Obican slucaj - dokazano pouzdan, prihvata se
                    # odmah, bez cekanja (nepromenjeno od pre DESETA
                    # GRESKA).
                    self.reference_hour = hour
                    self._pending_hour_bootstrap = None
                    self._pending_count_bootstrap = 0
                elif forward_distance <= 12:
                    # DESETA GRESKA - visesatni skok, sad zahteva
                    # potvrdu kroz self.confirm_count uzastopnih,
                    # razlicitih redova pre nego sto se stvarno prihvati.
                    if hour == self._pending_hour_bootstrap:
                        self._pending_count_bootstrap += 1
                    else:
                        self._pending_hour_bootstrap = hour
                        self._pending_count_bootstrap = 1
                    print(
                        "    [DIJAGNOSTIKA bootstrap sat visesatni skok "
                        f"CEKA] trenutni={self.reference_hour} "
                        f"kandidat={hour} vidjeno="
                        f"{self._pending_count_bootstrap}x tekst={text!r}"
                    )
                    if self._pending_count_bootstrap >= self.confirm_count:
                        print(
                            "    [DIJAGNOSTIKA bootstrap sat visesatni "
                            f"skok POTVRDJEN] {self.reference_hour} -> "
                            f"{hour}"
                        )
                        self.reference_hour = hour
                        self._pending_hour_bootstrap = None
                        self._pending_count_bootstrap = 0
                    # inace: ovaj red i dalje dobija STARI (poslednji
                    # potvrdjeni) sat ispod - vidi napomena na vrhu fajla
                    # zasto je ovo bezbednije od trenutnog prepisivanja.
                else:
                    # Ni trenutni, ni razuman skok unapred - verovatno
                    # OCR greska u OVOM redu. Ignorisemo, zadrzavamo
                    # poslednji poznati sat, ponistavamo cekanje.
                    self._pending_hour_bootstrap = None
                    self._pending_count_bootstrap = 0

        if self.reference_hour is None:
            return text

        return f"[{self.reference_hour}.{minute}]" + text[match.end():]
