# 第二十二轮 · 直接消费编号节点

正式起点 `a55fcf353d0e7dfc1a022c8d345ae2493800dff7`，树 `4b745fda638466dd7e1c9fdf44490ffc8dbbeef0`。仅供受审输入、Linux x86-64 本机实验。原有命令、[AB](continuation.zh-CN.md)、[FSD](frames.zh-CN.md) 和全部旧配方及失败记录保留。[独立诊断数据](../benchmarks/general/arena-profile.json)包括原版预筛、每轮计数、同次旧实现对照、ELF 布局、原版采样和空缓存复核。耗时结论另用无探针构建。

## A · 关闭和编译去除

沿用固定的 LuaHBTeX 1.24.0、O2 配置及[上游来源和许可](checkpoints.zh-CN.md#采用的边界)。直接复用该版本的 `smemory_word`、`get_avail`、`flush_list`、`begin_token_list`、`macro_call` 匹配器和跳转表。两套干净归档分别重链，候选归档不带实验对象或替换时保存为 `erased`，与参照 SHA-256 均为 `a42d5f5f1aa57b538abbc7b9c24c64792fe7aae2c1f0a0eb16fbd2f2498f2a28`。

新程序 `checkpoint` 默认关闭。只接受 `NOVATEX_TOKEN_BODIES=1`，零或缺省均关闭，无效值、初始化模式或表分配失败报告原因并走原路径。恢复协议另由既有宿主开启。主循环入口一次选择版本，宏调用入口一次选择，弹出实参时检查所属槽位。无条件保留 AB 的物理文件入口检查。C 源只替换六个编译单元，逐个核验固定写入点的源文件集合。取词内环和任意原生写操作均不查询实验模式。执行器只观察输入状态。

下表为 GCC 14.2 的普通构建，单位为指令区字节。`nm -S` 记录大小和地址，`objdump -d` 复查符号引用。新分支用 `noinline` 分开 `nv_call` 与 `nv_control`，其代码仍占二进制空间。

| 函数 | 原版 | 上轮 | 本轮 A–C |
|---|---:|---:|---:|
| get_next | 3216 | 3884 | 3298 |
| get_x_token | 156 | 537 | 156 |
| macro_call | 2403 | 8012 | 2581 |
| main_control | 4796 | 6128 | 4847 |
| scan_toks | 1176 | 1987 | 1176 |
| get_avail | 219 | 285 | 219 |
| flush_list | 69 | 129 | 69 |
| end_token_list | 257 | 257 | 353 |

上轮有 269 个直接调用 `cp_span_write` 的位置。关闭时仍要检查反向表指针，不能将静态调用位置数当成动态调用次数。`get_next/get_avail/macro_call/scan_toks` 对该函数和 `cp_reverse` 合计各 1/2/41/28 处引用，本轮均为零。硬件指令、分支和缓存未命中事件在本机 `perf_event_open` 返回 EPERM，未调整权限。指令区布局、分支与文件入口均可能影响关闭耗时，不能由反汇编分摊百分比。

## B · 唯一存储和回收

- 定义、读格式和局部或全局替换继续写唯一的 `fixmem`。宏头拥有引用，模板和正文均为编号链。正常压入增加原引用，弹出仍按原逻辑释放。别名、重定义、嵌套调用和 Lua 看见原编号。没有第二份值数组、全局反向索引、写屏障或转成兼容视图的步骤。所有宏仍使用原链，未声称消除了指针追逐。
- 真实参数先由匹配器拥有。发布前失败仍由原匹配器清理。成功并通过栈界检查后，非空实参由 `param_stack` 独占，重复引用只借用。仅附加末节点编号与长度。该版本只有 `expand.c` 写实参栈，`textoken.c` 借用，`inputstack.c` 回收，Lua token 对象单独分配。没有跨扩容的地址。弹栈先清槽，再把尾接回 `avail`，整链一次归还，扣减原 `dyn_used`。空实参或未接管的槽仍执行 `flush_list`。若以后允许外部重连活实参，必须先停用该优化并复核所有权。
- C 与 Rust 校验宽度、对齐和字段偏移。每一普通独立进程一次 Rust 分配、一次销毁，恢复子进程沿用父进程的写时复制状态。容量 20,000 的表请求 160,000 字节，单个槽 8 字节。扫描中的局部记录上限 9 × 8 字节。只有审计版发布及回收各跨语言一次，逐节点验证边界、尾和精确长度。两套等价 token 表示同时存活的峰值、物化字节和回写字节均为零。原生实参复制与栈元数据仍计成本。

同目录同一 `order` 首轮，两代各 29,320 次宏调用、41,852 个实参帧，PDF 及逐轮证据一致。上轮 `ft_install` 的 51,411 次词读取紧接一次 8 字节写，含之后拒绝的安装。本轮删除了这些镜像写入，共 411,288 字节和 1,844,900 次写屏障检查。上轮保留容量 4096 × 96 × 8 字节的词数组和 2,097,152 字节反向表，未用容量不能算作同时存活的副本。原版自身没有这份镜像。

本轮 7,024 次无参数、22,210 次带模板，86 次交原路径。非空实参发布和归还均为 36,443 次，峰值 45 槽，结束为零。省去回收追链 376,627 个节点，扫描仍有 399,029 次实参节点填充。普通列表读取 389,790 次，直接路径尝试及取出均为 297,015 次，其中 60,976 次后继紧邻。模板值/链访问点 520,046 / 102,679 次。另有段预检 152,792 次及内层重读 99,166 次。各口径是源码事件，不能当作硬件访存总量。4,096 次重用压力稿首轮发布及回收 61,109 条链，共归还 454,961 个节点，4,376 次分隔回退，Lua 观察点与原版一致。

## C · 模板、扫描和执行

共用原模板匹配及重叠分隔逻辑。段路径只处理同一宏或实参帧内的完整无分隔组、或单个普通字符分隔的无组片段。最多预检 256 个输入，验证空闲前缀且不分配临时词数组。通过后直接填入最终节点，利用已有空闲链接。线性区段用编号加一读取，其他仍跟随后继。两枚括号保留原回收后的编号、内容及顺序，实际仍写入其值。上述首轮处理 7,726 个组和 722 段分隔参数，拒绝 15,490 次，仅 3,056 个内部节点能按连续编号取值。

段内遇到参数替换、表格边界、段落、外部命令、回调状态、追踪、中断、越界或空间不足，在提交前回原匹配器。已消费的左括号不会重读。正常直接取词实时查询 `eqtb`，占位符只推进一次并压入真实实参帧，后续失败从当前帧继续。主循环仍执行原中断检查、诊断和分派。局部控制、特殊展开和文件读取继续使用上游实现。回归包括空组、重叠分隔、动态类别、分组、局部和全局赋值、递归、对齐、Lua 回调改宏、编号、命令与宏追踪、三处扫描错误及嵌套错误第 9 行。未穷举任意 Lua 重入、异步中断的所有时刻、恶意格式和第三方原生扩展。

## 复核方法

沿用[上轮本地实验](frame-evaluation.zh-CN.md)中的发行树、文稿与探针。下例的 `lab` 表示包含 `--twins --probe --docs --dist` 及其值的 Bash 数组。`papers` 另含 `--tenkana --ams --manuals --guides` 及对应目录。输出目录须为空或尚未创建。`frames_audit` 为上轮审计版目录。

```bash
python3 tools/build_arena.py --twins "$twins" --output out/arena
python3 tools/build_arena.py --twins "$twins" --output out/arena-audit --audit
python3 tools/verify_arena.py "${lab[@]}" --checkpoint out/arena-audit \
  --frames "$frames_audit" --output out/arena-identity
python3 tools/verify_arena_projects.py "${lab[@]}" "${papers[@]}" \
  --checkpoint out/arena-audit --only logbook --only long --only field --output out/arena-three
python3 tools/arena_profile.py "${lab[@]}" --ams "$ams" --manuals "$manuals" --output out/arena-profile
```

审计重放沿用干净原版、同辅助历史原版、同历史候选三路检查。先比干净语义，再比同历史的每轮资源、警告、生成文件、写入次序和 PDF。26 页 logbook、24 页 long、10 页 field 共 20 个修订点，候选 24 次实际执行，全部同历史 PDF 字节相同。保留 `#85` 的控制目录隔离。以下留出选择在候选实现前冻结，未用来调整内核。

## 独立来源和预筛

`tools/arena_corpus.py` 的 SHA-256 为 `0cd577e448904e7b4058e64f550fe464903fbc21635d449e386a4c02fc9f3480`。保留 29 份既有修订及全部 6 份原版拒绝。新输入来自 Debian 的 [texlive-base 文档发行目录](https://deb.debian.org/debian/pool/main/t/texlive-base/)。两个包均为 `2024.20250309-1_all`。`--guides` 指向解包后 `usr/share/doc/texlive-doc/latex`。只改名及编辑私有工作副本。

| 包 | SHA-256 |
|---|---|
| texlive-latex-base-doc | `425288f5b1fac70e17cece93c9a102df69bf66f9143d9f6815709973e3d30670` |
| texlive-latex-recommended-doc | `cd67c01c25d7c0000d331c18ca884576fc117d0fe5622a7ac356ce38a976b68b` |

手工收集可独立编译的公开指南、通讯、实例和包文档，另含 CTAN 的 titlesec 和 enumitem。使用未改引擎和相同完整交付门槛。31 个候选的源摘要、长度、反斜线计数与判定在 `screening`，不是全发行抽样。按类别选合格页数最长的 base 指南 cfgguide（12 页）、LaTeX News 中的 ltnews35（8 页）和 recommended 中的 linenoamsmathdemo（13 页，1,077 个反斜线）。前两者为 LaTeX Project，LPPL 1.3c 或更高版本，后一份为 Karl Wette，LPPL 1.3 或更高版本。新增长稿最长 13 页，较长的 24 和 26 页工程来自前轮。各冻结三次累积修订，原版 12 个交付点全部通过干净与同历史比较。其余通过但未选的是 l3news09、ltx3info、modguide、ltnews39、ltnews34、section-doc。

| 原版失败原因 | 全部 22 个文件，省略扩展名 |
|---|---|
| 行盒超宽，部分还报告字体警告 | fntguide、clsguide、usrguide、encguide、clsguide-historic、etoolbox、psnfss2e、ltnews33、ltnews32、ltnews40、ulineno、translator |
| PDF 位置 XML 解析错误 | usrguide-historic、lualinalg、titlesec |
| 缺字 | ltnews37、ltnews31、ltnews30 |
| 输入错误 | lineno 第 58 行、fancybox-doc 第 80 行、beamerexample-conference-talk 在 inputenc.sty 第 164 行 |
| 缺依赖 | enumitem 缺 bera.sty |

空字体缓存中文 bulletin 在原版上重做两组，每组两次全新目录，交付和读取证据均一致。保留前轮拒绝记录，本轮正式计时仍逐次检查。
