# 断行输入视图实验

[任务 #10](https://github.com/frangled123/novatex-engine/issues/10) 使用单独的 `0005-nodes.patch`。默认和 `NOVATEX_NODES=0` 沿原链表读取。只有值为 `1` 且退出统计注册成功时启用。其他设置给出诊断并关闭。要完全撤销改动，使用 `out/twins/bin/reference-lualatex`。

## 有效期

原版先做断字与连字字距处理，执行 Lua 的段前过滤器和可能替换整个断行过程的回调。只有实际进入原生断行的段落才建立视图。每轮搜索从当时的链表重新复制前 256 个顶层节点的编号、类型和后继编号。数据保存在单次调用的栈上。新一轮重读列表，嵌套调用有独立存储。Lua 完全接管断行时不建视图。

判断节点类型、取下一个节点之前都用活的节点核验这三项。任何一项不符，当次即改走链表并停用该轮剩余视图。未复制的长段尾部同样走链表。没有用缓存的地址去索引内存。字形、字宽、方向、属性、断字分支、胶水和惩罚沿用引擎数据和计算路径。不会重排节点、重编号或把属性改成另一份副本。实验假定输入给原生断行器的列表合法，不负责修复 Lua 造成的悬空指针或环。

## 核验和计量

按[原生对照构建](native-build.md)准备两个程序与同一格式，激活 TeX 及 PDF 检查环境。在 Linux 项目根目录使用未占用的输出路径。

```sh
gcc -std=c11 -O2 -Wall -Wextra -Werror tests/node_control.c -o out/node-control
NOVATEX_NODES=1 out/node-control
python3 tools/build_experiment.py nodes --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_nodes.py --output out/line-traces
python3 tools/bench_experiment.py nodes --output out/node-controls
python3 tools/bench_experiment.py nodes --case survey --warmups 1 --runs 30 --output out/line-survey
```

C 驱动在读取类型和后继之间改链接，另测嵌套、类型变化、遍历跳转与长段。真实样例由 `benchmarks/nodes/main.tex` 和 `observe.lua` 组成。第一段和第二段文字相同，第二段在回调中实际插入 22 pt 加 1 sp 的字距。若断点没变，测试就失败。另检查手动和自动断字、中文和带重音拉丁字符、TRT 和 TLT 方向切换。段前通过两套节点 API 互写互读属性，段后检查首字形仍为同一个编号并且属性保留。记录每行的字形序列、宽度、字距、胶水分量和十六进制浮点伸缩比例。首次加载和预热后的无补丁输出也须一致。仅在同一环境比较编号。

`NOVATEX_NODES_V1` 每进程依次给出原生断行调用数、搜索轮数、复制节点数、视图交付数、链表交付数、失效次数、构造总纳秒。无段落的表格允许全零。重复搜索从头再建，计入总数。构造用单调时钟读数，按段开销用总纳秒除以调用数，是当次进程的均值。完整构建包含检查、复制、重建、失效、计时和退出统计。构造计时不能涵盖读取时逐项核验的代价。

两页调查报告用三种程序交替完整构建，六种顺序均衡分配。每次新建项目目录，共用已预热的字体缓存。先核对逐页 PDF、辅助输出和输入清单，再分析时间。这个试验仍须读取原节点确保一致。仅凭命中比例不能得出加速结论。还未覆盖任意第三方断行器、复杂双向脚本排形和所有字体扩展组合。
