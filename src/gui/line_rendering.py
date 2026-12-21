"""Deljena HTML logika za prikaz JEDNOG prevedenog reda - koriste je i
OverlayWindow (gui/overlay_window.py) i TranslationWindow (gui/
translation_window.py, i za "Separate window" prikaz i za post-STOP
"Session History" pregled), da izgled bude DOSLEDAN na sva tri mesta (isti
font/boja/formatiranje) - JEDAN izvor istine, isti princip kao DEVETNAESTA
GRESKA u utils/chat_processing.py (OCR-ispravke premestene na JEDNO mesto
da se dve kopije ne bi vremenom razisle jedna od druge).

PEDESETPRVA GRESKA (korisnikov zahtev) - oznaka izvornog jezika
("[English]") na kraju svakog prevedenog reda: UVEK manjim fontom (u
odnosu na trenutno izabranu "Translation font size" vrednost) I UVEK
boldovana, BEZ OBZIRA na "Bold text" opciju za Overlay (koja se postavlja
NA NIVOU CELOG dokumenta u OverlayWindow, vidi tamo) - boldovanje ovde se
postavlja EKSPLICITNO, po-redu, kroz inline HTML style, sto ima prednost
nad podrazumevanim fontom dokumenta."""

import html

# Za koliko poena je oznaka jezika MANJA od trenutne "Translation font
# size" vrednosti - i donji prag (da ostane citljiva i na najmanjoj
# ponudjenoj velicini, "Small").
_LABEL_FONT_SIZE_REDUCTION_PT = 3
_MIN_LABEL_FONT_SIZE_PT = 7


def render_translated_line_html(hex_color, text, source_language=None, base_font_size=13):
    """Vraca HTML fragment za JEDAN red prevoda - glavni tekst u boji
    kanala (hex_color, ista boja kojom je originalni red procitan sa
    ekrana), plus - SAMO kad je source_language dat (vidi translation/
    translator.py::_source_language_label za tacne uslove kada se to
    desava) - oznaku izvornog jezika ("[English]") na kraju, manjim i UVEK
    boldovanim fontom u odnosu na base_font_size.

    html.escape na OBA dela sprecava da chat tekst (koji moze da sadrzi
    "<", ">", "&") ili ime jezika slucajno pokvari HTML formatiranje."""
    safe_text = html.escape(text)
    html_line = f'<span style="color:#{hex_color};">{safe_text}</span>'

    if source_language:
        label_font_size = max(_MIN_LABEL_FONT_SIZE_PT, base_font_size - _LABEL_FONT_SIZE_REDUCTION_PT)
        safe_label = html.escape(f"[{source_language}]")
        html_line += (
            f' <span style="color:#{hex_color}; font-size:{label_font_size}pt; '
            f'font-weight:bold;">{safe_label}</span>'
        )

    return html_line
