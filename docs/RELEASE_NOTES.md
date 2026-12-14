# LumaNX 0.4.8

## Changes

- **Game imports.** Choose which contents to import from supported NUP files. A NUP for a title already in the library can become an independent Mac installation with its own cache, runtime, and saves. Start fresh or copy the existing save once. The import preview flags duplicate and older versions for ordinary imports.
- **Storage and NAS.** Settings now shows library disk usage and a read-only cleanup preview. LumaNX can compact rebuild caches, reclaim unreferenced cache objects, and remove superseded local builds after a successful rebuild when enabled. Managed sources can move to NAS while an existing prepared Mac runtime remains available offline.
- **Launcher.** Download and verify updates from within the app. Game Details shows source files and the engine revision. Game language follows macOS when no default is set, and missing cover downloads are opt-in.
- **Game preparation.** Updated bundled nxnative from `cf43fe4` to `44a88f4`. Restored derived profiles for supported NSP/XCI inputs and improved compatibility with current shader metadata and MetalFX output on macOS 26. [Compare upstream commits](https://github.com/seedds/nxnative/compare/cf43fe45043c0144a7f3650f6d15ebb3934b5d87...44a88f4c52191a259d43583090ea6d99ac4527b6)

## Installation and validation

Download **LumaNX-0.4.8-arm64.dmg** and compare its SHA-256 with the one below. Quit LumaNX and any active tasks before replacing the app. Prepare a game again to apply the new engine to its runtime and shader files.

Requires Apple Silicon and macOS 26 or later. The app uses ad-hoc signing and is distributed without notarization. Preparing games requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow checks controller and engine regressions, Swift and Worker tests, a synthetic unsigned iOS package, app signatures, DMG contents, and runtime relocation. Full-game and iOS-device compatibility remain unverified.

---

## 中文说明

- **游戏导入。** 支持选择导入 NUP 中的部分内容。同一游戏的 NUP 可在 Mac 上独立安装，使用单独的构建缓存、运行时和存档。可开新档，也可从已有安装复制一次存档。普通导入的预览会提示重复或较旧的版本。
- **存储与 NAS。** 设置中新增游戏库占用报告和只读清理预览。启动器可压实构建缓存、清理未引用对象，并在开启对应选项后于重建成功时清理旧构建。托管源可移至 NAS，已准备好的 Mac 运行时仍可在离线时使用。
- **启动器。** 支持在应用内下载和校验更新。详情页显示源文件和引擎修订版本。未选默认游戏语言时跟随 macOS，可自行开启缺失封面下载。
- **游戏准备。** 内置 nxnative 由 `cf43fe4` 更新至 `44a88f4`。恢复了受支持的 NSP/XCI 派生配置，并改善与新版着色器元数据及 macOS 26 MetalFX 输出的兼容性。 [查看上游提交](https://github.com/seedds/nxnative/compare/cf43fe45043c0144a7f3650f6d15ebb3934b5d87...44a88f4c52191a259d43583090ea6d99ac4527b6)

下载 **LumaNX-0.4.8-arm64.dmg**，用下方 SHA-256 校验。替换前请退出璃游和正在执行的任务。重新准备游戏后，新引擎才会应用到该游戏的运行时和着色器文件。

需要 Apple Silicon 和 macOS 26 或以上。安装包采用 ad-hoc 签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台和 XcodeGen。

发布流水线会检查手柄与引擎回归、Swift 和 Worker 测试、合成未签名 iOS 包、应用签名、DMG 内容及运行时搬移。完整游戏流程与 iOS 真机兼容性仍待验证。
