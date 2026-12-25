# R0Browser 三平台自动发布配置单

交给 GitHub 仓库管理员和三个包平台的维护者。请先完成账号绑定，再由获准的维护者推送版本标签。不要把登录密码、验证码或 API Key 发给其他人。

## 工作方式

| 操作 | 结果 |
| --- | --- |
| 推送普通分支或创建、更新 PR | [SDK checks](https://github.com/r0ysue/r0browser/actions/workflows/ci.yml) 运行测试，无发布权限 |
| 在 [SDK release](https://github.com/r0ysue/r0browser/actions/workflows/release.yml) 选择 main，点击 Run workflow | 运行测试、验证官网运行时、生成三个平台的包，上传到本次运行的 Artifacts，保留 14 天。发布任务跳过 |
| 新建并推送形如 `v0.3.0` 的 SDK 标签 | 测试和全部构建通过后，使用 GitHub OIDC 自动发布到 npm、PyPI、NuGet |

版本标签必须与三个 SDK 版本完全相同。桌面版版本号由根目录的 `VERSION` 单独维护，请用 `manager-v*` 区分桌面标签。此流程不创建 GitHub Release，也不更新官网。

## 1. 统一填写的 GitHub 信息

| 平台 | 包名 | Owner / User | Repository | Workflow filename | Environment |
| --- | --- | --- | --- | --- | --- |
| npm | `r0browser` | `r0ysue` | `r0browser` | `release.yml` | `npm` |
| PyPI | `r0browser` | `r0ysue` | `r0browser` | `release.yml` | `pypi` |
| NuGet | `R0Browser` | `r0ysue` | `r0browser` | `release.yml` | `nuget` |

仓库地址为 [github.com/r0ysue/r0browser](https://github.com/r0ysue/r0browser)。三处工作流文件名均只填 `release.yml`，省略目录。保留上表的大小写。

## 2. GitHub 管理员

- [ ] 在 [Settings → Environments](https://github.com/r0ysue/r0browser/settings/environments) 创建 `npm`、`pypi`、`nuget` 三个环境。建议每个环境的 Deployment branches and tags 都选择 **Selected branches and tags**，添加类型为 **Tag** 的 `v*.*.*` 规则。希望无人值守时不要设置必需审批人。
- [ ] 在 [Settings → Secrets and variables → Actions → Variables](https://github.com/r0ysue/r0browser/settings/variables/actions) 新建 **Repository variable** `NUGET_USER`，值为下一节所用 nuget.org 个人账号的用户名。不要填邮箱、组织名或 API Key。缺少此变量时，三个发布任务都会停止。
- [ ] 在 [Settings → Rules → Rulesets](https://github.com/r0ysue/r0browser/settings/rules) 建议为 `v*.*.*` 创建启用状态的标签规则集。限制标签的创建、更新和删除，允许指定发布维护者绕过规则。只对已审核的提交打标签。
- [ ] 不需要创建长期 npm、PyPI、NuGet 发布令牌。工作流只给三个发布任务授予 `id-token: write`。

参考 [GitHub 部署环境](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)和[标签规则集](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository)。

## 3. 三个平台的账号维护者

### PyPI

- [ ] 使用正式 PyPI 账号，完成邮箱验证和双因素认证。首次发布前进入 [Account settings → Publishing](https://pypi.org/manage/account/publishing/)，选择 GitHub，添加 **pending publisher**。按上表填写项目名、所有者、仓库、文件名和环境。首次成功上传 wheel 时创建项目。
- [ ] 若账号已拥有该项目，在项目的 **Manage → Publishing** 中添加相同配置即可。待发布授权不会预留包名。[PyPI 官方说明](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)

### NuGet

- [ ] 登录 [nuget.org → Trusted Publishing](https://www.nuget.org/account/trustedpublishing)，新增 GitHub 策略，策略名可用 `r0browser-sdk`。选择实际的包所有者，按上表填写 GitHub 信息。授权范围包含创建新包和发布已有包的新版本，包名匹配 `R0Browser`。
- [ ] 将登录账号的 **Profile username** 告知 GitHub 管理员填入 `NUGET_USER`。如策略显示临时激活，请在 7 天内完成首次发布，过期可重新激活。[NuGet 官方说明](https://learn.microsoft.com/en-us/nuget/nuget-org/trusted-publishing)

### npm

- [ ] 先确认包名归属。若 npm 上尚无该包，需要维护者从已验证的 tgz 进行一次交互式首发。**下方 npm publish 命令会立即公开发布**，请在首发获批后操作。已有包且持有管理权限时，跳过此步骤。
- [ ] 在 [SDK release](https://github.com/r0ysue/r0browser/actions/workflows/release.yml) 手动运行准备发布的提交，确认测试和全部构建成功。从该次运行下载 **npm-sdk**，解压外层 ZIP，保留里面的 tgz。用启用了双因素认证的 npm 账号在 tgz 所在目录执行以下命令。示例版本为 `0.3.0`。

```sh
npm login --registry=https://registry.npmjs.org
npm whoami --registry=https://registry.npmjs.org
npm publish ./r0browser-0.3.0.tgz --registry=https://registry.npmjs.org --access public --ignore-scripts
```

- [ ] 在 [npm 包页面](https://www.npmjs.com/package/r0browser) 进入 **Settings → Trusted publishing → GitHub Actions**，按上表填写，允许直接运行 **npm publish**。只允许暂存会阻止自动发布。
- [ ] npm 新建授权须在 2 天内完成第一次可信发布。手动首发后的同版本标签会核对 SHA-512 并跳过相同的包，这一步不会激活 npm 授权。因此建议在下一个新版本准备好时绑定，如授权已过期则删除失效配置并重新添加。[npm 首发说明](https://docs.npmjs.com/creating-and-publishing-unscoped-public-packages/) · [可信发布说明](https://docs.npmjs.com/trusted-publishers/)

## 4. 版本维护者每次发版

1. 更新 `pyproject.toml`、`packages/js/package.json`、`packages/js/package-lock.json`、`packages/dotnet/src/R0Browser/R0Browser.csproj` 和 `examples/dotnet/Example.csproj` 的 SDK 版本。将对应 Windows CLI ZIP 放到官网 `https://www.r0browser.com/cli-packages/`，并同步 `packages/js/src/windows-runtime.json` 中的文件名和实际摘要。
2. 先运行 `python scripts/release.py version` 和 `python scripts/release.py runtime`。提交变更，在 GitHub 手动运行一次 **SDK release**，核对提交 SHA 以及 npm、NuGet 和 5 个平台共 20 个原生 wheel 的构建结果。
3. 正式发布时从同一已验证提交创建标签。以下示例将触发公开发布，请把占位符换成实际 SHA，并按实际版本修改标签。

```sh
git tag -a v0.3.0 <已验证的提交SHA> -m "R0Browser SDK 0.3.0"
git push origin refs/tags/v0.3.0
```

4. 打开 [Actions](https://github.com/r0ysue/r0browser/actions/workflows/release.yml) 核对三个发布任务，再到 [npm](https://www.npmjs.com/package/r0browser)、[PyPI](https://pypi.org/project/r0browser/) 和 [NuGet](https://www.nuget.org/packages/R0Browser) 确认版本。包索引可能需要几分钟更新。

三个平台各自提交，可能部分成功。授权或网络问题修复后，从原标签触发的运行选择 **Re-run failed jobs**，复用已验证的产物。手动 Run workflow 只会演练。已公开的同版本内容不可覆盖，内容有变化时请递增版本。
