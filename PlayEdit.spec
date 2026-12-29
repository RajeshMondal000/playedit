# Build with: python build.py
from pathlib import Path

icon = "assets/icon.ico" if Path("assets/icon.ico").is_file() else None
# Explorer's "Open with" shows the description stored in the exe; without one it shows "PlayEdit.exe".
about = {}
exec(Path("desktop_app/__init__.py").read_text(encoding="utf-8"), about)
version = about["__version__"]
numbers = tuple((list(map(int, version.split("."))) + [0, 0, 0, 0])[:4])
fields = {"CompanyName": "Rajesh Mondal", "FileDescription": "PlayEdit", "FileVersion": version,
          "InternalName": "PlayEdit", "OriginalFilename": "PlayEdit.exe", "ProductName": "PlayEdit",
          "ProductVersion": version}
strings = ", ".join(f"StringStruct({key!r}, {value!r})" for key, value in fields.items())
Path("build").mkdir(exist_ok=True)
Path("build/version_info.txt").write_text(
    f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}), kids=["
    f"StringFileInfo([StringTable('040904B0', [{strings}])]), "
    "VarFileInfo([VarStruct('Translation', [1033, 1200])])])", encoding="utf-8")

a = Analysis(["start_desktop.py"], datas=[("resources", "resources"), ("assets", "assets")], hiddenimports=["mpv"],
             excludes=["flask", "tkinter", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="PlayEdit",
          console=False, upx=False, icon=icon, version="build/version_info.txt")
coll = COLLECT(exe, a.binaries, a.datas, name="PlayEdit", upx=False)
