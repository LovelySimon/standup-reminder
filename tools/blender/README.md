# 松间夜营 · Pinewood Nights — Blender 篝火背景

`standup-reminder` 沉浸模式的全窗口背景：夜晚松林空地里的篝火、石圈、炭木、帐篷暖光、月牙、萤火虫与薄烟。
全部场景由 Blender Python 从零程序化建模，无任何外部贴图 / 模型 / 素材；动效全部是 `t = frame / 96`
的周期函数，所以 8 秒循环首尾严格连续。

## 产物（`assets/ambient/`）

| 文件 | 说明 |
| --- | --- |
| `campfire_loop.webp` | 900×600，96 帧，12 fps，8.0 s，无缝循环动画 WebP（`loop=0`） |
| `campfire_poster.png` | 1440×960，点亮海报静帧（与动画同一构图 / 同一帧姿态，t=0.375） |
| `campfire_dusk.png` | 1440×960，未点燃版（火焰/火星隐藏，仅弱余烬 + 帐篷暖光 + 月光 + 萤火虫） |
| `campfire_loop.gif` | 480×320 预览 GIF（可选，给不支持动画 WebP 的环境） |
| `campfire_scene.blend` | 可打开的 Blender 源文件（模型、灯光、相机、材质；动画由脚本驱动） |

工作帧在 `.tmp/campfire/`（不进 assets）：`frames/raw_0000..0095.png`、`raw_poster.png`、`raw_dusk.png`、
`contact_sheet.jpg`（8 帧自检拼图）、`qa.json`（帧数/时长/首尾差异/亮度统计）。

## 重建

```powershell
# 1) Blender：构建场景 + 保存 .blend + 渲染 96 帧(1350x900) + poster/dusk(2160x1440)，约 8 分钟
D:\blender\blender.exe -b --factory-startup --python tools\blender\build_campfire.py -- --mode all

# 2) 后期：辉光 / 调色 / 选择性景深 / 薄雾 / 颗粒 / 暗角 → WebP + PNG + GIF + QA（约 1 分钟）
#    需要 numpy + Pillow；本机可直接用 DSH 自带 runtime：
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe tools\blender\postprocess_campfire.py --mode all
```

或者用一键脚本（自动找 Blender / 带 numpy+Pillow 的 Python）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\blender\rebuild_campfire.ps1
# 可以跳过渲染只重跑后期： -PostOnly
```

### 只渲染特定部分

```powershell
# 快速预览（900x600，约 5 秒）
D:\blender\blender.exe -b --factory-startup --python tools\blender\build_campfire.py -- --mode preview --samples 32 --no-blend
<python> tools\blender\postprocess_campfire.py --mode preview

# 只重渲动画 / 只重渲静帧
... -- --mode loop --loop-samples 44
... -- --mode poster --still-samples 96
... -- --mode dusk --still-samples 96
# 动效自检：先渲 8 个稀疏帧，然后合成 contact sheet（其他帧需先存在；contact 默认读 0,12,...,84）
... -- --mode loop --frames 0,12,24,36,48,60,72,84 --loop-samples 20
```

`--mode all` 会先保存 `.blend`，再依次渲染 loop → poster → dusk。  
`--dof` 可启用 Eevee 原生景深（默认关闭：远景星点会变成巨大焦外光斑，所以景深改在后期按焦点遮罩做，
火焰/石圈/木柴/前景台面/帐篷保持清晰，松林由近到远逐渐柔化）。

## 场景构成（`build_campfire.py`）

- **镜头**：35 mm、3:2、机位 `(-0.30, -5.60, 1.45)`，轻微仰拍；火堆底投影 ≈ `(0.523, 0.874)`，
  火焰顶点 ≈ `0.50–0.52 h`，帐篷位于右侧中景 `x≈0.65–0.82, y≈0.51–0.70`，地平线 ≈ `0.57`。
- **篝火**：13 块位移噪声岩石围圈（前中留缺口给炭化前缘木柴）；交叉原木 + 4 根斜靠木柴 + 前缘炭木 +
  侧倒木；Voronoi 裂纹发光的炭木材质；40+ 煤块与 14 块大余烬（按地表高度摆放）。
- **火焰**：18 张朝向镜头的自定义火焰网格（UV 可控、每帧重算顶点）；中心线摆动、宽度脉动、
  向上传播的波纹、高度呼吸；发光着色器按 UV 高度/横向位置 + 双频噪声叠出外焰橙红→中焰琥珀→焰心淡金，
  带软 alpha 与逐帧周期闪烁。
- **火星 / 萤火虫**：52 颗火星（周期重生，暖橙小光点，向上 + 微风右漂）、18 只萤火虫
  （Lissajous 慢漂 + 呼吸式明灭），发光大小/颜色通过对象颜色逐帧驱动。
- **松林**：40 棵程序化松树（云杉为主 + 少量欧洲赤松），每棵由锥形树干 + 多条枝 + 每枝 4 簇针叶扇
  （三维细长针叶叶片）组成；分 `fg / near / mid / far` 四层，各层材质明度与冷色渐变，配月光冷边与火光暖边。
- **帐篷**：A 字帆布帐篷（3/4 视角、轻微下垂与褶皱），深橄榄赭色帆布；仅挂灯/门缝附近有暖色透光渐变，
  内部床卷、地布、木杆、拉绳、地钉、发光灯球与灯芯点光。
- **环境**：程序化地表（苔藓/土壤/火塘灰烬混合 + 径向灰烬遮罩）、两层远山、150–200 m 处 84 颗小星
  （少量闪烁）、约 90 m 处月牙（亮盘 + 偏置遮挡盘）、前景 560 簇草 + 8 簇带穗高草、座木与搪瓷马克杯、
  散石与火圈外松石。
- **灯光**：火堆 5 层暖点光（主光/焰芯/高位/前补/后轮廓）+ 松林暖补光；冷色月光主光 + 补光；
  帐篷内灯球、内灯、外溢光。所有火焰相关光强以整数频率正弦叠加做周期抖动。
- **世界**：深青黑竖向渐变天空（World 节点），夜间冷色环境。

## 后期（`postprocess_campfire.py`）

1. Lanczos 降采样（loop 1350×900 → 900×600；静帧 2160×1440 → 1440×960）。
2. 选择性景深：焦点遮罩覆盖火焰/石圈/前缘木柴/台面/座木与帐篷，向外逐渐切换到更强柔化（两级模糊混合）。
3. 大气：地平线冷青薄雾带 + 火焰上方很淡的暖灰烟（FFT 周期噪声、整周期漂移，循环无缝）+ 火光薄晕。
4. Bloom：高光阈值提取 + 3 档高斯叠加 + 轻微暖偏（克制，不糊火焰核心）；另加火光空气晕、地面暖池、
   月晕、灯球晕。
5. 调色：S 曲线、饱和度、阴影青绿抬升 + 高光琥珀、暗部细节提亮；日暮版单独走更冷的调色。
6. 顶部 25% 压暗 + 两侧渐暗 + 椭圆暗角；细胶片颗粒（逐帧定种子，亮度权重）；8 bit 输出。

循环保证：Blender 中所有位移、光强、发光、火星/萤火虫/星星闪烁均为 `t` 的周期函数；烟/雾由 FFT
周期纹理按整周期平移采样；颗粒逐帧随机但不影响首尾衔接。

## QA（`postprocess_campfire.py --mode qa` → `.tmp/campfire/qa.json`）

- WebP：Pillow 读取 `n_frames = 96`、`size = 900×600`、帧时长列表 83/84 ms、合计 8000 ms、`loop=0`。
  **注意**：Pillow 对动画 WebP 的 `info["duration"]` 要在 `seek(i)` 且解码该帧（`load()`/`convert()`）后才可靠；
  本资产首帧 84 ms、其余 83/84 ms 交替，96 帧合计 8000 ms（12 fps）。
  实测 `python ambient.py`：`frames 96, duration_ms 8064`（`CampfireAnimation` 按首帧 84 ms 估算），
  与真实 8000 ms 差 64 ms（0.8%），用于循环播放不影响观感；若要精确可改用 96×83.33 ms 或逐帧 timestamp。
- 循环缝隙：`|frame[0] - frame[95]|` 与相邻帧差均值/范围比较，应落在相邻帧差范围内。
- 亮度：全图 / 顶部 25% / 底部舞台 / 火焰区域均值，过曝像素占比；poster 与 dusk 同样输出统计。
- 自检图：`.tmp/campfire/contact_sheet.jpg`（0,12,…,84 共 8 帧，4×2）。

## 已知限制

- 火焰是「动画网格 + 自发光着色器」的分层纸片式拟真，不是体积火 / 流体模拟；8 秒循环内不追求物理级细节。
- `.blend` 保存的是帧 0 的场景状态；动画由 `build_campfire.py` 的周期函数逐帧驱动（不是关键帧动画）。
  在 Blender 里直接播放时间轴不会自动动；要重新渲染请跑脚本。
- 火星/萤火虫/星空/月牙/薄烟为程序化小几何体 + 后期合成，非 HDRI/实拍素材。
- 最高画质渲染耗时约 8 分钟（RTX 3060 Laptop + Eevee）；预览模式约 5 秒。
- 重建脚本默认 Blender 路径 `D:\blender\blender.exe`，可用环境变量 `BLENDER_EXE` 覆盖；
  后期脚本需要 numpy + Pillow（用环境变量 `CAMPFIRE_PYTHON` 指定解释器）。
