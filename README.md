# 垃圾场

## Sifu-Mei · 《师父》女主默认服装替换

一期目标是让自定义角色在 PC 版剧情模式中使用原有动作。当前提供源数据检查、初步蒙皮和打包工具。尚未生成可安装的模组。

### 1. 检查本地导出目录

使用 Python 3.10 或更新版。克隆后进入 `Sifu-Mei`，在仓库外解压角色文件。以下示例使用 Windows 命令行。

```bat
python inspect_kk.py "D:\Mei\source"
python -m unittest -v
```

选择同时包含 `model.pmx`、`Outfit 00` 和 `KK_*.json` 的目录。检查器读取 PMX 2.0 至形态键计数，检查 PNG 文件头和非空 JSON 的语法。它不会验证全部形态键或贴图内容。

首份输入包含 26,642 个身体顶点和 40,056 个服装及配饰顶点。两份骨骼名称及顺序一致，仍需核对静止姿势。PMX 贴图引用数均为零。保留全部 193 张 PNG 和 15 份配置，空的 KK_AccessoryStateData.json 已知且允许。

### 2. 还原与蒙皮

先用与导出格式匹配的 [KKBP](https://github.com/kkbp-dev/kkbp) 在 Blender 中还原材质，检查头发、眼睛、衣物和透明区域。保留独立母版。准备从本机游戏取得的原版女主参考网格和骨架，检查当前版本资源路径。

在工作副本中将目标网格对齐参考姿势，应用必要的变换并解除旧父级，保持世界坐标。目标须为独立网格，无修改器。下例的三个名字分别是参考网格、目标网格和游戏骨架的对象名。

```bat
blender -b "D:\Mei\aligned.blend" --python-exit-code 1 -P transfer.py -- Reference Target Rig "D:\Mei\bound.blend"
```

脚本清空目标顶点组，按最近面插值复制权重，保留每点最多四个变形骨影响，归一化后另存。面部、发梢、裙摆和手指须单独复核。导出时只选目标和骨架。场景中的参考模型不得随包发布。

### 3. 烘焙与打包

在 UE4.26 的 Sifu 工程中导入 FBX，网格引用与原版兼容的 `/Game/Characters/Skeleton/Base_skeleton`。手工完成材质和 Windows Cook。将所需烘焙文件复制到独立暂存目录，保留 Content 下的相对路径。

- 默认女主网格放在 `Characters/MainChar/W/Meshes/SK_W_MainChar_01`，需要 .uasset 和 .uexp。
- 自制依赖统一放入 `Mods/SifuMei/`。只接受 .uasset、.uexp、.ubulk。占位骨架和原版资源不入包。

```bat
python pack.py "D:\Mei\stage\Content" "D:\Mei\preview"
python pack.py "D:\Mei\stage\Content" "D:\Mei\release" --unrealpak "D:\UE_4.26\Engine\Binaries\Win64\UnrealPak.exe" --sig "D:\Sifu\Sifu\Content\Paks\pakchunk0-WindowsNoEditor.sig"
```

第一条仅生成清单。第二条调用 UnrealPak 创建和测试包，再按社区惯例复制本机签名文件。每次使用新输出目录。清单含本地绝对路径，仅留本机。打包测试无法判断资产引用是否正确，需另行检查。

将同名 pak 与 sig 放到游戏的 `Sifu\Content\Paks\~mods` 下，暂时移走冲突模组，选择女主默认服装测试。卸载时仅移走这两个新增文件。

### 验证范围

已用原始导出目录执行检查，用 Blender 4.3.2 合成网格验证转移和存盘，用模拟文件验证打包清单。尚待验证 KKBP 导入、真实角色绑定、UE 烘焙、UnrealPak 和游戏运行。

工程参考见 [Sifu 换模技术记录](https://github.com/ccd775/GameModdingKnowledge/tree/main/games/sifu)。公开仓库仅提交工具、测试和文档。角色、游戏资源和构建产物留在仓库外。


### 公开复核资产例外

- `Sifu-Mei/models/Mei-Bound-v2.fbx` 是 2026-12-15 明确加入的当前绑定结果复核文件，仅用于风格与绑定检查，不是可安装模组，也不是原始导出素材归档。
- 该文件是本仓库对 FBX 默认忽略规则的一项明确例外。其他原始模型、贴图、导出目录与构建产物仍留在仓库外；新增 FBX 不应自动跟随此例外。
- 对应文件说明见 [Sifu-Mei/models/README.md](Sifu-Mei/models/README.md)。
