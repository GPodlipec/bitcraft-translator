from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QDialog


class AreaSelector(QDialog):
    """
    Prozor preko SVIH povezanih ekrana (ne samo primarnog) koji zatamni
    pozadinu i omogucava korisniku da prevlacenjem misa oznaci pravougaonu
    oblast (npr. chat u igri) - zamena za raniji nacin sa dva pritiska na F8.

    Podrzava vise monitora (npr. igra na drugom ekranu od onog na kom je
    aplikacija) - prozor pokriva ceo "virtuelni" desktop koji obuhvata sve
    ekrane, pa selekcija radi bez obzira na kom je monitoru BitCraft.

    Upotreba:
        selector = AreaSelector()
        if selector.exec() == QDialog.Accepted:
            rect = selector.selected_rect  # QRect, globalne koordinate ekrana
    """

    def __init__(self):
        super().__init__()

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        # Providna pozadina prozora - bez ovoga, "isecanje rupe" u zatamnjenju
        # (CompositionMode_Clear nize u paintEvent-u) ne bi moglo da pokaze
        # stvarni ekran ispod, samo crnu/belu povrsinu.
        self.setAttribute(Qt.WA_TranslucentBackground)

        # Obuhvati SVE ekrane, ne samo primarni - spoji njihove geometrije u
        # jedan veliki pravougaonik ("virtuelni desktop").
        virtual_rect = QRect()
        for screen in QGuiApplication.screens():
            virtual_rect = virtual_rect.united(screen.geometry())

        # Widget koordinate su UVEK relativne u odnosu na gornji levi ugao
        # prozora (0, 0), a taj ugao ovde moze biti na negativnoj ekranskoj
        # poziciji (npr. ako je drugi monitor postavljen levo ili iznad
        # primarnog). Pamtimo pocetnu tacku da bismo kasnije mogli tacno da
        # prevedemo lokalne koordinate misa u prave, globalne koordinate
        # ekrana (potrebne za pyautogui.screenshot).
        self.virtual_origin = virtual_rect.topLeft()
        self.setGeometry(virtual_rect)

        self.setCursor(Qt.CrossCursor)

        self.start_point = None
        self.current_point = None
        self.selected_rect = None

    def paintEvent(self, event):
        painter = QPainter(self)

        # Zatamnjena pozadina preko celog ekrana.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 120))

        painter.setPen(QColor(255, 255, 255))
        painter.drawText(
            20, 30,
            "Prevuci misem preko oblasti koju zelis da oznacis. ESC za otkazivanje.",
        )

        if self.start_point and self.current_point:
            selection = QRect(self.start_point, self.current_point).normalized()

            # "Isecanje rupe" u zatamnjenju unutar izabrane oblasti, da se
            # kroz nju vidi stvarni ekran (efekat kao kod alata za snimanje
            # ekrana).
            painter.setCompositionMode(QPainter.CompositionMode_Clear)
            painter.fillRect(selection, Qt.transparent)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)

            pen = QPen(QColor(0, 200, 255), 2)
            painter.setPen(pen)
            painter.drawRect(selection)

    def mousePressEvent(self, event):
        self.start_point = event.position().toPoint()
        self.current_point = self.start_point
        self.update()

    def mouseMoveEvent(self, event):
        if self.start_point is not None:
            self.current_point = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start_point is not None:
            self.current_point = event.position().toPoint()
            local_rect = QRect(self.start_point, self.current_point).normalized()

            # Prevodimo iz lokalnih (widget) koordinata u GLOBALNE (ekranske)
            # koordinate - vidi objasnjenje u __init__.
            global_top_left = local_rect.topLeft() + self.virtual_origin
            self.selected_rect = QRect(global_top_left, local_rect.size())

            self.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
