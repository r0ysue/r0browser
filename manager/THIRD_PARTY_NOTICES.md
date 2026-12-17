# 管理器第三方组件

[MIT 许可](LICENSE)覆盖管理器自有代码。以下资源保留各自的许可。

| 资源 | 来源与许可 |
| --- | --- |
| Inter 可变字体，7 个分片 | `@fontsource-variable/inter@5.3.0`，[版权及 OFL 1.1 文本](public/licenses/inter-OFL.txt) |
| Noto Sans SC 可变字体，101 个分片 | `@fontsource-variable/noto-sans-sc@5.3.1`，[版权及 OFL 1.1 文本](public/licenses/noto-sans-sc-OFL.txt) |
| 平台字体 | [TeX Gyre 说明](fonts/TeX-Gyre-README.txt)和 [GUST 字体许可](fonts/GUST-FONT-LICENSE.txt) |

界面字体来自上表两个指定版本的 npm 包，已按文件核对。Vite 将 `public/licenses/` 原样带入 `dist/licenses/`。平台字体相关文件与 Python 运行时一起打包。对外分发前需单独确认衍生字体名称和品牌资产使用范围。

## 前端运行依赖

[前端依赖许可汇编](public/licenses/frontend-dependencies.txt)包含 [npm 锁文件](package-lock.json) 中全部五个生产依赖的版权声明和许可原文。Vite 构建后，该文件位于 `dist/licenses/frontend-dependencies.txt`。

| 组件 | 版本 | 许可 |
| --- | --- | --- |
| React、React DOM | 19.1.1 | MIT |
| scheduler | 0.26.0 | MIT |
| lucide-react | 0.468.0 | ISC，含源自 Feather 的 MIT 许可部分 |
| qrcode.react | 4.2.0 | ISC，含 Project Nayuki 的 MIT 许可二维码生成库 |

升级依赖后，请对照锁文件和已安装包中的 `LICENSE` 更新汇编，核对组件内嵌的第三方声明。Python 运行依赖见 [requirements.txt](requirements.txt) 和 [requirements-macos.txt](requirements-macos.txt)。分发桌面应用时还需随附实际打包的运行时及其依赖声明。
