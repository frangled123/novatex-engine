# 第十二轮决策记录 · 原稿修改后何时拿到完整 PDF

**唯一建议是先独立审查 Tenkana 的兼容性边界。** 在这台 Linux x86-64 机器和已有样本上，Tenkana 1.1.1 能保留原版 LuaHBTeX，在真实编辑后更快交付与干净原版一致的完整页面、引用和可见写入。代价包括进程常驻、额外内存和对输入及进程行为的假设。尚无任意宏包、Lua 回调、时钟或外部副作用等价的证据。本轮只做对照，无产品开关变更或推广。

| 方向 | 决策 | 依据 |
|---|---|---|
| 持续改稿、长稿尾改 | 优先复用上游，待资格审查 | 同档原版保留辅助对 Tenkana 的配对中位倍率为 6.04×、5.48×、6.92×，有一个尾改慢例。对照直接使用同一修订。 |
| 首次构建、内核重写 | 暂停 | book 首编变慢，首编样本不足。没有单个已验证可替换的低层热点能解释编辑收益。 |
| #61 会话与严格双路 | 保留现有行为，停止扩展白名单 | 未审计预览只能说明交互等待。严格双路单独核验。外写稿不能依靠现有会话命中。 |
| 差分基准 | 继续自主维护 | 数学替换曾把两个不同的梯度符号变成相同文字。仅看构建返回值或字体名会漏检。 |

## 恢复边界的取舍

把**是否能从本次编辑前的检查点恢复**作为评审对象。导言和后续排版跨越包加载、字体和 Lua 状态，直接复用完整进程已有正向数据。自改 C 需要在 LuaHBTeX 内管理暂停、文件偏移、缓冲输出和回调重入。独立 Rust 模块可管理修订、依赖清单和子进程，却不能凭这些信息重建 Lua 栈或打开的文件。上游已经提供独立的命令边界，优先评估它，暂停重复实现这两种方案。

候选接口仅限研究进程，输入为固定引擎和环境、独占项目目录、源码修订及辅助状态，输出为退出状态、各轮恢复点、完整 PDF、诊断及写入证据。拒绝、未知事件或依赖变化要能丢弃状态、记录原因并重新从全新原版收敛。断开方式是关闭该项目快照并直接调用原版。不能自动重试已经产生不可撤销副作用的文稿。

反例是 Lua 回调读取未被 recorder 记录的配置，或恢复前已执行的外部写入需要在本次请求再次发生。即便页面完全相同，漏写、重复写或读取旧值都会破坏契约。依照[章程停止条件](charter.zh-CN.md)，任何未解释差异都应停用相关路径。通过同等正确性、成本和性能审查才考虑适配，有可复现的上游问题再评估贡献。没有对外提交，也没有开始下一轮。

### 此后每轮必须回答的五个问题

1. 这次缩短哪一种等待，交付何种保证？首次 1.3×、持续改稿 2×、长稿尾改 3× 仍是研究目标。
2. 同平台、同原稿和同等正确性下，最强可用对照是什么？若已有同等方案，优先复用。
3. 计入首编、失效、额外轮次、校验和退出后，净节省多少？分别列长尾、慢例、常驻内存和测量误差。
4. 代价落在哪些宏包、数学、字形、回调、写入、平台和许可证上？如何关闭并回到原版？
5. 哪条差异、不可追踪的状态或负收益会触发停止？没有足够证据时只记录未验证，不推广。

## 同机配对结果

每类 30 对，表中为完整 PDF 的 P50 / P95 毫秒。前四列是按各自规则收敛的日常构建。最后一列是独立的未审计预览。每个修订另做事后复核，核验时间在总计表分列。

| 真实编辑 | 原版保留辅助 | 全新原版 | Tenkana 关快照 | Tenkana 开快照 | #61 预览 |
|---|---:|---:|---:|---:|---:|
| 正文 | 5196 / 9305 | 10680 / 13490 | 5081 / 8157 | 853 / 1436 | 2177 / 3565 |
| 外部 | 5424 / 7625 | 10700 / 16207 | 5642 / 7747 | 948 / 1535 | 2237 / 3669 |
| 尾改 | 2037 / 2717 | 4055 / 4871 | 2008 / 2760 | 307 / 533 | 7818 / 11138 |

配对差为对照减开快照，倍率为同一修订的对照时间除以开快照时间。给出配对中位数与 95% 区间。没有拿不同保证下的时间计算提速。

| 编辑 | 对照 | 节省毫秒 [区间] | 倍率 [区间] | 快照较慢次数 |
|---|---|---:|---:|---:|
| 正文 | 保留辅助 | 4237 [3993, 4762] | 6.04 [5.54, 6.97] | 0 |
| 正文 | 关快照 | 4302 [3930, 4803] | 6.49 [5.64, 7.18] | 0 |
| 外部 | 保留辅助 | 4551 [4100, 4887] | 5.48 [4.80, 6.41] | 0 |
| 外部 | 关快照 | 4676 [3986, 5122] | 6.01 [4.83, 7.06] | 0 |
| 尾改 | 保留辅助 | 1727 [1591, 1845] | 6.92 [6.26, 7.91] | 1 |
| 尾改 | 关快照 | 1708 [1592, 1813] | 6.93 [5.94, 7.99] | 1 |

echo 的 60 次改稿中，第一次正文修改恢复导言，另 59 次恢复行快照。最慢正文 1,572 ms，最慢外部 2,042 ms。book 首次尾改恢复导言，用时 2,168 ms，慢于原版 2,013 ms 和关快照 1,876 ms。其余 29 次恢复行快照，次慢 533 ms。例子为 `main.tex` 第 12 行和 `islands.tex` 第 25 行。尾改集中在同一位置，换章和随机跳转未验证。

真实改稿均为保留辅助一轮、全新两轮、Tenkana 关和开各一轮。#61 在 echo 的 60 次均命中会话、一轮，book 的 30 次均回退、两轮。其守卫、内置检查、发布的中位毫秒分别为正文 473 / 505 / 131，外部 448 / 515 / 136，尾改 <1 / 3,737 / 81。检查可与其他工作重叠。不能把这些数直接相加或全归给引擎。

**净等待**　只计首编、上述真实编辑和退出，echo 原版保留辅助 360.88 s、关快照 347.43 s、开快照 65.48 s，较保留辅助少 295.41 s。book 分别为 65.55、67.13、15.19 s，少 50.37 s。计时组每稿仅一次首编，echo 原版 / 开快照为 15.34 / 6.63 s，book 为 3.94 / 4.36 s。两者首编都跑两轮，开快照的第二轮恢复导言。echo 改导言和复原均拒绝复用，开快照耗时 4.87、4.94 s，原版 4.84、4.18 s。

以下是含首编、无变化、编辑、撤销、失效、恢复和退出等全部请求的总秒数 / 轮次。100 次请求的 400 份对照 PDF 全部通过独立复核，字节仅交叉引用流 ID 不同。echo 的两次无变化开快照为 9、12 ms，不在上述 60 对内。book 的增删页均两轮。

| 项目 | 请求 | 保留辅助 | 逐次干净 | 关快照 | 开快照 | #61 预览 | 离线复核秒 |
|---|---:|---:|---:|---:|---:|---:|---:|
| echo | 66 | 383.29 / 67 | 727.74 / 132 | 361.54 / 65 | 76.43 / 65 | 179.26 / 67 | 105.67 |
| book | 34 | 74.38 / 37 | 140.66 / 68 | 77.69 / 37 | 18.94 / 37 | 279.29 / 68 | 740.92 |

## 短历史筛查

共 25 次请求，另加 4 次末次严格双路。与独立全新原版相比，104 份对照 PDF 的逐页与外部结果均通过，104 份的字节差异均限于交叉引用流的两项文档 ID。表格为含退出总秒数 / 实际 TeX 轮次，严格列只含最后一次。不将预览、无修改命中、严格交付或离线复核与日常收敛时间相除。

| 项目 | 请求 | 保留辅助 | 逐次干净 | Tenkana 关快照 | Tenkana 开快照 | #61 预览 | 严格末次 | 离线复核秒 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| echo | 8 | 47.66 / 9 | 93.66 / 16 | 39.92 / 7 | 21.15 / 7 | 46.66 / 9 | 24.16 / 4 | 12.24 |
| book | 5 | 19.16 / 8 | 23.26 / 10 | 18.57 / 8 | 9.39 / 8 | 41.09 / 10 | 16.43 / 4 | 114.79 |
| holdout | 6 | 46.36 / 7 | 77.43 / 12 | 44.56 / 7 | 23.69 / 7 | 83.02 / 12 | 24.88 / 4 | 12.34 |
| canopy | 6 | 51.75 / 7 | 94.31 / 12 | 48.24 / 7 | 30.62 / 7 | 97.95 / 12 | 28.78 / 4 | 31.37 |

首次请求单列，单位毫秒，均两轮，Tenkana 开快照均为完整首轮再恢复导言。这里有内存采样干扰，仅作功能观察。

| 项目 | 保留辅助 | 干净 | 关快照 | 开快照 | #61 预览 |
|---|---:|---:|---:|---:|---:|
| echo | 10817 | 12239 | 10238 | 5954 | 15612 |
| book | 4282 | 5201 | 4447 | 3267 | 8848 |
| holdout | 17062 | 16694 | 11769 | 8119 | 14698 |
| canopy | 15899 | 14006 | 14389 | 11111 | 14746 |

* echo 的两次无修改，Tenkana 关为 71、75 ms，开为 87、75 ms，预览为 742、699 ms，均零轮。正文从导言恢复，外部和撤销从行恢复。改导言和复原均重新全跑。初试修改段首缩进无法观察到页面变化，正式筛查改成水平偏移 5 pt，要求像素变化。
* book 的第四章末尾数字实际变化，后撤销。在第三章插页再撤销，50→51→50 页，首页末页号、正文引用、目录、48 条 `main.cards` 写入均正确。尾改恢复导言，撤销从行恢复，增删页各跑两轮。
* holdout 与 canopy 均按原有首编、导言、首中尾和外部六步。导言失效，首段从导言恢复，中尾从行恢复。最后修改导言读取的常量文件触发 holdout 完整重跑，canopy 的 PNG 替换从行恢复。三条按页写入及 open、close 顺序分别通过。#61 在这两份稿件和 book 的 17 次请求均报 `unsupported-profile`，走冷预览。

以下为观测到的进程组 PSS，单位 MiB。闲置列取请求结束后的最大值，包含保留的状态。缺失列为开快照扫描失败次数 / 总次数。常驻成本使这些结果不能直接外推到多项目。

| 稿件 | 保留峰值 | 关峰值 | 开峰值 | 开闲置 | 缺失 | 预览峰值 | 预览闲置 |
|---|---:|---:|---:|---:|---:|---:|---:|
| echo | 367 | 369 | 542 | 368 | 7 / 243 | 567 | 394 |
| book | 122 | 123 | 154 | 126 | 6 / 109 | 196 | 76 |
| holdout | 385 | 384 | 589 | 404 | 3 / 265 | 454 | 67 |
| canopy | 408 | 404 | 633 | 431 | 4 / 298 | 476 | 68 |

## 时间花在哪里

沿用[原生计时补丁](profiling.md)，同源同档三次轮换原版、关计数、开计数。每次先首编两轮，再保留辅助文件做一次真实改稿，均一轮收敛。echo 改正文，holdout 只改 basin.tex 的刻度板说明，book 改第四章末尾。每次另用干净原版验输出，辅助、写入、页面和语义通过，字节相同或仅文档 ID 不同。

下表为逐次独占时间除以当次开计数完整墙钟后的中位百分比。各列各自取中位，横向不必恰为 100%。启动为 Lua 初始化，开文件只含 `start_input` 的打开和首行，字体为 `tex_def_font`，宏为 `macro_call`，Lua 为四种调用和回调，断行为 `line_break`，输出为出页和关闭后端。主循环与未归类项仍含未单独计时的节点等工作。外层含启动前段、退出、计量和收敛检查。

| 稿件 | 启动 | 格式 | 开文件 | 字体 | 宏 | Lua | 断行 | 输出 | 主循环 | 未归类 | 外层 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| echo 首次 | 0.08 | 4.35 | 1.54 | 6.84 | 10.01 | 55.97 | 0.09 | 5.13 | 12.55 | 2.20 | 1.22 |
| echo 正文 | 0.07 | 4.93 | 1.64 | 6.46 | 10.51 | 55.98 | 0.11 | 4.20 | 12.01 | 2.09 | 1.01 |
| holdout 首次 | 0.06 | 4.23 | 4.20 | 5.91 | 10.55 | 51.78 | 0.16 | 5.67 | 14.54 | 2.02 | 0.94 |
| holdout 首段 | 0.06 | 3.60 | 4.25 | 5.81 | 10.80 | 51.73 | 0.19 | 4.32 | 14.80 | 2.07 | 1.42 |
| book 首次 | 0.17 | 14.30 | 0.61 | 1.94 | 5.70 | 51.08 | 4.10 | 6.69 | 13.99 | 3.04 | 2.05 |
| book 尾改 | 0.17 | 10.93 | 0.73 | 1.47 | 6.37 | 48.13 | 4.80 | 6.97 | 14.25 | 1.97 | 1.63 |

下表单位为毫秒。干扰两列是逐对差的中位数。导言和追加轮次均已包含在开计数时间内，不能与独占时间相加。审计是驱动另行核对该步全部 PDF 的墙钟，不进入任一路构建。book 的 50 页解释了逐页核验的负担。

| 稿件 | 原版 | 关 | 开 | 关减原版 | 开减关 | 导言 | 追加轮次 | 离线核对 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| echo 首次 | 13270 | 10114 | 12295 | -3156 | 2181 | 10034 | 6150 | 1826 |
| echo 正文 | 5259 | 5638 | 7039 | 379 | 27 | 5729 | 0 | 1046 |
| holdout 首次 | 11682 | 11899 | 12512 | -68 | 92 | 9467 | 6434 | 1818 |
| holdout 首段 | 5692 | 5990 | 6137 | -123 | 257 | 4767 | 0 | 1875 |
| book 首次 | 5125 | 5029 | 6284 | 995 | -55 | 2540 | 3204 | 21809 |
| book 尾改 | 2136 | 1989 | 2094 | -8 | 197 | 1012 | 0 | 21529 |

另在原版进程的临时副本中，复用 [Lua 探针](../benchmarks/startup/probe.lua) 和[符号表钩子](../benchmarks/startup/symbols.tex)，按各轮墙钟求和，单位毫秒。类加载、unicode-math 包钩子、`\setmathfont`、进入正文分别计时。符号表、`loadfont`、索引是嵌套观察，不能再加。索引用 luaotfload 3.29 自报的 `load_names` 整毫秒读数。热缓存下 OTF 原始解析钩子未触发。首轮试采只读日志漏掉了终端索引计时，已改为逐轮检查标准输出并重跑 echo。

| 稿件 | 探针总计 | 与原版配对差 | 类加载 | 数学包 | 设数学字体 | 符号表 | loadfont | 索引 | 进入正文 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| echo 首次 | 13000 | 626 | 4769 | 267 | 3775 | 279 | 1381 | 13 | 131 |
| echo 正文 | 7007 | 1748 | 2128 | 128 | 2095 | 113 | 867 | 8 | 65 |
| holdout 首次 | 11430 | -406 | 2849 | 162 | 2520 | 183 | 1068 | 11 | 305 |
| holdout 首段 | 5880 | 198 | 1430 | 80 | 1159 | 83 | 577 | 4 | 112 |

* 两份中文稿的导言占 75.8%–81.4%，book 占 45.3%–46.8%。首编追加轮占 48.3%–51.4%。原版、关、开的差异会变号，甚至超过两秒。只有三个观测，不能从这些偏差反推未计时程序的精确成本。
* Lua 独占合计约 48.1%–56.0%，其中直接令牌块 `luatokencall` 占整程 18.8%–43.7%。这里含包内实际工作。只重写调用接口不会自动消除这些工作。节点与断行合计至少含表中断行项，缺少独立节点计数器，不能把主循环全归给节点。
* 若某项占比为 `f` 且孤立加快两倍，整程理论倍率为 `1/(1−f/2)`。即使全部 Lua 工作都能加倍，也只有约 1.32–1.39×。宏约 1.03–1.06×，断行至多约 1.025×。中文稿设置数学字体占诊断总计的 20.6%–29.0%，加倍约 1.11–1.17×。单改符号表约 1.01×。这些反事实估算彼此重叠，不能相乘。

## 改稿实验的否决证据

[现有混排样本](../benchmarks/startup/mixed.tex)保留 ctexart、Fandol、XITS 及全部正文。只在副本改加载方式。先用固定 LaTeX 2024-11-01 PL2，再用隔离的 2026-11-01 格式，格式内各有原版作对照。后者是同一原生二进制叠加十个已核验发行包，未更换系统发行版。两组各跑一次，不比较速度。

| 方式 | 同格式原版复核 |
|---|---|
| 把字体文件名改为 `XITS Math` | 两组页面、文字、位置、字形和映射一致。整份 PDF 字节另有差异，不能宣称字节相同。 |
| 强制 `Renderer=HarfBuzz` | 两组均在第 11 行结束公式时缺 `\Umathfraction_rule\displaystyle`，无 PDF。 |
| 以 `lum-xits` 代替 `unicode-math` 和显式设字体 | TeX Live r80357，v0.11。旧格式在 `tuxits-math.fd:21` 缺 `\DeclareMathScriptfontMapping`。新格式出现 OMX/cmex 尺寸替代，照常拒绝。仅诊断遗留 PDF 时发现文字、位置、像素、几何、字形与映射不符。 |

反例是 `\nabla h \qquad \symbfup{\nabla} h`。原版依次有 U+2207 和 U+1D6C1，XITSMath-Regular 字形 1144 和 3103。新格式的 lum 输出两处均提取为 U+2207，轨迹没有 U+1D6C1。∂、∮、∫ 的字形仍为 1139、3593、3590，Fandol 的“河”为 1930。没有为追求可编译而改动公式，也没有把被拒绝的输出计作一次成功构建。

## 公开实现能复用到哪一步

下列源码链接固定到本轮读取的提交。除 Tenkana、数学包和本机 luaotfload 外，只查了公开源码或说明。没有采用作者公布的速度，也没有把外部代码、二进制或文稿带入仓库。

| 项目和边界 | 对本问题的证据 | 取舍 |
| --- | --- | --- |
| [texrs 0.6.8](https://github.com/MenkeTechnologies/texrs/blob/e517fcd88527fe3d3a5f5185575e7c8429625f8b/Cargo.toml#L81) · MIT，依赖另计 | [编译器](https://github.com/MenkeTechnologies/texrs/blob/e517fcd88527fe3d3a5f5185575e7c8429625f8b/src/compiler.rs#L194) 将命令流降到 fusevm 的 Chunk，例如计数器槽、条件跳转。嵌入 Lua 5.3 并实现 [callback.register](https://github.com/MenkeTechnologies/texrs/blob/e517fcd88527fe3d3a5f5185575e7c8429625f8b/src/lua/callback.rs#L157)。但 [Lua 在生成程序时执行](https://github.com/MenkeTechnologies/texrs/blob/e517fcd88527fe3d3a5f5185575e7c8429625f8b/src/lua.rs#L67)，当时没有正在排版的 `tex.box`、当前列表或 `node.write`。 | **暂停移植字节码**。遇到据当前盒宽构造新节点的宏，把执行提前会改变结果。未测其吞吐。 |
| [NemaTeX](https://github.com/DanielMSussman/NemaTeX/tree/12ceeeb53f277eded3b7a4219bacf58b9ac65547/src) · [许可尚未选定](https://github.com/DanielMSussman/NemaTeX/blob/12ceeeb53f277eded3b7a4219bacf58b9ac65547/LICENSE.md) | 递归树 443 个文件，`src/` 的 39 个全是 README 和 CMake 清单。有外部组件、样本和部分测试，[构建入口](https://github.com/DanielMSussman/NemaTeX/blob/12ceeeb53f277eded3b7a4219bacf58b9ac65547/CMakeLists.txt#L25) 所列 `nematex.cpp` 缺失。 | **待验证**。未取得引擎实现，无可复现二进制或代码复用依据。 |
| [lua-unicode-math](https://github.com/zauguin/lua-unicode-math/blob/17b8dbe27c9e34c5b95b1e1ff62b4e0acdf3cfbe/lua-unicode-math.dtx#L62) · LPPL 1.3c+ | 提供 `lum-xits` 字体包。本轮使用发行包和原始符号单测。重写宏包引用需要作者参与。 | **暂停替换**。已发现字形和映射差异。 |
| [luaotfload](https://github.com/latex3/luaotfload/blob/f0d45e3d15429f1a6323f02ba6b94ecd33bef157/src/luaotfload-database.lua#L567) · [GPLv2](https://github.com/latex3/luaotfload/blob/f0d45e3d15429f1a6323f02ba6b94ecd33bef157/README.md#L88) | `load_names` 读名字索引，`lookup_font_name_cached` 查字体名。测量使用固定发行树内的实际实现，另核对上游接口。索引载入、字体实例构造与数学符号表是三个不同步骤。 | **复用上游**。字体解析继续交给实际发行版。 |
| [Realtime TeX](https://github.com/HenryXiaoYang/realtime-tex/blob/d9eb5ad7cbd220a7f83912afbd93b3f3c5a4c8af/docs/how-it-works.md#L43) · MIT | [Lua 显示列表](https://github.com/HenryXiaoYang/realtime-tex/blob/d9eb5ad7cbd220a7f83912afbd93b3f3c5a4c8af/tex/rtex-dl.lua#L6) 传段落字形和坐标，后台再做全局版面，另有 `export --check`。 | **暂停局部回显研发**。段落覆盖层没有当前修订的完整分页和写入证据。 |
| [Rosina](https://github.com/PetalAdrift/liveTeX-Rosina/blob/dff263fc213bd67843acc4d81de91eb0d1405f08/src/lua_live.lua#L121) · [自定义许可 1.0](https://github.com/PetalAdrift/liveTeX-Rosina/blob/dff263fc213bd67843acc4d81de91eb0d1405f08/LICENSE) | Lua 常驻进程从 `LiveBox` 取局部结果。未改版本再发行需署名等，改版再发行或托管服务需另获书面许可。 | **暂停集成**。仅阅接口，不复制实现。 |
| [TeXlyre-BusyTeX 1.4.1](https://github.com/TeXlyre/texlyre-busytex/blob/61b83cde2836d42cf941f6559d36c9678d52cbf2/package.json#L3) · AGPL-3.0-or-later | [LuaLatex.compile](https://github.com/TeXlyre/texlyre-busytex/blob/61b83cde2836d42cf941f6559d36c9678d52cbf2/src/tools/lualatex.ts#L5) 选 `luahbtex_bibtex8` 的 WASM 驱动。浏览器资源下载、存储和字体树另计。 | **待验证**。保留独立浏览器对照，不把它等同本机优化档。 |

## 复测约定

发行依据为 [CTAN 的 Tenkana 页面](https://ctan.org/tex-archive/support/tenkana)、[1.1.1 手册](https://ctan.math.illinois.edu/support/tenkana/tenkana.1) 和 [TeX Live 镜像](https://ctan.math.illinois.edu/systems/texlive/tlnet/)。目录简介仍写草稿和 `--final`。手册 REFERENCES、OPTIONS 和本机 `--help` 确认直接调用默认按辅助变化重跑，至多四轮。`--single` 只跑一轮，旧 `--draft` 和 `--final` 已忽略。没有外层构建工具。首轮 `full` 加次轮恢复只记为首编。每次真实编辑以 `-v` 第一个 pass 的实际事件判定命中。无变化可零轮返回，`--no-snapshots` 也可以。自动暂停含行首，分章样本使用 `\input`，不能推断命中了 `\include` 检查点。

* TeX Live `tenkana.x86_64-linux` r81466。对照本机发行公钥指纹 `C78B82D8C79512F79CC0D7C80D5E5D9106BAB6BC`，在私有临时钥匙目录从 `texlive.infra` r80721 更新同一公钥的过期自签。GnuPG 给出 `GOODSIG` 和 `VALIDSIG`，签名子钥 `D8F2F86057A857E42A88106A4CE1877E19438C70`。没有设置信任等级。`sqv` 的策略拒绝旧 SHA-1 公钥绑定，不能算第二个通过的验证器。另核对解压索引、容器 SHA-512 和二进制 SHA-256。包声明 GPL-3.0-or-later，维护者对生成代码版权和缺少人工审阅有提示。未审计其安全性，不分发它。早期 TeX Live 0.4.0 探路未纳入数据。
* 非特权 Linux x86-64，单机串行，Xeon Platinum 8573C，配额 4 CPU、16 GiB，热系统与字体缓存、项目首次无辅助状态。只使用公开固定输入、私有工作目录和显式环境，禁 shell escape 及 Lua socket。Tenkana 使用 `LD_PRELOAD` 和 `fork`，关闭落盘快照，TTL 3600 秒，内存比例与暂停策略默认，最后逐稿 `--clean`。时间戳、外部副作用、任意 Lua 读依赖、跨重启、并发保存、恶意输入及异常退出恢复没有安全保证。
* 基线 [#61](https://github.com/frangled123/novatex-engine/pull/61) `35bdbb5c`。原版 / 会话 / 格式 / 安装包 SHA-256 前缀依次为 `a42d5f5f1aa5`、`9f59dcad4162`、`0d1844a12fce`、`19b57b3cdda6`。LuaHBTeX 1.24.0，固定源码 `6a300188053b8f2ded89dbd52293732a706b9c0e`，`-O2`。保留辅助、每次新目录、Tenkana 开关共用同一原版可执行文件及格式。预览使用同源同档的 #61 会话引擎和安装包，启用 `--engine-session --overlap-checks --parallel-lookups --layout-aux`，始终 `unverified`。不满足条件记录退回。独立 `--full` 只在每组筛查末次执行，需同时有 full 和 clean。只测现有预览，无局部绘制测试。
* 计时从已写入本次源码的请求开始，到完整编译收敛或客户端收到响应。普通原版含子进程计量启动、日志和辅助检查，Tenkana 含进程、状态判断和重跑，预览含其内置校验与发布。不同管理器有不同重跑规则。合计含退出，不包含离线核对和其他路线。独立核对耗时另记。每条路径的所有修订与同修订全新原版逐页比较 120 dpi RGB、字词和位置、字体资源、字形轨迹、映射、链接、书签、页数、结构、辅助内容、警告和可见写入。PDF 整体字节单列。对照还核对直接编译的外部资源摘要。Tenkana 和数学实验使用 Poppler 25.03.0。归因实验的 pdftoppm、pdfinfo 为 26.05.0，pdftotext 为 25.03.0。同组使用相同读取器、PyMuPDF 1.26.6 和 pypdf 6.21.4。
* 先用短历史筛查。内存为 Linux `smaps_rollup` 同次扫描 PSS，约 50 ms 间隔，尽量包含已脱离父进程且工作目录和二进制匹配的快照持有者。扫描有缺失，峰值为观测下界，未累计不同时刻的峰值。正式配对关闭采样，每类 30 次不同修订，每 10 次平衡 5 路所在位置及前后邻居。P95 取排序第 29 个。配对中位数和 95% 百分位区间按[项目协议](../benchmarks/README.md)成对重抽 10,000 次，种子 1，不删慢例。历史内有相关性，区间仅描述这台机器的这一串修订。

## 可复测入口

按[开发说明](development.md)启用 TeX、安装锁定的 PDF 读取器，按 [CLI 构建步骤](cli.zh-CN.md)准备 `out/twins` 原生 O2 对和 `out/session`，再用 `python3 tools/build_profile.py --archive out/texlive-source.tar.gz --jobs 4` 生成同源计时版。沿用已有预热字体库。准备可信发行索引并核验容器，镜像滚动更新后若校验值变化，应另行复审。不得用身份不明的替代包。以非特权用户运行，输出目录须是 `out/` 下的新子目录。

```sh
set -eu
umask 077
mkdir -p out/review
base=https://ctan.math.illinois.edu/systems/texlive/tlnet/archive
curl -fsS "$base/tenkana.x86_64-linux.tar.xz" -o out/review/tk.tar.xz
curl -fsS "$base/lua-unicode-math.tar.xz" -o out/review/lum.tar.xz
sha256sum -c <<'SUMS'
53ba19bd5032b91af8737bac1a1c73aa941f059ab20d314acf6dddb9f01c01d9  out/review/tk.tar.xz
c46f1549fef975c82576285118333bfcbf9f66d746a21889ddf23be465bc42d7  out/review/lum.tar.xz
SUMS
tar -xOJf out/review/tk.tar.xz bin/x86_64-linux/tenkana >out/review/tenkana
chmod 700 out/review/tenkana
set -- --twins out/twins --engine out/session --tenkana out/review/tenkana
for c in echo book holdout canopy; do
  python3 tools/review_tenkana.py "$@" --case "$c" --output "out/review/check-$c"
done
for c in echo book; do
  python3 tools/review_tenkana.py "$@" --case "$c" --pairs "out/review/check-$c/review.json" --output "out/review/pairs-$c"
done
for c in echo holdout book; do
  python3 tools/review_profile.py --twins out/twins --profile out/profile --case "$c" --output "out/review/profile-$c"
done
set -- --twins out/twins --archive out/review/lum.tar.xz
python3 tools/review_math.py "$@" --output out/review/math
for p in lua-uni-algos unicode-data latex l3kernel firstaid fontspec unicode-math amsmath tools graphics; do
  curl -fsS "$base/$p.tar.xz" -o "out/review/$p.tar.xz"
done
python3 tools/review_math.py "$@" --overlay out/review --output out/review/math-2026
```

[对照脚本](../tools/review_tenkana.py) 固定二进制 SHA-256 `7c929457bd0a58243991ccb85f657e29bc14551eaeb1fa9a0df86835fad625d7`，记录 `--help`、`--version`、计划、源码、二进制、格式和逐次证据。`review.json` 的 `rows` 保留次序、资源、引擎事件、轮数、字节分类、审计差异及墙钟，`close_ms`、`totals` 和 `groups` 分列退出、总计与配对统计。[归因脚本](../tools/review_profile.py) 写 `profile.json`，[改稿实验](../tools/review_math.py) 写 `math.json`。计划 SHA-256 前缀按 echo、book、holdout、canopy 顺序为 `13479e4aef53`、`8fc1adb76d48`、`42c447d4d8d6`、`4bf201db27c3`。配对组分别为 `bc2f6777465b`、`e2e5c9a0dbc0`。原始报告、临时依赖和诊断副本不进仓库。
