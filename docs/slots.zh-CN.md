# 树冠观测稿与 Lua 函数调用

## 选择和开关

上一次[参数扫描](argument.zh-CN.md)的配对读数为 0.9845×，默认关闭。本次独立试验只改一处函数调用。此前的阶段剖析中，八章讲义、蓄水槽、绘图和长文的 `luafunctioncall` 分别约 1965、1848、176、62 ms。蓄水槽两轮共进入 38,548 次。计时包含被调用的 Lua 逻辑，也有插桩开销，不能据此预估栈操作的收益。

`0009-slots.patch` 只用于固定源码的一份独立构建。每次仍从注册表查当前函数表。在表上先压入原版追踪函数，再按槽号取最新函数，保留原参数、错误处理器位置和受保护调用。成功后一次恢复栈顶，省去中间的栈元素移动。没有保存函数指针、跳过回调或复用 Lua 堆。空槽不调用。异常时按原路径移除处理器、调用回收和错误处理。函数表不适用时走原实现。

- 未设置 `NOVATEX_SLOTS` 或取值为 `0` 时保持原路径。仅 `1` 开启。未知设置或退出记录无法注册时输出原因并关闭。开发 CLI 清除该开关。
- 开启时每次进程退出打印 `NOVATEX_SLOTS_V1`、完成的受保护调用数及其中错误数。检查桩和分支开销计入总时间。不能检测到开关、正常样例出现 Lua 错误或任一证据不一致时，实验失败。默认双构建和用户成品仍可独立使用。

## 文稿和负例

`benchmarks/canopy` 是原创九页《林下的第二场雨》。读数虚构，脚本用标准库生成外部 PNG。初版、导言、开头、中段、末段和更换同名外图组成六步序列。只改图时要求仅第三页变化。之后逐次改抄本编号，要求只改变第九页。每路保留各自收敛的辅助文件，每轮都完整排版。覆盖中文和 XITS 数学、卷积、矩阵、分段公式、表格、TikZ、外图、目录、前后向页码和公式引用、书签及链接。

稿件第一次回调写入 `open` 并替换自身，第二次写入 `close` 并删除自身，第三次调用空槽。每次构建前移走旧回执，核实本次读序、写序和预期警告位置。另在独立副本中引入 TeX 错误和真实的 Lua 回调异常。核实无 PDF、退出状态、行号和回溯。原来的 17 页数学讲义是未参与本实验调优的留出工程，保留初版、全篇步长修改及逐节写入核对。

## 复测

按[双构建指南](native-build.md)准备同源同档双构建和固定归档，使用全新输出目录。原版对照用保留辅助文件的正常全编。首编还测未设置开关的实验二进制。随后原版、关闭、开启三路交错，六种次序各重复五次。

```sh
python3 tools/build_experiment.py slots --archive out/texlive-source.tar.gz --twins out/O2 --output out/slots --jobs 3
python3 tools/bench_experiment.py slots --twins out/O2 --build out/slots --suite-jobs 2 --output out/slot-controls
python3 tools/check_canopy.py --twins out/O2 --variant out/slots --runs 30 --output out/canopy-pairs
python3 tools/bench_daily.py --canopy --output out/canopy-daily
python3 tools/canopy.py --output out/manuscript
python3 tools/package_preview.py build out/canopy.pyz
python3 -I out/canopy.pyz out/manuscript/main.tex --native --output out/read
```

`canopy.json` 的 `workflow_ms` 从取用辅助状态、写入到排版收敛，`checked_ms` 再加单路 PDF 和依赖验证。所有路径完成后再跨路比对，不含独立 CLI 启动和正式发布。`sequence_ms` 为首编和后五次修改的合计。各进程记录耗时、轮数和可取得的子进程峰值 RSS。对 30 组尾部编辑报告中位数、P95，以及同次编辑耗时比的中位数和固定种子的 10,000 次配对重采样区间。单机的相邻编辑可能相关。使用 `--smoke` 仅核对初版、错误和一次尾部修改，不测留出工程。共享 CI 的耗时不能用于提速结论。

`bench_daily.py --canopy` 单独使用安装环境中的原版 LuaLaTeX，按上述六个修订轮换六条路径。分别记录干净全编、保留辅助全编、严格核验、原生 CLI、未核验预览及先出预览再同步核验的正式发布。每次审计同时复核最终成品和先交付的独立草稿。额外的跨路核对不计入用户等待。每种编辑只有一个观测，不能套用 30 对尾部修改的区间。
