# Windows x64 依赖构建与替换

安装发布版不需要编译。插件包内的 `wheels/` 已包含一个为 Blender 5.3 的 CPython 3.13 构建的 Shapely 包。下面说明如何从本目录所附源码重新生成它，或替换所使用的 GEOS。

## 对应源码

| 源码包 | 上游 | SHA-256 |
| --- | --- | --- |
| `sources/geos-3.14.1.tar.bz2` | [OSGeo](https://download.osgeo.org/geos/geos-3.14.1.tar.bz2) | `3c20919cda9a505db07b5216baa980bacdaa0702da715b43f176fb07eff7e716` |
| `sources/shapely-2.2.0.tar.gz` | [PyPI](https://pypi.org/project/shapely/2.2.0/#files) | `e8865e553d874a1ec4a032057ea81fca9def37b188cd8fb550af3b3480b3f88c` |

两份压缩包保留上游原件。GEOS 内含 nlohmann/json 3.11.3 和 Ryu 的源码。各组件授权见 `licenses/` 与上游源码。构建脚本与 CMake 配置按 GPL-3.0-or-later 提供。编译器、Windows SDK、Python 和通用构建工具由构建环境提供。

## 从头构建

测试环境为 Windows x64、Visual Studio 的 x64 C++ 工具集 14.52、Windows SDK 10.0.26100、CPython 3.13.18 和 NumPy 2.3.4。MSVC 和 SDK 可用 Visual Studio Installer 的「使用 C++ 的桌面开发」组件安装。以下命令用于 **x64 Native Tools Command Prompt**，在本文件所在的 `third_party` 目录执行。选一个全新的、位于插件目录外的工作目录。首次安装编译工具的 Python 包需要联网，也可以使用事先下载好的本地包。

```bat
set "WORK=%TEMP%\cardboard-tools-191"
py -3.13 -m venv "%WORK%\env"
call "%WORK%\env\Scripts\activate.bat"
python -m pip install --only-binary :all: -r build-requirements.txt
python rebuild.py "%WORK%\build" --jobs 6
```

输出为 `%WORK%\build\shapely-2.2.0+cardboard.1-cp313-cp313-win_amd64.whl`。保留原包备份后，将新文件复制到插件的 `wheels` 目录，再用 Blender 的扩展构建命令打包。更换文件名时同步修改 `blender_manifest.toml`。编译器和构建时间可改变文件的哈希值。

## 构建处理

1. `rebuild.py` 校验压缩包并在工作目录内解压，用 CMake 和 Ninja 编译 GEOS 的两个共享库。上游 GEOS 源文件保持原样。`geos-msvc.cmake` 仅对 `KdTree.cpp` 关闭优化，以避免本次测试中 MSVC 19.52 的优化构建在空树查询处崩溃。
2. 脚本在工作副本里给 Shapely 加上本地构建标识 `+cardboard.1`，并在 Meson 配置中选用已有的 NumPy 头文件回退查找逻辑，以兼容含空格的路径。这些改动均可在脚本中逐行查看。
3. Meson 与 Cython 生成 CPython 扩展。delvewheel 为 GEOS 动态库文件名增加散列后缀、更新导入名并插入加载代码。脚本仅允许打包两个 GEOS DLL，排除微软运行库 DLL，并加入授权文件、重建 wheel 的 RECORD 清单。微软运行库由 Blender 或操作系统环境提供。

## 替换 GEOS

可自行修改 `%WORK%\build\geos-3.14.1` 内的源码。继续在相同的编译环境中执行以下命令，重新编译两个库并重新链接 Shapely。也可将其他兼容构建的头文件、CMake 配置、导入库与 DLL 一起安装到同一 `prefix` 后执行最后一步。替换的库需要兼容 GEOS C API 和目标架构。

```bat
cmake --build "%WORK%\build\obj" --parallel 6
cmake --install "%WORK%\build\obj"
python rebuild.py "%WORK%\build" --reuse-geos
```

`--reuse-geos` 保留工作目录内的 GEOS 修改，重新从原始压缩包提取 Shapely。请另行保存自行修改的 Shapely 文件。用替换后的 wheel 重新构建并在独立的 Blender 用户配置中测试，避免从已加载的共享 Python 环境中误用旧版本。若重新分发修改后的版本，请保留授权文件、标明改动，附上与实际二进制对应的修改后源码及构建资料。
