# Leeds 3D · 利兹大学与市中心（超清 1m LiDAR + Blender 4.5 版）

[打开地图](https://leeds-3d.vercel.app/) · [Triangle 与后方长阶](https://leeds-3d.vercel.app/#3) · [第一人称上行](https://leeds-3d.vercel.app/#stairs) · [高清长阶](https://leeds-3d.vercel.app/hd#stairs)

## Blender 4.5 超清 4K Cycles 渲染预览

本项目已完成基于 **英国环境署（UK EA）1 米精度 LiDAR（DTM + DSM）** + **Esri World Imagery z18（`6711 × 7891`）航拍正射影像** + **全套 PBR 材质（Albedo / Normal / ORM）** 的超清重构，并提供可在 **Blender 4.5 LTS** 中直接打开与二次渲染的完整工程 [blender/leeds_ultra_hd.blend](blender/leeds_ultra_hd.blend) 以及 7 个视角的 `3840 × 2160`（4K）Cycles Metal GPU 渲染图（位于 `renders/`）。

| 市中心与全景鸟瞰 | 顶视航拍对比视角（Google Maps 风格） |
|---|---|
| ![利兹全景鸟瞰](previews/Blender-01_Leeds_Aerial_Panorama.jpg) | ![顶视航拍视角](previews/Blender-07_TopDown_GoogleMaps_View.jpg) |

| 利兹大学 Parkinson Building | 利兹市政厅与市中心 |
|---|---|
| ![利兹大学 Parkinson](previews/Blender-02_University_Parkinson.jpg) | ![利兹市政厅](previews/Blender-03_City_Centre_TownHall.jpg) |

| 利兹火车站与艾尔河滨水 | The Triangle 与 Burley |
|---|---|
| ![利兹火车站与艾尔河](previews/Blender-04_Railway_Station_Waterfront.jpg) | ![The Triangle](previews/Blender-05_The_Triangle_Burley.jpg) |

## Westfield Road 长阶

点击「长阶漫游」或 Triangle 后方的绿色「长阶」标记。点击「上行」自动行走，「暂停」可停在当前位置。滑杆按台阶定位，按住画面拖动可环顾，W 和 S 可逐级移动。点击「返回地图」或按 Esc 回到 Triangle 鸟瞰。也可以搜索「楼梯」、Westfield、Belle Vue 或 Steps。

当地称为 [Ninety-Nine Steps](https://secretlibraryleeds.net/2015/03/09/stepping-out/)。随包 OSM 现场调查记录了 [主段 110 级](https://www.openstreetmap.org/way/444572649)，混凝土、中央扶手、有灯，另有[下方 6 级](https://www.openstreetmap.org/way/444572650)。两段之间有道路。滑杆只统计主段。主段中心线长约 57.3 米，去掉路口后建模长度约 50.8 米，高差约 16.6 米（由 1m LiDAR DTM 精确拟合）。分别按高清和移动版地形拟合，避免踏步被地面遮挡。梯宽、六段梯跑、五个平台、矮墙、护栏、灯位和绿篱是参考[现场照片](https://commons.wikimedia.org/wiki/File:Steps_from_Westfield_Road_to_Belle_Vue_Road_-_geograph.org.uk_-_7975813.jpg)及地形重建的近似细节，未作逐级测量。

![长阶漫游（Blender 4K 渲染）](previews/Blender-06_NinetyNine_Steps_Walk.jpg)

## 在 iPhone 上打开

直接用 Safari 打开上面的在线地图。默认加载轻量版，压缩分块模型约 8.51 MB，高清模型约 49.02 MB（含完整 PBR 法线/粗糙度/AO 贴图与高分航拍），仅在进入高清页时加载。网页版图例内可切换。想从电脑直接提供离线文件时，按以下步骤操作。

1. 将 iPhone 与 Mac 连到同一个允许设备互访的可信 Wi-Fi。
2. 双击解压目录内的 **iPhone.command**。也可以在该目录运行 `python3 phone.py`。只需要 Python 3，二维码模块已随项目附带。
3. 保持终端和电脑运行。用手机相机扫描 Mac 浏览器显示的二维码，在 Safari 中打开。若 macOS 显示网络访问提示，需要允许本次局域网连接才能扫码访问。
4. 终端按 Control+C 停止。启动器只通过随机网址提供轻量页面，不提供目录、源代码或其他文件。使用局域网 HTTP，未加密。启动 60 分钟后服务停止。此后可再次双击生成新二维码。网络变化后也请重新生成。

也可以单独部署 viewer.html 到自己可用的静态网页服务器，用 Safari 打开相应网址。通过“文件”应用预览本地 HTML 时，JavaScript 可能无法执行，推荐扫码。两版 HTML 都内嵌了全部地图资源，加载后无需在线请求地图瓦片。

## 地图操作

- 单指拖动旋转，双指平移或捏合缩放，轻点建筑显示信息，点击右上角指南针恢复正北。也可搜索 Triangle、火车站、Parkinson、Town Hall 或 Trinity。
- 底栏有大学、市中心、火车站、Triangle、Trinity、鸟瞰、低空漫游及钟楼八个视角。也可在页面地址末尾添加 #2 直达车站，#3 直达 The Triangle。
- 桌面端左键旋转，右键平移，滚轮缩放，双击定位，WASD 移动。移动时可穿过建筑。
- 左下角为图例。右侧可开关地标、太阳阴影、植被图层与动态车流/行人。高清版新增 PMREM 天空环境贴图反射与全通道各向异性过滤，轻量版默认使用烘焙阴影以降低移动端负载。

| 文件 | 建议用途 | 三角形数 | 材质数 |
|---|---|---:|---:|
| `viewer.html` 与 `leeds_mobile.glb` | 手机 Safari、平板及普通笔记本 | 249,389 | 50 |
| `viewer_hd.html` 与 `leeds_realistic_3d.glb` | 桌面高细节查看与建模软件导入（全 PBR） | 1,884,714 | 54 |
| `blender/leeds_ultra_hd.blend` | Blender 4.5 离线超清编辑与 4K Cycles 渲染（含 4,050 株植物建模树木与 372 株真叶片长阶树篱） | 含实例化植被 | 54 Cycles PBR |

两版网页模型包含同一批 3,892 个建筑要素与 4,050 个 LiDAR 校验树位，采用相同局部米制坐标。移动版进行了形状简化，降低地形采样密度、纹理分辨率及树冠面数。交互时自动降低像素密度，停止后恢复。不要在 iPhone 上优先加载 HD 文件。

## 数据范围与精度

区域为西经 1.5695 至 1.5335、北纬 53.7885 至 53.8135。局部地图约 2.372 × 2.783 km（约 6.60 km²）。XYZ 瓦片及 OSM 采用 Web Mercator 投影，并以中心纬度的 WGS84 比例换算为局部米制坐标。原点为 53.8010，-1.5515 附近的地表中心。GLB 的 X 轴向东，Y 向上，Z 向南。网页模型边界外的卫星地表仅供远景显示。

- **1 米实测高程与屋顶起伏**：引入英国环境署（Environment Agency）全国 1m 精度 LiDAR DTM（地形）与 First-Return DSM（地表实测高度），建筑表 `buildings.csv` 共 3,892 栋建筑中，**3,818 栋（98.1%）采用 1m LiDAR 实测高度**，29 栋采用 OSM 精确测量高度，5 栋按楼层推算，仅 40 栋为估算；大型建筑同时基于 LiDAR nDSM 提取屋顶多级退台轮廓。
- **高分辨率航拍底图与屋顶投射**：升级为 **Esri World Imagery z18**（原始 `6711 × 7891` 像素），完整保留真实道路标线、屋顶天窗、停车场与草坪纹理，并将航拍正射影像直接 UV 投射到平屋顶表面。
- **精细地标与 PBR 材质**：精细建模 Parkinson Building（57 m 钟塔与柱廊）、Leeds Town Hall（68.6 m 维多利亚钟塔、铜绿穹顶与科林斯柱廊）、Leeds Civic Hall（双铜绿尖塔）、Brotherton Library、Corn Exchange、First Direct Arena、Broadcasting Tower、Altus House、Bridgewater Place、The Triangle 与 Leeds Railway Station 拱形站棚；全部立面与屋面均配有 Albedo + Normal + ORM（AO / Roughness / Metallic）PBR 贴图。

## 构建、Blender 渲染与验证

建议使用 Python 3.11 至 3.13，进入项目目录后运行以下命令。首次安装依赖需要联网；如需直接从 UK EA 实时拉取 1m LiDAR GeoTIFF，可额外安装 `rasterio`（未安装时会自动读取仓库内的 `cache/lidar_heights.json` 缓存）。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python build_leeds_3d.py
python check_model.py
```

### Blender 4.5 超清工程构建与 4K 渲染

安装 Blender 4.5 LTS（macOS 可通过 `brew install --cask blender`）后，可直接一键生成 `.blend` 工程并利用 Apple Silicon Metal GPU 渲染全部 7 个 4K 视角：

```bash
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender_leeds_ultra.py -- --samples 72 --res 3840x2160 --views all
```

可选参数：`--views 01,03` 指定部分视角，`--res 1920x1080` 快速预览，`--skip-render` 仅更新 `blender/leeds_ultra_hd.blend`。

默认 `build_leeds_3d.py` 按顺序生成高清和移动两版。参数 `--mobile` 只生成移动版，`--hd` 只生成高清版，`--refresh` 会尝试更新 OSM 快照，失败后使用本地缓存。若只编辑网页模板，可运行 `python pack.py` 重新打包。自备允许离线嵌入的高清影像时可设置 `LEEDS_XYZ`、`LEEDS_CREDIT` 和 `LEEDS_Z`（建议用 18），模板使用 `{z}/{x}/{y}` 和 256 像素 XYZ 瓦片。

`check_model.py` 核对两份 GLB 的几何、纹理、UV、资源内嵌、漫游数据、台阶网格和离线网页模型 SHA-256 一致性。

## 网站发布

仓库已配置 `.github/workflows/deploy-vercel.yml` 自动部署到 Vercel，也可以手动部署静态 `dist` 目录（需要 Python 3 和已登录的 Vercel CLI）：

```bash
python3 check_model.py
python3 build_site.py dist
vercel link --cwd dist --project leeds-3d
vercel deploy --cwd dist --prod
```

`build_site.py` 将两份离线网页中的压缩模型拆成带内容哈希的分块，在载入时并发下载和重试。网页入口为 `/` 和 `/hd`，片段 `#stairs` 可直接进入长阶。发布后可以用 `python3 check_site.py https://leeds-3d.vercel.app/` 比对线上版本与本地 `dist`。

## 署名与使用范围

- © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，地图数据库与衍生数据表遵循 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。快照时间 2026-12-16 06:56:06 UTC。
- **UK Environment Agency National LIDAR Programme 1m Composite**（DTM & First-Return DSM），遵循英国政府开放许可 [Open Government Licence v3.0 (OGL v3.0)](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)，经 Source Cooperative COG 流式获取。
- **Esri World Imagery (ArcGIS)** 高分辨率航拍底图与屋顶正射影像，保留 © Esri, Maxar, Earthstar Geographics 署名；支持通过 `LEEDS_XYZ` 环境变量替换其他影像源，回退源为 EOxCloudless（CC BY-NC-SA 4.0）。
- Meta and World Resources Institute (WRI) – 2024. High Resolution Canopy Height Maps (CHM)，[AWS 数据集](https://registry.opendata.aws/dataforgood-fb-forests/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)（无 LiDAR 时的树冠回退源）。
- 远景地形来自 [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/)，按 [Tilezen 数据来源与署名](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) 使用。
- Three.js r146 及配套加载器和控制器采用 MIT 许可，见 `vendor/LICENSE`。
- fflate 0.8.2 用作解压后备，Segno 用于本机二维码，许可证见 `vendor/fflate.LICENSE` 和 `vendor/segno/LICENSE`。
