# 小麦桌宠

一只叫「小麦」的奶牛猫像素桌宠，趴在你的屏幕角落陪你敲键盘。

![小麦](docs/preview.png)

## 下载

到 [Releases](../../releases/latest) 下载 `XiaomaiPet.exe`（页面上显示为「小麦桌宠.exe」），双击即可运行，不需要安装 Python。支持 Windows 10 / 11。

> 第一次打开如果弹出「Windows 已保护你的电脑」，点「更多信息」→「仍要运行」。
> 程序没有数字签名，又会读取键盘状态来让小麦跟着敲键，所以会被提醒。
> 程序只统计敲键次数，不记录敲了什么内容，也不联网。

## 玩法

- 你敲键盘，小麦会用爪子敲对应的键；动鼠标、点鼠标，小鼠标垫上同步显示轨迹和点击
- 左键按住拖动位置；单击头摸摸它（冒爱心）；戳肚子它会跳起来；双击跳一跳
- 眼睛会跟着鼠标看；很久不动会打哈欠、睡觉；时不时喵喵叫两声
- 右键菜单：今日敲键统计、大小、透明度、叫声频率、音量、声音开关、按键文字、鼠标轨迹、总在最前、开机自启、退出

exe 版的设置和叫声文件保存在 `%APPDATA%\CowCatPet`。

## 从源码运行

需要 Windows + Python 3.8+ 和 Pillow：

```powershell
pip install pillow
pythonw cowcat.pyw
```

## 自己打包 exe

```powershell
pip install pillow pyinstaller
python build.py
```

产物在 `dist/小麦桌宠.exe`。

## 实现

- 画面在 120×110 的像素画布上绘制，按整数倍最近邻放大，用 Win32 `UpdateLayeredWindow` 逐像素透明显示
- 用 `GetAsyncKeyState` / `GetCursorPos` 轮询全局键鼠状态（不装钩子，不需要额外依赖）
- 喵叫声由程序合成（`sounds/` 首次运行时生成）

## 致谢

界面文字使用 [Fusion Pixel Font（缝合像素字体）](https://github.com/TakWolf/fusion-pixel-font)，SIL Open Font License 1.1，授权文件见 `assets/licenses/`。
