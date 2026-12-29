from . import (QCoreApplication, QLocale, QObject, QSettings, QStandardPaths, QThread, QTimer, QUrl, Signal, Slot,  # noqa: F401
               null_classes, qVersion)

__getattr__ = null_classes(globals())  # Qt, QEvent, QPointF, QRectF, QSize...
