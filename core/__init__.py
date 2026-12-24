import sys

# Every entry point imports this file first. Keep it readable for older Pythons.
if sys.version_info < (3, 11):
    sys.exit("Twoshelf needs Python 3.11 or newer. This is Python %d.%d (%s)."
             % (sys.version_info[0], sys.version_info[1], sys.executable))

__version__ = "0.1.0"
