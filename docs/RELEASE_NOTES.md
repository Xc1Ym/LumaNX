# LumaNX 0.4.7

## Changes

- **Bundled nxnative update.** The engine advances from `80f2749` to `cf43fe4`. The import applies SDK guards for the updated MetalFX code. [Compare upstream commits](https://github.com/seedds/nxnative/compare/80f27491457d507be5bbe5a1be8da3a9fb2ddd19...cf43fe45043c0144a7f3650f6d15ebb3934b5d87)
- **Game preparation.** Registered NVN builds generate and verify their shader tables during preparation when the engine ships the profile without those tables. LumaNX also installs the engine's compressed pipeline prewarm list when available.
- **Legacy Mac builds.** Use **Prepare game** when upgrading an older Breath of the Wild build to the bundled engine. Legacy migration requires an engine with a reference shader map for comparison.

## Installation and validation

Download **LumaNX-0.4.7-arm64.dmg** and verify the SHA-256 shown on the GitHub release. Quit the app and active tasks before replacing the application. Prepare games again to apply the new engine to their runtime and shader artifacts.

Requires Apple Silicon and macOS 26+. Packages use **ad-hoc signing** and are distributed without notarization. Game preparation requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow runs Python and Swift regression tests, native controller and engine checks, Metal diagnostics, unsigned synthetic iOS packaging, portable runtime bundling, app signing, DMG and source audits, and runtime relocation before publishing the DMG. Full-game and iOS-device compatibility still need real-world testing. NUP and directory imports use registered game profiles. The package includes the launcher and dependencies under their respective licenses and excludes games, keys, firmware and player data.

---

## 中文说明

- **更新内置 nxnative。** 引擎从 `80f2749` 更新至 `cf43fe4`。同步时为新版 MetalFX 调用补上 SDK 兼容处理。[查看上游提交对比](https://github.com/seedds/nxnative/compare/80f27491457d507be5bbe5a1be8da3a9fb2ddd19...cf43fe45043c0144a7f3650f6d15ebb3934b5d87)
- **游戏准备。** 如果引擎的已适配 NVN 游戏配置未附带着色器表，启动器会在准备阶段生成并校验，同时安装引擎提供的压缩管线预热清单。
- **旧版 Mac 构建。** 如果要将已有《旷野之息》构建升级至内置引擎，请使用**准备游戏**重新构建。旧版迁移需要引擎提供可供比对的着色器映射。

下载 **LumaNX-0.4.7-arm64.dmg**，按 GitHub Release 页面给出的 SHA-256 校验，退出应用及任务后替换应用。重新准备游戏后，新的引擎会应用于运行时和着色器产物。

要求 Apple Silicon、macOS 26 及以上。安装包采用临时签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台与 XcodeGen。

标签流水线在发布前完成 Python 和 Swift 回归、原生手柄与引擎检查、Metal 诊断、合成未签名 iOS 包、运行库封装、应用签名、DMG 和源码审计及搬移校验。完整游戏流程与 iOS 真机仍待验收。NUP 与目录导入使用已登记的游戏配置。安装包包含启动器及其依赖，保留各自许可，不附带游戏、密钥、固件或玩家数据。
