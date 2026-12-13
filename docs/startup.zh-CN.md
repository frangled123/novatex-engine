# 首次构建中的格式、字体与数学

[#8](https://github.com/frangled123/novatex-engine/issues/8) 在已核验的原生基线上测试一个开关。原稿、数学字体和宏包保持不变。启动路径不需要导言区快照，不复用项目辅助文件，也不叠加会话补丁。

## 复测

在 Linux 上完成[同源双构建](native-build.md)、[计时构建](profiling.md)和对应的正确性核验。保留相同的 TeX 激活环境和 Python 读取器。下列命令复用归档、无补丁参照、受控字体缓存、计时程序和同一份已核验格式。每次选择新的输出目录。

```sh
gcc -std=c11 -O2 -Wall -Wextra -Werror tests/format_control.c -o out/format-control
NOVATEX_FORMAT=1 out/format-control
python3 tools/build_experiment.py format --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_startup.py --output out/startup
python3 tools/bench_experiment.py format --output out/format-controls
python3 tools/bench_experiment.py format --case math --runs 30 --warmups 1 --output out/format-math
```

## 可撤销的单项变化

此前在同一固定原版的 `core` 和 `math` 上都观测到 `load_fmt_file` 的耗时。上游以大端序写入可移植数据。此处的小端平台在解压后使用临时内存和两次完整拷贝来完成字节序转换。实验仅在读取 4 字节和 8 字节元素时对目标区逐元素转换。使用定长 `memcpy` 进出局部无符号整数，避免未对齐访问和别名假设。格式的写入、解压、字段顺序与内容校验均沿用上游。

- `out/format/bin/default-lualatex` 在未设置 `NOVATEX_FORMAT` 时关闭实验。单独的 `off-lualatex` 强制关闭，`on-lualatex` 设置为 1。关闭时所有宽度使用原实现。显式恢复到无补丁程序可调用 `out/twins/bin/reference-lualatex`。
- 未知开关值和不支持的目标关闭实验并输出原因。测试的目标为小端 Linux、GCC、启用共享格式的构建。其他元素宽度仍经过上游转换。启用时每次格式读取完成后，在标准错误输出 `NOVATEX_FORMAT_V1` 和三个计数，依次为处理的 4 字节元素数、8 字节元素数和转交原实现的调用数。核验程序逐轮检查格式和计数，缺失、重复、关闭时出现或未覆盖分支都会使本次实验失败。
- C 控制对 1 至 16 字节宽度、0 至 17 个元素测试非对齐输入。逐字节核对端序、两端保护区、回退及两次转换后的内容。它使用单独编译的测试驱动。性能测量只用固定构建参数的引擎。

## 观测范围

`startup.json` 中每次都是全新项目目录，每个模式使用自己的初始空字体缓存，然后在第二次构建中保留该字体缓存。操作系统文件缓存未清空。空缓存与已填充缓存分列。候选开启、关闭与无补丁原版以相同的未改写 `math.tex` 运行，逐份核对 PDF、辅助状态，并按相同缓存条件核对输入清单。

冷启动有一项额外检查。字体加载器可能在新缓存中写出 `xitsmath-regular.lua`，再读回其中的表。实际观测过两张数学字距表交换存储编号、所有引用一起调整的情况。报告保留两份原始清单和摘要。仅当唯一差异是这一个文件的内容哈希、路径位于新建的私有缓存且两份录制文件都证明首次读取晚于写入时，才启动额外核验。使用原版引擎加载刚生成的本地副本，按字体加载器本身的规则展开数据，逐项比较类型、值、键和共享表引用。还须识别内存副本中加一的字距值。未通过则停止。预热缓存、正式计时、其他文件及读取顺序仍执行原有严格检查。不要对任意来源的 Lua 文件运行此探针。

另起计时进程为同一个数学样例的临时副本加入观测点。额外代码必须保持 PDF 与辅助文件一致。内部函数不存在、空缓存下没有捕获到实际解析或数学观测缺失均使检查失败。计时窗口可以重叠，不应相加。

| 记录项 | 测量边界 | 单位 |
| --- | --- | --- |
| `format_wall_ns` | 计时补丁的 `load_fmt_file` 整次调用 | 单调时钟纳秒 |
| `font_load` | 观测安装之后 `fonts.definers.loadfont` 的最外层调用，含缓存、解析和后续处理 | 进程 CPU 微秒、次数 |
| `otf_parse` | `fonts.handlers.otf.readers.loadfont` 实际读取 OpenType 数据，通常嵌在上一项中 | 进程 CPU 微秒、次数 |
| `symbols` | 设置 XITS 数学字体和文档初始化期间执行 `unicode-math` 的符号表 | 进程 CPU 微秒、次数 |
| `formula` | 原样例中第一处显式展示公式，从进入展示环境前到退出后 | 进程 CPU 微秒、次数 |

[中西文控制](../benchmarks/startup/mixed.tex) 用 Fandol 和 XITS。检查普通与粗体 Nabla、直立偏微分、积分、闭合积分和中文字形，并按完整 PDF 规则比较默认、关闭、开启三种方式。另用无补丁程序对一份临时副本改用经典 AMS 符号与粗体命令。这个独立负例必须报告字体和像素差异。不能将它计入同输入提速。

## 如何阅读结果

不带 `--case` 的命令会对启用的候选重复完整原生样本集和编辑测试。带 `--case math` 的命令在同一个已预热字体缓存下，每次从只有原稿的目录编译完整 PDF，没有既有项目状态。三种程序以六种顺序交替。逐次记录轮次、耗时、进程峰值 RSS、执行顺序、摘要和差异。原始 PDF 差分与输入散列不计入引擎时间。每份结果通过后才汇总。正式组与预热分列。

`timings.json` 的耗时以毫秒记录，峰值 RSS 以 KiB 记录。P50 为中位数，P95 取升序第 `ceil(0.95 n)` 项，至少需要 20 组。满 30 组才给出配对比值与差值中位数的 95% 区间，按组有放回重采样 10000 次，种子为 1，取第 250 与 9750 个顺序统计量。以无补丁参照和开启模式衡量端到端差异，关闭和开启的对照帮助区分代码布局与实验本身的影响。共享 CI 只检验正确性。首次提速 1.3 倍是研究目标，单次空缓存或内部阶段观测均不足以证明达到目标。
