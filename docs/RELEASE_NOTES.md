# LumaNX 0.5.3

## Changes

- **Compressed RomFS images open again.** The 0.5.2 installer omitted the library name the game host uses to load Zstandard. This could make a valid image appear incomplete (`errno=45`). If you saw this error, replace the app and retry the existing image before rebuilding it. (#87, #88)
- **Incremental NUP updates.** LumaNX now checks required resources after applying additions and deletions across package layers. When importing selected packages, it warns if a required base game or earlier update is missing. DLC extraction works with both the old and new packers. (#89)
- **Updated nxnative.** The bundled snapshot advances to [a1a3d157](https://github.com/seedds/nxnative/commit/a1a3d15728239db248283960b216aba11e366115), with 153 new game profiles since 0.5.2. Prepare existing games again to apply engine changes. A profile alone does not guarantee compatibility with every game version.

## Installation and validation

Download **LumaNX-0.5.3-arm64.dmg** and compare its SHA-256 with the one below. Finish or cancel active tasks and quit LumaNX before replacing the app.

Requires Apple Silicon and macOS 26 or later. The app uses ad-hoc signing and is distributed without notarization. Preparing games requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow checks controller and engine regressions, Swift and Worker tests, a synthetic unsigned iOS package, app signatures, DMG contents, runtime relocation, and offline startup of the bundled reader. It also checks the Zstandard decoder and its five required symbols after moving the app. Full gameplay and physical iOS devices have not been tested.

---

## 中文说明

- **修复压缩 RomFS 启动失败。** 0.5.2 安装包缺少游戏启动时加载 Zstandard 所需的库文件别名，可能把完整的镜像误报为“复制不完整”（`errno=45`）。如果遇到这个错误，请先替换应用，用原镜像重试，无需先重建镜像。（#87、#88）
- **支持 NUP 增量更新。** 璃游会按照更新顺序合并新增和删除的内容，再检查所需资源。按包选择导入时，如果漏选了依赖的本体或前置更新，璃游会提示补选。DLC 提取也已兼容新旧两版打包工具。（#89）
- **更新内置 nxnative。** 引擎更新至 [a1a3d157](https://github.com/seedds/nxnative/commit/a1a3d15728239db248283960b216aba11e366115)，较 0.5.2 新增 153 个游戏配置。已有游戏需重新准备才能应用引擎变化。具体兼容性仍取决于游戏版本。

## 安装与验证

下载 **LumaNX-0.5.3-arm64.dmg**，用下方 SHA-256 校验。替换应用前，请先完成或取消正在执行的任务，再退出璃游。

需要 Apple Silicon Mac 和 macOS 26 或以上。安装包采用 ad-hoc 签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台和 XcodeGen。

发布流程会运行手柄与引擎回归测试、Swift 与 Worker 测试，检查合成的未签名 iOS 包、应用签名、DMG 内容、运行库搬移及内置读取器离线启动。应用搬移后还会加载 Zstandard 解码库并检查五个必需的函数。未验证完整游戏流程及 iOS 真机兼容性。
