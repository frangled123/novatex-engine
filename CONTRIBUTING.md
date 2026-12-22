# Contributing to NovaTeX

Independent engine development has ended. The steps below document how experiments were reviewed. There is no active feature roadmap or scheduled review of new patches.

See the [original cases](reproductions/README.md) for inputs and controls. If you reproduce an observation independently, check the relevant project's current version and contribution rules before sharing it. The [charter](docs/charter.zh-CN.md), [engineering plan](docs/design.zh-CN.md) and [roadmap](docs/roadmap.zh-CN.md) describe the original scope.

## Historical review process

1. Pick one reproducible problem. State the upstream commit or TeX Live release, OS, CPU architecture, relevant packages, expected output and what was observed.
2. Provide a small self-contained input you may redistribute. Remove local paths, user information, proprietary fonts and real manuscripts.
3. Include a negative control that detects the regression. Run the [reference checks](docs/development.md) and report the results. Describe features that remain untested.
4. Separate measurement, behavior changes and performance experiments. For each engine change provide a way to disable it. Explain dependency invalidation, platform limits, memory costs and fallback behavior.
5. Submit the source and reproduction commands. Identify third-party files and licenses. New original contributions use GPL-2.0-or-later.

Report potential security problems privately to the repository owner. Keep public issues limited to non-sensitive reproductions.

独立引擎研发已结束。以上流程仅供回顾。复核历史结果可从[中文案例指南](reproductions/README.zh-CN.md)开始。
