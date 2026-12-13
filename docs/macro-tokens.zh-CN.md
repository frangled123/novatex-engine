# 宏体连续 Token 视图

[#9](https://github.com/frangled123/novatex-engine/issues/9) 试验已定义且只读的短宏体。原版链表继续保存完整语义，视图只影响已匹配完参数后扫描宏体的读取。此实验默认关闭，独立应用 `0004-tokens.patch`，没有叠加格式、会话或性能计时补丁。

## 怎样避免读到过期内容

1. 在 `macro_call` 完成参数匹配并设置正文的第一个索引后，由当前输入栈深度选择一个槽位。每层至多一份视图，共 128 层。更深的宏只走原路径。槽位只保存整数索引和 Token 值，不保存 `fixmem` 指针，不接管引用计数。
2. 首次调用依原扫描顺序记录每个已读单元的原索引、值和后继索引。只有连续读到空链接且长度不超过 32 的记录可复用。中断、跳步或过长的宏体不会完成记录。不会为了填充缓存而预读尚未消费的 Token。
3. 同一层的下一次调用必须有相同的宏表头和首个正文索引。对连续数组中将要返回的单元，再同当前链表逐项核对这三个整数。遇到局部重定义、地址复用、链接改变、Lua 活动或游标不匹配时，从当前单元起使用原表示。不同层的嵌套调用和参数展开不会推进调用方的游标。
4. 原程序继续解析控制序列的当前含义，处理参数、活动字符、分组、展开抑制和诊断。没有把控制序列的含义冻结到连续数组。全部校验、记录和丢弃成本都计入引擎运行时间。每次仍读取原链表，不能预设它会加速。

`out/tokens/bin/default-lualatex` 默认禁用实验，显式设置 `NOVATEX_TOKENS=1` 才启用。使用 `off-lualatex` 可以强制关闭，未知值给出诊断并关闭，`out/twins/bin/reference-lualatex` 始终使用无补丁的原程序。启用时退出报告 `NOVATEX_TOKENS_V1`，四个数字是从已核验视图交付的单元数、完成记录的宏体次数、原链表交付的宏体单元数和已发现的失效次数。未完成记录和超过容量的输入按原链表交付。失效计数为零不表示识别了每次写入，校验仅在可能读到缓存内容时进行。

## 复现

使用[无补丁双构建](native-build.md)的归档、运行树和同一激活环境。以下命令在仓库根目录运行，每次选择新输出目录。

```sh
gcc -std=c11 -O2 -Wall -Wextra -Werror tests/token_control.c -o out/token-control
NOVATEX_TOKENS=1 out/token-control
python3 tools/build_experiment.py tokens --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_tokens.py --output out/token-traces
python3 tools/bench_experiment.py tokens --output out/token-controls
python3 tools/bench_experiment.py tokens --case micro --warmups 1 --runs 30 --output out/token-micro
python3 tools/bench_experiment.py tokens --case survey --warmups 1 --runs 30 --output out/token-survey
```

- C 驱动直接编译同一份实现。它模拟重用期间的改值、改链接、进入 Lua 和跳读，验证从失效处立即返回真实数据，还检查嵌套、部分扫描、33 个单元和超深输入。它不向真实引擎加入测试专用写入接口。
- [展开样例](../benchmarks/tokens/order.tex) 开启 TeX 自带的宏与命令追踪。比对范围从第一条标记到最后一条标记，包含带分隔符的参数、活动字符、分组内外的含义、延迟展开、重定义和 `token.set_macro`。除了同源比较，另行核验 6 个预期值、可见文字和完整 PDF。
- [错误样例](../benchmarks/tokens/error.tex) 让第三次调用在第 9 行失败。要求退出码为 1、没有 PDF、控制序列名、内外两层调用和行号均一致。原版、默认、强制关闭和开启四种路径的诊断片段和展开轨迹存入 `tokens.json`。
- [微基准](../benchmarks/tokens/micro.tex) 对短宏计数 100000 次，计数不符时主动报错。[调查报告](../benchmarks/tokens/survey.tex) 是一份为本仓库原创的完整两页样本，包含文字、表格、公式、单位和调查记录。没有使用私人文档或将该样本当作用户工程的代表。
- 两个负载分别按[三方配对方案](startup.zh-CN.md#如何阅读结果)记录完整生成时间、逐轮数据、峰值 RSS、各类命中和差异。单独报告预热。CI 只跑功能检查和单组三方对照。已有的六例入口不增加这些实验负载。
