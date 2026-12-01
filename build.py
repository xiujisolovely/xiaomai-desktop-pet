# -*- coding: utf-8 -*-
"""
打包脚本：生成像素猫头图标，并用 PyInstaller 打成单个 exe。
用法：  python build.py
产物：  dist/小麦桌宠.exe   （拷给别人，双击即可运行，不需要装 Python）
"""
import importlib.util
import os
import shutil
import subprocess
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")
DIST = os.path.join(HERE, "dist")
FINAL_NAME = "小麦桌宠.exe"


def load_pet_module():
    spec = importlib.util.spec_from_file_location("cowcat", os.path.join(HERE, "cowcat.pyw"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_icon(path):
    m = load_pet_module()
    art = m.Art()
    img = art.body[0].copy()
    for i, (ex, ey) in enumerate(m.EYES):
        m.CowCat.draw_eye(None, img, ex, ey, "open", 0, 0, i)
    px = img.load()
    for x, y in ((57, 58), (58, 59), (59, 59), (60, 58), (61, 59), (62, 59), (63, 58)):
        px[x, y] = m.rgba("line")
    head = img.crop((28, 22, 92, 86))                    # 64x64：耳朵到胸口
    icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    icon.alpha_composite(head)
    big = icon.resize((256, 256), Image.NEAREST)
    big.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(os.path.join(BUILD, "icon_preview.png"))


def main():
    os.makedirs(BUILD, exist_ok=True)
    ico = os.path.join(BUILD, "icon.ico")
    make_icon(ico)
    assets = os.path.join(HERE, "assets")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
           "--name", "CowCatPet", "--icon", ico,
           "--add-data", assets + os.pathsep + "assets",
           "--distpath", DIST, "--workpath", os.path.join(BUILD, "work"), "--specpath", BUILD,
           "--exclude-module", "numpy", "--exclude-module", "PIL.ImageQt", "--exclude-module", "PIL.ImageTk",
           os.path.join(HERE, "cowcat.pyw")]
    print(" ".join(cmd))
    subprocess.check_call(cmd)
    src = os.path.join(DIST, "CowCatPet.exe")
    dst = os.path.join(DIST, FINAL_NAME)
    if os.path.exists(dst):
        os.remove(dst)
    shutil.move(src, dst)
    print("\n完成：", dst, "(%.1f MB)" % (os.path.getsize(dst) / 1024 / 1024))


if __name__ == "__main__":
    main()
