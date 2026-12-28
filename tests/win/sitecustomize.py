# Preview tests on the English cloud Windows: the system language is Russian for the tests, and every process of
# fraza137_test (it starts itself at other screen scales) has its own data folder, as XDG_* give it on Linux
import locale, os, sys, tempfile
locale.windows_locale[0x0409] = "ru_RU"
if any("137_test" in a for a in getattr(sys, "orig_argv", [])):
    for name in ("LOCALAPPDATA", "APPDATA"):
        os.environ[name] = tempfile.mkdtemp(prefix="clipsd-win-")
