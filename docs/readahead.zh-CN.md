# 格式文件顺序预读

这一轮只改变 LuaHBTeX 读取已验证的 `lualatex.fmt` 的方式。原版双构建、格式文件及默认命令不变。与 `0003-format.patch` 的字节序实验互斥。构建和剖析在同一台 Linux x64 机器上进行，使用固定的 LuaHBTeX 1.24.0、GCC 14.2、`-O2` 和同一套字体缓存。

## 选择依据

沿用 `0001-phase-timing.patch` 记录独立构建，逐次比较原版、关闭和开启插桩。下表是开启插桩的两次功能采样中，按完整项目汇总全部轮次的函数自身时间中位数，单位为毫秒。采样期间有其他任务。插桩会改变开销，各函数也没有覆盖所有执行时间。这些数据仅用于选择实验。

|输入|页数|轮数|Lua 记号调用|加载格式|宏调用|断行|
|---|---:|---:|---:|---:|---:|---:|
|八节中文数学与 TikZ 讲义|9|2|2635.8|533.5|1393.6|78.1|
|测量表与正文|2|1|772.1|205.1|19.9|6.0|
|十万次计数宏|1|1|859.0|206.9|31.1|0.9|
|TikZ 绘图|1|1|1264.3|217.1|129.6|0.04|
|长文|24|2|2531.5|509.8|57.5|226.2|

讲义的大头包含 Lua 调用和回调。格式加载每轮都会执行，短文也有明显开销，且可以在不改变宏、节点或回调生命周期的条件下单独测量。实验检验把许多小请求合并到较少的 zlib 调用能否节省时间。

## 原理和限制

只给独立实验二进制设置 `NOVATEX_READAHEAD=1`。缺省和 `0` 沿用原始 `gzread`。未知值和无法分配 32 KiB 的情况带原因退回原读取。预读区仅在打开格式输入后分配，先耗尽未读数据，再为小请求填充。大段直接读入目标。不到请求长度就继续读，提前结束或读出错时终止本次加载，禁止将未初始化的尾部交给字节序转换。关闭时释放缓存和计数。没有修改磁盘格式、写出、字节序或 TeX 对象。只测试可信的固定格式，不提供任意损坏格式的恢复。

每次开启都要求记录请求数、预读次数、直接读取次数、复制字节数和直读字节数。它们是 `gzread` 调用与解压后字节，不能换算成少读的磁盘字节。zlib 已有自己的缓存，额外复制可能抵消节省。分配失败时验证器不会将回退记成开启成功。

## 复测

准备[固定归档](native-build.md)，对各步骤使用新目录。原版与候选的双构建先完成 `tools/check_twins.py`。共享 CI 的构建只验证行为。

```sh
python3 tools/build_twins.py --archive out/texlive-source.tar.gz --optimization O2 --output out/O2 --jobs 4
python3 tools/check_twins.py --build out/O2 --output out/twins-O2-checked
python3 tools/build_profile.py --archive out/texlive-source.tar.gz --twins out/O2 --output out/phases --jobs 4
python3 tools/bench_projects.py --twins out/O2 --variant out/phases --runs 2 --output out/project-phases
gcc -std=c11 -O2 -Wall -Wextra -Werror tests/readahead_control.c -o out/read-control
NOVATEX_READAHEAD=1 out/read-control
python3 tools/build_experiment.py readahead --archive out/texlive-source.tar.gz --twins out/O2 --jobs 4
python3 tools/bench_projects.py --twins out/O2 --variant out/readahead --readahead --output out/read-projects
python3 tools/bench_experiment.py readahead --twins out/O2 --output out/read-checks
python3 tools/bench_experiment.py readahead --twins out/O2 --case survey --warmups 1 --runs 30 --output out/read-survey
```

C 控制使用错位指针、跨边界请求、强制短读、截断和分配失败。项目检查另用默认、关闭、开启三个启动器逐一对比原版的宏重定义、分组、字符类别、嵌套错误行号、节点身份、断行和 Lua 回调。讲义和四个负载按六种次序轮换原版、关闭、开启。逐次核对独立目录的 PDF、字形、辅助文件、实际输入顺序及讲义写入记录。`projects.json` 保存每轮数据和进程峰值。完整回归还包括原有六类真实编辑。

## 本机结果

五个项目的每轮格式加载都观察到 1,235,926 次请求、175 次填充、4 次直读、5,734,400 字节复制和 9,651,454 字节直读。全部项目的对照通过。另在同机测量两页 `survey` 文档，预热一次后轮换六种次序，保留 30 组三路配对。没有与本机其他构建并行运行。

|进程|完整构建 P50 / P95 毫秒|峰值 RSS 中位 / 最大 KiB|
|---|---:|---:|
|无补丁原版|1300.293 / 1528.692|101466 / 114768|
|编入但关闭|1285.952 / 1458.372|106016 / 115256|
|开启|1258.198 / 1519.024|101826 / 115272|

逐对原版与开启耗时比中位数 1.0395，95% 区间 [0.9564, 1.0964]。关闭与开启为 1.0066 [0.9699, 1.0654]。原版减去开启的中位差为 48.69 ms，95% 区间 [−57.993, 122.197]。按仓库固定种子抽样 10,000 次。没有确认实质收益，保留默认关闭的负结果。计时覆盖引擎进程，独立 PDF 复核是额外审查工作。没有由这组数据推断热编辑的发布延迟、跨平台收益或共享 CI 性能。
