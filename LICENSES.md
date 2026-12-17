# 许可范围

| 路径 | 适用范围 |
| --- | --- |
| `manager/` 的自有源码、测试和窗口宿主，根目录 `setup-manager.*`、`start-manager.*` 及其调用的 `scripts/build_local.py` | [MIT](manager/LICENSE) |
| 管理器字体及第三方依赖 | [管理器第三方说明](manager/THIRD_PARTY_NOTICES.md) |
| `packages/python/`、`packages/js/`、`packages/dotnet/` 的 SDK 与 CLI 自有部分 | 延续原项目专有许可。另见 [.NET 许可](packages/dotnet/license.txt) |
| 已标明上游来源的移植代码 | [第三方声明及 MIT 许可](THIRD_PARTY_NOTICES.md) |
| 浏览器内核、云端服务、品牌资源 | 不纳入本次管理器 MIT 授权 |

Python wheel 同时包含 SDK 和编译后的管理器运行时。管理器模块沿用 MIT 许可，打包时保留其许可文本。此清单仅界定本地工程中已确定的授权范围。
