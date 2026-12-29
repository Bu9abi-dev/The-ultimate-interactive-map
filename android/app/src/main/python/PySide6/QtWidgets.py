from . import QObject, null_classes


class QWidget(QObject):
    def _no(self, *args, **kwargs):
        return None

    resize = move = show = hide = close = update = raise_ = closeEvent = _no  # Qt's methods without a capital letter


class QMainWindow(QWidget):
    pass


class QFileDialog:
    """Android's pickers work the other way round: the person picks first, then droid.py puts the answer in reply and
    runs the PC's code, which asks here."""
    reply = ""  # a path, or a list of them

    @staticmethod
    def getOpenFileName(*args, **kwargs):
        return QFileDialog.reply, ""

    getSaveFileName = getOpenFileName

    @staticmethod
    def getOpenFileNames(*args, **kwargs):
        return QFileDialog.reply, ""

    @staticmethod
    def getExistingDirectory(*args, **kwargs):
        return QFileDialog.reply


class QInputDialog:
    reply = ""

    @staticmethod
    def getText(*args, **kwargs):
        return QInputDialog.reply, bool(QInputDialog.reply)


__getattr__ = null_classes(globals())  # QApplication, QLabel, QVBoxLayout...
