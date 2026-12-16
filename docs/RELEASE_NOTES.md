# LumaNX 0.5.2

## Changes

- **Custom game covers.** Right-click a game cover in the library list or game details header and choose **Change Cover…** to pick a PNG or JPEG image. LumaNX crops and scales it to a 256×256 JPEG stored separately as `cover-custom.jpg` and preferred over package or downloaded artwork, so re-importing the same package preserves your choice. Works even when cover downloads are disabled. (#84)
- **Reliable task pause and cancel.** Fixed an issue where pausing a running task failed with Cocoa error 3584 and cancelling could fail silently because the bundled Python framework launcher `exec`s `Python.app`, advancing the kernel PID generation. LumaNX now verifies process continuity using the process start time and audit token fields before refreshing the token, reports undelivered cancellations instead of leaving tasks stuck in cancelling, and keeps cancellation retryable. (#85)

## Installation and validation

Download **LumaNX-0.5.2-arm64.dmg** and compare its SHA-256 with the one below. Quit LumaNX and any active tasks before replacing the app.

Requires Apple Silicon and macOS 26 or later. The app uses ad-hoc signing and is distributed without notarization. Preparing games requires full Xcode with Metal. IPA export also requires the iOS platform and XcodeGen.

The release workflow checks controller and engine regressions, Swift and Worker tests, a synthetic unsigned iOS package, app signatures, DMG contents, runtime relocation, and that the packaged reader runs without a .NET runtime or SDK. Full-game and iOS-device compatibility remain unverified.

---

## 中文说明

- **自定义游戏封面。** 在游戏库列表或游戏详情顶部右键点击封面并选择**更换封面…**，即可选用本地 PNG 或 JPEG 图片。璃游会将其裁切缩放为 256×256 JPEG 并单独保存为 `cover-custom.jpg`，优先于游戏包内置或在线下载的封面显示，重复导入同一游戏包不会覆盖自定义封面；未开启自动下载封面时同样可用。（#84）
- **修复任务暂停与取消失效。** 修复内置 Python 框架启动器在启动后立即 `exec` 到 `Python.app` 导致内核 PID 代际递增，从而引起暂停任务报 Cocoa error 3584、取消任务静默失效的问题。现在通过进程启动时间与 audit token 字段校验进程连续性后再刷新令牌，并在取消信号未送达时明确报错且保留可重试状态。（#85）

下载 **LumaNX-0.5.2-arm64.dmg**，用下方 SHA-256 校验。替换前请退出璃游和正在执行的任务。

需要 Apple Silicon 和 macOS 26 或以上。安装包采用 ad-hoc 签名，尚未公证。准备游戏需完整 Xcode 与 Metal，导出 IPA 另需 iOS 平台和 XcodeGen。

标签流水线在发布前完成原生手柄与引擎回归、Swift 与 Worker 测试、合成未签名 iOS 包、应用签名、DMG 内容、运行库搬移，以及读取工具在无 .NET 运行时与 SDK 环境下的启动校验。完整游戏流程与 iOS 真机仍待验收。
