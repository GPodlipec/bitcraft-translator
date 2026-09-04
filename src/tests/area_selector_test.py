import os
import sys

from PIL import ImageGrab
from PySide6.QtWidgets import QApplication, QDialog

# Isti razlog kao u ocr_test.py - "src" folder mora biti prvi u sys.path da
# bi import-i unutar projekta (npr. "gui...") radili bez obzira odakle se
# skripta pokrene.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gui.area_selector import AreaSelector


def main():
    app = QApplication(sys.argv)

    print("Zatamnice se ekran. Otvori BitCraft, pa prevuci misem preko chat oblasti.")
    print("(ESC za otkazivanje.)")

    selector = AreaSelector()
    result = selector.exec()

    if result != QDialog.Accepted or selector.selected_rect is None:
        print("Selekcija otkazana.")
        return

    rect = selector.selected_rect

    if rect.width() < 5 or rect.height() < 5:
        print("Oblast je premala - pokusaj ponovo i povuci veci pravougaonik.")
        return

    print(f"Izabrana oblast: x={rect.x()}, y={rect.y()}, width={rect.width()}, height={rect.height()}")

    # all_screens=True - vidi objasnjenje u ocr_test.py: pyautogui.screenshot()
    # bi na Windowsu vratio crnu sliku za oblasti van primarnog monitora.
    bbox = (rect.x(), rect.y(), rect.x() + rect.width(), rect.y() + rect.height())
    screenshot = ImageGrab.grab(bbox=bbox, all_screens=True)
    screenshot.save("chat_test.png")

    print("Screenshot sacuvan kao chat_test.png - otvori ga i proveri da li je to tacno chat oblast.")


if __name__ == "__main__":
    main()
