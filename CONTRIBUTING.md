# Contributing to NovaTeX

Read the [charter](docs/charter.zh-CN.md) and [engineering plan](docs/design.zh-CN.md). The [roadmap](docs/roadmap.zh-CN.md) links to the current public milestones.

1. Pick one reproducible problem. State the upstream commit or TeX Live release, OS, CPU architecture, relevant packages, expected output and what was observed.
2. Provide a small self-contained input you may redistribute. Remove local paths, user information, proprietary fonts and real manuscripts.
3. Include a negative control that detects the regression. Run the [reference checks](docs/development.md) and report the results. Describe features that remain untested.
4. Separate measurement, behavior changes and performance experiments. For each engine change provide a way to disable it. Explain dependency invalidation, platform limits, memory costs and fallback behavior.
5. Submit the source and reproduction commands. Identify third-party files and licenses. New original contributions use GPL-2.0-or-later.

Report potential security problems privately to the repository owner. Keep public issues limited to non-sensitive reproductions.

欢迎中文或英文贡献。请优先提供能公开分发的最小复现、预期行为和运行环境。性能改动须附完整 PDF 的对照结果及关闭该优化的方法。
