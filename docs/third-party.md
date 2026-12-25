# 第三方材料

## 2.2.0 界面

- [MDUI](https://github.com/zdhxiong/mdui)，固定 npm 2.1.5，MIT。使用官方全局构建提供导航、按钮、开关、弹窗和提示；脚本、样式、许可证位于 assets/web/vendor/mdui。
- 相比 Bootstrap 的网页布局组件和 Ionic 的完整应用组件能力，MDUI 可直接接入现有普通 HTML/JavaScript；本次保留 WebView 与 Leaflet。没有引入前端框架或运行时 CDN。
- 发布包 npm 完整性及 SHA-256 见 [ui-dependencies.json](ui-dependencies.json)，复取脚本为 scripts/fetch_ui_assets.py。
- 白百合原图由用户提供，保存在 brand/lily-original.jpg；图标仅作等比例尺寸与格式适配。floral.svg 为本次原创的花卉线描，没有打包参考文件夹中的海报、文字或水印。不将用户图片标为 MDUI 的 MIT 材料。
- prepare_brand.py 使用 Pillow 制作图标格式，仅在开发时需要；应用运行不新增 Python 依赖。

## 2.1.1 影像与缺图处理

- [leaflet-extras/leaflet-providers](https://github.com/leaflet-extras/leaflet-providers)，npm 2.0.0，BSD-2-Clause；复用 Esri.WorldImagery 与 OpenStreetMap.Mapnik 的图层配置和署名。
- [ghybs/Leaflet.TileLayer.Fallback](https://github.com/ghybs/Leaflet.TileLayer.Fallback)，npm 1.0.4，Apache-2.0；复用父瓦片裁剪回退，本地适配器限制回退层数和超时并保留局部失败提示。
- 选择这两个插件以复用现有 Leaflet/WebView，无需更换为 WebGL 引擎。脚本和许可证位于 assets/web/vendor/providers、fallback；来源、npm 完整性和 SHA-256 见 map-dependencies.json，可用 scripts/fetch_imagery_assets.py 复取。
- 默认影像来自 Esri World Imagery 在线服务；插件开源不等于影像数据开源。保留服务要求的署名，未离线打包影像。[Leaflet 原始级别说明](https://leafletjs.com/reference.html#tilelayer-maxnativezoom)、[ArcGIS 缺图参数说明](https://developers.arcgis.com/rest/services-reference/enterprise/map-tile/)支持最高原始级别与 blankTile=false 的处理。

## 2.1.0 地图组件

- Leaflet 1.9.4：[GitHub](https://github.com/Leaflet/Leaflet/tree/v1.9.4)，BSD-2-Clause；浏览器资源与 LICENSE.txt 随包。
- Leaflet-Geoman Free 2.18.3：[GitHub](https://github.com/geoman-io/leaflet-geoman/tree/v2.18.3)，MIT；使用官方预构建 bundle 和许可证。
- 坐标转换：[wandergis/coordtransform](https://github.com/wandergis/coordtransform/tree/606c6f3b57b6f1d60458793fea39928d2b11b637)，MIT；coordinates.py 是 WGS84 → GCJ-02 的标准库移植，许可证在 vendor/coordtransform-LICENSE.txt。
- 版本、发布包 SHA-256、npm 完整性与坐标源文件哈希见 [map-dependencies.json](map-dependencies.json)，下载脚本 scripts/fetch_map_assets.py。固定版本随包，不依赖 CDN 动态脚本。
- 底图署名 © OpenStreetMap contributors；公开搜索受 Nominatim 使用规则约束。网络限制与原型使用范围见 [地图说明](map-preview.md)。

## Certifi 根证书包

- 来源：https://github.com/certifi/python-certifi
- 发布包：https://pypi.org/project/certifi/2026.10.23/
- 版本：2026.10.23
- wheel SHA-256：`e9b54de76e530bb6cf0ccd036787103acb58fd42ba930ea8bf948ddbaa2f61d1`
- 原样复制的 cacert.pem SHA-256：`2ef52ad56b4803e264045c915e55c236cbfa045b84b81efefc218a19eb44bd2b`
- 许可证：MPL-2.0，原许可证随包保留在 src/bumo/vendor/certifi-LICENSE.txt。

只使用公开根证书数据，不导入 Certifi Python 包；不增加安卓运行时依赖。原有系统信任仍保留，并由标准 ssl.SSLContext 补充上述证书，证书链及主机名校验保持开启。

## 随包 SM 算法

沿用本工程既有的 bumo.vendor.gmssl 代码。2.0.2 只修改调用侧为包内相对导入，不再根据系统安装状态切换算法实现。

Python 模块缓存与相对导入行为参见：https://docs.python.org/3.12/reference/import.html


## 2.3.0 字体与花卉

- Bodoni Moda Regular 静态 TTF，官方仓库 https://github.com/indestructible-type/Bodoni ，提交 30ce6cdc354ef179a3b72ba0f0e71826e599348c。OFL 许可证随 fonts/OFL.txt 提供，下载链接和 SHA256 见 font-dependencies.json。没有运行时字体 CDN。
- 花卉来源为用户提供的四张参考图片。原图保存在 flowers/originals，界面裁剪避开海报文字与水印，裁剪范围及哈希见 floral-assets.json；该来源说明不代表第三方图片属于开源许可。
- 百合沿用用户原图，按主体居中并生成不同尺寸格式。floral.svg 为既有原创线描。
- 轻量月历只使用普通 JavaScript。比较 FullCalendar https://github.com/fullcalendar/fullcalendar 后，因只需月视图与本地详情，没有引入事件排程库。

## 2.3.4 发布补充

- 使用说明页和公开 README 复用本工程原创 floral.svg；公开仓库不上传用户参考原图或运行截图。
- 包内 gmssl 沿用原工程实现，含本地兼容修改；上游项目现为 https://github.com/py-gmssl/py-gmssl （旧 duanhongyi/gmssl 地址重定向），MIT 许可证补存 vendor/gmssl-LICENSE.txt。
- 发布 README、使用方法及个人声明与开发工程分离，不公开源码或运行数据；第三方材料保持各自许可。
