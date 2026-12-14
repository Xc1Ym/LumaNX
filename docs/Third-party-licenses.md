# Third-party components and copyright

LumaNX's launcher and original icon use the MIT License, Copyright © 2026 LumaDock contributors. Third-party components retain their own licenses. This license grants no rights to Nintendo games, firmware, keys, trademarks or other rights holders' material.

## Bundled engine acknowledgements

Special thanks to [nxnative](https://github.com/seedds/nxnative) (MIT, Copyright © 2026 jhaizhou). The pinned source snapshot and shader translator are bundled in `Engine/nxnative`, together with upstream LICENSE and dependency notices. A LibHac metadata reader is compiled on the app builder and included under `Engine/reader`. `Engine/nxnative/manifest.json` records the upstream revision, hashes and local controller adaptation. Engine screenshots are excluded. The snapshot retains the licenses for Ryujinx / Spv.Generator, libvpx, stb_vorbis and Vulkan headers under `dm/third_party`. We also thank [d2r-mobile](https://github.com/jhaizhou-ops/d2r-mobile) and [MacNativeGames](https://github.com/ly05010419/MacNativeGames). LumaNX’s metadata bridge is in `Worker/NspMetadata.cs`.

## SAK-Mac conversion integration

Conversion command orchestration and machine-readable / tqdm progress parsing are adapted from [SAK-Mac](https://github.com/ggaoph-lab/SAK-Mac), Copyright (c) 2026 ggaoph-lab, at commit `c8e0baa59a168d9efaa0b556af70e0a08bda51de`. The complete upstream [MIT notice](licenses/SAK-Mac-LICENSE.txt) is retained in source and bundled documentation.

[NSC_BUILDER](https://github.com/julesontheroad/NSC_BUILDER) (`e9083e83383281bdd9e167d3141163dcc56b6710`, MIT) and [nsz](https://github.com/nicoboss/nsz) (`4aea60e8ea7cb1099f286fc57cc7aade6338f32c`, MIT) are included under `Runtime/converter`. NSC_BUILDER includes SAK-Mac's Python 3.11+ / macOS patch and LumaNX's offline-import patch; each upstream license and patch is in `Runtime/converter/licenses`. Keys are never bundled, and NSC_BUILDER runs from a private temporary snapshot.

Pinned offline Python dependencies and their exact source URLs/hashes are listed in `Runtime/converter/manifest.json`. Their original license/notice files remain in each package's `.dist-info` metadata. Dependencies include MPL-2.0 components enlighten, jinxed, prefixed and tqdm (also MIT). Corresponding unmodified source distributions for these components are included in `Runtime/converter/sources`; their licenses apply to those components. The conversion backends run as separate Python processes. `scripts/bundle_converter.py` and `requirements-conversion.txt` describe the collection process; no backends are fetched while using the app.

## Bundled generic dependencies

CPython (PSF License), Capstone (BSD), lz4 (BSD), fontTools (MIT), SPIRV-Cross (Apache-2.0), Zstandard (BSD option), [zbic](https://github.com/kinnay/zbic) (GPL-2.0), and their runtime dependencies retain their license texts in `Runtime/licenses` and package metadata. Exact versions are recorded in `Runtime/versions.json`. The unmodified zbic source archive, its SHA-256 and source URL are retained in `Runtime/sources`; its license is in `Runtime/licenses/zbic-LICENSE.txt`. The engine reader (`Engine/reader/nx_extract`) and shader translator (`dmsh_xlate`) are standalone NativeAOT arm64 executables that statically include the .NET runtime (MIT and third-party notices, retained in `Engine/reader/dotnet-LICENSE.txt` and `Engine/reader/dotnet-ThirdPartyNotices.txt`); no separate .NET runtime is bundled, and the .NET SDK is installed separately when building from source.

Apple Xcode, Metal compiler components and fonts are not redistributed. LumaNX includes no games, updates, DLC, firmware, keys, game artwork, saves or player caches. It is not affiliated with, sponsored by or endorsed by Nintendo or game publishers. Import only content you are authorized to use.
