# Sifu-Mei · 首次绑定与复核

适用 Blender 4.3.2。使用该项目首份 KK 导出、对应的静态工作副本和自行取得的默认女主 PSK。脚本使用固定源材质序号、源骨名与姿势校准值，切勿直接套用其他角色。角色、参考网格、游戏资源和输出文件均留在仓库外。

## 复现

在本目录运行。示例路径均需替换。使用空的输出目录。若已有 stage_kk.py 生成的副本，可以跳过第一行。

```bat
blender -b --factory-startup --python-exit-code 1 -P stage_kk.py -- D:\Mei\source D:\Mei\stage.blend
blender -b D:\Mei\stage.blend --python-exit-code 1 -P bind_mei.py -- D:\Mei\source D:\Mei\SK_W_MainChar_01.psk D:\Mei\bound.blend
blender -b D:\Mei\bound.blend --python-exit-code 1 -P verify_bind.py
blender -b D:\Mei\bound.blend --python-exit-code 1 -P export_mei.py -- D:\Mei\bound.fbx
blender -b D:\Mei\bound.blend --python-exit-code 1 -P verify_fbx.py -- D:\Mei\bound.fbx
```

## 复核范围

- Armature 和 Reference_W 默认隐藏。在大纲视图中显示骨架，切换到姿态模式检查。Reference_W 只供对齐，导出脚本仅选择 Body、Outfit 和 Armature。
- 以厘米为单位重建 PSK 的 268 个骨骼，保留父级。分段拟合肩肘腕和腿部，按区域采样原版扭转骨权重。发饰刚性跟随头部，裙摆与背饰使用近似权重。该流程代替通用 transfer.py，请勿再次覆盖权重。
- verify_bind.py 临时测试转头、屈肘、抬腿和屈膝，并检验回到静止姿势的误差。打印的最大单边增长用于比较迭代。它不能判断所有穿模与外观问题。
- verify_fbx.py 在独立进程重载 FBX，比较骨骼名称、父级、关节位置，检查网格集合、总面数及权重。尚未验证 UE 的轴向、骨架兼容或材质表现。
- FBX 供测试导入。先在独立工程中核对参考姿势和材质，排查叠加网格、眼部透明与隐藏层。不能直接放进游戏。此版本还没有表情、动态长发或布料模拟。
