# 本地开发约定

- 在干净的项目目录中运行[构建和检查](README.md)。管理器代码在 `manager/` 维护，Python SDK 直接使用这份运行时源码构建平台 wheel。
- 管理器自有贡献采用 MIT。SDK 和第三方组件的许可边界见 [LICENSES.md](LICENSES.md)。
- 管理器版本由 `VERSION` 与管理器的 npm 元数据共同记录。SDK 版本同时核对根 `pyproject.toml`、JS 包和锁文件、NuGet 项目、示例项目和 Windows CLI 清单。
- 变更接口时同步更新示例和测试。请勿把本地数据、依赖目录、令牌、安装包或调试日志带入源码。当前工程只做本地构建与验证。
