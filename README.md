# Leeds 3D · 利兹大学与市中心

[打开地图](https://leeds-3d.vercel.app/) · [Triangle 与后方长阶](https://leeds-3d.vercel.app/#3) · [第一人称上行](https://leeds-3d.vercel.app/#stairs) · [高清长阶](https://leeds-3d.vercel.app/hd#stairs)

## Westfield Road 长阶

点击「长阶漫游」或 Triangle 后方的绿色「长阶」标记。点击「上行」自动行走，「暂停」可停在当前位置。滑杆按台阶定位，按住画面拖动可环顾，W 和 S 可逐级移动。点击「返回地图」或按 Esc 回到 Triangle 鸟瞰。也可以搜索「楼梯」、Westfield、Belle Vue 或 Steps。

当地称为 [Ninety-Nine Steps](https://secretlibraryleeds.net/2015/03/09/stepping-out/)。随包 OSM 现场调查记录了 [主段 110 级](https://www.openstreetmap.org/way/444572649)，混凝土、中央扶手、有灯，另有[下方 6 级](https://www.openstreetmap.org/way/444572650)。两段之间有道路。滑杆只统计主段。主段中心线长约 57.3 米，去掉路口后建模长度约 50.8 米，高差约 11 米。分别按高清和移动版地形拟合，避免踏步被地面遮挡。梯宽、六段梯跑、五个平台、矮墙、护栏、灯位和绿篱是参考[现场照片](https://commons.wikimedia.org/wiki/File:Steps_from_Westfield_Road_to_Belle_Vue_Road_-_geograph.org.uk_-_7975813.jpg)及地形重建的近似细节，未作逐级测量。仅用照片作参考，模型贴图均由代码生成或来自下方列明的数据源。

![长阶漫游](previews/Steps-HD.jpg)

## 在 iPhone 上打开

直接用 Safari 打开上面的在线地图。默认加载轻量版，压缩模型约 6.54 MB，高清模型约 37.09 MB，仅在进入高清页时加载。网页版图例内可切换。想从电脑直接提供离线文件时，按以下步骤操作。

1. 将 iPhone 与 Mac 连到同一个允许设备互访的可信 Wi-Fi。
2. 双击解压目录内的 **iPhone.command**。也可以在该目录运行 `python3 phone.py`。只需要 Python 3，二维码模块已随项目附带。
3. 保持终端和电脑运行。用手机相机扫描 Mac 浏览器显示的二维码，在 Safari 中打开。若 macOS 显示网络访问提示，需要允许本次局域网连接才能扫码访问。
4. 终端按 Control+C 停止。启动器只通过随机网址提供轻量页面，不提供目录、源代码或其他文件。使用局域网 HTTP，未加密。启动 60 分钟后服务停止。此后可再次双击生成新二维码。网络变化后也请重新生成。

也可以单独部署 viewer.html 到自己可用的静态网页服务器，用 Safari 打开相应网址。通过“文件”应用预览本地 HTML 时，JavaScript 可能无法执行，推荐扫码。两版 HTML 都内嵌了全部地图资源，加载后无需在线请求地图瓦片。

## 地图操作

- 单指拖动旋转，双指平移或捏合缩放，轻点建筑显示信息，点击右上角指南针恢复正北。也可搜索 Triangle、火车站、Parkinson 或 Trinity。
- 底栏有大学、市中心、火车站、Triangle、Trinity、鸟瞰、低空漫游及钟楼八个视角。也可在页面地址末尾添加 #2 直达车站，#3 直达 The Triangle。
- 桌面端左键旋转，右键平移，滚轮缩放，双击定位，WASD 移动。移动时可穿过建筑。
- 左下角为图例。右侧可开关地标、太阳阴影和树木。轻量版默认使用烘焙阴影，关闭实时阴影可减小负载。

| 文件 | 建议用途 | 三角形数 |
|---|---|---:|
| viewer.html 和 leeds_mobile.glb | 手机 Safari、平板及普通笔记本 | 306,584 |
| viewer_hd.html 和 leeds_realistic_3d.glb | 桌面高细节查看和建模软件导入 | 2,193,780 |

两版包含同一批 3,892 个建筑要素、5,595 个树位，采用相同地图坐标。移动版进行了形状简化，降低地形采样密度、纹理分辨率及树冠面数，减少车辆、灯柱、屋顶设备及细小构件，步道主要烘焙到地表。交互时自动降低像素密度，停止后恢复，静止时不持续渲染。图片和模型在 HTML 内压缩。不要在 iPhone 上优先加载 HD 文件。

## 数据范围与精度

区域为西经 1.5695 至 1.5335、北纬 53.7885 至 53.8135。局部地图约 2.372 × 2.783 km，约 6.60 km²，上一版约 3.30 km²。XYZ 瓦片及 OSM 采用 Web Mercator 投影，并以中心纬度的 WGS84 比例换算为局部米制坐标。原点为 53.8010，-1.5515 附近的地表中心。GLB 的 X 轴向东，Y 向上，Z 向南。网页模型边界外的卫星地表仅供远景显示。

- [The Triangle](https://www.openstreetmap.org/way/234455827) 位于 Burley Road，OSM 以 addr:housename 标注。21 米高度为估算。市中心的 Trinity Leeds 另设独立入口。
- [Leeds Railway Station](https://www.openstreetmap.org/way/766277095) 主体楼层记录为一层。另建站台、铁路中心线及[独立站棚](https://www.openstreetmap.org/way/27478966)。高架、站棚的垂直位置与钢结构为示意。
- 建筑表 buildings.csv 含 OSM 编号、用途、形心、主体高度、来源及相对高程。30 个建筑采用明确高度标签，469 个按层数乘 3.5 米，3,393 个依据用途、面积或地标资料估算。Parkinson 的主体与 57 米钟塔分开处理。立面、树木形状、附属构件和部分道路宽度为程序生成，局部地形和立交可能相交。
- 底图为原始约 10 米分辨率的 Sentinel-2 卫星影像，经裁切、重采样和 OSM 增强。高清版地面 4096 × 4096，移动版 2048 × 2048。无 Google 影像或实景摄影测量网格。

## 构建和验证

建议使用 Python 3.11 至 3.13，进入项目目录后运行以下命令。入口会检查和安装缺失模块。首次安装依赖需要联网。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python build_leeds_3d.py
python check_model.py
```

默认按顺序生成高清和移动两版。参数 --mobile 只生成移动版，--hd 只生成高清版，--refresh 会尝试更新 OSM 快照，失败后使用本地缓存。环境就绪后可复用 leeds.osm.json.gz 和 cache 目录离线构建。若只编辑网页模板，可运行 python pack.py 重新打包。可选安装 tifffile 和 rasterio 后执行 python canopy.py 更新树冠高度栅格。自备允许离线嵌入的高清影像时可设置 LEEDS_XYZ、LEEDS_CREDIT 和 LEEDS_Z（建议用 17），模板使用 {z}/{x}/{y} 和 256 像素 XYZ 瓦片。

交付版本用 Khronos glTF Validator 检查两份 GLB，均为 0 错误、0 警告。check_model.py 核对纹理、UV、资源内嵌、漫游数据、台阶网格和离线模型一致性。测试覆盖 iOS 18.5 iPhone 16 模拟器 Safari、WebKit 移动视口交互与 Chrome 桌面高清查看。真机帧率取决于设备性能与温度。

## 网站发布

独立部署静态目录，Git 推送不会自动更新线上网站。需要 Python 3 和已登录的 Vercel CLI。使用专用 dist 目录，避免发布工程源码、私有文件或认证信息。首次关联项目时选择项目所属团队。只在确认绑定正确后运行生产发布命令。

```bash
python3 check_model.py
python3 build_site.py dist
vercel link --cwd dist --project leeds-3d
vercel deploy --cwd dist --prod
```

build_site.py 将两份离线网页中的压缩模型拆成带内容哈希的分块，在载入时并发下载和重试。网页入口为 / 和 /hd，片段 #stairs 可直接进入长阶。发布后可以用 `python3 check_site.py https://leeds-3d.vercel.app/` 比对线上版本与本地 dist。只需离线打开时，用 viewer.html 或 viewer_hd.html 即可。自定义域名需在域名服务商的 DNS 面板中设置 Vercel 要求的 CNAME。

## 署名与使用范围

- © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，地图数据库与衍生数据表遵循 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。快照时间 2026-12-16 06:56:06 UTC。
- EOxCloudless [https://cloudless.eox.at](https://cloudless.eox.at) by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2025)。拼接、裁切、调色及叠加地物后的影像遵循 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)。本包包含非商业影像，分享请保留署名并遵守[来源条件](https://cloudless.eox.at/license-non-commercial)。用于商业项目需替换影像或获得合适授权。
- Meta and World Resources Institute (WRI) – 2024. High Resolution Canopy Height Maps (CHM). Source imagery for CHM © 2016 Maxar. Accessed 16 December 2026. [AWS 数据集](https://registry.opendata.aws/dataforgood-fb-forests/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。已裁切、重采样、提取树位。
- 地形来自 [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/)，按 [Tilezen 数据来源与署名](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) 使用。
- Three.js r146 及配套加载器和控制器采用 MIT 许可，见 vendor/LICENSE。
- fflate 0.8.2 用作解压后备，Segno 用于本机二维码，许可证见 vendor/fflate.LICENSE 和 vendor/segno/LICENSE。
