# 独立游戏贴图

插件在 Blender 中按需烘焙纸纹。若要在其他软件中使用独立 PNG，在 Windows x64 安装带 NumPy 的 Python，进入仓库根目录，执行以下命令。

```powershell
python cardboard_tools/baker.py build/paper 4096 PLAIN DIAMOND
```

这会生成经典原纸和菱格压纹两套 4K 贴图，例如 `build/paper/PLAIN/PLAIN_4096_BaseColor.png`。可将 4096 改成 1024 或 2048。省略纸种标识会生成全部 15 套，包括裁切边和瓦楞芯。再次烘焙请指定空目录。

## 通道

```text
BaseColor    基础色，sRGB，无方向性光照和环境遮蔽
NormalGL     切线空间 OpenGL 法线，+Y，线性数据
Roughness    线性粗糙度，越白越粗糙
Height       16 位线性灰度，全频高度，0.5 为零，范围 ±0.512 mm
AO           线性环境遮蔽，白色表示未遮蔽。由高度场多方向采样估算局部自遮蔽
```

所有纸种金属度均设 0。法线数据用法线贴图类型导入。引擎按 -Y 解读时翻转绿色通道。
使用光滑度的着色器应使用 1 − Roughness。贴图使用重复采样，远景建议启用 mipmap 和各向异性过滤。
独立 NormalGL 已包含压纹和纤维。若使用这个通道，不要叠加同一全频高度的 Bump。
Blender 插件内部使用独立的 FiberGL（微观法线）与 Relief（宏观及中观高度）组合。
分离出的裁切边使用完整高度投影。游戏模型若沿用原始平铺 UV，竖直切面需要为引擎另做投影。

## 物理尺寸

UV 平铺次数等于展开长度或宽度除以该纸种的周期。定义见 [baker.py](../cardboard_tools/baker.py)。

| 标识 | 材质 | 周期（mm） |
| --- | --- | ---: |
| PLAIN | 经典原纸 | 128 |
| HONEY | 麦芽牛皮 | 122 |
| COCOA | 深棕粗纤 | 142 |
| RECYCLED | 再生灰板 | 148 |
| IVORY | 象牙白卡 | 96 |
| RIBBED | 竖纹牛皮 | 144 |
| OAT | 燕麦麻纸 | 150 |
| DIAMOND | 菱格压纹 | 158 |
| WORN | 旧箱折痕 | 192 |
| BRICK | 砖红横纹 | 132 |
| SAGE | 松绿布纹 | 108 |
| DENIM | 靛蓝斜纤 | 130 |
| COAL | 炭黑细格 | 104 |
| EDGE | 裁切边 | 58 |
| CORE | 瓦楞芯 | 104 |
