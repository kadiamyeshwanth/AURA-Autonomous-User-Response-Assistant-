# PyInstaller build for AURA. Build with:  python -m PyInstaller aura.spec --noconfirm
# Produces dist/AURA/AURA.exe (one-dir: fastest startup, easy to inspect).
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

datas = [("assets", "assets"), ("skills", "skills")]
binaries = []
hiddenimports = ["win32gui", "win32con", "win32clipboard", "comtypes.client", "pycaw.pycaw",
                 "icalendar", "dateutil.rrule", "dateutil.tz", "PIL.ImageGrab"]

# Offline speech: Vosk ships its DLLs and faster-whisper its VAD assets as package data.
for package in ("vosk", "faster_whisper", "ctranslate2", "tokenizers", "huggingface_hub", "live2d", "OpenGL"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("speech_recognition")  # flac converter for the Google fallback
binaries += collect_dynamic_libs("sounddevice")
hiddenimports += collect_submodules("aura")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "torch", "IPython", "PyQt5", "PyQt6"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AURA",
    icon="assets/aura.ico",
    console=False,       # a desktop app; logs go to ~/.aura/logs/aura.log
    disable_windowed_traceback=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="AURA")
