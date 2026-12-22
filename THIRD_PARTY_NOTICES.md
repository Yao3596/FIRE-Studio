# FIRE Studio 第三方组件与许可

本页列出 Windows x64 发行包使用的运行库、打包工具及其来源。各组件的版权和许可见随附的 [third_party_licenses](third_party_licenses) 文件夹。本页不指定 FIRE Studio 自身的许可证。FIRE Studio 由社区独立开发，与狼蛛及下列组件的作者无隶属关系。

## Qt 和 Qt for Python

Copyright (C) The Qt Company Ltd. and other contributors.

本程序通过 PySide6 使用 Qt，随 Windows 版本提供动态库与插件。Qt、PySide6 和 Shiboken6 的开放源代码发行版在此采用 [GNU LGPL 第 3 版](third_party_licenses/LGPL-3.0-only.txt)，一并附上其引用的 [GNU GPL 第 3 版](third_party_licenses/GPL-3.0-only.txt)。可按下文步骤替换兼容库、重新打包并调试修改过的库。

| 组件 | 对应版本的上游源码 | 内含组件的署名和许可 |
| --- | --- | --- |
| PySide6 Essentials、Shiboken6 6.8.3 | [pyside-setup 6.8.3](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz) | [Qt for Python](third_party_licenses/pyside-setup-6.8.3.txt) |
| Qt Core、Gui、Widgets、Network 和平台插件 | [qtbase 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz) | [Qt Base](third_party_licenses/qtbase-6.8.3.txt) · [Unicode](third_party_licenses/Unicode-3.0.txt) |
| Qt SVG | [qtsvg 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz) | [Qt SVG](third_party_licenses/qtsvg-6.8.3.txt) |
| Qt 图片格式插件 | [qtimageformats 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtimageformats-everywhere-src-6.8.3.tar.xz) | [Qt Image Formats](third_party_licenses/qtimageformats-6.8.3.txt) |

这四份组件清单附有上游源码压缩包的 SHA-256。署名由对应源码中的 `qt_attribution.json` 和随附许可整理，包含部分可选组件。Windows 软件渲染库 `opengl32sw.dll` 中的版本标识对应 [Mesa 11.2.2](https://archive.mesa3d.org/older-versions/11.x/11.2.2/mesa-11.2.2.tar.xz) 和 [LLVM 3.6.2](https://github.com/llvm/llvm-project/tree/llvmorg-3.6.2/llvm)。参见 [Mesa](third_party_licenses/Mesa-11.2.2.txt)、[LLVM](third_party_licenses/LLVM-3.6.2.txt) 和 [OpenBSD regex](third_party_licenses/LLVM-regex-3.6.2.txt) 的许可。

## Python 和图像处理

| 组件 | 用途与来源 | 许可文件 |
| --- | --- | --- |
| CPython 3.11.9 | [解释器和标准库](https://www.python.org/ftp/python/3.11.9/Python-3.11.9.tar.xz) | [Windows 发行版许可](third_party_licenses/Python-3.11.9.txt)，含 PSF、bzip2、libffi 及 Microsoft 运行库说明 |
| Pillow 11.3.0 | [图像与 GIF 编解码](https://github.com/python-pillow/Pillow/tree/11.3.0) | [MIT-CMU 及 Windows wheel 附带的图像库许可](third_party_licenses/Pillow-11.3.0.txt) |
| PyInstaller 6.13.0 | [打包工具、引导程序及运行时钩子](https://github.com/pyinstaller/pyinstaller/tree/v6.13.0) | [GPL、引导程序例外及 Apache 2.0](third_party_licenses/PyInstaller-6.13.0.txt) |

CPython 的 [Windows 构建配置](https://github.com/python/cpython/blob/v3.11.9/PCbuild/python.props) 列出其原生依赖。附上 [OpenSSL 3.0.13](third_party_licenses/OpenSSL-3.0.13.txt)、[Expat 2.6.0](third_party_licenses/Expat-2.6.0.txt)、[zlib 1.3.1](third_party_licenses/zlib-1.3.1.txt) 及 [XZ Utils 5.2.5 中的 liblzma](third_party_licenses/XZ-5.2.5.txt) 相关说明。SQLite 3.45.1 的来源及声明见 [SQLite 项目](https://sqlite.org/copyright.html)。微软运行库的版权归 Microsoft Corporation 所有。

This software is based in part on the work of the Independent JPEG Group.

Portions of this software are copyright © 2024 The FreeType Project (www.freetype.org). All rights reserved.

## 替换库和重新打包

从与程序版本一致的 GitHub Release 取得项目源码，在源码根目录用 PowerShell 运行以下命令。需要 Windows x64 和 Python 3.11。先创建独立环境并装入基线版本。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
```

要试用修改后的 Qt 或绑定，可按上游源码内的构建说明生成兼容的 PySide6 Essentials 和 Shiboken6 wheel，再用 `pip install --force-reinstall --no-deps` 同时安装这两个本地 wheel。也可在程序关闭时将虚拟环境中 `.venv\Lib\site-packages\PySide6` 内的 Qt DLL 和对应插件替换为兼容构建。保持架构、接口版本和插件目录一致。重新运行安装基线版本的步骤可能还原这些替换。

通过下面的命令离线检查界面，或用修改后的依赖重新生成单文件程序。打包脚本使用同一虚拟环境，产物位于 `dist`。

```powershell
.\.venv\Scripts\python.exe -B studio.pyw --check-ui
.\build-studio.ps1
```

打包所需的 PDF 和 GIF 随项目源码提供。制作发布压缩包时，将可执行文件、本说明和完整的 `third_party_licenses` 文件夹放在同一级目录。若调整依赖版本，请一并更新版本号、来源和许可文本。
