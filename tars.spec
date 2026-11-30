# PyInstaller build for TARS. Build with:  python -m PyInstaller tars.spec --noconfirm
# Produces dist/TARS/TARS.exe (one-dir: fastest startup, easy to inspect).
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

datas = [("assets", "assets"), ("skills", "skills")]
binaries = []
hiddenimports = ["win32gui", "win32con", "win32clipboard", "comtypes.client", "pycaw.pycaw",
                 "icalendar", "dateutil.rrule", "dateutil.tz", "PIL.ImageGrab"]

# Offline speech (Vosk DLLs, faster-whisper VAD assets), the Kokoro voice (onnxruntime,
# espeak-ng data, phonemizer) and web search (ddgs with its native HTTP client) ship package data.
for package in ("vosk", "faster_whisper", "ctranslate2", "tokenizers", "huggingface_hub", "OpenGL",
                "kokoro_onnx", "onnxruntime", "espeakng_loader", "phonemizer", "ddgs", "primp", "lxml"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("speech_recognition")  # flac converter for the Google fallback
binaries += collect_dynamic_libs("sounddevice")
hiddenimports += collect_submodules("tars")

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
    name="TARS",
    icon="assets/tars.ico",
    console=False,       # a desktop app; logs go to ~/.tars/logs/tars.log
    disable_windowed_traceback=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TARS")
