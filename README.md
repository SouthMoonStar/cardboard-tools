# Cardboard Tools · 瓦楞纸板工具

用 Blender 做纸板模型。画出切口，印上图案，沿折痕把纸板折起，再把几块纸板拼成角色或道具。每块板都有两层面纸和真实的瓦楞芯。

**[下载 v1.13.1 安装包](https://github.com/SouthMoonStar/cardboard-tools/releases/download/v1.13.1/cardboard_tools-1.13.1.zip)**　·　[版本说明](https://github.com/SouthMoonStar/cardboard-tools/releases/tag/v1.13.1)　·　[使用说明](docs/USAGE.md)　·　[GPL-3.0-or-later](LICENSE)

适用于 **Windows x64 · Blender 5.3**，已在 Blender 5.3.1 验证。插件自带 CPython 3.13 几何库和纸纹烘焙器，可离线运行。其他系统或 Python 版本需要另外构建。

## 安装与升级

1. 下载 **`cardboard_tools-1.13.1.zip`**，保留 ZIP 原样。GitHub 自动生成的 `Source code` 是开发用源码包。
2. 在 Blender 的「编辑 → 偏好设置 → 插件」打开右上角菜单，选择「从磁盘安装」，选中安装包并启用「瓦楞纸板工具」。从旧版升级后请保存工作并重启 Blender。
3. 回到三维视口，在物体模式按 **T** 显示左侧工具栏。按 **Z** 选择「材质预览」，查看纸纹、印刷和凹凸效果。

旧工程保持原有外观。用第四个工具重新选中已有硬折，保持「硬折」并确认，即可更新折头。旧裁切件可多选后按 **F3** 搜索「裁切件原点居中」。

## 从一张纸板开始

| 左侧工具 | 操作 |
| --- | --- |
| ① 生成瓦楞纸板 | 输入尺寸、表观密度和波浪数，再从缩略图挑选纸纹。默认尺寸为 1000 × 1000 × 5 mm。 |
| ② 边缘缩放 | 拖边改尺寸，拖角同时调整长宽。按住 Shift 拖角可保持原比例。 |
| ③ 绘画裁切 | 多笔围出切口，框选和编辑笔画，给正反面分别印刷。多个区域可分件裁切，每件原点自动居中。 |
| ④ 纸板折弯 | 自由旋转折线或按 X / Y 对齐。分别调节两侧角度，从硬折到圆润共五档。 |
| ⑤ 材质贴图替换 | 预览 13 种 PBR 纸纹，对多张纸板批量换色换纹，保留印刷、裁切边和楞芯。 |
| ⑥ 纸板拼接 | 选择载体和待拼接的部件，点选接触面，移动虚影并按 R 旋转。平行或垂直拼好后仍能分别折弯。 |

![多笔闭合裁出带孔吊牌和星星](docs/canvas.png)

*裁切示例（早期版本界面）*　多笔线条围出吊牌和星星，选择「分为 2 件」后即可分别移动两个成品，保留各自的小孔。

## 纸纹预览

| 经典原纸 | 菱格压纹 | 松绿布纹 | 旧箱折痕 |
| :---: | :---: | :---: | :---: |
| ![经典原纸](cardboard_tools/surface/previews/PLAIN.png) | ![菱格压纹](cardboard_tools/surface/previews/DIAMOND.png) | ![松绿布纹](cardboard_tools/surface/previews/SAGE.png) | ![旧箱折痕](cardboard_tools/surface/previews/WORN.png) |

上图来自插件的 Cycles 预览。可选 1K、2K、4K，首次使用时按需生成，同种纸纹和精度共用贴图。已应用的纸纹、印刷图片会随 .blend 保存。需要独立的游戏贴图时，参阅[通道与离线烘焙说明](docs/PBR.md)。

[完整使用说明](docs/USAGE.md) · [更新记录](CHANGELOG.md) · [依赖与源码](cardboard_tools/NOTICE.txt)

## 开发和测试

下载仓库后可以直接使用附带的 Windows wheel。安装 Python 3.11 或更高版本，在仓库根目录运行以下命令。将示例路径替换为本机的 Blender 5.3 可执行文件路径。

```powershell
python build.py --blender "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --test
```

脚本使用 Blender 构建并验证安装包，核对 wheel 内的文件清单，然后在临时用户配置中安装插件，测试多笔轮廓、分件原点、折弯、拼接接点、文件重开和双面渲染。结果写入 `build/`。省略 `--test` 可仅构建和检查安装包。

重建或替换几何库请阅读 [Windows 构建指南](cardboard_tools/third_party/BUILD.md)。纸纹烘焙器的源码在 [surface/bake.cpp](cardboard_tools/surface/bake.cpp)，可在 x64 Visual Studio 开发者命令提示符中执行 `cardboard_tools\surface\build.cmd` 重建。提交问题时，请注明 Blender 和操作系统版本、复现步骤、预期与实际结果。附带截图或示例文件前，请检查是否含有个人信息和不便公开的素材。

## 许可

插件代码按 [GNU GPL 第 3 版或后续版本](LICENSE) 提供。允许商用和收费分发。再分发时请保留授权信息，向接收者提供完整对应源码并保留协议授予的权利。第三方组件按[各自的许可证](cardboard_tools/third_party/licenses/)提供。详见[商用与分发说明](docs/DISTRIBUTION.md)。

Cardboard Tools 是独立开发的插件。Blender 是 Blender Foundation 的商标。本项目与 Blender Foundation 无隶属关系，未获其背书。
