# 第二十轮 · 连续编辑和空会话

基线为 #77 的 `80af645c`。保留第十九轮配方、二进制身份和所有历史测量。候选只供 Linux x86-64 的本机、单写者、受审项目实验。默认命令和发行路径保持不变。撤回时停止实验进程并改用同源原版。所有保存点随进程退出一起消失。

## A · 多文件输入边界

[引擎](../engine/continuation.inc)从固定 LuaHBTeX `6a300188…` 的 `texfileio.c` 接入两处。

* 进入真实物理输入时，按设备、inode 给宿主发送当前打开的文件身份。主文件仍在读下一行之前检查物理位置。定制读回调或 Lua 行过滤会阻止后续保存。
* `start_input` 解析完文件名、打开章节之前也可保存。只保留单层主输入，要求无其它读描述符、不在 Lua 中、已有页输出且进度足够。多层嵌套中的修改从覆盖它的外层边界重新进入。主输入重新打开、逐字节复核前缀，排除 libc 读超前。上限仍为六层。

[宿主](../tools/continuation.py)在私有目录的每级子目录观察打开、移动、创建、删除和写关闭。每次保存前分别检查引擎报告、本地实际打开的名字与已刷出的 recorder。主文件须只有一条读取记录。丢失的输入记录、独立重读、未知写入、溢出或已关闭的写者阻止保存。Web2C 的临时 recorder 必须有同一 cookie 的移入、移出事件，且目标是本作业的记录文件。选择旧状态前重新校验上轮完整 recorder 的身份及内容。观察器建立失败时在执行前全编。每次比较又用独立观察器核对实际写关闭顺序。

Rust 账本将完整局部名字集合、辅助状态、环境和命令作为上下文，新增与删除都失效。规则同时覆盖过去未命中的查询和同名遮蔽。已有局部文件按各层实际读取的字节失效。附加的有序查找目录、真实外部输入和日志中的字体经过文件身份及 SHA-256 校验。只允许封闭发行树和受审输入。支持相对子目录、局部样式、图片和已经生成的外部书目。纯粹切换 expl3 语法不再直接拒绝。宏能间接构造任意效果，静态预检只提供额外限制，不能证明任意 TeX 程序安全。未知资产、显式 Lua、外写、时钟和随机等仍保守全编。没有为未知宏包、任意目录之外的写入、并发修改或其它系统提供通用快照。

### 独立对照

A 的 O2 审计二进制为 `3a74b389659e953b7a26f44b68ec5e5dd14abd8da2b4adbfb29b3c200a39a2ad`。五个工程的 26 次交付逐次与干净、同辅助原版比较，候选 PDF 均与同辅助原版逐字节一致。逐页像素、文字、位置、页数、链接、辅助收敛、外部读取次序、警告、生成文件及写关闭一起核验。下表计的是审计版的实际宏调用与已输出的页。改动早于第一个安全边界时从头执行。

| 工程与修订 | 完整页数 | 少排页 | 跳过宏 | 继续执行宏 |
|---|---:|---:|---:|---:|
| field 嵌套尾改、换图、改书目、中章，各一次 | 10 | 4 | 287167 | 18369 |
| field 首章 | 10 | 1 | 278247 | 27289 |
| field 局部宏包、导言 | 10 | 0 | 0 | 305536、305692 |
| annotations，上一轮全编 | 4 | 0 | 436112 | 370935 |
| metadata，上一轮全编 | 4 | 2 | 529061 | 277345 |
| logbook 尾章 | 26 | 14 | 293465 | 36479 |
| long 循环体中的尾页修改 | 24 | 0 | 27461 | 36569 |

循环定义本身在前部变化，旧迭代状态无法跨越该依赖。保留前面的宏初始化，24 页全部重新排版。八章 [field](../tools/project_corpus.py) 为原创，七次改动累计在同一修订链上。图片数据现场生成，文末参考文件不是外部 BibTeX 进程。

额外实跑了 Lua 读取 North/South、追加写入、同尺寸同时间戳替换、缺失后出现、同名遮蔽、包查找改序、跨页增页和动态回调。追加轨迹两轮得到 PBPB，下一轮累计 PBPBPB。选点后前缀损坏、修订冲突、取消、超时、崩溃和未定义命令均保住上次发布物并收回持有进程。工程 A/B/A 没有跨工作区恢复。截断和删除已收敛的 recorder 分别得到 `recorder-changed` 和 `recorder-lost`，两次都在使用任何持有进程之前走完原版路径。

### 实现来源

沿用[前轮所列版本和许可](checkpoints.zh-CN.md#采用的边界)。本轮复看 TeX Live r81466 的 Tenkana 1.1.1（GPL-3.0-or-later）的缺失输入、文件偏移和进程回收，作为独立工具比较。Realtime TeX `d9eb5ad7`（MIT）的段落边界依赖周围上下文，局部预览不满足完整交付。Texcraft/texlang `c1dbf5df`（MIT）的 Token、命令和虚拟机区分表示与执行，不能直接替换 Lua 可见编号。复用本仓库的 O2 重链接、实际 TeX 输入栈、原生 PDF 后端、宿主和差异判据，未搬入上述三个项目的源码。

### 复现

复用[第十九轮准备步骤](checkpoints.zh-CN.md)的 O2 双树、诊断器、发行文档和独立 AMS 样本。选择对应提交及全新输出子目录。下方 `COMMON` 为 Bash 数组，含 `--twins`、`--probe`、`--docs`、`--dist` 四项。

```bash
python3 tools/build_continuation.py --twins "$TWINS" --audit --output out/project-audit
python3 tools/verify_continuation.py "${COMMON[@]}" --checkpoint out/project-audit \
  --only field --only annotations --only metadata --only logbook --only long --output out/project-proof
python3 tools/checkpoint_controls.py "${COMMON[@]}" --checkpoint out/project-audit --project \
  --output out/project-controls
```

在第一轮完成后改变私有缓存的文件集合，下一轮实际返回 `cache-changed`、恢复深度 0。与另一目录里的原版相比只有 PDF ID 差异，逐轮读取、实际写关闭和最终交付对照通过。另复跑 A 的拒绝、工作区切换、跨页重排和存活期控制，其中 6 项在选中第 2 层后故意失败，均保留旧发布物并回收进程。

## B · 一次空会话内的初始化

用[原版及配套诊断器](../tools/profile_convergence.py)独立跑 field、logbook、long 和 tide 的首次完整交付。四次新建工作区、9 轮，私有发行缓存已热。单轮进程时间中位数 908.20 ms，`luaotfload.main` 279.25 ms，其中模式匹配 157.90 ms、源码编译 54.06 ms。各列分别取中位数。诊断开销、首次磁盘读取及调度都有扰动，这组数据只用于定位重复工作。

在实测的固定格式上，第一行读入后还会执行 `every_job`，中途会进入另一个输入层。现在在 `get_next` 第一次回到主物理输入层时，要求第一行尚未取词、非 Lua 重入、单主文件、尚未输出页、打开的写者恰好为日志和 recorder。读取到的首行字节也进入 C 复核。field 的这一点已记录 46 次 Lua 文件读取。第一轮由同一进程正常初始化，保留这个父进程，子进程排完首稿。初轮不采集注定会因辅助文件改变而失效的正文快照。

第二轮及必要的后续收敛轮重新取词、读取本轮辅助输入并生成完整 PDF。这个父进程只为首次修订保留，须复核工作区和 inode、命令、环境、所有输入全字节、外部依赖、可写字体缓存目录中的名字及文件身份。缓存为空或查不清时先全编。任何源码变化永久撤销这层的独立选择资格，之后仍可保留在有效正文父进程下面。原来六个正文槽不变，最多额外一个等待进程。没有预编译稿件、跨工程共享 Lua VM 或改写持久格式。回收、验证、进程和状态成本在交付实验中一并计入。

审计二进制 `d63e20a770a79f350b19e43a98416c8b75111111e70056310b050e399830866f`。上述四个工程 27 次交付、34 轮，全部匹配同辅助原版，另有独立干净对照。首稿 9 轮中的 5 轮从初始化状态继续，各省去 304 次初始化宏调用，复用页数全部为零。26 页工程第二、三轮仍执行 329671、329640 次宏调用，均排出完整 26 页。中段改稿增页后第二轮从头执行，首行导言改动也从头执行。

```bash
python3 tools/profile_convergence.py "${COMMON[@]}" --output out/first-profile
python3 tools/verify_continuation.py "${COMMON[@]}" --checkpoint out/project-audit --startup \
  --only field --only logbook --only long --only tide --output out/first-proof
python3 tools/checkpoint_controls.py "${COMMON[@]}" --checkpoint out/project-audit --startup \
  --output out/first-controls
```
