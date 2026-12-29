from . import null_classes

__getattr__ = null_classes(globals())
