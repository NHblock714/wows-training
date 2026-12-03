# WOWS 港口开发部

Windows 上的《World of Warships》战绩查询与录像分析工具。可导入录像、回看小地图和结算、查询账号战绩、生成 AI 报告，并在战术板上绘制和协作。「舰历对决」可以用本机已缓存的公开账号组建舰队，进行单人演习或好友约战。

## 使用与维护

| 文档 | 内容 |
| --- | --- |
| [操作指南](docs/操作指南.md) | 回放、战绩、AI、战术绘制和常用导出 |
| [开发维护手册](docs/开发维护手册.md) | 当前源码基线、功能架构、存储、构建和验收 |
| [回放与战绩分析接口](docs/回放与战绩分析接口.md) | REP、统计、公开账号、本地模型、外部 LLM 和 Skill |
| [战术绘制接口](docs/战术绘制接口.md) | 地图底图、图元、动画、文件格式和联机协议 |
| [舰历对决架构](docs/开发维护手册.md#舰历对决) · [分区与地图规则](docs/舰历对决战区规则.md) · [制作规格](docs/舰历对决制作规格.md) · [界面美术复核](docs/舰历对决界面美术复核.md) | 账号与牌桌数据流、好友房协议、演习港背景和实机截图 |
| [跨网战术室服务端](docs/跨网战术室服务端.md) | Windows 服务端及公网映射 |
| [更新说明](CHANGELOG.md) · [第三方鸣谢](THIRD_PARTY_NOTICES.md) | 已发布版本、资源和许可 |

## 安装与更新

从 [GitHub Releases](https://github.com/NHblock714/wows-training/releases/latest) 获取 Windows x64 安装包。首次启动后创建本地资料库，在「客户端设置 → 版本更新」可检查和下载更新。AI 服务由使用者在「AI 连接」配置。

源码构建使用 Windows 和 Python 3.13。先从对应发行页下载 `WOWSTraining-0.40.2-win64-distribution.zip`，再用发行页的 SHA-256 还原运行资料。还原后可直接启动源码，也可使用 PyInstaller 构建。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\.venv\Scripts\python.exe tools/restore_runtime_assets.py <便携包路径> --sha256 <发行页给出的SHA256>
.\.venv\Scripts\python.exe desktop_launcher.py
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm WOWSTraining.spec
```

还原脚本会核验便携包并恢复映射、舰历牌桌媒体、模型与参考资料。公开源码和运行资料来自同一发行版本。便携包和安装包的构建入口见维护手册。

## 鸣谢

- Replay 文件结构及基础解析依赖参考 `replay_unpack`、`wows-replays` 和 `minimap-renderer` 等项目。
- 本地开火与走位推理使用 WoWSP-D1 的上游权重。模型源码、使用范围和许可见 [模型说明](decision_models/NOTICE.md) 与 [权重说明](decision_models/WEIGHTS-NOTICE.md)。
- 公开战绩使用 Wargaming 数据，部分 PR 基准和单舰榜单来自 WoWS Numbers。F1 WOWS 提供了部分历史统计、成就规则和设计参考。完整来源及对应文件在 [第三方鸣谢](THIRD_PARTY_NOTICES.md)。
