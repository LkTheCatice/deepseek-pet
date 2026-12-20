# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs  # noqa: E402

# 本地 OCR（可选依赖）：把 rapidocr 的模型和 onnxruntime 的 dll 一起收进来。
try:
    rapidocr_datas = collect_data_files("rapidocr_onnxruntime", include_py_files=False)
except Exception:
    rapidocr_datas = []
try:
    onnx_binaries = collect_dynamic_libs("onnxruntime")
except Exception:
    onnx_binaries = []

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=onnx_binaries,
    datas=[
        ("assets", "assets"),
        ("dsh-bridge", "dsh-bridge"),
        ("vendor/dsh-video-storyboard", "vendor/dsh-video-storyboard"),
        ("deepseek_pet/bili_login_worker.py", "deepseek_pet"),
    ] + rapidocr_datas,
    hiddenimports=[
        "PIL._tkinter_finder",
        "deepseek_pet.persona",
        "deepseek_pet.persona_ui",
        "deepseek_pet.memory",
        "deepseek_pet.character_pack",
        "deepseek_pet.asr_install",
        "deepseek_pet.bili_guard",
        "deepseek_pet.bili_login",
        "deepseek_pet.bili_spend",
        "deepseek_pet.bili_ui",
        "deepseek_pet.bili_runner",
        "deepseek_pet.video_ui",
        "deepseek_pet.video_profiles",
        "deepseek_pet.cache_paths",
        "deepseek_pet.accounts",
        "deepseek_pet.settings_center",
        "deepseek_pet.qq_ws",
        "deepseek_pet.qq_agent",
        "deepseek_pet.qq_media",
        "deepseek_pet.qq_vision",
        "rapidocr_onnxruntime",
        "onnxruntime",
        "deepseek_pet.napcat_setup",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tests", "pandas", "scipy", "matplotlib", "tkinter.test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DeepSeekPet",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/app.ico",
    version="version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DeepSeekPet",
)
