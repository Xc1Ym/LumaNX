# LumaNX 0.5.1

## Changes

- **Smaller download and install.** The DMG falls from 147 MB in 0.4.8 to 85 MB (−42%) and the installed app from 370 MB to 186 MB (−50%), even though this release also bundles a larger engine snapshot. The 88 MB bundled .NET 10 runtime is gone: the engine's metadata reader is now published as a stripped ARM64 NativeAOT executable while the app is packaged, with its .NET license and third-party notices bundled beside it. The conversion backend keeps only the offline packages it actually uses, the packaged engine omits upstream documentation, tests and per-game notes, its universal shader tools are thinned to ARM64 before signing, and unused CPython test modules plus a duplicate `libzstd` are dropped. On unchanged engine content the packaging changes cut the DMG by about 60%; the larger shader manifests in the new engine snapshot account for most of what remains.
- **Bundled engine update.** The engine advances from `44a88f4` to `39c1835` (57 upstream commits): new and refreshed game profiles, NVN fixes for sparse textures, mapped-range invalidation, color feedback and presentation in external fullscreen, an HID fallback for silent virtual controllers, and movie frame-rate propagation. [Compare upstream commits](https://github.com/seedds/nxnative/compare/44a88f4c52191a259d43583090ea6d99ac4527b6...39c183536b3e58aeb1727deb107f32efe5810c06)

## Installation and validation

Download **LumaNX-0.5.1-arm64.dmg** and compare its SHA-256 with the one below. Quit LumaNX and any active tasks before replacing the app. Prepare a game again to apply the new engine to its runtime and shader files.

Requires Apple Silicon and macOS 26 or later. The app uses ad-hoc signing and is distributed without notarization. Preparing games requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow checks controller and engine regressions, Swift and Worker tests, a synthetic unsigned iOS package, app signatures, DMG contents, runtime relocation, and that the packaged reader runs without a .NET runtime or SDK. Full-game and iOS-device compatibility remain unverified.

---

## 中文说明

- **安装包与安装体积缩小。** DMG 由 0.4.8 的 147 MB 降至 85 MB（−42%），安装后的应用由 370 MB 降至 186 MB（−50%），且本次同时内置了更大的引擎快照。88 MB 的内置 .NET 10 运行时已移除：引擎的元数据读取工具在打包时发布为裁剪符号的 ARM64 NativeAOT 可执行文件，其 .NET 许可与第三方声明随附在旁。转换后端仅保留实际使用的离线依赖，打包副本省略上游文档、测试与各游戏说明，通用着色器工具在签名前裁剪为 ARM64，并清理未使用的 CPython 测试模块与重复的 `libzstd`。对相同引擎内容，打包优化可再缩减约 60%；当前体积主要来自新引擎快照中更大的着色器清单。
- **内置引擎更新。** 引擎由 `44a88f4` 更新至 `39c1835`（上游 57 个提交）：新增与更新多款游戏配置，修复 NVN 稀疏纹理、映射区间失效、颜色反馈及外接全屏呈现，为无信号的虚拟手柄增加 HID 回退，并传递影片帧率。 [查看上游提交](https://github.com/seedds/nxnative/compare/44a88f4c52191a259d43583090ea6d99ac4527b6...39c183536b3e58aeb1727deb107f32efe5810c06)

下载 **LumaNX-0.5.1-arm64.dmg**，用下方 SHA-256 校验。替换前请退出璃游和正在执行的任务。重新准备游戏后，新引擎才会应用到该游戏的运行时和着色器文件。

需要 Apple Silicon 和 macOS 26 或以上。安装包采用 ad-hoc 签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台和 XcodeGen。

标签流水线在发布前完成原生手柄与引擎回归、Swift 与 Worker 测试、合成未签名 iOS 包、应用签名、DMG 内容、运行库搬移，以及读取工具在无 .NET 运行时与 SDK 环境下的启动校验。完整游戏流程与 iOS 真机仍待验收。
