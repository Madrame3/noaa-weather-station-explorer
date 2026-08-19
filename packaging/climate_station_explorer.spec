# -*- mode: python ; coding: utf-8 -*-
import os

project_root = os.path.abspath(os.path.join(SPECPATH, ".."))

analysis = Analysis(
    [os.path.join(SPECPATH, "climate_station_explorer_launcher.py")],
    pathex=[project_root],
    binaries=[],
    datas=[
        (os.path.join(project_root, "climate_app", "static"), "climate_app/static"),
        (os.path.join(project_root, "data", "cache", "noaa", "ghcnd-countries.txt"), "climate_app/seed_data"),
        (os.path.join(project_root, "data", "cache", "noaa", "ghcnd-stations.txt"), "climate_app/seed_data"),
        (os.path.join(project_root, "data", "cache", "noaa", "ghcnd-inventory.txt"), "climate_app/seed_data"),
        (os.path.join(project_root, "data", "cache", "noaa", "isd", "isd-history.txt"), "climate_app/seed_data"),
        (os.path.join(project_root, "data", "cache", "noaa", "isd", "isd-lite-format.txt"), "climate_app/seed_data"),
        (os.path.join(project_root, "docs", "UTC日汇总计算说明.md"), "docs"),
        (os.path.join(project_root, "docs", "Walter-Lieth缺测筛选算法说明.md"), "docs"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="ClimateStationExplorer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
