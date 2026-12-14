# 1.0 发布审核与回退

对应 [#14](https://github.com/frangled123/novatex-engine/issues/14)。本分支提交的是兼容性审查材料。版本号仍表示[路线](roadmap.zh-CN.md)中的目标。默认构建为未应用引擎补丁的 LuaHBTeX 1.24.0，另名 `novatex`，配合明确选择 `lualatex` 的启动器。所有加速、会话、多核和浏览器试验都在默认路径之外。保持已安装的 `lualatex`、文稿、宏包和字体不变。

**尚无稳定版。** 测试通过只产生 `technical_checks=passed` 和 `release_authorized=false`。不自动合并、创建标签或发布软件。需先独立复核各阶段 PR、默认路径差异、最终软件清单与[授权缺口](third-party.zh-CN.md)，再对最终待发提交重新验证。若待审分支发生变动，以新提交的测试和日志为准。

## 在 Linux 上重建和核对

审核以当前受审 Git 提交为准。除构建配方清单外，还比对样例目录、Git 对象和文件内容。按 `engine/session.rs` 中两种嵌入宏提取的 TeX 文件必须与会话样例集完全相符。每个路径及 SHA-256 写入 `audit.embedded_sources`。编译前冻结工程，逐份核实双构建报告中的文稿次序、预热及实测输入清单、参考文献库和编辑修订链。未跟踪输入、缺失文件、内容改变、陈旧报告或审核中途的修订变化均中止审核。`out/`、`.venv/` 和正常的 Python 字节码缓存不参与样例枚举。

在干净的受信任检出中启用[开发环境](development.md)，记录 `git rev-parse HEAD`。按[原生构建说明](native-build.md)准备已固定的归档。以下命令假定归档已在本地，各输出路径尚未使用。源码、格式、程序和原始报告只保存在 `out/`。

```sh
sha256sum -c release/inputs.sha256
python3 -m unittest discover -s tests -v
python3 tools/bench.py --case all --candidate lualatex --output out/self.json
python3 tools/bench_edits.py --output out/self-edits.json
python3 tools/build_twins.py --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_twins.py
(cd out/twins/source && sha256sum -c ../../../release/notices.sha256)
python3 tools/check_release.py --archive out/texlive-source.tar.gz --output out/review
sha256sum out/twins/bin/luahbtex out/twins/bin/novatex out/twins/formats/lualatex.fmt \
  out/review/formats/lualatex.fmt out/twin-checks/verified.json out/review/review.json
```

- 核对 [upstream.json](../upstream.json) 中的提交 `6a300188053b8f2ded89dbd52293732a706b9c0e`、归档 SHA-256 `ab72044ed1abd9866d3e3899941cf5e66b0f22f889c749ce606d8c4cf571872b` 和空补丁列表。审核脚本逐文件对照归档内容和源树，检查链接目标、遗漏与额外文件。#29 当时有五个实验补丁。加入[逐记号实验](dispatch.zh-CN.md)后共六个，分别在同一干净源码树上检查可应用性，不叠加。
- [#29 的 26 个构建输入](https://github.com/frangled123/novatex-engine/blob/aeb08e89034aa3b6be2eb2d3abcd7a52c2229b00/release/inputs.sha256)清单 SHA-256 为 `3ed3876c3181e8b02cf0054a58e3412b38e50e3cb73d7adbb775df92a21ce265`。后续[构建输入](../release/inputs.sha256)纳入全部 Windows 配套脚本，按实际提交运行 `sha256sum release/inputs.sha256` 并在各 PR 记录新摘要。[27 份上游材料](../release/notices.sha256)清单 SHA-256 为 `b22b2ede78480d73300e8a938c6f707e2c40f62e8e2ad7dbacf023bb4328e55d`。以受审提交为信任起点。清单不能替代来源认证、许可判断或签名。
- 双构建各用单独的对象树。审核要求 Linux 上二者为不同文件、字节相同，且构建脚本、命令、格式、实际装载文件、启动器和四份报告可核验。原生两次独立双构建见 [#18](https://github.com/frangled123/novatex-engine/pull/18) 和 [#28](https://github.com/frangled123/novatex-engine/pull/28)。本机 GCC 14.2、`-O0` 的四个程序均为 `64446ab9c60ffaaa9e45d1998b752c1cf9538d20a4ad597979d04d69f3d5abdd`。不要求其他编译器或系统产生同样的散列。
- 先用共享格式完成双构建验证。再在独立目录生成第二份格式，验证两个程序各自加载预期的真实路径及散列。除格式散列外，要求输入摘要、内容和读取顺序一致。覆盖 6 个基础、3 个扩展、2 个语义文档和双文件初稿及 6 个后续状态。候选连续保留编辑辅助文件，参照每次从空目录排版。逐页检查像素、文字、坐标、页数、语义、引用、辅助输出和 Lua 写入。
- `out/review/review.json` 记录检出提交、所有受跟踪文件摘要、上游身份、构建、第三方材料、各实验、环境、两份格式和逐组报告摘要。每组 JSON 包含修订、原始 PDF 散列、轮次、耗时与差异。按[测量规范](../benchmarks/README.md)检查原始样本。失败时检查工作目录，修正后用新路径重跑。只向 PR 提供脱敏结果和实测日志链接，不上传制品。

## 已解释的差异和仍有的限制

1. 固定版本 `pdfgen.c` 的 `print_ID` 将 UTC 日期和 PDF 的绝对路径拼在一起计算 MD5。即使内容相同，改变目录也会改变两个标识。审核按固定时间 `20250101T000000Z` 和实际路径逐个预测并严格验证这两个值，仅在内存比较时去掉这一项的值。缺少、重复、伪造标识或其余任何字节差异都失败。原始 PDF 保持不变。此规则仅适用于当前构建。
2. `lualatex.fmt` 在同一主机也不保证字节相同。两次原生基准的格式摘要为 `d2f9aa1e7beb400bca67da67d97c89584e6650b3860fc54d0335ccf83ccae4c1`、`a613e0ea11be4cae89a4d4a163aa59ecd692fdcdc1315272d5b43f8292da501a`。对应的 57 份输出、186 对页面和轮数一致。对另两次原样转储，解压长度为 15381510 和 15386046 字节，活动单元相差 567，恰为 567 个 8 字节记录。差值集中在 `__intarray:w` 对应的临时 Token。上游 `dumpdata.c` 保存包括空闲链的固定内存区，Lua 的 Token 回收时机影响转储。另在一次性副本中于转储前两次强制回收，两组活动单元均降至 399943，空闲区仍有差异。六份诊断格式导出的 17990 份宏定义相同。这是局部成因证据，不能推出任意格式状态等价。发布审核始终做实编对照，不分发共用格式。
3. 同平台实测、回退和跳过见[平台验收](qualification.zh-CN.md)和 [#28 实际日志](https://github.com/frangled123/novatex-engine/pull/28)。Linux x64、Linux ARM64、macOS 15 两种架构、macOS 26 ARM64 与 Windows x64 各自验证原生双构建。Windows x64 双方使用相同 UCRT 适配。Windows 11 ARM64 原生只验证编译探针，TeX 工具链走 x64 模拟。两种 Windows 均跳过 POSIX 启动器。完整发布审核和会话恢复目前只验收 Linux x64。其他平台核实完整重编。
4. #28 时的 Linux 浏览器检查只覆盖两份拉丁文字样例。后续[浏览器验收](qualification.zh-CN.md)增加了中文、XITS 和 TikZ 混排、缓存损坏与恢复。64、192、320 和 512 MiB 各档的线性内存上限不含浏览器总开销。Safari 的结果来自审查方单机，尚未独立复核。未验收移动端、多轮交叉引用、浏览器会话恢复或任意用户代码的安全隔离。

## 未打补丁的完整构建测量

本批次在 [#28](https://github.com/frangled123/novatex-engine/pull/28) 的已核验原生双构建上运行。Debian 13，Python 3.12.14，PyMuPDF 1.26.6、MuPDF 1.26.11、pypdf 6.21.4。`pdfinfo` 和 `pdftoppm` 为 26.05.0，`pdftotext` 为 25.03.0。每次比较的双方使用相同工具。

本机 Linux x64，Xeon Platinum 8573C，CPU 配额 4 核，内存上限 16 GiB。GCC 14.2，固定源码 LuaHBTeX 1.24.0，`-O0`，两份原生程序散列相同。使用已准备的字体缓存与同一份 `a613e0ea…` 格式，120 DPI。前六行 A 与 B 均在全新目录编译，A 用参照，B 用候选。后六行 A 每次新建目录，B 从本轮初稿连续保留辅助文件，二者编译同一修订。每项预热一对，再交替先后次序各 15 对。正式共 360 对、690 对页面，未剔除任何样本。预热也核验。原始文件、运行脚本、输入清单、格式、引用与逐页差异已复查，全部一致。

| 项目 | 页 | 轮 A / B | A P50 / P95 ms | B P50 / P95 ms | A−B 配对中位差及 95% 区间 ms | A / B 最高 KiB |
| --- | --- | --- | --- | --- | --- | --- |
| cjk | 1 | 1 / 1 | 7006.859 / 14001.316 | 6842.148 / 9620.838 | 215.532 [-225.236, 365.592] | 334600 / 334644 |
| core | 1 | 1 / 1 | 2044.248 / 2457.047 | 2131.444 / 2574.824 | -85.458 [-212.088, -19.962] | 114284 / 114284 |
| drawing | 1 | 1 / 1 | 2594.068 / 3791.257 | 2698.527 / 4043.652 | -144.596 [-272.994, 58.453] | 115496 / 115420 |
| lua | 1 | 1 / 1 | 1782.822 / 2724.677 | 1912.49 / 2584.953 | 3.572 [-102.97, 119.638] | 107220 / 107228 |
| math | 1 | 1 / 1 | 4275.599 / 7618.285 | 4436.992 / 8089.787 | -211.333 [-718.704, 194.215] | 165924 / 165884 |
| refs | 2 | 2 / 2 | 3928.077 / 4648.206 | 3964.985 / 5014.456 | -74.168 [-193.042, 47.579] | 113548 / 111884 |
| unchanged | 2 | 2 / 1 | 4347.902 / 5781.765 | 2039.295 / 2869.477 | 2364.832 [2098.898, 2495.128] | 111960 / 110380 |
| first | 2 | 2 / 1 | 4164.056 / 5840.244 | 2040.428 / 3059.083 | 2155.322 [1995.642, 2307.833] | 111936 / 110364 |
| middle | 3 | 2 / 2 | 4159.784 / 6001.142 | 3982.067 / 6083.396 | 55.146 [-51.297, 211.926] | 111940 / 112084 |
| last | 3 | 2 / 1 | 4142.727 / 4819.042 | 2051.099 / 2980.391 | 2121.035 [1957.154, 2170.489] | 111936 / 110328 |
| preamble | 3 | 2 / 2 | 4187.622 / 5079.09 | 4145.879 / 5177.861 | 18.545 [-166.011, 197.534] | 111908 / 110408 |
| external | 3 | 2 / 1 | 4336.238 / 6040.277 | 2100.428 / 2856.865 | 2130.416 [1901.542, 2493.949] | 113188 / 110356 |

另计 30 份初稿，两页两轮，P50 / P95 为 4151.338 / 6101.671 ms，最高 111932 KiB。时间包含完成 PDF 所需的各轮，另行执行的结果核验不计入。P95 取 30 个值升序第 29 项。区间按完整配对有放回重采样 10000 次，种子 1，取第 250 和 9750 项。内存为单个子进程峰值的最大值。共享主机有时序噪声，`core` 在相同二进制下仍出现偏离零的区间，保留原结果。四个编辑状态少跑一轮，中段和导言区仍须两轮。不能从这些差值推断引擎优化收益。

本次原始报告 SHA-256，完整构建 `d6521baf4cc7caa9ba195ab290eb7b4a94b75742c436c969836fe9ec18f613b7`，编辑回放 `bde060ab55884947429ac39041f5b587bb63469b3d2da8205de6d9e56f9739b8`。原始文件留在本地忽略目录。

按前述步骤准备双构建并核验。用新的报告名复测，保留全部原始结果。先做首次使用与预热诊断，正式测量期间避免其他构建和测试。共享 CI 只用于核实功能。

```sh
python3 tools/bench.py --case all --reference out/twins/bin/reference-lualatex \
  --candidate out/twins/bin/candidate-lualatex --warmups 1 --runs 30 --dpi 120 --output out/fresh-30.json
python3 tools/bench_edits.py --reference out/twins/bin/reference-lualatex \
  --candidate out/twins/bin/candidate-lualatex --warmups 1 --runs 30 --dpi 120 --output out/edits-30.json
```

## 分阶段实验结果

下列 PR 包含原始试验的环境、命令、配对统计、失败和限制。表内是不同阶段、不同工作负载的本地结果，不能串乘。时间比为各组参照时间除以开启时间后取中位数，方括号为配对自助法 95% 区间。各项均可通过重新选用无补丁参照完整回退。

| 里程碑与证据 | 测量与边界 |
| --- | --- |
| 0.1 [编辑](https://github.com/frangled123/novatex-engine/pull/15)、[语义](https://github.com/frangled123/novatex-engine/pull/16)、[计量](https://github.com/frangled123/novatex-engine/pull/17) | 系统 LuaLaTeX 末段单项 30 对。保留与全新分别 1 和 2 轮，P50 为 1316.342 / 2808.687 ms，P95 为 1674.490 / 4688.897 ms。 |
| 0.2 [双构建](https://github.com/frangled123/novatex-engine/pull/18)、[计时](https://github.com/frangled123/novatex-engine/pull/19) | `NOVATEX_PROFILE` 实验。原版、关闭、开启的完整构建 P50 依次为 2035.442 / 1949.656 / 1966.508 ms，重复为 2024.840 / 2067.008 / 2056.469 ms。两批开启减关闭区间均跨零。 |
| 0.3 [导言区](https://github.com/frangled123/novatex-engine/pull/20)、[隔离](https://github.com/frangled123/novatex-engine/pull/21) | 只测受信任的 Linux 固定工程。五步序列 4 次命中、1 次回退。末段连续修改两批各 30 次均命中。与保留辅助文件的原版重启相比为 5.1044 [4.9195, 5.3895] 和 5.4142 [5.0061, 5.7223]，首次建会话成本另计。隔离检查 7/17 命中、10/17 回退。另测连续 256 次编辑和 512 页。 |
| 0.4 [启动](https://github.com/frangled123/novatex-engine/pull/22) | `NOVATEX_FORMAT` 数学工程 1.0152 [0.9531, 1.1596]，未达 1.3 倍目标。首次字体成本另见[探针说明](startup.zh-CN.md)。 |
| 0.5 [宏展开](https://github.com/frangled123/novatex-engine/pull/23) | `NOVATEX_TOKENS` 微基准 0.9671 [0.9273, 1.0503]，完整调查报告 1.0719 [0.9886, 1.1663]。 |
| 0.6 [断行](https://github.com/frangled123/novatex-engine/pull/24)、[跨平台提前验证](https://github.com/frangled123/novatex-engine/pull/25) | `NOVATEX_NODES` 调查报告 1.0076 [0.8995, 1.0501]。回调可能使视图失效。后续阶段均保留平台回归。 |
| 0.7 [执行历史](https://github.com/frangled123/novatex-engine/pull/26) | `--history` 复用前 20 页。10 组 221 对页面，2 命中、7 回退、1 主动关闭。含目录和前向引用变化。没有证明尾部编辑达 3 倍。 |
| 0.8 [独立项目](https://github.com/frangled123/novatex-engine/pull/27) | 每批四份工程，1、2、4 个工作线程，各 30 批。吞吐中位数 0.3172 / 0.4310 / 0.5107 份每秒，单项延迟中位数 7541.989 / 6052.6385 / 6359.5505 ms，同时 RSS 峰值的中位数 106896 / 201936 / 278284 KiB。独立流每档只验证 8 个，零回退。 |
| 0.9 [平台与浏览器](https://github.com/frangled123/novatex-engine/pull/28) | 7 种宿主配置。浏览器另计首次下载、格式生成、复制、缓存、编辑与取消。每组编译器的两种浏览器产出 14 份与同机原生字节一致的 PDF，另有 2 次运行中取消及 2 次预期错误。 |

## 升级、验收与回退

1. 保留旧检出、启动器、工具版本、输入快照、最后一次已核验的 PDF 和原始报告。新检出先核对清单与上述双构建，使用新目录生成格式和缓存。不要沿用旧的辅助文件、会话、执行历史或浏览器资源缓存。
2. 只对受信任工程的副本切换到 `out/twins/bin/candidate-lualatex`。参照用 `out/twins/bin/reference-lualatex`。使用同平台、同版本的依赖，分别完整编译至引用收敛。用 `python3 tools/compare_pdf.py reference.pdf candidate.pdf` 核对 PDF，另查日志、依赖、辅助文件、外部工具和引用。只有已核对且修订仍匹配的成品可替换前次输出。
3. 实验按各自文档独立构建。关闭时清除表中环境变量，停用管理器和 `--history`，改用无补丁启动器。出现未解释的差异、状态失效、取消、错误或不收敛时保留上次成品、当前源码和失败记录。不要把回退计为优化命中。
4. 需要回退时恢复原工具路径和匹配的 TeX 环境，使用旧的已核验启动器或系统 `lualatex` 在新目录重建当前修订，重新核对引用与成品。基准仍可使用上面的系统自检命令。无需替换系统程序或改写工程。
