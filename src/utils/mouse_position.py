import keyboard
import pyautogui


def wait_for_position(message):

    print(message)

    keyboard.wait("F8")

    x, y = pyautogui.position()

    print(f"Captured: {x}, {y}")

    return x, y