# 第十九轮 · 从真实执行前缀继续

本轮固定起点为修复后的 `v2/evaluation`（`4c935a21`）。同源 LuaHBTeX 保持默认，实验只在 Linux x86-64 的私有、单写者、受审语料实验室内显式运行。未开放任意用户稿件，也没有安装后台服务。论文稿件、配置、密钥和持久化内存映像都不进入本实验。

## 初始化契约复核

`nv2_scan` 原先接收 `&mut Batch`。展开器在栈上分配的 `attempt` 没有初始化整个 `batch`，包括仅开 D 而历史未命中的路径。按 Rust [MaybeUninit](https://doc.rust-lang.org/std/mem/union.MaybeUninit.html#method.assume_init_mut) 与 [ptr](https://doc.rust-lang.org/std/ptr/index.html) 的引用有效性要求，事后写入长度不能补救已经形成的无效引用。网页在本环境被拒，交叉核对 rustc 1.85.1 源码中 [MaybeUninit](https://github.com/rust-lang/rust/blob/1.85.1/library/core/src/mem/maybe_uninit.rs) 与 [ptr](https://github.com/rust-lang/rust/blob/1.85.1/library/core/src/ptr/mod.rs) 的同名文档。

修复 `70c39f0c` 把出参改成裸指针，先拒绝空或未对齐地址，对有效存储先写零长度，随后只写占用槽及参数，成功才发布长度。调用方仍须提供足量独占存储且与输入不重叠。`Plan` 来自已初始化的表或零初始化对象，`Context` 也是，未放宽约束。保留原来 160、820、1264 字节三种布局。C 驱动首次使用未初始化栈对象，另以哨兵核对尾部。Rust 用 `MaybeUninit` 及 96、97 槽边界覆盖拒绝路径。

`23e26715`、`d55a7e58`、`4c935a21` 逐级包含修复。GCC 14.2 和 rustc 1.85.1，同源 O2。以下摘要仅指这一批复测，[第十八轮原始测量](v2-evaluation.zh-CN.md)保留原义。

| 构建 | SHA-256 |
|---|---|
| 原版 | `a42d5f5f1aa57b538abbc7b9c24c64792fe7aae2c1f0a0eb16fbd2f2498f2a28` |
| V2 审计 | `97b2b7ecd5a947b18685542ccdddc173496982d39ac45aa9b1705d6b3f77fc49` |
| V2 普通 | `9be644663c73e830aeea211b7741ba6fed75bd9148630f29d6baa99036681fab` |

两版各跑 C、D、CD、ABCD 和全关，嵌套宏首稿与实际改稿共 20 次交付、30 轮。PDF 均与同辅助原版逐字节相同，读写及诊断相符。另重跑 [C/D 反例](v2.zh-CN.md)、书目替换、取消、冲突、旧请求和编译中再编辑不覆盖成功发布物。ABCD 在双文件、24 页长稿、跨章与链接样例的 21 次交付通过干净及同辅助比较。这里只报告兼容性。

## 采用的边界

* [Tenkana 1.1.1](https://ctan.org/pkg/tenkana) 和[手册](https://ctan.math.illinois.edu/support/tenkana/tenkana.1)，GPL-3.0-or-later。[前轮锁定](review.zh-CN.md)的 TeX Live r81466，命令摘要 `7c929457…`。本轮复查 CTAN 与镜像，未见更新版。读 `snapshot.py` 的 plan、save_snapshot、resume、kill_holders（源码摘要 `93a0b418…`），`tenkanasnap.c` 的文件位置和持有进程（`fd86d895…`）以及 `shim.py`（`44d4188a…`）。导言、章节和行首暂停能保留已执行的工作。复跑 #63 时，North 改 South 后开、关快照都零轮返回 North。前后各追加一字节时，两轮分别得到 PBB 和 PBPB。保留为独立进程对照，不复制实现或沿用其命中判据。
* [Realtime TeX](https://github.com/HenryXiaoYang/realtime-tex/blob/d9eb5ad7cbd220a7f83912afbd93b3f3c5a4c8af/docs/how-it-works.md) 和同提交 `tex/rtex-dl.lua`，MIT。段落需要周围的字体、参数和版面上下文。本实验直接保留运行中的输入栈与节点，最终仍须验证全局引用及交付。
* [Texlang](https://github.com/jamespfennell/texcraft/tree/c1dbf5dfe3a480daf73972c394ac8231e0c6ebd0/crates/texlang/src) 的 `command`、`token` 和 `vm`，crate 清单声明 MIT。命令区分展开与执行，控制序列名使用不透明编号。采用分开审计表示与执行的思路。当前 Lua 接口仍可观察真实的 Token 编号。
* 沿用 NovaTeX 的同源链接、私有 TeX 树、辅助收敛和 PDF 比较。原有导言、跨章与 20 页历史实验中的固定断点只用于回归。V2 D 仍独立保留，不扩大跨轮参数表。

## A · 活的输入及后端

[构建脚本](../tools/build_checkpoint.py)校验上游 `6a300188…`、O2 双树、被换入的源码及原始重新链接。直接在 `lua_input_ln` 取得下一条物理行、运行 Lua 行过滤器之前进入 [C 后端](../engine/checkpoint.inc)。只有主文件、无定制读取器、单线程、非 Lua 执行中、有可核验的打开输出时才保存。最多六层，按物理进度和真实 shipout 间距选择。导言及正文都可以成为断点。只保存执行到该处的字节、位置、进程内字体与 Lua 状态、未刷出的后端缓冲及对象编号。每处主文件前缀及已刷出的输出各限 16 MiB。

保存点的父进程停留在同一个 C 栈帧，子进程继续排版。父进程放弃可写文件描述，不延迟子进程的关闭事件。恢复子进程重新打开输入、逐字节复核并走过已读前缀，清掉 libc 读超前。对受控的输出重建前缀和偏移，后续由原 PDF 后端生成剩余页、交叉引用表和结尾。完整旧 PDF 在每轮调用前删除。内存只在本机通过写时复制继承。父进程按栈次序 wait4，退出不用 TeX 的结束钩子。进程组可取消，子进程设有父进程死亡信号。

[Rust 账本](../engine/checkpoint.rs)持有输入字节、代次及各层截至保存时实际读取的项目文件。上下文含工程目录和 inode、命令、环境、辅助输入与文件名集合。新增名字可能遮蔽原命中，删除名字可能让后续目录生效。任何此类变化都退到头部。已有文件按首次实际读取决定作废层，主文件按首个不同字节决定。失效后代销毁，选择最后一个仍有效的父进程。[宿主](../tools/checkpoint.py)只操作私有目录，首轮无辅助输入使用原版。辅助输入变化时重新执行，不跨代假定引用已经收敛。显式 Lua、外写或观察能力不足的情况保守全编。源码筛查仅为受审实验的额外限制，不能为任意 TeX 程序证明纯度。

审计引擎 `dcc39c5e017806af144beb2e0669695626c030c5e3ce78c7cf8b108947bd67d1` 计数实际 `macro_call`、行补充和已输出页。26 页原创 logbook 有 24 个独立章节、目录、数学和跨页引用，稳定完整轮执行 329,944 次宏调用。每次改稿后都保留完整 26 页，结果逐字节等于同辅助原版。

| 修订 | 恢复字节 | 已输出页 | 跳过宏 | 继续执行宏 | 继续输出页 |
|---|---:|---:|---:|---:|---:|
| 尾章 | 3130 | 14 | 293465 | 36479 | 12 |
| 中章 | 1649 | 8 | 274901 | 55043 | 18 |
| 首章 | 299 | 2 | 255737 | 74207 | 24 |

撤销和重做也通过。旧 `long` 把 24 页放在一个循环中，末页的修改物理上位于循环定义内，恢复点未输出任何页面，只跳过 27,461 次宏调用。双文件首段跳过 27,457 次，末段跳过前两页，外部文件变化跳过 27,458 次。中段增页第二轮从头执行，导言变动两轮都从头执行。三组共 19 次交付通过新目录和同辅助比较。完整字节、像素、文本、位置、字形、页数、链接、读取次序、写关闭、辅助文件及警告一起核对。审计计数不能代替等待时间。

## 复现

沿用[第十八轮的准备](v2.zh-CN.md)。`TWINS` 为同源 O2 树，`PROBE` 为已核验的启动探针目录。`DOCS` 指向 TeX Live 文档树，`DIST` 指向 texmf-dist。每次使用新的输出目录。额外的三份真实稿件在编译前由[清单](../tools/checkpoint_corpus.py)冻结。它们来自声明 LPPL 1.3c 的包，仓库不分发原稿。

```sh
set -- --twins "$TWINS" --probe "$PROBE" --docs "$DOCS" --dist "$DIST"
python3 tools/build_v2.py --twins "$TWINS" --output out/v2-audit --audit
python3 tools/build_v2.py --twins "$TWINS" --output out/v2-normal
python3 tools/verify_scanner_matrix.py "$@" --audit out/v2-audit --ordinary out/v2-normal --output out/scanner-proof
python3 tools/build_checkpoint.py --twins "$TWINS" --output out/cp-audit --audit
python3 tools/verify_checkpoint.py "$@" --checkpoint out/cp-audit --only logbook --only tide --only long --output out/cp-proof
```

`proof.json` 保存修订摘要、执行次序、每轮恢复位置、读写证据、轮数、耗时和进程数据。异常时报告标为未完成。还原只需停用实验命令，继续使用同源原版。macOS 和 Windows 只测可移植账本及既有路径，不会走 Linux 的 fork 和 /proc。共享运行器只验证行为。

## B · 依赖、失效与发布

[守卫](../tools/checkpoint_guard.py)把记录文件中的实际输入、日志中的字体、引擎和附加查找目录纳入下一轮决策。比较文件身份与字节摘要，逐个枚举额外的有序目录，保留空搜索槽。三棵分发树采用封闭的索引环境，入口和退出均验证清单。无从枚举的额外搜索路径、动态输入、未知项目原生模块和外写均在启动前走原版。项目目录的写关闭由独立的 inotify 观察。出现已经关闭的写者或主文件有独立读取时，后面的暂停位置不再接纳。若守卫在执行中失效则终止交付，不重试已执行的副作用。

`proof.json` 分列首个不同的主文件字节、失效层数、实际恢复点、每处当时读过的项目文件、外部依赖数、字体数和守卫时间。宏定义、寄存器和字符类别随着真实执行状态一起保存，前缀改变从更早位置重新建立状态，不尝试逐宏猜测依赖。已知的 Lua 调用、回调、时间、随机及外部写入采用全编。TeX 分发、格式、缓存及外部资源必须在私有实验期间受控，不能推论任意第三方宏包、原生扩展或动态构造的控制序列都可以安全恢复。

[实跑反例](../tools/checkpoint_controls.py)沿用相同的 Linux 审计引擎。命令接上文的变量。

```sh
python3 tools/checkpoint_controls.py "$@" --checkpoint out/cp-audit --output out/cp-controls
```

* Lua 读取从 North 改为 South 时实际显示 South。外写两轮产生 PBPB，下一次真实改稿追加 PB。逐轮比对文件内容、关闭次数和顺序。动态回调使用当前环境和读数。含时间与种子随机的路径走全编。
* 新增、删除、同名遮蔽、同长度同时间戳替换和跨页引用分别对照全新与同辅助原版。跨页由 2 页变为 3 页，首轮命中第 2 层，第二轮重新执行。额外的同名宏包试验覆盖首次未命中、前置包出现、调换顺序及删除，依次输出 Low、High、High、Low、Low、High、Low。A→B→A 无跨工程命中。
* 复用 V2 私有输出事务。C 子进程在 Rust 已选层后独立拒绝篡改前缀。源稿在执行中再次变化、取消、超时、杀掉持有进程及第 5 行未定义控制序列都保留上次成功 PDF。最初故障注入依赖内核未提供的任务 children 列表，改为通过本实验启动的进程句柄触发，重测通过。子进程采用 Linux 临时 subreaper 及独立进程组，只等待本组后代，退出时恢复原设置。没有磁盘恢复或跨机迁移。

## C · 连续宏体作为执行输入

在 [Rust 执行存储](../engine/checkpoint_tokens.rs)中，宏体第一次进入 `begin_token_list` 后按真实 Token 编号采集。每个槽保存拥有者、非零代次和一段连续的值及后继。按位置反查代次、槽和序号。`get_next_tokenlist` 在宏帧中直接取出词及下一编号，随后仍执行原来的控制序列查表、参数栈、分组及展开。嵌套宏返回、重复进入和别名不依赖单个向前游标。切换输入、修改类别码及 Lua 观察时，原有编号保持可见。原链仍为参数匹配、诊断、回收和未接管路径服务。

[构建器](../tools/build_checkpoint.py)锁定了上游全部访问 Token 存储的源码集合与字节。24 个对应的 C 翻译单元重编，单独引擎库中的 `printing.c` 只为诊断读链。直接写、设置宏、引用计数、快速分配与回收均先经[写屏障](../engine/checkpoint_tokens.h)。读宏改为 const，未转接的直接赋值会编译失败。每次写入先使受影响的整段失效，冲突和共享槽在替换前解除反向边。4096 槽，每段最多 96 词，位置上限为 2²⁰。长列表、无效位置和未观察到的所有权均保留原取词。不能追踪进程外代码直接改写内部地址，禁止用此实验装载未知原生模块。

[逐词审计](../tools/verify_token_bodies.py)仍逐一比较旧链的值与后继，不等立即终止。普通版去掉这项差分探针，保留所有权、代次和写屏障。命令沿用 A 的环境变量，需用当前源重新构建。

```sh
python3 tools/build_checkpoint.py --twins "$TWINS" --output out/span-audit --audit
python3 tools/verify_token_bodies.py "$@" --checkpoint out/span-audit --output out/body-proof
python3 tools/verify_checkpoint.py "$@" --checkpoint out/span-audit --bodies --output out/joint-proof
```

Linux x86-64，审计引擎 `47ab722b384e5c8c41ceece6de25dd6102a2a1e1518113c4e03cf34bfb3848e1`。分隔参数与展开次序、嵌套、重定义与 Lua 回调、调度和基础文档五组各两轮全部逐字节一致。额外比较 Lua 读取的编号、`token.set_macro` 修改后的值、活动字符和回调记录。第 9 行错误在开、关、无效开关及原版保持一致。

| 计数口径 | 合计 |
|---|---:|
| 进入的非空宏体 / 已有表示 | 315509 / 276248 |
| 真实宏帧取词 / Rust 直接交付 | 4688442 / 3371297 |
| 新建段 / 写入失效 | 32899 / 16247 |
| 采集时读取的原链节点，含放弃的采集 | 1031327 |
| 普通版路径需读的原链节点，未接管加上采集 | 2348472 |

在这个取词点覆盖 71.91%，扣掉采集成本后，原链读取次数按路径推算减少 49.91%。不含扫描参数、其他读链位置或审计专用读回。它不能说明全机性能。`NOVATEX_TOKEN_BODIES=1` 只在独立实验引擎生效，省略或设为 `0` 关闭。检查点由私有控制通道单独启用，`--bodies` 显式组合二者。

组合审计首批共 20 个工程。旧十工程、增补、长稿、双文件和 logbook 全部保留。另三份冻结的真实稿件中，metadata 的四次交付通过，动态路径未命中。tianqing 缺少 Erewhon-Math，leading 缺少 newpxtext.sty，原有 xiaoshan 仍为第 13 行垂直溢出。原版及候选均失败。首次执行在未分类的缺字体错误处停止，补入通用缺失资源诊断后单独重跑三份新增稿。未变更引擎、文档内容、字体或准入条件。前三路对照中 17 个工程的 93 次候选交付、128 轮均与同辅助原版逐字节一致。首稿之后 76 次请求（含一次无修改），61 次首轮从检查点继续，14 次动态全编，一次导言失效。统计只涉及成功交付，三份未完成的工程不进入性能配对。

## D · 完整交付

[无探针实测与复现](checkpoint-evaluation.zh-CN.md)补充三份外部文档，与修复后的 V2、同源原版和独立 Tenkana 比较。按工程保留未交付、动态全编和关闭顺序不符的记录，分别报告首编、改稿、持续修改和完整会话。
