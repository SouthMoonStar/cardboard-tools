# Cardboard Tools · 瓦楞纸板工具

在 Blender 里制作有真实瓦楞芯的纸板，沿画好的轮廓裁切、翻面印刷，再把两边折到需要的角度。

**v1.9.1**　·　**Windows x64**　·　**Blender 5.3**　·　[GPL-3.0-or-later](LICENSE)

![在绘画裁切窗口用多条直线描出吊牌和五角星，圆孔也随轮廓一起切出](docs/canvas.png)

图中的吊牌和星星由多笔线条围成。「分为 2 件」让两件成品可以分别移动，内部的小孔随各自的轮廓保留。

## 安装

1. 打开本仓库的 **Releases**，在 v1.9.1 的 **Assets** 下下载 **`cardboard_tools-1.9.1.zip`**。保留 ZIP 原样。GitHub 自动生成的 `Source code` 用于查看项目源码。
2. 在 Blender 的「编辑 → 偏好设置 → 插件」打开右上角菜单，选择「从磁盘安装」，选中刚下载的文件并启用「瓦楞纸板工具」。从旧版升级后请保存工作并重启 Blender。
3. 回到三维视口，在物体模式下按 **T** 显示左侧工具栏。

已在 Windows x64 的 Blender 5.3.1 上验证。包内含适配 CPython 3.13 的几何库，其他操作系统和 Python 版本需要另行构建。运行时无需联网。

## 从一张纸板开始

| 左侧工具 | 操作 |
| --- | --- |
| 生成瓦楞纸板 | 设定长、宽、厚、表观密度和波浪数。默认尺寸为 1000 × 1000 × 5 mm。 |
| 边缘缩放 | 拖边改尺寸，拖角同时调整长宽。按住 Shift 拖角可保持原比例。 |
| 绘画裁切 | 新建或打开所选纸板，用直线、自由线、椭圆和矩形围出切口。两面可分别贴图，裁切贯穿整板。 |
| 纸板折弯 | 移动鼠标定位折线，用 X 或 Y 对齐。自由模式可按住右键转动折线，用两个半圆分别调节两侧折角。 |

[完整使用说明](docs/USAGE.md) · [更新记录](CHANGELOG.md) · [依赖与源码](cardboard_tools/NOTICE.txt)

## 开发和测试

下载仓库后可以直接使用附带的 Windows wheel。安装 Python 3.11 或更高版本，在仓库根目录运行以下命令。将示例路径替换为本机的 Blender 5.3 可执行文件路径。

```powershell
python build.py --blender "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --test
```

脚本使用 Blender 构建并验证安装包，核对 wheel 内的文件清单，然后在临时用户配置中安装插件，测试轮廓识别、分件、折弯、文件重开和双面渲染。结果写入 `build/`。省略 `--test` 可仅构建和检查安装包。

重建或替换几何库请阅读 [Windows 构建指南](cardboard_tools/third_party/BUILD.md)。提交问题时，请注明 Blender 和操作系统版本、复现步骤、预期与实际结果。附带截图或示例文件前，请检查是否含有个人信息和不便公开的素材。

## 许可

插件代码按 [GNU GPL 第 3 版或后续版本](LICENSE) 提供。允许商用和收费分发。再分发时请保留授权信息，向接收者提供完整对应源码并保留协议授予的权利。第三方组件按[各自的许可证](cardboard_tools/third_party/licenses/)提供。详见[商用与分发说明](docs/DISTRIBUTION.md)。

Cardboard Tools 是独立开发的插件。Blender 是 Blender Foundation 的商标。本项目与 Blender Foundation 无隶属关系，未获其背书。
