# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


project_root = Path(SPECPATH)
version_file = str(project_root / "build" / "windows_version_info.txt")
common = dict(
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        (str(project_root / "config.json"), "."),
        (str(project_root / "LICENSE"), "."),
        (str(project_root / "THIRD_PARTY_NOTICES.md"), "."),
        (str(project_root / "SECURITY.md"), "."),
        (str(project_root / "SMARTSCREEN.md"), "."),
        (str(project_root / "ACCEPTANCE.md"), "."),
        (str(project_root / "licenses"), "licenses"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

gui_analysis = Analysis([str(project_root / "autologinuestc_gui.py")], **common)
cli_analysis = Analysis([str(project_root / "autologinuestc_cli.py")], **common)

gui_pyz = PYZ(gui_analysis.pure)
cli_pyz = PYZ(cli_analysis.pure)

gui_exe = EXE(
    gui_pyz,
    gui_analysis.scripts,
    [],
    exclude_binaries=True,
    name="AutoLoginUESTC",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
    codesign_identity=None,
    entitlements_file=None,
    icon="NONE",
    version=version_file,
    uac_admin=True,
)

cli_exe = EXE(
    cli_pyz,
    cli_analysis.scripts,
    [],
    exclude_binaries=True,
    name="AutoLoginUESTC-CLI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
    codesign_identity=None,
    entitlements_file=None,
    icon="NONE",
    version=version_file,
    uac_admin=False,
)

wifi_analysis = Analysis([str(project_root / "autologinuestc_wifi.py")], **common)
wifi_exe = EXE(
    PYZ(wifi_analysis.pure),
    wifi_analysis.scripts,
    [],
    exclude_binaries=True,
    name="AutoLoginUESTC-WiFi",
    console=False,
    upx=False,
    target_arch="x86_64",
    version=version_file,
    uac_admin=False,
)

bundle = COLLECT(
    gui_exe,
    cli_exe,
    wifi_exe,
    wifi_analysis.binaries,
    wifi_analysis.datas,
    gui_analysis.binaries,
    gui_analysis.datas,
    cli_analysis.binaries,
    cli_analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AutoLoginUESTC",
)
