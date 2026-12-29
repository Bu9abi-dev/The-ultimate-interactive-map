from . import NULL, null_classes


class QDesktopServices:
    open = print  # what opens a link in the browser; droid.py sets Android's

    @staticmethod
    def openUrl(url):
        QDesktopServices.open(url.toString())


class _Clipboard:
    read = staticmethod(lambda: "")  # likewise

    def text(self) -> str:
        return _Clipboard.read() or ""


class QGuiApplication:
    Clipboard = _Clipboard
    clipboard = staticmethod(_Clipboard)
    primaryScreen = styleHints = applicationState = staticmethod(lambda: NULL)
    screens = staticmethod(lambda: [])


__getattr__ = null_classes(globals())  # QColor, QPainter, QPixmap...
