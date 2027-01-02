# -*- mode: python ; coding: utf-8 -*-
"""
AnisGuard Desktop — PyInstaller build spec
Produces a single-file executable with the UI bundled inside.
Works on Linux (build machine) and Windows (target).
"""

import os
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

block_cipher = None

# Bundle the entire ui/ directory plus the deploy/remove scripts server.py
# needs to shell out to at runtime (server.py is now imported directly by
# launcher.py and run in-process, so whatever it can find via its own
# frozen-aware path resolution must actually be bundled here too).
ui_datas = [
    ('ui', 'ui'),
    ('desktop_diagnostics.py', '.'),
    ('scripts/linux/Deploy-Shield.sh', '.'),
    ('scripts/windows/Deploy-Shield.ps1', '.'),
    ('scripts/linux/Remove-Shield.sh', '.'),
    ('scripts/windows/Remove-Shield.ps1', '.'),
    ('scripts/linux/Enable-AutoShield.sh', '.'),
    ('scripts/windows/Enable-AutoShield.ps1', '.'),
    ('scripts/linux/Create-Desktop-Shortcuts.sh', '.'),
    ('scripts/windows/Create-Desktop-Shortcuts.ps1', '.'),
]

a = Analysis(
    ['launcher.py'],
    pathex=['.'],
    binaries=[],
    datas=ui_datas,
    hiddenimports=[
        'server',
        'webview',
        'webview.platforms.gtk',
        'webview.platforms.winforms',
        'webview.platforms.edgechromium',
        'webview.platforms.cocoa',
        'webview.js',
        'webview.event',
        'proxy_tools',
        'bottle',
        'threading',
        'socket',
        'subprocess',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'email', 'html', 'http', 'xml'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='AnisGuard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # No console window — pure GUI app
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,              # TODO: add icon.ico for Windows
)
