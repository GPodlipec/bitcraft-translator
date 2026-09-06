"""
Prevod chat poruka - koristi Google Translate preko biblioteke
"deep-translator" (NIJE zvanicni Google Cloud API - ne treba API kljuc
ni nalog, samo internet konekcija). Instalacija:

    pip install deep-translator

VAZNO: pisano je citanjem dokumentovanog API-ja biblioteke i testirano na
STVARNIM pozivima koje si ti pokrenuo (ovaj sandbox nema pristup
internetu/PyPI-ju da bih sam probao pozive uzivo). Prve verzije su
otkrile dva stvarna problema na tvom testu (vidi ispod) - ovo je
ispravljena verzija.

STA SE PREVODI, A STA NE (bitan deo dizajna):

1. Metapodaci na pocetku reda (vreme "[HH.MM]", kanal "[Local]"/"To",
   ime posiljaoca "[Ime]") se NIKAD ne prevode - split_message() ih
   odvaja od stvarne poruke pre slanja na prevod, i vraca ih NETAKNUTE
   na svoje mesto posle prevoda.

2. Zagrade KOJE SE POJAVE USRED same poruke (npr. link na predmet -
   "check out this [Iron Sword] I found") se TAKODJE ne prevode - ali
   njih ne mozemo prosto odseci (jesu deo recenice, na razlicitim
   mestima). Zato ih PRIVREMENO zamenjujemo "placeholder" tokenima pre
   slanja na prevod, i posle prevoda ih vracamo nazad na mesto tokena.

   PRVI POKUSAJ ovoga je koristio slovni token (npr. "zzzzBRK0zzzz") -
   NA STVARNOM TESTU se pokazalo da Google Translate, kad prevodi NA
   srpski, translacije CEO izlaz u cirilicu - ukljucujuci i nas token,
   koji izgleda kao "rec" (npr. "zzzzBRK0zzzz" -> "ззззБРК0зззз"). Nasa
   provera je trazila LATINICNI oblik tokena, pa ga nije prepoznala, i
   [Iron Pickaxe] se izgubio iz prevoda. ISPRAVKA: token je sada niz
   CIFARA - brojevi se ne transliterisu (isti su u cirilici i latinici),
   pa token uvek prezivi prevod prepoznatljiv. Dodatno, restore
   funkcija tolerise da Google eventualno ubaci "." ili razmak izmedju
   cifara (npr. ako token protumaci kao veliki broj i doda hiljadarski
   separator).

3. GEJMERSKE SKRACENICE (npr. "hbu" = "how about you", "irl" = "in real
   life") - Google Translate ih ne prepoznaje kao skracenice, prevodi ih
   doslovno ili ih ostavlja kao besmislenu rec (videli smo na testu:
   "hbu?" -> "хбу?", ne prevedeno). Zato ih PRE slanja na prevod
   razvijamo u pun oblik (GAMING_ABBREVIATIONS recnik ispod) - tako
   Google Translate ima kontekst da ih ispravno prevede.

4. CIRILICNI HOMOGLIFI U METAPODACIMA - otkriveno na stvarnom testu sa
   MultiScriptOCR-om (src/ocr/multi_recognizer.py): kad JEDAN red sadrzi
   I latinicne metapodatke (npr. "[AFK Legends] [Lipec]") I stvarnu
   cirilicu u samoj poruci, MultiScriptOCR ispravno bira "eslav"
   (cirilicni) OCR prolaz za CEO red (jer red STVARNO sadrzi cirilicu) -
   ali taj isti prolaz ponekad pogresno prepozna PONEKO latinicno slovo
   u metapodacima kao vizuelno slicno cirilicno slovo (npr. "Legends" ->
   "Lеgепds", "Lipec" -> "Liрес" - "e"/"e"/"p" i "r"/"e"/"c" zamenjeni
   vizuelno slicnim cirilicnim slovima). Pošto se metapodaci NIKAD ne
   prevode (samo vracaju kakvi jesu), ta OCR greska bi inace prosla
   netaknuta do prikaza. sanitize_metadata_homoglyphs() ispod to
   ispravlja - ali SAMO u okviru metapodataka (prefix), NIKAD u samoj
   poruci, gde cirilica moze biti stvaran, nameran sadrzaj (npr. igrac
   koji pise cirilicom).

CIRILICA VS LATINICA: Google Translate za srpski ("sr") UVEK vraca
cirilicu - nema poseban jezicki kod za "srpski latinicom". Zato,
ako je zeljen latinicni izlaz, mi SAMI transliterisemo cirilicni
rezultat u latinicu (cyrillic_to_latin() ispod) - ovo je pouzdano i
BEZ dvosmislenosti za srpski (za razliku od obrnutog smera,
latinica -> cirilica, gde npr. "nj" moze biti "њ" ili "н"+"j" - ali
mi idemo samo cirilica -> latinica, koji je uvek jednoznacan).

CILJNI JEZIK: korisnik bira svoj ciljni jezik (za sada podrazumevano
srpski, "sr" - kasnije ce ovo doci iz UI izbora jezika pri pokretanju
aplikacije, sa odvojenim izborom pisma za srpski - "Serbian (Cyrillic)"
ili "Serbian (Latin)", kako je predlozeno), i prevodi se SVE sto NIJE
vec na tom jeziku. GoogleTranslator(source="auto", ...) sam prepoznaje
izvorni jezik svakog reda - ako je red VEC na ciljnom jeziku, prevod
obicno vrati tekst nepromenjen.
"""

import difflib
import re
import time

from deep_translator import GoogleTranslator

# DEVETNAESTA GRESKA (vidi opsiran komentar uz definicije u
# utils/chat_processing.py) - normalizacija OCR "lookalike" varijanti
# smajlica ("o/" mahanje, ":O" iznenadjenje) se SADA radi TAMO (u
# chat_processing.py, PRE dedup-a - vidi merge_wrapped_lines) umesto da
# ovaj fajl drzi SVOJU, odvojenu kopiju istih regexa - jedan izvor istine,
# nema rizika da se dve kopije vremenom razidju. I dalje ih pozivamo ispod
# (translate_line) kao odbranu u dubinu - bezopasno/idempotentno ako
# tekst stigne ovamo VEC normalizovan (uobicajen slucaj kroz pravi
# pipeline), a i dalje ispravno normalizuje ako translate_line ikad bude
# pozvan mimo tog pipeline-a (npr. direktno iz testova).
from utils.chat_processing import (
    _fix_farewell_emote_ocr_variants,
    _fix_stray_char_after_channel_bracket,
    _fix_surprised_emote_ocr_variants,
    _fix_wave_emote_ocr_variants,
    _normalize_full_header_bracket_lookalikes,
    _KNOWN_CHAT_CHANNELS,
)

# ---------------------------------------------------------------------------
# Metapodaci na pocetku reda (vreme/kanal/posiljalac) - nikad se ne prevode.
# ---------------------------------------------------------------------------
LEADING_METADATA_RE = re.compile(r"^((?:\[[^\]]*\]|To)\s*)+")

BRACKET_RE = re.compile(r"\[[^\]]*\]")


def split_message(line):
    """Deli red na (metapodaci_prefiks, tekst_poruke). Metapodaci
    (vreme, kanal, ime posiljaoca) se vracaju TACNO onakvi kakvi jesu -
    ne prevode se."""
    match = LEADING_METADATA_RE.match(line)
    if not match:
        return "", line
    return match.group(0), line[match.end():]


# ---------------------------------------------------------------------------
# Cirilicni homoglifi u metapodacima - vidi napomenu #4 na vrhu fajla.
# Mapa NAMERNO sadrzi samo slova koja su vizuelno GOTOVO IDENTICNA
# latinicnom parnjaku (uobicajena "confusables" lista) - "п" -> "n" je
# dodato jer je EMPIRIJSKI potvrdjeno na stvarnom testu (font ove igre ih
# ocigledno cini dovoljno slicnim da OCR mesa), iako oblik nije 100%
# isti kao kod pravih confusable parova.
# ---------------------------------------------------------------------------
_CYRILLIC_HOMOGLYPH_TO_LATIN = {
    "а": "a", "А": "A",
    "е": "e", "Е": "E",
    "о": "o", "О": "O",
    "р": "p", "Р": "P",
    "с": "c", "С": "C",
    "у": "y", "У": "Y",
    "х": "x", "Х": "X",
    "к": "k", "К": "K",
    "м": "m", "М": "M",
    "т": "t", "Т": "T",
    "в": "b", "В": "B",
    "н": "h", "Н": "H",
    "п": "n",
}


def sanitize_metadata_homoglyphs(prefix):
    """Vraca cirilicne homoglife (vizuelno slicna slova) u metapodacima
    (prefix - vreme/kanal/ime) nazad na latinicu - vidi napomenu #4 na
    vrhu fajla. NAMERNO se primenjuje SAMO na prefix (metapodatke), NIKAD
    na samu poruku - tamo cirilica moze biti stvaran, nameran sadrzaj."""
    return "".join(_CYRILLIC_HOMOGLYPH_TO_LATIN.get(ch, ch) for ch in prefix)


# ---------------------------------------------------------------------------
# Pogresno procitana zatvorena zagrada IMENA KANALA - potvrdjeno na
# stvarnom testu: "[Region]" se cesto cita kao "[Regioni" (zatvorena
# zagrada "]" procitana kao slovo, npr. "i"/"j"), pre nego sto odmah
# sledi zagrada imena igraca - npr. "[Regioni [Lipec]". Kanal je UVEK
# jedno od poznatih, fiksnih imena (ne proizvoljan tekst) - zato mozemo
# bezbedno prepoznati ovaj obrazac i ispraviti ga, bez rizika da diramo
# necije stvarno ime ili poruku.
#
# NAPOMENA - _KNOWN_CHAT_CHANNELS PREMESTEN (TRIDESETCETVRTA GRESKA,
# chat_processing.py): spisak sada zivi TAMO (isti razlog kao DEVETNAESTA
# GRESKA za smajlic-ispravke - druga, OGLEDALSKA ispravka istog obrasca
# [TRIDESETCETVRTA GRESKA tamo] mora da se desi PRE dedup-a, ne samo pre
# prevoda) - ovde ga samo uvozimo, jedan izvor istine.
# ---------------------------------------------------------------------------
_CHANNEL_BRACKET_RE = re.compile(
    r"\[(" + "|".join(re.escape(name) for name in _KNOWN_CHAT_CHANNELS) + r")[^\[\]]{0,2}(?=\[)"
)


def fix_channel_brackets(prefix):
    """Ispravlja zatvorenu zagradu imena kanala kad je OCR pogresno
    procita (npr. "[Regioni [Lipec]" -> "[Region] [Lipec]") - vidi
    napomenu iznad. Vec ispravno formatirane zagrade ("[Region] [...]")
    OSTAJU NETAKNUTE - regex zahteva da NEMA prave "]" pre sledece
    zagrade, sto se ne poklapa kad je zagrada vec ispravna."""
    return _CHANNEL_BRACKET_RE.sub(lambda m: f"[{m.group(1)}] ", prefix)


def _make_token(index):
    """Placeholder token za zasticenu zagradu - SAMO cifre (vidi
    napomenu #2 na vrhu fajla zasto ne slova). "080" prefiks/sufiks je
    proizvoljno izabran, neuobicajen niz da se ne pomesa sa stvarnim
    brojem iz poruke (npr. kolicinom predmeta)."""
    return f"080{index:03d}080"


def _token_pattern(token):
    """Regex koji prepoznaje token i pored toga sto Google Translate
    moze da ubaci razdvajac (tacka/zarez/razmak) izmedju cifara, ako ga
    protumaci kao veliki broj (npr. hiljadarski separator)."""
    return re.compile(r"[.,\s]*".join(re.escape(ch) for ch in token))


def _protect_brackets(text):
    """Zamenjuje sve '[zagrade]' KOJE SE POJAVE USRED poruke jedinstvenim
    (cifarskim) placeholder tokenima, pre slanja na prevod - da
    prevodilac ne bi "preveo" ili izmenio imena predmeta/igraca pomenuta
    u poruci. Vraca (zasticen_tekst, mapa_token->original)."""
    placeholders = {}

    def replace(match):
        token = _make_token(len(placeholders))
        placeholders[token] = match.group(0)
        return token

    protected = BRACKET_RE.sub(replace, text)
    return protected, placeholders


def _restore_brackets(text, placeholders):
    """Vraca placeholder tokene nazad na originalne zagrade posle
    prevoda - tolerantno na eventualno ubacene razdvajace (vidi
    _token_pattern)."""
    for token, original in placeholders.items():
        text = _token_pattern(token).sub(original, text)
    return text


# ---------------------------------------------------------------------------
# Smajlici i "smeh" skracenice koje se NE prevode, vec ostaju TACNO onakve
# kakve su otkucane (korisnikov zahtev posle stvarnog testa) - isti
# placeholder princip kao zastita zagrada iznad (_protect_brackets): Google
# Translate ume da "prevede" ili iskvari kratke simbolicke smajlice (npr.
# ":D" moze zavrsiti kao neka besmislena interpunkcija posle prevoda), a
# poznate "smeh" skracenice (lol, lmao...) prevodilac cesto ili doslovno
# "prevede" pogresno ili ih izbaci - najjednostavnije i najpouzdanije je da
# ih uopste ne saljemo na prevod. Namerno UZAK, lako prosiriv spisak - lako
# je dodati jos ako se na sledecem testu pokaze da nesto fali (isti
# obrazac kao GAMING_ABBREVIATIONS ispod).
# ---------------------------------------------------------------------------
PASSTHROUGH_WORDS = [
    "lol", "lmao", "lmfao", "lfmao", "rofl", "roflmao",
    # "youtube" (ispravno otkucano, NIJE OCR greska) - Google Translate ga
    # pri prevodu recenice na srpski dosledno pogresno transliterise
    # nazad kao "ioutube" (potvrdjeno 2x u istom logu, na TACNO napisanoj
    # reci) - isti princip kao "lol" iznad: najpouzdanije je da ovakve
    # reci uopste ne saljemo na prevod.
    "youtube",
    # "qwq" - tekstualni "smajli"/emote (placuci/dirnuto lice, cest u
    # gejmerskom/anime slengu, korisnikov zahtev) - sastoji se od slovnih
    # karaktera pa ide OVDE (PASSTHROUGH_WORDS koristi \b granice reci),
    # a ne u PASSTHROUGH_EMOTICONS ispod (ta lista je namerno BEZ \b
    # granica jer cilja simbolicke smajlice bez "rec" karaktera - vidi
    # napomenu tamo). Google ga bez ovoga pogresno transliterise/prevede.
    "qwq",
    # "discord" (korisnikov zahtev) - u kontekstu ove igre UVEK oznacava
    # PROGRAM (chat aplikaciju), nikad doslovno znacenje reci "neslaganje/
    # razdor" - Google ga bez ovoga doslovno prevodi kao "neslozi" (npr.
    # "it's on discord?" -> "je u neslozi?"), sto je besmisleno u ovom
    # kontekstu. Isti princip kao "youtube" iznad.
    "discord",
]

_PASSTHROUGH_WORD_RE = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in sorted(PASSTHROUGH_WORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

# Simbolicki smajlici NE mogu da koriste \b (sastoje se od interpunkcije,
# ne "reci") - zato poseban regex, bez granica reci. Poredjani od DUZIH ka
# KRACIM da npr. ":'(" ne bude "pojeden" delimicno kracim unosom pre nego
# stigne na red.
PASSTHROUGH_EMOTICONS = [
    "xD", ":'(", "o.O", "O_o", ":3", "<3", "^^", ":D", ":P", ":O",
    ";)", ":)", ":(",
    # "mahanje" smajlici (BitCraft chat pozdrav/emote) - korisnikov zahtev.
    # Sortiranje po duzini (vidi sort iznad) vec obezbedjuje da se DUZI
    # oblici (npr. "o/ /", "o//") probaju PRE kracih ("o/") na ISTOM
    # mestu u tekstu, tako da se npr. "o//" ne prepozna slucajno kao
    # "o/" + jos jedno "/" koje ostaje neprevedeno.
    "o/ /", "o//", "/o/", "o7", "o/",
    # TRIDESETPETA GRESKA (korisnikov terminalski izvestaj - PONOVLJENO u
    # dva odvojena loga): OCR ponekad procita latinicno "x" u "xD" kao
    # VIZUELNO IDENTICNO cirilicno "х" (U+0445) - "хD" onda ne pogadja
    # ovaj spisak (trazi se doslovno latinicno "x"), pa ode na prevod i
    # Google ga pretvori u besmisleno "kD". Posto su "x" i "х" vizuelno
    # NERAZLUCIVI likovnom oku, dodavanje ove tacne cirilicne varijante
    # ovde je bezbedno - krajnji prikaz izgleda identicno kao pravo "xD",
    # a ne prevodi se pogresno.
    "хD",
    # "8]" - "kul"/sunglasses smajlic, potvrdjeno VISE PUTA kroz vise
    # razlicitih logova ("they should just copy it 8]", "vaš specijalni 8]",
    # "no problem 8]", "0000w ok 8]", "Fair 8]") - bez ovoga Google ga
    # ostavlja kao doslovan tekst pored ostatka poruke, sto je npr. bas
    # uzrok zasto se izolovano "Fair 8]" prevodilo kao "Sajam 8]" (vidi
    # _ISOLATED_FAIR_RE ispod - taj regex sada racuna i na placeholder
    # token koji ovde nastaje).
    "8]",
]

_PASSTHROUGH_EMOTICON_RE = re.compile(
    "|".join(re.escape(e) for e in sorted(PASSTHROUGH_EMOTICONS, key=len, reverse=True)),
    re.IGNORECASE,
)

# DVANAESTA/TRINAESTA GRESKA (mahanje "o/" i iznenadjenje ":O" smajlici
# povremeno OCR-ovani kao "0]"/"o]"/"0/" odnosno ':0' - detaljna istorija
# oba problema, ukljucujuci DEVETNAESTA GRESKA koja ih je premestila OVDE
# iz ovog fajla) sada zive u utils/chat_processing.py, uvezene na vrhu
# ovog fajla (_fix_wave_emote_ocr_variants/_fix_surprised_emote_ocr_variants)
# - vidi tamo za pun komentar. Razlog premestanja: normalizacija MORA da se
# desi PRE dedup provere (find_new_lines u main_window.py), koja se desava
# PRE nego sto translate_line ovde uopste dobije red na obradu - inace se
# ISTA fizicka poruka (samo razlicito OCR-ovana iz ciklusa u ciklus) moze
# prikazati DVA PUTA kao dva "razlicita" reda, narocito kod OVAKO kratkih
# smajlica gde 1 pogresan karakter vec cini pola sadrzaja.


def _protect_passthrough(text, placeholders):
    """Isti placeholder princip kao _protect_brackets (vidi tamo, i
    _make_token/_token_pattern) - samo za smajlice/'smeh' skracenice
    (PASSTHROUGH_WORDS/PASSTHROUGH_EMOTICONS iznad) umesto zagrada. DELI
    ISTI placeholders recnik sa pozivom _protect_brackets (indeksi tokena
    se nastavljaju odatle) da bi ih JEDAN _restore_brackets poziv na kraju
    sve vratio nazad odjednom, bez obzira da li su bili zagrada ili
    smajlic/skracenica.

    Redosled (prvo reci, PA simboli) je NAMERAN: posle zastite simbola bi
    token (niz cifara) mogao da se "zalepi" BEZ razmaka uz susednu rec
    (npr. "lolxD" -> "lol080000080"), sto bi pokvarilo \\b granicu reci za
    PASSTHROUGH_WORD_RE ispod (cifre su isto "\\w" kao i slova) - zastitom
    reci PRVO, dok je tekst jos ceo original, ovo se izbegava."""
    def replace(match):
        token = _make_token(len(placeholders))
        placeholders[token] = match.group(0)
        return token

    text = _PASSTHROUGH_WORD_RE.sub(replace, text)
    text = _PASSTHROUGH_EMOTICON_RE.sub(replace, text)
    return text


# ---------------------------------------------------------------------------
# Gejmerske/chat skracenice - razvijaju se u pun oblik PRE prevoda, da bi
# Google Translate imao kontekst (inace ih ili doslovno "prevede" pogresno,
# ili ih ostavi neprevedene - videli smo oba na stvarnom testu). Namerno
# konzervativna, "sigurna" lista - skracenice koje bi mogle da se pomesaju
# sa stvarnim engleskim recima (npr. "wc") su izostavljene; lako je dodati
# jos ako zatreba.
# ---------------------------------------------------------------------------
GAMING_ABBREVIATIONS = {
    "btw": "by the way",
    # "btv" - OCR cesto procita "w" kao "v" (potvrdjeno na stvarnom
    # testu: "btw" -> "btv") - dodato kao zaseban unos (ne ispravka
    # teksta pre ovoga) da bi se i taj pogresno procitan oblik i dalje
    # prepoznao i pravilno razvio pre prevoda.
    "btv": "by the way",
    "hbu": "how about you",
    "wbu": "what about you",
    "nw": "no worries",
    "np": "no problem",
    # "lmk" - cesta gejmerska/chat skracenica (korisnikov zahtev), potvrdjeno
    # u logu ("kk, lmk if you end up needing them" - OCR procitao kao "Imk").
    "lmk": "let me know",
    # "kk" - cesta skracenica za "ok"/"okej" (korisnikov zahtev), potvrdjeno
    # u logu ("kk, lmk if you end up needing them").
    "kk": "ok",
    # "tbh" - cesta skracenica za "to be honest" (korisnikov zahtev).
    "tbh": "to be honest",
    # "gtg" - cesta skracenica za "got to go"/"gotta go" (korisnikov zahtev).
    "gtg": "got to go",
    # "wc" - u ovoj igri (chat sa vise kanala - Solo/Region/itd.) skoro
    # uvek znaci "wrong chat" (korisnikov zahtev), NE uobicajeno englesko
    # znacenje "water closet" (toalet) - isti princip kao "discord" iznad
    # (PASSTHROUGH_WORDS): korisnikovo poznavanje konteksta igre ima
    # prednost, potvrdjeno u logu ("wc as per usual", "oh... wc!").
    "wc": "wrong chat",
    # "wb" - cesta gejmerska/chat skracenica za "welcome back" (korisnikov
    # zahtev) - potvrdjeno u logu da se bez ovoga Google transliterise kao
    # besmisleno "vb" ("wb :]" -> "vb o/").
    "wb": "welcome back",
    "ty": "thank you",
    # "tyty"/"tyy"/"tyyy" - pojacane/ponovljene varijante "ty" (korisnikov
    # zahtev, velika/mala slova vec pokriva IGNORECASE u _ABBREVIATION_RE
    # ispod).
    "tyty": "thank you",
    "tyy": "thank you",
    "tyyy": "thank you",
    "tyyyy": "thank you",
    # "fyyy" - OCR t->f greska na "tyyy" (korisnikov zahtev, potvrdjeno na
    # stvarnom testu - isti t->f obrazac kao ostale greske u ovom fajlu).
    "fyyy": "thank you",
    # "tyfy" - jos jedna OCR/pogresno procitana varijanta "tyty" (korisnikov
    # zahtev, potvrdjeno u logu - bez ovoga Google je pogresno transliterisao
    # kao "расти"/rasti).
    "tyfy": "thank you",
    "tyvm": "thank you very much",
    "yw": "you're welcome",
    "gg": "good game",
    "gz": "congratulations",
    # Google "nighty night" prevodi doslovno/pogresno ("nocna noc" umesto
    # "laku noc") - potvrdjeno na stvarnom testu, dok "good night" ISTI
    # Google ispravno prevodi ("laku noc") - vidi se u istom logu. Zato
    # cilja direktno na "good night", ne na doslovniji "nighty night".
    "nn": "good night",
    # "gn" - jos jedan cest kratak pozdrav za laku noc (korisnikov zahtev).
    "gn": "good night",
    # "atm" u gejmerskom/chat kontekstu skoro uvek znaci "at this moment"
    # ("trenutno"), NE "automated teller machine" (bankomat) - Google bez
    # ovoga cesto pogresno prevodi kao "bankomat".
    "atm": "at this moment",
    "gl": "good luck",
    "hf": "have fun",
    "glhf": "good luck have fun",
    "afk": "away from keyboard",
    "brb": "be right back",
    "irl": "in real life",
    "idk": "i don't know",
    "imo": "in my opinion",
    "imho": "in my humble opinion",
    "lfg": "looking for group",
    "lft": "looking for team",
    "wtb": "want to buy",
    "wts": "want to sell",
    "wtt": "want to trade",
    "pls": "please",
    "plz": "please",
    "thx": "thanks",
    "sry": "sorry",
    "ppl": "people",
    "wdym": "what do you mean",
    "fyi": "for your information",
    # "y"/"n" kao samostalna poruka (ceo red, bez ostalih reci) - cest
    # kratak odgovor u chatu ("y" umesto "yes"/"da", "n" umesto "no"/"ne").
    # Bezbedno je i pored jednog slova, jer _ABBREVIATION_RE koristi \b
    # granice reci - pogadja SAMO kad se "y"/"n" pojavi kao IZOLOVAN token
    # (ceo red ili odvojena rec), nikad kao deo duze reci (npr. "any",
    # "in" ostaju netaknuti).
    "y": "yes",
    "n": "no",
    # TRIDESETSEDMA GRESKA (korisnikov terminalski izvestaj - DOSLEDAN
    # obrazac kroz CEO log, ~desetak razlicitih reci): OCR ovde
    # SISTEMATSKI cita slovo "t" kao "f" (verovatno font/render kviz u
    # igri u tom trenutku) - "fhe"/"affer"/"healfh"/"craff"/"crif"/
    # "fhink"/"outpuf"/"constanfly"/"sffill"/"don'f"/"if's" ne postoje
    # kao engleske reci, pa je bezbedno prepoznati ih tacno kao ove
    # konkretne, potvrdjene oblike (isti princip kao "btv" -> "by the way"
    # iznad za OCR "btw"). NAMERNO izostavljeno: "fo" (=to) - prekratko i
    # rizicno, jer "fo" postoji kao stvaran sleng ("fo sho", "fo real").
    "fhe": "the",
    "affer": "after",
    "healfh": "health",
    "craff": "craft",
    "crif": "crit",
    "fhink": "think",
    "outpuf": "output",
    "constanfly": "constantly",
    "sffill": "still",
    "don'f": "don't",
    "if's": "it's",
    # TRIDESETOSMA GRESKA - isti t->f OCR obrazac, nove potvrdjene reci
    # (svaka se ponovila kroz vise od jednog logova, nijedna nije stvarna
    # engleska rec): "fime"=time, "wifh"=with, "sefflement(s)"=settlement(s).
    "fime": "time",
    "wifh": "with",
    "sefflement": "settlement",
    "sefflements": "settlements",
    # "inacfive" - isti obrazac, ovde konkretno u nazivu predmeta
    # "[Inactive Hexite Sealed Vault]" (wisp poruke) - potvrdjeno 2x kroz
    # razlicite logove naspram ispravno procitanog "Inactive" u istom logu.
    "inacfive": "inactive",
    # TRIDESETDEVETA GRESKA - "foo" (OCR t->f od "too", potvrdjeno 2x u
    # istom logu: "a fair price foo", "almost there foo") i "fimes"
    # (mnozina vec odobrenog "fime"/"time", ista OCR greska).
    "foo": "too",
    "fimes": "times",
    # "xp" (experience points) - NIJE OCR greska, ali Google Translate ga
    # DOSLEDNO pogresno prevodi kao besmisleno "kp"/"KSP" (transliteracija
    # umesto prevoda) - potvrdjeno vise puta kroz dva loga ("79 xp",
    # "hunting xp", "2.5%xp", "opening my xp", "not xp, effort"). Razvijanje
    # u pun oblik pre prevoda resava isti problem kao i kod ostalih
    # skracenica iznad.
    "xp": "experience points",
    # "puf" - OCR t->f od "put", potvrdjeno 2x kroz razlicite logove
    # ("I puf on market", "ive puf the craft open") - isti bezbedan
    # obrazac kao ostale t/f ispravke, nije stvarna engleska rec.
    "puf": "put",
    # "buf" - OCR t->f od "but", potvrdjeno 2x u istom logu ("buf I
    # can't even scratch", "yeah buf I know it was more than...") - isti
    # bezbedan t/f obrazac, nije stvarna engleska rec.
    "buf": "but",
    # CETRDESETPRVA GRESKA (korisnikov terminalski izvestaj - razgovor o
    # macetima/mackama) - isti t->f OCR obrazac na "kitten"/"kitty"/
    # "kitties", potvrdjeno kroz vise razlicitih oblika u istom logu, nijedan
    # nije stvarna engleska rec.
    "kiften": "kitten",
    "kifty": "kitty",
    "kiffies": "kitties",
    "kiftirs": "kitties",
    # "goffa" - OCR t->f od "gotta" (korisnikov zahtev, potvrdjeno u logu),
    # nije stvarna engleska rec.
    "goffa": "gotta",
    # "smelfing" - OCR t->f od "smelting" (korisnikov zahtev, potvrdjeno u
    # logu, kontekst kovacnice/topljenja rude), nije stvarna engleska rec.
    "smelfing": "smelting",
    # "besf" - OCR t->f od "best" (korisnikov zahtev, potvrdjeno u logu),
    # nije stvarna engleska rec.
    "besf": "best",
    # "Aflanfis"/"Aflantis"/"Atlanfis" - OCR t->f varijante imena "Atlantis"
    # (pomenuto u razgovoru o crtanim/animiranim filmovima, korisnikov
    # zahtev) - dodate sve tri moguce varijante spelovanja, nijedna nije
    # stvarna rec/postojece ime.
    "aflanfis": "atlantis",
    "aflantis": "atlantis",
    "atlanfis": "atlantis",
    # "alfhough" - OCR t->f od "although" (korisnikov zahtev, potvrdjeno u
    # logu), nije stvarna engleska rec.
    "alfhough": "although",
    # CETRDESETDRUGA GRESKA - isti t->f OCR obrazac, potvrdjeno 2x (drugo
    # pojavljivanje "setflement" je ranije zabelezeno kao odlozeno
    # jednokratno vidjenje, sada se ponovilo, sto prelazi prag).
    # "anofher" = another, potvrdjeno 2x u istom logu ("move setflement to
    # anofher region", "anofher 1250 brought back then").
    "anofher": "another",
    # "setflement" = settlement, t->f SAMO na PRVOM "t" - razlicito od vec
    # odobrenog "sefflement" (oba "t" -> f) iznad; ovo je DODATNA, posebna
    # varijanta iste reci, ne zamenjuje postojeci unos.
    "setflement": "settlement",
    # CETRDESETTRECA GRESKA - isti t->f OCR obrazac, koren "travel",
    # potvrdjeno 2x u istom logu ("98 fravelers fruit", "im not fravelling
    # all the way to swamps"). "traveling" (jedno l) namerno radi
    # doslednosti sa vec postojecim imenom predmeta u igri
    # "[Traveler's Fruit]" (americki pravopis, jedno l).
    "fravelers": "travelers",
    "fravelling": "traveling",
    # CETRDESETCETVRTA GRESKA - "tooltips" pokvareno na DVA razlicita nacina
    # u ISTOJ poruci ("fooltips", "Toolfips") - isti t->f obrazac na
    # razlicitom slovu iste reci, jaka evidencija da je OCR trenutno
    # nepouzdan bas na ovoj reci uprkos tome sto pojedinacno svaki oblik
    # ima samo 1 pojavljivanje. Nijedan nije stvarna engleska rec.
    "fooltips": "tooltips",
    "toolfips": "tooltips",
}

_ABBREVIATION_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(GAMING_ABBREVIATIONS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


# TRIDESETCETVRTA GRESKA (korisnikov terminalski izvestaj - PONOVLJENO,
# IDENTICNO u dva odvojena loga): "'ello" (neformalno "hello" bez "h", sa
# vodecim apostrofom) Google dosledno POGRESNO prevodi u besmisleno "'to" -
# ne prepoznaje ga kao pozdrav. Ne moze se prosto dodati u
# GAMING_ABBREVIATIONS/_ABBREVIATION_RE iznad, jer taj obrazac koristi
# \b (granica reci) na POCETKU skracenice - a \b NE prepoznaje granicu
# izmedju razmaka i apostrofa (oba su "ne-rec" karakteri, \b trazi tacno
# JEDNU stranu da bude "rec" karakter). Isti razlog zasto PASSTHROUGH_EMOTICONS
# iznad takodje ne koristi \b. Zato: poseban recnik + regex sa negativnim
# lookbehind-om (?<!\w) umesto \b na pocetku - i dalje sprecava pogresno
# poklapanje UNUTAR prave reci, ali ispravno prepoznaje apostrof odmah
# posle razmaka/pocetka recenice/interpunkcije.
GAMING_ABBREVIATIONS_APOSTROPHE = {
    "'ello": "hello",
}

_ABBREVIATION_APOSTROPHE_RE = re.compile(
    r"(?<!\w)("
    + "|".join(re.escape(k) for k in sorted(GAMING_ABBREVIATIONS_APOSTROPHE, key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)


# TRIDESETDEVETA GRESKA (nastavak) - "fair" kao IZOLOVANA kratka reakcija
# (npr. "080000080, fair" tj. "lol, fair", ili samo "fair") Google
# DOSLEDNO pogresno prevodi kao imenicu "sajam"/"pijaca" umesto prideva
# "fer/pošteno" - potvrdjeno vise puta kroz dva loga. ALI ista rec u punoj
# recenici ("that's fair", "fair enough", "fair point", "a fair price") se
# prevodi ispravno - obican GAMING_ABBREVIATIONS unos NIJE bezbedan ovde
# jer bi svako pojavljivanje "fair" pretvorio u "fair enough", ukljucujuci
# vec ispravne slucajeve ("fair enough" -> "fair enough enough"). Zato
# poseban, UZAK regex koji menja SAMO kad je "fair" (uz opcionalnu tacku/
# uzvicnik) CEO preostali sadrzaj poruke, eventualno posle vodeceg
# placeholder tokena (broj) i zareza/razmaka (mesto gde je bio smajlic) -
# npr. "fair", "fair.", "080000080, fair". NAMERNO ne hvata slucajeve gde
# posle "fair" sledi jos teksta (npr. "fair. thats one thing...") jer je
# Google tu nedosledan (ponekad ispravno prevede isti obrazac) - rizik od
# pogresnog pogadjanja veci je od koristi.
#
# DRUGA ISPRAVKA (korisnikov terminalski izvestaj - "Fair 8]" i dalje
# prevedeno kao "Sajam 8]"): originalni regex nije racunao na PRATECI
# smajlic POSLE "fair" (npr. "Fair 8]") - do sada je "8]" bio jedini
# nezasticen simbolicki smajlic (nije bio u PASSTHROUGH_EMOTICONS), pa je
# ceo "Fair 8]" isao na prevod kao obican tekst i "fair" NIJE bio poslednja
# rec, sto je ISOLATED_FAIR_RE promasio. Sada kad je "8]" dodat u
# PASSTHROUGH_EMOTICONS (vidi iznad), on se PRE ovog koraka vec zamenio
# placeholder tokenom (_make_token, oblik "080" + 3 cifre + "080") - zato
# regex ispod SADA dozvoljava i opcioni PRATECI placeholder token (uz
# opcionalnu tacku/uzvicnik posle njega), npr. "fair 080000080".
_ISOLATED_FAIR_RE = re.compile(
    r"^(\d+[,\s]+)?fair([.!]?|\s+080\d{3}080[.!]?)$", re.IGNORECASE
)


def _fix_isolated_fair(text):
    match = _ISOLATED_FAIR_RE.match(text)
    if not match:
        return text
    prefix = match.group(1) or ""
    suffix = match.group(2) or ""
    return f"{prefix}fair enough{suffix}"


def expand_gaming_abbreviations(text):
    """Zamenjuje poznate gejmerske skracenice (hbu, irl, gg...) njihovim
    punim oblikom, radi boljeg konteksta za prevod. Ne dira velika/mala
    slova ostatka teksta - skracenica se uvek zamenjuje malim slovima
    (dovoljno dobro za sredinu recenice; na pocetku recenice ce prevod i
    dalje ispravno velikim slovom poceti prevedenu recenicu)."""

    def replace(match):
        return GAMING_ABBREVIATIONS[match.group(0).lower()]

    def replace_apostrophe(match):
        return GAMING_ABBREVIATIONS_APOSTROPHE[match.group(0).lower()]

    def replace_trailing_bracket(match):
        return GAMING_ABBREVIATIONS_TRAILING_BRACKET[match.group(0).lower()]

    text = _ABBREVIATION_APOSTROPHE_RE.sub(replace_apostrophe, text)
    text = _ABBREVIATION_TRAILING_BRACKET_RE.sub(replace_trailing_bracket, text)
    text = _ABBREVIATION_RE.sub(replace, text)
    return _fix_isolated_fair(text)


# TRIDESETSESTA GRESKA (korisnikov terminalski izvestaj - PONOVLJENO TRI
# PUTA u istom logu, jednom cak potvrdjeno DUPLIM ocitavanjem ISTE poruke:
# jednom ispravno kao "lol", drugi put kao "lo]"): OCR povremeno procita
# poslednje "l" u "lol" kao "]" (vizuelno slicno, narocito na ivici
# hvatanja/kraju poruke) - i kad se "lol" pojavljuje SAMOSTALNO, i NASRED
# recenice ("...old news lo]"). Isti razlog kao TRIDESETCETVRTA GRESKA
# iznad (apostrof) sprecava prosto dodavanje u GAMING_ABBREVIATIONS - ovde
# je problem na SUPROTNOJ (desnoj) strani: obican zavrsni \b ne prepoznaje
# granicu izmedju "]" i razmaka/kraja recenice (oba "ne-rec" karaktera).
# Zato: poseban recnik + regex sa \b na pocetku (ovde je bezbedan - "l" je
# rec karakter) i negativnim lookahead-om (?!\w) umesto \b na kraju.
GAMING_ABBREVIATIONS_TRAILING_BRACKET = {
    "lo]": "lol",
}

_ABBREVIATION_TRAILING_BRACKET_RE = re.compile(
    r"\b("
    + "|".join(re.escape(k) for k in sorted(GAMING_ABBREVIATIONS_TRAILING_BRACKET, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# CETRNAESTA GRESKA (korisnikov terminalski izvestaj, sa BEZUSLOVNOM
# dijagnostikom uz DESETA GRESKA transliteracioni "guard" iznad kao dokaz -
# korisnikovo pitanje "da li se velika slova prevode ili ne?"): SVA VELIKA
# SLOVA rec ("CHEATER!") se DOSLEDNO, PONOVLJENO na VISE odvojenih poruka
# "prevodi" u SKORO identican tekst - potvrdjeno TRI puta u istom
# terminalskom izvestaju, UVEK isti obrazac (jedno slovo "H" ispadne):
#   original='CHEATER!' restored='CEATER!' ratio=0.933
#   original='pfff... CHEATER!' restored='pfff... CEATER!' ratio=0.968
#   original='[Lipecl pfff... CHEATER!' restored='[Lipecl pfff... CEATER!' ratio=0.979
# Ovo je DOSLEDNO ponasanje (ne slucajna tranzientna greska), sto znaci da
# Google OVDE UOPSTE NE PREVODI kad naidje na SVA VELIKA SLOVA rec - isti
# mehanizam kao DESETA GRESKA iznad (pogresna auto-detekcija izvornog
# jezika za kratak/neobican tekst), samo OVDE OKIDAC nije duzina/slog nego
# SVA VELIKA slova - Google ih ocigledno tretira drugacije (kao akronim/
# "vikanje"/entitet), ne kao obicnu englesku rec koju bi normalno preveo.
# Transliteracioni "guard" (DESETA GRESKA) ISPRAVNO hvata ovaj slucaj (visok
# ratio) i sprecava da se pokazani, iskrivljeni "CEATER!" prikaze korisniku
# - ALI posledica je da se STVARNA poruka NIKAD ne prevede, sto je
# korisnikova prvobitna pritubzba (i za izolovano "CHEATER!" i za celu
# recenicu "Why do you say CHEATER when you mean cheater?", koja sadrzi
# ISTU rec usred sebe i na ISTI nacin okida guard za CELU recenicu).
#
# Ispravka (korisnikov izbor - poznat kompromis, vidi razgovor): SVAKA
# izolovana rec od 2+ slova koja je u CELOSTI velikim slovima se PRETVARA
# u mala slova PRE slanja na prevod - Google onda (potvrdjeno u nasem
# testu simulacije) STVARNO prevede sadrzaj, umesto da ga tretira kao
# akronim. CENA: prevedeni tekst GUBI "VIKANJE" formatiranje (SVA VELIKA
# slova) u krajnjem srpskom prikazu - prevod ce izgledati kao obicna
# recenica. Namerno se NE dira ostatak velicine slova (pocetno veliko
# slovo recenice, imena...) - SAMO reci koje su u CELOSTI velika slova, i
# SAMO 2+ slova (jednoslovne "I" i slicne ostaju netaknute - "\b[A-Z]{2,}\b"
# ispod). Primenjuje se POSLE expand_gaming_abbreviations (koje VEC
# ispravno rukuje poznatim skracenicama pisanim velikim slovima, npr.
# "BTW" - IGNORECASE u _ABBREVIATION_RE - i UVEK zamenjuje malim slovima
# svojom vrednoscu, pa ovaj korak tu nema sta dalje da dira).
_ALL_CAPS_WORD_RE = re.compile(r"\b[A-Z]{2,}\b")


def _lowercase_all_caps_words(text):
    """Vidi CETRNAESTA GRESKA iznad. Pretvara SVAKU izolovanu rec od 2+
    slova koja je U CELOSTI velikim slovima u malo slovo (npr. "CHEATER"
    -> "cheater") - ostatak teksta (jednoslovne reci, mesovita/mala slova)
    netaknut."""
    return _ALL_CAPS_WORD_RE.sub(lambda m: m.group(0).lower(), text)


# ---------------------------------------------------------------------------
# Cirilica -> latinica (samo za srpski) - vidi napomenu na vrhu fajla.
# Digrafi (Љ, Њ, Џ) MORAJU ici PRE pojedinacnih slova u zameni, inace bi
# se npr. deo "Њ" pogresno zamenio kao da je "Н" pre nego stigne red na
# citav znak (ovde to nije problem jer su to razliciti Unicode znakovi,
# ali redosled cuvamo eksplicitno radi jasnoce i buducih izmena).
# ---------------------------------------------------------------------------
_CYRILLIC_TO_LATIN_MAP = [
    ("Љ", "Lj"), ("љ", "lj"),
    ("Њ", "Nj"), ("њ", "nj"),
    ("Џ", "Dž"), ("џ", "dž"),
    ("А", "A"), ("а", "a"),
    ("Б", "B"), ("б", "b"),
    ("В", "V"), ("в", "v"),
    ("Г", "G"), ("г", "g"),
    ("Д", "D"), ("д", "d"),
    ("Ђ", "Đ"), ("ђ", "đ"),
    ("Е", "E"), ("е", "e"),
    ("Ж", "Ž"), ("ж", "ž"),
    ("З", "Z"), ("з", "z"),
    ("И", "I"), ("и", "i"),
    ("Ј", "J"), ("ј", "j"),
    ("К", "K"), ("к", "k"),
    ("Л", "L"), ("л", "l"),
    ("М", "M"), ("м", "m"),
    ("Н", "N"), ("н", "n"),
    ("О", "O"), ("о", "o"),
    ("П", "P"), ("п", "p"),
    ("Р", "R"), ("р", "r"),
    ("С", "S"), ("с", "s"),
    ("Т", "T"), ("т", "t"),
    ("Ћ", "Ć"), ("ћ", "ć"),
    ("У", "U"), ("у", "u"),
    ("Ф", "F"), ("ф", "f"),
    ("Х", "H"), ("х", "h"),
    ("Ц", "C"), ("ц", "c"),
    ("Ч", "Č"), ("ч", "č"),
    ("Ш", "Š"), ("ш", "š"),
]


def cyrillic_to_latin(text):
    """Transliteracija srpske cirilice u latinicu - jednoznacna, bez
    nagadjanja (za razliku od obrnutog smera). Znakovi koji nisu u mapi
    (npr. vec-latinicna slova, brojevi, interpunkcija) ostaju netaknuti."""
    for cyr, lat in _CYRILLIC_TO_LATIN_MAP:
        text = text.replace(cyr, lat)
    return text


# ---------------------------------------------------------------------------
# Grcka slova koja vizuelno lice na latinicu - POTVRDJENO na stvarnom
# testu (tacan Unicode kod proveren, ne pretpostavka): Google Translate
# je za "a" (npr. u "have a good one!") dosledno vratio grcko malo slovo
# alfa (U+03B1, "α") umesto latinicnog "a" - NIJE cirilicno "а" (koje bi
# vec bilo uhvaceno cyrillic_to_latin() iznad, ali je ipak drugi Unicode
# blok). Primenjuje se na PREVEDENU poruku (ne na metapodatke - ti vec
# prolaze kroz sanitize_metadata_homoglyphs) i NEZAVISNO od ciljnog
# jezika (ovo je opsti kvalitet-izlaza kviirk Google Translate-a, ne
# nesto specificno za srpski). Namerno konzervativna lista - samo slova
# koja su OPSTEPOZNATA kao vizuelno gotovo identicna latinicnom pandanu
# (ista lista koja se koristi i za prepoznavanje "homograph" prevara u
# domenskim imenima) - mala teorijska mana: ako neko NAMERNO napise pravo
# grcko slovo u poruci, i ono ce biti zamenjeno, ali je to u chatu igre
# krajnje redak slucaj naspram cestog Google Translate kviirk-a.
# ---------------------------------------------------------------------------
_GREEK_LOOKALIKE_TO_LATIN = {
    "Α": "A", "α": "a",
    "Β": "B",
    "Ε": "E",
    "Ζ": "Z",
    "Η": "H",
    "Ι": "I", "ι": "i",
    "Κ": "K",
    "Μ": "M",
    "Ν": "N", "ν": "v",
    "Ο": "O", "ο": "o",
    "Ρ": "P", "ρ": "p",
    "Τ": "T",
    "Υ": "Y",
    "Χ": "X",
}


def sanitize_greek_lookalikes(text):
    """Vraca grcka slova koja vizuelno lice na latinicu nazad na
    latinicu, u PREVEDENOM tekstu poruke - vidi napomenu iznad."""
    return "".join(_GREEK_LOOKALIKE_TO_LATIN.get(ch, ch) for ch in text)


# ---------------------------------------------------------------------------
# Detekcija "laznog uspeha" - deep-translator POTVRDJENO NA STVARNOM TESTU
# ume da vrati sadrzaj GRESKE SA SERVERA (npr. Google-ova HTTP 500
# stranica) KAO DA JE to stvaran prevod - translate() u tom slucaju NE
# baca izuzetak (nas try/except gore ga ne hvata), samo vrati string koji
# LICI na prevod ali je zapravo tekst sa stranice greske (npr. "Error 500
# (Server Error)!!1500.That's an error.There was an error. Please try
# again later.That's all we know."). Ova provera je NAMERNO GRUBA (trazi
# poznate fraze sa Google/HTTP stranica gresaka) - nije savrsena (moze
# teorijski da promasi neki drugi oblik greske, ili - malo verovatno u
# chatu igre - da pogodi legitimnu poruku koja bas sadrzi ove fraze), ali
# hvata TACNO potvrdjeni slucaj sa testa.
# ---------------------------------------------------------------------------
_ERROR_RESPONSE_MARKERS = (
    "server error",
    "that's an error",
    "please try again later",
    "error 500",
    "error 429",
    "error 403",
)


def _looks_like_error_response(text):
    lowered = text.lower()
    return any(marker in lowered for marker in _ERROR_RESPONSE_MARKERS)


# ---------------------------------------------------------------------------
# PONOVNI POKUSAJI (dodato posle stvarnog testa - korisnik je prvi put
# dobio "[prevod nije uspeo: server je vratio gresku]" tokom brzog testa
# koji je u kratkom vremenu prosao kroz vise jezika zaredom, sto znaci
# dosta poziva ka Google Translate-u u kratkom periodu). I izuzetak (npr.
# mrezni problem) I "lazan uspeh" (vidi _looks_like_error_response iznad)
# su ceste TRANZIENTNE greske kod besplatnih/nezvanicnih API-ja poput
# ovog (deep-translator) - obicno prolaze same posle par sekundi, narocito
# posle kratkog kasnog rate-limit-a. Umesto da odustanemo na PRVI
# neuspeh (kao do sada), sada probamo do MAX_TRANSLATE_ATTEMPTS puta,
# sa kratkom pauzom izmedju - i tek ako SVI pokusaji promase, vracamo
# poruku o gresci kao i pre. Bezbedno je "spavati" ovde (time.sleep) -
# translate_line() se poziva iz PollWorker-a, POZADINSKE niti (main_window.py),
# nikad sa glavne Qt niti.
#
# TRIDESETPRVA GRESKA, KALIBRACIJA NA OSNOVU STVARNIH PODATAKA (korisnikov
# terminalski izvestaj - TRIDESETA GRESKA dijagnostika iznad prvi put
# pokazala TACAN sirov odgovor servisa: dosledno "Error 500 (Server
# Error)!!1500.That's an error...Please try again later...", DESETINE puta
# tokom jedne sesije): dijagnostika potvrdjuje da je posredi PRAVI,
# POVREMENI (ne trajan) prekid kod Google servisa - VECINA pogodjenih
# poruka se OPORAVI vec na 2. ili 3. pokusaju (ubedljiva vecina uspesnih
# prevoda u ovom izvestaju imala je bar 1 neuspeo pokusaj pre uspeha), ALI
# je i dalje ostalo oko 19 poruka u ISTOJ sesiji kojima ni SVA 3 pokusaja
# (sa 1.5s pauzom) nisu bila dovoljna. Kako vecina OPORAVKA dolazi vec na
# 2-3. pokusaju, dodatni pokusaji imaju realnu sansu da spasu jos poruka
# iz te preostale grupe - cena je ogranicena (dodatnih najvise ~3s cekanja
# SAMO za poruke koje bi ionako na kraju bile prikazane sa napomenom o
# gresci). Podignuto MAX_TRANSLATE_ATTEMPTS 3->5, RETRY_DELAY_SECONDS
# 1.5->2.0 (malo duza pauza takodje daje servisu vise vremena da se
# oporavi izmedju pokusaja).
#
# TRIDESETDRUGA GRESKA, TRIDESETPRVA GRESKA OPOVRGNUTA NA SLEDECEM
# STVARNOM TESTU (korisnikov terminalski izvestaj - "Sad je bilo puno
# nekih vracenih gresaka..." - OVOG PUTA cak VISE (~39) poruka je potpuno
# propalo nego PRE povecanja pokusaja (~19), a terminal je bio jos
# napunjeniji): pazljivom proverom OVOG loga, SVAKI uspesan prevod koji je
# uopste imao neuspelih pokusaja pre sebe oporavio se NAJKASNIJE na 2.
# ili 3. pokusaju - NIJEDAN jedini slucaj u ovom izvestaju nije spasen
# bas 4. ili 5. pokusajem. To znaci da TRIDESETPRVA GRESKA pretpostavka
# (dodatni pokusaji ce spasiti jos poruka) NIJE potvrdjena - stvaran
# uzrok ovog puta je bio DUZI/OZBILJNIJI prekid servisa (vise poruka
# ukupno pogodjeno), ne kraci koji bi dodatni pokusaji mogli da preziveju,
# pa su 4. i 5. pokusaj SAMO produzili cekanje i udvostrucili/utrostrucili
# broj identicnih "[DIJAGNOSTIKA server vratio gresku]" linija po
# poruci - otuda korisnikov utisak "puno vracenih gresaka", pogorsan NASOM
# sopstvenom izmenom, ne samo gorim danom za Google servis.
#
# Ispravka: VRACENO na dokazane, originalne vrednosti (3 pokusaja, 1.5s
# pauza) - nema dokaza da je bilo sta vise od toga ikad pomoglo, u
# NIJEDNOM od dva stvarna testa do sada. Ne cuvamo izmenu koja nije
# dokazano korisna SAMO zato sto zvuci razumno - isti princip kao svuda u
# ovom fajlu (nikad ne nagadjamo/menjamo bez konkretnog dokaza).
#
# TRIDESETTRECA GRESKA (korisnikov terminalski izvestaj - "Error 500" se
# NASTAVIO da se pojavljuje u SLEDECOJ sesiji, ovog puta MESOVITO - deo
# poruka prodje, deo ne, u ISTOJ sesiji): ovo potvrdjuje da je posredi
# PONAVLJAJUCI, ne jednokratan spoljni ispad - obicno ODMAH ponavljanje
# (iznad) mu ne moze pomoci (TRIDESETDRUGA GRESKA). Umesto jos agresivnijeg
# ODMAH ponavljanja (vec pokazano da ne pomaze), main_window.py sad ima
# ODLOZEN re-pokusaj NEKOLIKO MINUTA kasnije, u SLEDECIM ciklusima (vidi
# DEFERRED_RETRY_DELAY_SECONDS tamo) - za to mu treba nacin da SAZNA da li
# je translate_line() ZAISTA promasio zbog spoljne greske (vredno kasnijeg
# ponovnog pokusaja), za razliku od NAMERNIH odluka da se vrati original
# (prazna poruka, transliteracija odbacena - to NIJE kvar, ponavljanje im
# ne bi pomoglo niti je potrebno). translate_line_detailed() ispod vraca
# bas tu informaciju - translate_line() ostaje NEPROMENJEN spolja (i dalje
# vraca SAMO string) za postojece pozivaoce (testovi i sl.), samo sad
# iznutra poziva translate_line_detailed() i odbacuje drugu vrednost.
# ---------------------------------------------------------------------------
MAX_TRANSLATE_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 1.5


# ---------------------------------------------------------------------------
# CETRDESETDEVETA GRESKA (korisnikov predlog posle CETRDESETOSMA GRESKA
# ispravke iznad): fiksni engleski tekst za "[translation failed...]" jeste
# BOLJI od stare srpske verzije (bar je dosledan sa ostatkom UI-ja), ali
# korisnik je predlozio pametniju varijantu - POKUSAJ da se ova KONKRETNA
# recenica prevede na korisnikov IZABRANI ciljni jezik (isti Google Translate
# poziv, samo za OVU jednu fiksnu englesku frazu), pa ZAPAMTI taj prevod po
# jeziku (cache ispod) i koristi ga ubuduce BEZ ponovnog pozivanja mreze -
# dok se jezik ne promeni. Ako pokusaj ne uspe, koristi se engleski OVAJ PUT,
# ali se NISTA ne pamti kao "trajni neuspeh" - sledeci put kad zatreba (bilo
# koji sledeci red ciji prevod ne uspe), pokusace se OPET, sve dok jednom ne
# uspe. Ovo je bezbedno i jeftino: ne dodaje nikakve ponovne pokusaje za
# SAM prevod chat-a (translate_line/translate ostaju MAX_TRANSLATE_ATTEMPTS
# kao i do sada) - ovo je SAMO JEDAN dodatan, jednokratan poziv za ovu kratku
# frazu, i to najvise jednom po ciljnom jeziku (posle toga se cita iz cache-a).
#
# NAMERNO se prevodi SAMO fiksna fraza ("Translation failed after N
# attempts"), NIKAD i sam "last_error" deo (sirova poruka o gresci od
# deep-translator/mreze, npr. tekst izuzetka) - taj deo ostaje UVEK na
# engleskom, jer je to tehnicki detalj namenjen dijagnostici/prijavljivanju
# problema (kopira se npr. u bug-report), ne prirodan tekst za citanje, i
# njegov sadrzaj se menja iz poziva u poziv pa se ionako ne bi mogao cuvati u
# cache-u na isti nacin.
_FAILURE_NOTICE_CACHE = {}


def _failure_notice_phrase(target_language):
    """Vraca frazu "Translation failed after N attempts" prevedenu na
    target_language, uz cuvanje/citanje iz _FAILURE_NOTICE_CACHE (vidi
    napomena iznad, CETRDESETDEVETA GRESKA). Nikad ne baca izuzetak - u
    najgorem slucaju vraca engleski original."""
    english = f"Translation failed after {MAX_TRANSLATE_ATTEMPTS} attempts"

    if not target_language or target_language == "en":
        return english

    cached = _FAILURE_NOTICE_CACHE.get(target_language)
    if cached is not None:
        return cached

    try:
        translated = GoogleTranslator(source="en", target=target_language).translate(english)
    except Exception:
        translated = None

    if not translated:
        # Ne pamtimo neuspeh - sledeci put (sledeci red ciji prevod ne
        # uspe) pokusace se ponovo, dok jednom ne uspe.
        return english

    _FAILURE_NOTICE_CACHE[target_language] = translated
    return translated


# ---------------------------------------------------------------------------
# DESETA GRESKA - detekcija "prevoda" koji je u stvari samo TRANSLITERACIJA
# (fonetski prepis u drugo pismo, ne stvaran prevod) - vidi opsiran komentar
# uz poziv _looks_like_transliteration() u ChatTranslator.translate_line()
# za punu pricu ("goffa love fridays" -> "гоффа лове фридаис" -> "fridais").
# Isti prag (0.82) kao SIMILARITY_THRESHOLD u utils/chat_processing.py.
# ---------------------------------------------------------------------------
TRANSLITERATION_SIMILARITY_THRESHOLD = 0.82


def _alpha_only(text):
    """Vraca SAMO slovne karaktere iz teksta (cifre, interpunkcija i
    razmaci se uklanjaju). Pomocna funkcija za _looks_like_transliteration
    - vidi DVADESETDEVETA GRESKA napomena tamo zasto je ovo potrebno."""
    return "".join(ch for ch in text if ch.isalpha())


def _looks_like_transliteration(restored, message, threshold=TRANSLITERATION_SIMILARITY_THRESHOLD):
    """Vraca True ako je KONACAN rezultat (restored) VRLO SLICAN originalnoj
    poruci (message), ali ne identican - znak da Google nije stvarno preveo
    tekst, nego ga samo (nesavrseno) fonetski prepisao u drugo pismo pa smo
    ga mi prepisali nazad (cyrillic_to_latin), sa gubitkom kod glasova koji
    ne postoje u srpskom (npr. "y").

    DVADESETDEVETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
    izvestaj - cela recenica "Lipec- yes, 924 t3, 402 t4 and 246 t5 (110
    t6]" je ostala PRIKAZANA U CELOSTI NA ENGLESKOM, iako je log pokazao
    da je Google VRATIO ISPRAVAN prevod "da, 924 t3, 402 t4 i 246 t5 (110
    t6)" - "yes"->"da" i "and"->"i" su STVARNO prevedeni): dijagnostika
    [DIJAGNOSTIKA transliteracija ODBACENO] je pokazala ratio=0.853, iznad
    praga 0.82 - pa je STVARAN, ISPRAVAN prevod pogresno odbacen kao da je
    "samo transliteracija".

    Uzrok: poredjenje se dosad radilo na CELOM stringu, ukljucujuci CIFRE i
    interpunkciju ("924", "t3", "402", "t4", "246", "t5", "110", "t6",
    zagrade, zapete). Cifre/kodovi tipova (t3/t4/t5/t6) i interpunkcija su
    IDENTICNI u originalu i u SVAKOM ispravnom prevodu (brojevi se ne
    prevode) - kod poruka gde takav sadrzaj cini VECINU teksta, to
    VESTACKI napumpava ratio na visoko poklapanje BEZ OBZIRA da li je
    ostatak (par pravih reci) stvarno preveden ili ne. Test: "yes, 924 t3,
    402 t4 and 246 t5 (110 t6]" prema "da, 924 t3, 402 t4 i 246 t5 (110
    t6)" - ratio na CELOM stringu 0.853 (iznad praga), ali ratio SAMO na
    slovima ("yesttandtt" prema "dattitt") svega 0.471 (duboko ispod
    praga) - jasan dokaz da je "prevedeno" (yes/and su NESTALI, zamenjeni
    kracim srpskim recima) kad se ukloni sum od cifara.

    Provereno da ovo NE pokvari originalni DESETA GRESKA slucaj: "goffa
    love fridays" (poslato) prema "goffa love fridais" (vraceno) - ratio na
    celom stringu 0.944, ratio SAMO na slovima 0.938 - i dalje jasno iznad
    praga (ta poruka nema nijednu cifru, pa filtriranje cifara tu nista ne
    menja), tacna prava transliteracija se i dalje ispravno prepoznaje.

    Ispravka: ratio se sada racuna SAMO na slovnim karakterima obe strane
    (_alpha_only) - cifre/interpunkcija/razmaci vise ne uticu na odluku."""
    if not message.strip() or not restored.strip():
        return False
    restored_alpha = _alpha_only(restored)
    message_alpha = _alpha_only(message)
    if not restored_alpha or not message_alpha:
        return False
    ratio = difflib.SequenceMatcher(None, restored_alpha, message_alpha).ratio()
    return ratio >= threshold


def _translate_with_retries(translator_instance, text):
    """Zajednicka logika ponovnih pokusaja - IZDVOJENA iz
    ChatTranslator.translate_line (koja je i dalje jedini pozivalac za
    PRIMLJENE chat redove) da bi je BEZ DUPLIRANJA mogao da koristi i
    OutgoingTranslator ispod (za tekst koji igrac SAM UPISUJE - vidi
    OutgoingTranslator za punu pricu). Isto ponasanje kao pre ove izmene -
    vidi napomenu uz MAX_TRANSLATE_ATTEMPTS iznad zasto ponovni pokusaji
    uopste postoje. Vraca (prevod_ili_None, poslednja_greska_ili_None).

    SEDMA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov terminalski
    izvestaj - "gotta love fridays" (OCR ga je iskrivio u "goffa love
    fridais") je ostalo NEPREVEDENO, prikazano kao doslovno taj isti
    iskrivljeni engleski tekst, BEZ ikakve poruke o gresci): dosadasnja
    petlja je "prazan" odgovor (translator_instance.translate() vratio
    None ili prazan string, BEZ podignutog izuzetka) tretirala kao USPEH -
    "else: break" grana se izvrsavala cim NIJE prepoznata kao poznata
    tekstualna greska (_looks_like_error_response), a prazan string nikad
    i ne moze da sadrzi te poznate fraze, pa je prosao kao "uspesan"
    prevod. translate_line() onda vidi translated=None ALI last_error=None
    (ostao neinicijalizovan) - pa ne ulazi u granu koja dodaje "[prevod
    nije uspeo...]" napomenu, vec u "if not translated: return prefix +
    message" - tiho vraca NEPREVEDEN tekst, kao da prevod uopste nije ni
    bio potreban. Deep-translator NIJE zvanican API (vidi napomenu na vrhu
    fajla) - prazan odgovor bez izuzetka je, kao i "lazan uspeh" ispod, u
    praksi cesto TRANZIENTNA greska (npr. rate-limit koji vrati prazan
    HTML koji biblioteka ne uspe da isparsira u tekst), ne stvaran znak da
    prevod nije bio potreban - isti razlog zasto uopste postoji i
    _looks_like_error_response provera.

    Ispravka: prazan/None odgovor SADA se tretira ISTO kao
    _looks_like_error_response poklapanje - broji se kao neuspeh ovog
    pokusaja (postavlja last_error, ide na sledeci pokusaj/pauzu), umesto
    da se odmah prihvati kao "gotovo". Tek ako SVI pokusaji ostanu prazni,
    translate_line ce (ispravno) prikazati "[prevod nije uspeo...]"
    napomenu - jasan signal korisniku da nesto nije uspelo, umesto da
    iskrivljen engleski tekst tiho ostane kao da je prevod."""
    translated = None
    last_error = None

    for attempt in range(1, MAX_TRANSLATE_ATTEMPTS + 1):
        try:
            translated = translator_instance.translate(text)
        except Exception as exc:
            last_error = str(exc)
            translated = None
            # TRIDESETA GRESKA - vidi napomena ispod uz
            # "[DIJAGNOSTIKA server vratio gresku]" za punu pricu. Ovaj
            # ispis pokriva granu sa PODIGNUTIM izuzetkom (mrezna greska i
            # slicno) - da bismo na sledecem stvarnom testu videli i OVAJ
            # oblik neuspeha, ne samo "server je vratio gresku" granu.
            #
            # TRIDESETDRUGA GRESKA - vidi napomena uz MAX_TRANSLATE_ATTEMPTS
            # iznad: ispis je SADA uslovljen na POSLEDNJI pokusaj (umesto
            # SVAKI) - korisnikov terminalski izvestaj ("puno vracenih
            # gresaka") pokazao je da isti, IDENTICAN red ume da se ispise
            # do 5 puta ZAREDOM za JEDNU poruku koja na kraju SVEJEDNO
            # ne uspe - cista repeticija, ne nova informacija po pokusaju
            # (potvrdjeno - sirov_odgovor se NIKAD nije promenio izmedju
            # pokusaja u dosadasnjim izvestajima). Poruke koje se OPORAVE
            # posle 1-2 neuspela pokusaja sada uopste NE ispisuju ovaj red
            # (vec samo krajnji "[DIJAGNOSTIKA sirov prevod]" uspesan
            # rezultat) - dijagnostika i dalje hvata SVAKI konacan neuspeh,
            # samo vise ne ponavlja identican tekst po svakom pokusaju.
            if attempt == MAX_TRANSLATE_ATTEMPTS:
                print(
                    f"    [DIJAGNOSTIKA izuzetak pri prevodu] "
                    f"(svi {MAX_TRANSLATE_ATTEMPTS} pokusaja promasili) "
                    f"ulaz={text!r} izuzetak={last_error!r}"
                )
        else:
            # DIJAGNOSTIKA, OSMI KRUG - "SEDMA GRESKA" iznad je pretpostavila
            # da je PRAZAN odgovor (bez izuzetka) uzrok "goffa love fridais"
            # slucaja - ali ISTA recenica se DETERMINISTICKI (ne povremeno,
            # kao sto bi se ocekivalo za pravu tranzientnu gresku) ponovila
            # NEPROMENJENA i POSLE te ispravke, na sledecem stvarnom testu -
            # sto znaci da prazan odgovor NIJE (bar ne jedini) stvarni uzrok.
            # Ne nagadjamo drugi put bez dokaza - ovaj ispis pokazuje TACNO
            # sta translator_instance.translate() vraca kad rezultat ili
            # NIJE promenjen u odnosu na original, ili je prazan - upravo
            # dva "sumnjiva" oblika odgovora. Bezbedno privremeno (uklanja
            # se kad nadjemo stvaran uzrok).
            if not translated or translated == text:
                print(
                    f"    [DIJAGNOSTIKA prevod nepromenjen/prazan] "
                    f"ulaz={text!r} izlaz={translated!r}"
                )
            if not translated:
                last_error = "prazan odgovor od servisa"
                translated = None
            elif _looks_like_error_response(translated):
                # TRIDESETA GRESKA, NADJENA NA STVARNOM TESTU (korisnikov
                # terminalski izvestaj - DVANAEST uzastopnih redova, u
                # rasponu od "19.44" do "19.56" po vremenu iz chata, palo je
                # sa "[prevod nije uspeo posle 3 pokusaja: server je vratio
                # gresku]" - dok su redovi PRE toga (do "19.40") prevodjeni
                # normalno): ova grana ("_looks_like_error_response"
                # poklapanje) postoji jos od SEDME GRESKE, ali do sada NIKAD
                # nismo ispisali SAM sirov tekst koji je Google vratio - kad
                # se ovo desi, jednostavno se cuti i pretpostavi "server
                # error" bez ikakvog traga KOJA je tacno poznata fraza
                # (server error/error 429/error 500/...) pogodjena, niti da
                # li se odgovor MENJA izmedju pokusaja 1/2/3 unutar ISTOG
                # reda (sto bi pokazalo da li je ovo prolazna ili trajna
                # blokada). Dvanaest uzastopnih redova bez ijednog uspeha
                # (a raspon vremena u chatu - "19.44" do "19.56" - ukazuje
                # da je ovo trajalo VISE MINUTA stvarnog vremena, ne
                # sekundi) jak je znak da je posredi produzeno ogranicenje/
                # blokada od strane Google servisa (deep-translator NIJE
                # zvanican API - vidi napomenu na vrhu fajla), a ne
                # kratkotrajan "hipovi" koji bi MAX_TRANSLATE_ATTEMPTS=3 sa
                # RETRY_DELAY_SECONDS=1.5 pauzom uopste mogao da preživi.
                # Bez ovog ispisa NEMAMO dokaz kojom TACNO frazom Google
                # odgovara niti da li ijedan od 3 pokusaja unutar istog
                # reda ikad uspe - ne nagadjamo dalju ispravku (npr. duza
                # pauza, "circuit breaker" da se ne troše sva 3 pokusaja
                # tokom poznato lose serije) BEZ tog dokaza.
                #
                # TRIDESETDRUGA GRESKA - vidi napomena uz
                # MAX_TRANSLATE_ATTEMPTS iznad: ispis SADA samo na
                # POSLEDNJI pokusaj (identican razlog kao "izuzetak pri
                # prevodu" granu iznad - sirov_odgovor se pokazao IDENTICAN
                # izmedju pokusaja u dosadasnjim izvestajima, pa ponavljanje
                # ISTOG teksta po svakom pokusaju nije donosilo novu
                # informaciju, samo je punilo terminal).
                if attempt == MAX_TRANSLATE_ATTEMPTS:
                    print(
                        f"    [DIJAGNOSTIKA server vratio gresku] "
                        f"(svi {MAX_TRANSLATE_ATTEMPTS} pokusaja promasili) "
                        f"ulaz={text!r} sirov_odgovor={translated!r}"
                    )
                last_error = "server je vratio gresku"
                translated = None
            else:
                break

        if attempt < MAX_TRANSLATE_ATTEMPTS:
            time.sleep(RETRY_DELAY_SECONDS)

    return translated, last_error


class ChatTranslator:
    """Prevodi CEO red chata - ali samo stvarnu poruku, ne i metapodatke
    (vreme/kanal/posiljalac), sa zastitom zagrada usred poruke i
    razvijanjem gejmerskih skracenica pre prevoda (vidi napomene na vrhu
    fajla).

    to_latin: ako je True I target_language je srpski ("sr"), rezultat
    prevoda se transliterise iz cirilice u latinicu (Google Translate za
    srpski uvek vraca cirilicu)."""

    def __init__(self, target_language="sr", to_latin=True, expand_abbreviations=True):
        self.target_language = target_language
        self.to_latin = to_latin
        self.expand_abbreviations = expand_abbreviations
        self._translator = GoogleTranslator(source="auto", target=target_language)

    def translate_line(self, line):
        """Vraca preveden CEO red (isti format kao original - metapodaci
        netaknuti [uz sanitizaciju cirilicnih homoglifa - vidi napomenu
        #4 na vrhu fajla], samo poruka prevedena). Ako prevod ne uspe ni
        posle MAX_TRANSLATE_ATTEMPTS pokusaja (npr. nema interneta, ili
        API vraca gresku - vidi napomenu uz MAX_TRANSLATE_ATTEMPTS iznad),
        vraca ORIGINAL red sa napomenom o gresci na kraju - ne rusi ceo
        program zbog neuspelih poziva.

        TRIDESETTRECA GRESKA - tanak omotac oko translate_line_detailed()
        ispod, za postojece pozivaoce kojima treba SAMO tekst (odbacuje
        drugu vrednost)."""
        rendered, _failed = self.translate_line_detailed(line)
        return rendered

    def translate_line_detailed(self, line):
        """Isto kao translate_line() iznad, ali vraca (rendered, failed) -
        drugi element je True SAMO kad je prevod promasio zbog STVARNE
        spoljne (mrezne/server) greske posle svih pokusaja - vidi
        TRIDESETTRECA GRESKA iznad zasto je ovo main_window.py-jevom
        odlozenom re-pokusaju potrebno da razlikuje od NAMERNIH odluka da
        se vrati original (prazna poruka, transliteracija odbacena -
        NIJE kvar, ponovni pokusaj im ne bi ni pomogao ni bio potreban)."""
        # TRIDESETPETA/TRIDESETCETVRTA GRESKA (chat_processing.py) -
        # odbrana u dubinu, isti princip kao emotikon-ispravke ispod:
        # normalizacija se VEC desila u merge_wrapped_lines (PRE dedup-a),
        # ali se ovde ponavlja (bezopasno/idempotentno) za slucaj da
        # translate_line_detailed ikad bude pozvan mimo tog pipeline-a.
        # OBE moraju da se desi PRE split_message - TRIDESETPETA popravlja
        # samu (]-nalik procitanu) imensku zagradu, TRIDESETCETVRTA
        # uklanja visak karakter IZMEDJU kanala i imena - bez ijedne od
        # njih split_message inace stane prerano.
        line = _normalize_full_header_bracket_lookalikes(line)
        line = _fix_stray_char_after_channel_bracket(line)

        prefix, message = split_message(line)
        prefix = sanitize_metadata_homoglyphs(prefix)
        prefix = fix_channel_brackets(prefix)

        if not message.strip():
            return prefix + message, False

        # JEDANAESTA GRESKA (korisnikov zahtev - "..." dosledno zavrsavalo
        # sa "[prevod nije uspeo posle 3 pokusaja: prazan odgovor od
        # servisa]", iako to NIJE stvaran kvar): poruka koja NEMA NIJEDNO
        # slovo/cifru (npr. "...", "!!", samo interpunkcija) NEMA sta da se
        # prevede - Google na ovakav unos dosledno vraca prazan odgovor
        # (ne greskom, nego zato sto NEMA teksta ni na jednom jeziku), sto
        # SEDMA GRESKA (iznad, u _translate_with_retries) ispravno tretira
        # kao neuspeh vredan ponavljanja - ali ovde ponavljanje nikad ne
        # moze da pomogne (unos se ne menja izmedju pokusaja). Gore od
        # toga: "..." NIJE "nista za reci" - korisnik je EKSPLICITNO
        # naveo da je ovo namerna poruka ("ostao/ostala sam bez reci"),
        # pa poruka o gresci ovde ne bi bila samo suvisna nego i POGRESNA
        # (izgleda kao kvar aplikacije, a nije). \w u Python3 regex-u
        # pokriva slova SVIH pisama (unicode), ne samo latinicu/cirilicu -
        # bezbedno hvata i strane/mesovite poruke.
        if not re.search(r"\w", message, re.UNICODE):
            return prefix + message, False

        # DVANAESTA GRESKA - vidi napomena uz _WAVE_EMOTE_OCR_FIX_RE iznad.
        # Normalizuje PRE zastite/prevoda, da "message" (koji se koristi i
        # u granama ispod kad prevod NIJE moguc/uspeo) svuda pokazuje
        # ispravno "o/", ne sirovo "0]"/"o]"/"0/".
        message = _fix_wave_emote_ocr_variants(message)

        # TRINAESTA GRESKA - vidi napomena uz _SURPRISED_EMOTE_OCR_FIX_RE
        # iznad. Isti princip/mesto kao DVANAESTA GRESKA korak iznad.
        message = _fix_surprised_emote_ocr_variants(message)

        # Vidi TRIDESETTRECA GRESKA (chat_processing.py) - isti princip/
        # mesto kao dva koraka iznad, sada za "o7" (pozdravni smajlic).
        message = _fix_farewell_emote_ocr_variants(message)

        protected, placeholders = _protect_brackets(message)
        protected = _protect_passthrough(protected, placeholders)

        if self.expand_abbreviations:
            protected = expand_gaming_abbreviations(protected)

        # CETRNAESTA GRESKA - vidi napomena uz _ALL_CAPS_WORD_RE iznad.
        protected = _lowercase_all_caps_words(protected)

        translated, last_error = _translate_with_retries(self._translator, protected)

        # PRIVREMENA DIJAGNOSTIKA (dodato posle korisnikovog izvestaja o
        # visestrukim sumnjivim prevodima - npr. "hiii" prikazano kao "ovo"
        # - gde dosadasnje dijagnostike NISU ispisale nista, jer prevod NI
        # nije bio prazan NI identican ulazu, samo OCIGLEDNO pogresan/
        # besmislen): dosadasnje dijagnostike (SEDMA/DESETA GRESKA iznad)
        # hvataju SAMO dva konkretna, vec dokazana obrasca (prazan odgovor,
        # skoro-identican odgovor) - ne i "Google je vratio NESTO, ali to
        # NIJE stvaran prevod ulaza" uopsteno. Ovaj ispis pokazuje SIROV
        # Google odgovor za BAS SVAKU poruku (pre restore/cirilica->latinica/
        # ostalih koraka ispod) - da bismo na sledecem testu mogli da
        # uporedimo TACNO sta je poslato i sta je Google vratio za
        # konkretne sumnjive slucajeve, umesto da nagadjamo mehanizam bez
        # podataka. Bezbedno privremeno (uklanja se kad nadje svrsi).
        if translated:
            print(
                f"    [DIJAGNOSTIKA sirov prevod] poslato={protected!r} "
                f"google_vratio={translated!r}"
            )

        if translated is None and last_error is not None:
            # CETRDESETOSMA/CETRDESETDEVETA GRESKA - vidi opsirna napomena
            # uz _failure_notice_phrase() i _FAILURE_NOTICE_CACHE iznad.
            # Ukratko: pokusava se PREVOD ove kratke fraze na
            # self.target_language (uz cuvanje po jeziku), sa engleskim kao
            # bezbednim fallback-om dok taj pokusaj ne uspe. "last_error"
            # namerno ostaje uvek na engleskom (tehnicki detalj).
            notice = _failure_notice_phrase(self.target_language)
            return (
                prefix + message
                + f"  [{notice}: {last_error}]",
                True,
            )

        if not translated:
            return prefix + message, False

        restored = _restore_brackets(translated, placeholders)

        if self.to_latin and self.target_language == "sr":
            restored = cyrillic_to_latin(restored)

        restored = sanitize_greek_lookalikes(restored)

        # DESETA GRESKA, KONACNO NADJENA (bezuslovna dijagnostika je
        # otkrila TACAN mehanizam) - "goffa love fridays" je poslato na
        # prevod, a Google je vratio 'гоффа лове фридаис'. Kljucni dokaz:
        # "love" (STVARNA engleska rec) NIJE prevedena u "љубав" - ostala
        # je fonetski prepisana kao "лове". To znaci da Google OVDE UOPSTE
        # NIJE PREVODIO - auto-detekcija izvornog jezika je (verovatno
        # zbog kratkog/iskrivljenog teksta) POGRESNO prepoznala izvor KAO
        # srpski (isti kao cilj) - "prevod" sr->sr je u stvari samo
        # FONETSKI PREPIS u cirilicno pismo, ne stvaran prevod.
        #
        # Nas cyrillic_to_latin() ovo vraca nazad u latinicu, ALI taj
        # povratak NIJE savrsen krug: srpski (ni cirilica ni latinica)
        # nema slovo "y" kao poseban glas - Google ga je pri prepisu u
        # cirilicu zapisao kao "и" (najblizi srpski glas), a "и" se moze
        # vratiti SAMO u "i", nikad nazad u originalno "y". Rezultat:
        # "fridays" -> "фридаис" -> "fridais" - jedno slovo promasi na
        # svakom prepisu ovog tipa, DOSLEDNO, ne slucajno.
        #
        # Ispravka: ovo NIJE (i ne moze biti) prevodilacka greska koju
        # ispravljamo prevodjenjem - Google ovde UOPSTE nije preveo tekst,
        # samo ga (nesavrseno) prepisao u drugo pismo. Kad je KONACAN
        # rezultat VRLO SLICAN (ali ne nuzno doslovno IDENTICAN - upravo
        # kao "fridays"/"fridais") originalnoj poruci, to je pouzdan znak
        # da se ovaj scenario desio - u tom slucaju vracamo ORIGINALNU,
        # cistu poruku umesto rezultata prepisa, koji bi samo uveo NOVU
        # gresku (kao "fridays" -> "fridais") u tekst koji je vec bio
        # ispravan. TRANSLITERATION_SIMILARITY_THRESHOLD koristi ISTI prag
        # (0.82) kao SIMILARITY_THRESHOLD u utils/chat_processing.py, radi
        # doslednosti sa ostatkom projekta.
        if restored != message and _looks_like_transliteration(restored, message):
            # DIJAGNOSTIKA (dodato posle korisnikovog pitanja "da li se
            # velika slova prevode ili ne?" - "Lipec - pffff... CHEATER!"
            # je ostalo neprevedeno/"prepisano"): citav translate_line tok
            # NIGDE ne proverava velika/mala slova - ni ovde ni ijednom
            # drugom granom (potvrdjeno citanjem citavog fajla). Najverovatniji
            # uzrok je OVAJ isti mehanizam (DESETA GRESKA iznad, nadjen za
            # "goffa love fridays"): kratka poruka koja sadrzi VEC poznatu
            # englesku rec (npr. "CHEATER", cesto pozajmljenica i u srpskom)
            # moze da se prevede SKORO NEPROMENJENA (razlika samo u
            # velicini slova/interpunkciji) - sto ratio provera racuna kao
            # "izgleda kao transliteracija", pa vraca ORIGINAL neprevedenog
            # - iako ovog puta MOZDA nije stvarna gresna transliteracija
            # nego legitimno skoro-isti prevod koji smo POGRESNO odbacili.
            # Pocetak korisnikovog izvestaja (sa sirovim Google odgovorom za
            # BAS tu poruku) je izostao, pa jos NEMAMO dokaz koji od ova dva
            # scenarija je stvaran uzrok - ovaj ispis to pokazuje na
            # sledecem stvarnom testu, PRE nego sto nagadjamo ispravku.
            print(
                f"    [DIJAGNOSTIKA transliteracija ODBACENO] "
                f"original={message!r} restored={restored!r} ratio="
                f"{difflib.SequenceMatcher(None, restored, message).ratio():.3f}"
            )
            return prefix + message, False

        return prefix + restored, False


# ---------------------------------------------------------------------------
# OutgoingTranslator - prevodi SLOBODAN tekst koji IGRAC SAM UPISUJE (za
# dugme "Translate & Copy" u gui/main_window.py), NE primljene chat redove.
#
# ZASTO OVO NE KORISTI ChatTranslator DIREKTNO: ChatTranslator je
# napravljen za PRIMLJENE redove chata, koji UVEK imaju
# "[vreme] [kanal] [ime]" zaglavlje ispred stvarne poruke (split_message,
# sanitize_metadata_homoglyphs, fix_channel_brackets - sve to postoji SAMO
# zbog tog zaglavlja). Tekst koji korisnik OVDE upisuje NEMA nikakvo
# zaglavlje - CEO uneti tekst JESTE poruka, od prvog do poslednjeg
# karaktera. Zato je OutgoingTranslator ODVOJENA, jednostavnija klasa -
# ali DELI sa ChatTranslator sve sto NIJE vezano za zaglavlje: zastitu
# zagrada (_protect_brackets/_restore_brackets - da eventualno pomenut
# "[Iron Sword]" ostane netaknut), razvijanje gejmerskih skracenica
# (expand_gaming_abbreviations), cirilica->latinica transliteraciju za
# srpski (cyrillic_to_latin), ciscenje grckih slova nalik latinici
# (sanitize_greek_lookalikes), i logiku ponovnih pokusaja
# (_translate_with_retries) - sve to je JEDNAKO korisno i ovde.
#
# IZVORNI jezik se UVEK automatski prepoznaje (GoogleTranslator(source="auto", ...),
# isto kao u ChatTranslator) - korisnik NE mora rucno da kaze na kom je
# jeziku pisao, samo bira NA KOJI jezik zeli prevod (target_language, MOZE
# biti bilo koji podrzan jezik, NE samo engleski - ovo je bila konkretna
# razlika u odnosu na drugi, uporedjeni alat, koji je izlaz uvek fiksirao
# na engleski, vidi razgovor/napomenu u gui/main_window.py gde se ovo
# koristi).
# ---------------------------------------------------------------------------
class OutgoingTranslator:
    """Prevodi tekst koji korisnik UPISUJE (ne primljen chat red) na
    IZABRANI ciljni jezik - izvorni jezik teksta se prepoznaje automatski.
    Vidi napomenu iznad klase za punu pricu/razliku u odnosu na
    ChatTranslator."""

    def __init__(self, target_language="en", to_latin=True, expand_abbreviations=True):
        self.target_language = target_language
        self.to_latin = to_latin
        self.expand_abbreviations = expand_abbreviations
        self._translator = GoogleTranslator(source="auto", target=target_language)

    def set_target_language(self, target_language):
        """Menja ciljni jezik - napravi NOVU GoogleTranslator instancu (isti
        princip kao MainWindow.start_translator() pravi nov ChatTranslator
        pri promeni jezika - deep-translator ne podrzava pouzdanu izmenu
        target-a POSLE konstrukcije). Bezbedno je pozvati i kad se jezik
        NIJE stvarno promenio (rano se vraca, ne pravi nepotrebnu novu
        instancu)."""
        if target_language == self.target_language:
            return
        self.target_language = target_language
        self._translator = GoogleTranslator(source="auto", target=target_language)

    def translate(self, text):
        """Vraca preveden tekst. Prazan ulaz (posle strip()) vraca prazan
        string. Ako prevod ne uspe ni posle MAX_TRANSLATE_ATTEMPTS
        pokusaja, vraca ORIGINALAN tekst sa napomenom o gresci na kraju -
        isto ponasanje kao ChatTranslator.translate_line, iz istog
        razloga (ne rusi program, korisnik vidi sta se desilo)."""
        text = text.strip()
        if not text:
            return ""

        protected, placeholders = _protect_brackets(text)
        protected = _protect_passthrough(protected, placeholders)

        if self.expand_abbreviations:
            protected = expand_gaming_abbreviations(protected)

        # CETRNAESTA GRESKA - vidi napomena uz _ALL_CAPS_WORD_RE
        # (translation/translator.py, iznad ChatTranslator) - ISTI razlog
        # vazi i ovde (korisnikov SLOBODNO upisan tekst moze isto biti SVA
        # VELIKA SLOVA, npr. za naglasak - ista Google zabuna bi ga inace
        # ostavila neprevedenog).
        protected = _lowercase_all_caps_words(protected)

        translated, last_error = _translate_with_retries(self._translator, protected)

        if translated is None and last_error is not None:
            # CETRDESETOSMA/CETRDESETDEVETA GRESKA - vidi opsirna napomena
            # uz identicnu ispravku u ChatTranslator.translate_line()
            # iznad, i uz _failure_notice_phrase() definiciju na vrhu
            # fajla.
            notice = _failure_notice_phrase(self.target_language)
            return text + f"  [{notice}: {last_error}]"

        if not translated:
            return text

        restored = _restore_brackets(translated, placeholders)

        if self.to_latin and self.target_language == "sr":
            restored = cyrillic_to_latin(restored)

        restored = sanitize_greek_lookalikes(restored)

        return restored
