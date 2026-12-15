# 无分隔符宏参数与蓄水槽讲义

本实验独立使用 `0008-argument.patch`，默认关闭。没有与预读、记号分派、缓存、节点视图或会话补丁组合。原版双构建与发行默认输入不变。实验只用同版、同优化档和同一安装树的对照。

## 为什么测这里

此前八章讲义的独立阶段剖析中，`macro_call` 两轮自身时间约 1394 ms，断行约 78 ms。另用新写的中文数学讲义复核一次，两轮中 `luatokencall` 2505 ms，`do_run_callback` 2082 ms，`luafunctioncall` 1848 ms，`macro_call` 1422 ms，`line_break` 17 ms。插桩会改变运行时行为，当时还有其他本机构建。此处数字只用于选择实验。Lua 回调是可观察行为，继续逐次执行。

在 `macro_call` 已经调用原版 `get_token` 后，仅当当前参数无分隔符、尚未收取记号、目标为临时链表头，且读取的是一个无需额外检查的记号时，直接使用原版记号分配与入链动作，再进入公共的参数收尾逻辑。每次均读取当前绑定。不缓存展开结果，不保留上一轮的记号或节点指针。分组、空格、段落记号、分隔符匹配、跟踪、Lua 执行及其他不满足条件的情况继续走原扫描器。`NOVATEX_ARGUMENT=1` 启用，`0` 或未设置时关闭。未知值报告原因后关闭。开启时每轮打印 `NOVATEX_ARGUMENT_V1` 以及直接收取和继续常规扫描的次数。分支与计数开销均计入。

## 工程与核验

`benchmarks/reservoir` 是独立原创的五个 TeX 文件，按仓库的 GPL-2.0-or-later 提供。数据虚构。包含目录、跨页交叉引用、分段水量平衡、方差与矩阵、中文表格、由外部参数控制的 TikZ 图、书签和按章外写。六步短序列按顺序修改导言、首中尾三节和外部参数。再单独破坏参数文件，核实真实错误位置、失败退出及无 PDF。尾部重复试验每次改变最后一页的样本数，并要求前三页不变。

首次比较原版、默认、关闭和开启。后续三路各用独立的已收敛工作目录，轮换六种执行顺序，同一台机器串行运行。检查输入和查找顺序、格式、轮数、警告、宏展开、Lua 节点回调轨迹、逐页像素、文本位置、字形、导航、辅助文件和外写。原版对照是保留辅助文件的完整构建。额外审计工具不会把实验结果发布为用户成品。

`workflow_ms` 从暂存和上轮辅助核对到完整 PDF 收敛，含进程与排版。`checked_ms` 加上本路指纹、语义、资源与内容检查。独立交叉比较在三路结束后。`sequence_ms` 是从首次到外部编辑的六步总和。正式重复区间只看尾页编辑，至少 30 对。按同一编辑的两路时间求比，以固定种子重采样 10,000 次。共用缓存和编辑历史，不能解释成独立跨平台样本。首编和六步短序列各仅一次。

## 复测

按[双构建指南](native-build.md)准备固定归档和已通过核验的 `out/O2`，在全新目录执行。共享 CI 仅做功能复核，保持默认时间上限。

```sh
python3 tools/build_profile.py --archive out/texlive-source.tar.gz --twins out/O2 --output out/phases --jobs 3
python3 tools/check_reservoir.py --twins out/O2 --variant out/phases --profile --output out/probe
python3 tools/build_experiment.py argument --archive out/texlive-source.tar.gz --twins out/O2 --output out/argument --jobs 3
python3 tools/check_reservoir.py --twins out/O2 --variant out/argument --runs 30 --output out/paired
```
