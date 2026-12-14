# LumaNX 0.5.1

## Changes

- **Much smaller download.** The DMG falls from about 104 MB to about 40 MB, and the installed app from about 285 MB to about 117 MB, with no feature removed. The bundled .NET 10 runtime is gone: the engine's metadata reader is now published as a stripped ARM64 NativeAOT executable while the app is packaged, and its .NET license and third-party notices stay bundled beside it. The conversion backend keeps only the offline packages it actually uses, the packaged engine omits upstream documentation, tests and per-game notes, its universal shader tools are thinned to ARM64 before signing, and unused CPython test modules plus a duplicate `libzstd` are dropped.
- **Bundled engine update.** The engine advances from `44a88f4` to `39c1835` (57 upstream commits): new and refreshed game profiles, NVN fixes for sparse textures, mapped-range invalidation, color feedback and presentation in external fullscreen, an HID fallback for silent virtual controllers, and movie frame-rate propagation. [Compare upstream commits](https://github.com/seedds/nxnative/compare/44a88f4c52191a259d43583090ea6d99ac4527b6...39c183536b3e58aeb1727deb107f32efe5810c06)

## Installation and validation

Download **LumaNX-0.5.1-arm64.dmg** and compare its SHA-256 with the one below. Quit LumaNX and any active tasks before replacing the app. Prepare a game again to apply the new engine to its runtime and shader files.

Requires Apple Silicon and macOS 26 or later. The app uses ad-hoc signing and is distributed without notarization. Preparing games requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow checks controller and engine regressions, Swift and Worker tests, a synthetic unsigned iOS package, app signatures, DMG contents, runtime relocation, and that the packaged reader runs without a .NET runtime or SDK. Full-game and iOS-device compatibility remain unverified.

---

## 中文说明

- **安装包大幅缩小。** DMG 由约 104 MB 降至约 40 MB，安装后的应用由约 285 MB 降至约 117 MB，功能没有删减。应用不再内置 .NET 10 运行时：引擎的元数据读取工具在打包时发布为裁剪符号的 ARM64 NativeAOT 可执行文件，其 .NET 许可与第三方声明仍随附在旁。转换后端仅保留实际使用的离线依赖，打包副本省略上游文档、测试与各游戏说明，通用着色器工具在签名前裁剪为 ARM64，并清理未使用的 CPython 测试模块与重复的 `libzstd`。
- **内置引擎更新。** 引擎由 `44a88f4` 更新至 `39c1835`（上游 57 个提交）：新增与更新多款游戏配置，修复 NVN 稀疏纹理、映射区间失效、颜色反馈及外接全屏呈现，为无信号的虚拟手柄增加 HID 回退，并传递影片帧率。 [查看上游提交](https://github.com/seedds/nxnative/compare/44a88f4c52191a259d43583090ea6d99ac4527b6...39c183536b3e58aeb1727deb107f32efe5810c06)

下载 **LumaNX-0.5.1-arm64.dmg**，用下方 SHA-256 校验。替换前请退出璃游和正在执行的任务。重新准备游戏后，新引擎才会应用到该游戏的运行时和着色器文件。

需要 Apple Silicon 和 macOS 26 或以上。安装包采用 ad-hoc 签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台和 XcodeGen。

标签流水线在发布前完成原生手柄与引擎回归、Swift 与 Worker 测试、合成未签名 iOS 包、应用签名、DMG 内容、运行库搬移，以及读取工具在无 .NET 运行时与 SDK 环境下的启动校验。完整游戏流程与 iOS 真机仍待验收。
