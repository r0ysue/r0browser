# 本地开发约定

- 在干净的项目目录中运行[构建和检查](docs/development.md)。管理器代码在 `manager/` 维护，Python SDK 直接使用这份运行时源码构建平台 wheel。
- 管理器自有贡献采用 MIT。SDK 和第三方组件的许可边界见 [LICENSES.md](LICENSES.md)。
- 管理器版本由 `VERSION` 与管理器的 npm 元数据共同记录。SDK 版本同时核对根 `pyproject.toml`、JS 包和锁文件、NuGet 项目、示例项目和 Windows CLI 清单。
- 变更接口时同步更新示例和测试。请勿把本地数据、依赖目录、令牌、安装包或调试日志带入源码。
- 分支提交和 PR 只运行检查。推送与 SDK 版本一致的 `vX.Y.Z` 标签会触发 npm、PyPI、NuGet 公开发布。账号绑定、演练和发版步骤见[三平台自动发布配置单](docs/sdk-publishing.md)。

## 源码与资源

管理器、共享运行时、CLI 和三个 SDK 在本仓库维护。上层应用可以按提交引用本仓库，客户端构建本身没有上层仓库依赖。请在这里提交修复，并在上层应用的集成测试通过后更新依赖版本。

管理器的品牌色源文件为 [design/brand-tokens.json](design/brand-tokens.json)。运行 `python scripts/sync-brand.py` 生成 CSS，随后运行 `python scripts/sync-brand.py --check` 验证。客户端构建也会执行这项检查。界面和平台字体已经包含在仓库中。仅在更新字体时使用 `scripts/fetch-manager-fonts.py` 和 `scripts/build-platform-fonts.py`，并同步核对第三方声明。
