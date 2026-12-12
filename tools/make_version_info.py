"""从 launcher.__version__ 生成 PyInstaller 的版本资源文件。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from launcher import __version__  # noqa: E402

parts = (__version__.split(".") + ["0", "0", "0", "0"])[:4]
quad = ", ".join(str(int(p)) if p.isdigit() else "0" for p in parts)
out = Path(__file__).resolve().parent.parent / ".version_info.txt"
out.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({quad}), prodvers=({quad}), mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Hjialiang'),
      StringStruct('FileDescription', 'Basalt Launcher'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'BasaltLauncher'),
      StringStruct('LegalCopyright', 'Apache-2.0'),
      StringStruct('OriginalFilename', 'BasaltLauncher.exe'),
      StringStruct('ProductName', 'Basalt Launcher'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
print(out)
