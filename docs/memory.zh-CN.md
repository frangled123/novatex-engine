# 内存核验

在 [Linux 会话](session.zh-CN.md) 与 [浏览器](qualification.zh-CN.md) 的本地准备完成后用全新输出目录运行。普通命令默认关闭 320 MiB 和 192 MiB 混排试验。CI 对 Chromium 与 Firefox 显式启用两档及 512 MiB 对照，并运行三次原生会话编辑。百次编辑长测仅在本地运行。

```sh
python3 tools/check_memory.py --twins out/twins --session out/session --edits 12 --output out/memory
python3 tools/build_wasm.py --archive out/texlive-source.tar.gz --output out/wasm-budget --compact
python3 tools/check_wasm.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --compact --floor --output out/budget
```

- `memory.json` 的 `process_peaks_kib` 来自编译进程，分别列出首编、保留辅助文件、干净进程和每次重放的峰值。父引擎与管理器的高水位另存。`idle` 在会话准备后及每次编辑结束后读取管理器和仍存活后代的常驻集，同一时点的总和可能重复计算共享页。采样不完整就不计算首尾差。这里检验固定长度序列，不能证明长期没有内存泄漏。
- `browser.json` 中 `process_rss` 只跟踪本次启动的浏览器及当时可见后代。Linux 约每 200 毫秒读取一次 procfs。若内核未提供 `children`，改用 `ps` 的两列数字获取父子关系，对后代再核实父进程，报告不记录进程号。短命进程可能未被观测。共享映射会重复计入，多进程 RSS 之和既不能代表独占物理内存，也不能精确分摊到 JS、字形缓存或某次操作。不可采样时保留空值，不用 Worker 上限替代。
- 原 64 MiB INITEX 仍测试完整内存复制、拒绝复制后重编与缓存修复。192 MiB 文章仍制格式、首次排版和编辑。`--compact` 为混排从同一批对象另行链接 320 MiB 的固定线性内存，`--floor` 另试 192 MiB。禁止增长，记录整块复制量、清单传输量、格式大小及分步时间。整块复制量不含 MEMFS 写入、PDF 传输和浏览器内部复制。
- 只有明确的 Emscripten 内存不足才能将较小档记为 `oom`。随后同浏览器在新环境重新从头运行 512 MiB 的资源、格式、首次、编辑、运行中取消、损坏缓存及恢复检查。原生和浏览器 PDF 按页比较，重复修订另比字节。全部通过才标记 `recovered`。超时、异常、资源或 PDF 差异仍使实验失败。没有恢复已耗尽内存的引擎实例。

## 连续编辑与只读模块

Linux 试验沿用同一份已核验的 Emscripten 产物、原生对照和回环测试，选择两个新输出目录。`--repeat` 在首次编辑后增加一次撤销和重做。`--reuse-module` 在该 Worker 资源全部通过 SHA-256 核对后显式编译一次。两个开关均默认关闭。不开启复用时走 Emscripten 原有的实例化路径，浏览器内部可能仍有编译缓存。

```sh
python3 tools/check_wasm.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --compact --floor --repeat --output out/edits-fresh
python3 tools/check_wasm.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --compact --floor --repeat --reuse-module --output out/edits-local
```

编译好的 `WebAssembly.Module` 只属于一个 Worker 中的同一份公开工程。每次执行都创建新实例、线性内存与虚拟文件系统，用弱引用集合检测重复对象，检查初始文件清单。仅格式字节留在本 Worker 内供后续实例复制。取消会终止 Worker，后继者从头核验资源、编译模块并生成格式。项目切换不能复用之前的 Worker，脚本拒绝再次准备。没有跨工程源文件共享，仍不支持恢复引擎堆。此检查器只服务仓库的可再分发样例。

每个 Worker 的 `loads` 记录下载、修复和准备时间。`module_ms` 记录显式编译，已包含在准备时间中。每次执行报告实例序号、初始化、文件暂存、引擎和客户端总时间。每次修改都与相应的同版原生原稿或编辑稿比较并检查同修订的 PDF 哈希。`browser.json` 保留约 200 ms 一次的进程树 RSS 轨迹。分次采样以本机回环配置响应作近似时间对齐，短操作可能没有样本。共享页面可能重复计入。这里的 64、192、320、512 MiB 是单实例线性内存预算，进程树消耗可能高得多。不得从四次执行推断长期稳态或提升倍数。

保留原有的错误行号、取消、损坏字体单独重取、跨 Worker 资源共享诊断和低内存重试。混排出现特定 OOM 后必须在新的 512 MiB Worker 验证通过才算恢复。Safari 依旧需要 macOS 手动使用单独的普通窗口，保持隐私设置不变。未在本轮真机核验，不沿用较早的 Safari 结果。

### 本机连续编辑记录

Linux x64，Chromium 156 与 Firefox 153 ESR，Emscripten 3.1.69。相同产物顺次运行默认对照和显式模块复用。每种模式每个浏览器 30 条记录、21 份完整 PDF 均与各自原生结果逐字节一致。其余记录包括格式、故障与取消。两种模式的 192 MiB 混排均明确 OOM，随后用新 Worker 在 512 MiB 恢复。320 和 512 MiB 均只重取了损坏的 XITS 字体 548096 字节。64 MiB 的第二个 Worker 下载 0 字节，第三个只重取损坏的 34 字节输入。Safari 未实测。

表中斜杠分隔原稿、编辑、撤销、重做四次。时间取整到毫秒。每次客户端总时间包含实例化、暂存、执行和返回结果，另有首次 Worker 资源准备、格式生成及独立验证。显式模块编译只列首次 Worker。RSS 列取开启时各次操作窗口的进程树采样最大值，单位为 MiB。

|浏览器与预算|首次模块编译|初始化，默认|初始化，复用|客户端，默认|客户端，复用|复用时 RSS|
|---|---:|---|---|---|---|---|
|Chromium 64|25|122/43/99/38|11/8/6/22|1027/419/452/400|340/296/365/434|668/735/720/762|
|Chromium 192|27|79/96/48/101|20/15/48/8|977/975/936/973|1503/1398/1636/1347|801/893/971/1059|
|Chromium 320|21|92/136/110/137|11/9/14/10|4810/4954/5104/5151|4915/5484/5238/5296|979/1228/1478/1722|
|Chromium 512|20|66/128/166/101|16/8/7/7|5406/5613/5717/5195|5592/5314/4978/4940|980/1223/1477/1718|
|Firefox 64|164|246/198/239/123|17/6/7/7|939/562/996/434|554/474/298/661|1340/1361/1406/1501|
|Firefox 192|117|195/336/133/169|12/5/6/8|1218/1155/884/1020|1172/1198/1139/1112|1409/1493/1581/1663|
|Firefox 320|177|216/169/173/208|16/13/8/9|5666/5080/4566/4809|5643/4822/4455/4836|1548/1735/1492/1737|
|Firefox 512|200|248/150/101/214|21/8/8/12|5289/5085/4338/4842|5806/7871/5403/5484|1549/1636/1712/1697|

初始编译的代价移到 Worker 准备期。实例初始化通常较短，完整执行有时变慢。Chromium 的混排进程树采样值随连续操作增长。本次没有证明长会话内存稳定，也没有达到可报告提速区间的样本门槛。

## 长会话与轮换

`tools/bench_workers.py` 使用同一固定 WASM 和同机原生引擎，独立于已有 `check_wasm.py` 的短套件。默认 6 次编辑，沿用 Emscripten 实例化，不轮换。`--reuse-module` 只复用不可变模块。`--rotate N` 按每个 Worker 的成功排版次数限寿，0 关闭。另有一次实际运行中取消、XITS 缓存破坏与修复、一次工程切换和最终退出。两份工程更换主文图线、站名和读数。切换时销毁旧 Worker，重新准备和制格式。两个工程的源码不进共享缓存。每次执行都验证初始 MEMFS 文件清单并创建新实例、内存及文件系统。

```sh
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --mib 512 --steps 6 --output out/default-workers
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --mib 512 --steps 6 --reuse-module --output out/reuse-workers
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --mib 320 --steps 100 --reuse-module --rotate 20 --output out/long-workers
```

macOS 在[原生和 WASM 准备](qualification.zh-CN.md)之后，用新建的普通 Safari 窗口打开终端打印的本地地址。保持隐私设置不变。换新输出目录再去掉 `--reuse-module` 或 `--rotate 20` 作对照。

```sh
python3 tools/bench_workers.py --wasm out/wasm-budget --safari --mib 320 --steps 100 --reuse-module --rotate 20 --output out/safari-series
```

每个不同的公开修订都从头运行一次本机原生排版，核实两页文字、公式符号、字体、图和语义，再把对应 SHA-256 用于逐次核验。100 次编辑另加两个初版，共检查 102 份实际由浏览器重新编译的 PDF，包括重复读数、撤销、重做和恢复。每次转移二进制 PDF 到客户端，立即取摘要并释放，不在驱动保存 PDF、日志或实例数组。只累积有界的测量记录。源修订和原生摘要由 Python 独立绑定，浏览器不接收原生 PDF 或期望 PDF 摘要。任何一份不一致都失败。该长测不把 OOM 当通过。

`series.json` 中的 `loads` 含清单读取和核验、导入、模块编译与资源总字节。`elapsed_ms` 是发消息至接收结果。`gap_ms` 扣除初始化、暂存和引擎时间后，包含引擎返回后的格式摘要、提取和回包准备，以及收发、排队与调度余量 `outside_worker_ms`。不能把余量全部归到传输或回收。`digest_ms` 是客户端收包后另计的取摘要时间。`request_ms` 还把资源准备和格式创建计入每个新 Worker 的首份 PDF。`total_ms` 记录从读取配置后到结束的整段墙钟，包含取消和退出后额外的 800 毫秒空闲观察。P95 至少需要 20 个观测。实例内存上限、资源字节和 OS 采样 RSS 分开记录。按配置响应近似对齐，退出前后只用完整采样。没有强制 GC，下降或未下降均不能说明对象的具体生存期。手动 Safari 没有受控进程树 RSS。

审查方在此前版本的 macOS 27.3 arm64、Safari 27.3、Emscripten 3.1.69 上用 `check_wasm.py --compact --repeat` 比对默认和模块复用，42 份 PDF 与各自同机原生逐字节一致。其中复用时一次撤销在 320 / 512 MiB 下客户端为 2634 / 2598 ms，引擎为 1624 / 1587 ms。只作为新增分项的复测线索，不能据此归因或推断长会话性能。本次新增路径仍需单独在 Safari 验证。

## 在同一标签页内复用公开格式

`--reuse-format` 是独立实验开关。仅在受控的公开 survey 工程中使用。首次制格式前没有工程源码。绑定 WASM 和引擎脚本、全部公开资源及字体的清单、构建报告、驱动版本、浏览器标识、预算、模块选项、制格式与排版参数、时区和固定时间。客户端验证只读 Blob 的字节数和 SHA-256，新 Worker 核实自身环境和格式字节再加载。每次排版仍重算格式摘要。只在同一工程的轮换或取消恢复时尝试，工程切换即丢弃。格式不写 Cache Storage，不共享私有文件、可变实例、线性内存、Lua 堆或 MEMFS。输入来自预先指定的本机公开文件，不能用于不可信来源。

`--rotate-gap N` 与固定轮换互斥。同一 Worker 至少成功四次、最近一次 `gap_ms` 达到 N 毫秒时，下次请求才轮换。这个单样本信号不区分调度和回收，默认关闭。以下命令分别复测固定轮换、格式损坏与版本失效、强制触发按需轮换。对照去掉 `--reuse-format`，或再去掉 `--reuse-module`，每次使用空输出目录。

```sh
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --steps 100 --rotate 20 --reuse-module --reuse-format --output out/bound-format
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --steps 6 --rotate 2 --reuse-module --reuse-format --format-faults --output out/broken-format
python3 tools/bench_workers.py --wasm out/wasm-budget --chromium google-chrome --steps 12 --rotate-gap 1 --reuse-module --reuse-format --output out/gap-control
```

`request_ms` 现在从上次客户端完成验证（首份从读取配置后）计到本次客户端验证完毕。包含必要的新建 Worker、准备、失败重制、排版、取消恢复、回传、摘要及按序号和修订核对原生结果。原生对照预先在本机生成，回传后 Python 另作逐次独立核验。`without_idle_ms` 仅扣除显式插入的退出观察窗口。`summary.initial` 和 `summary.edits` 分列初版与后续编辑，`total_ms` 还包含最终退出。`format_create_ms` 和 `format_reuse_ms` 是制格式或加载格式的消息往返时间，首次导出后的客户端校验另含在请求总时间内。

两端用 `performance.timeOrigin + performance.now()` 对齐。`queue_ms`、`handler_ms`、`reply_ms` 分别计发出到进入 Worker、处理、发回到接收。可有计时精度误差。`digest_submit_ms` 与 `digest_resume_ms` 分开记录格式摘要提交和等待恢复。`slow_indices` 报告 `gap_ms` 至少 500 毫秒的请求。逐条结合分解、进程树样本和浏览器可选的主线程 JS 堆读数检查慢请求是否只是换了位置。回收时机及异步恢复的等待原因不能由这些读数唯一确定。缺失的堆读数或 RSS 样本不当作零。

### 单 Worker 的审查序列

`--safari-trace` 可在三种浏览器上独立重放。初始读数 64。令 `i=0..19`，对 `j=0,1,2` 分别取 `11+((3*i+j)*37)%79` 为 a、b、c，每组依次写入 a、b、c、b、c，最后两次为撤销和重做。保持 320 MiB。无取消或跨工程切换。另保留上面的跨工程序列。

```sh
python3 tools/bench_workers.py --wasm out/wasm-budget --safari --safari-trace --mib 320 --output out/safari-plain
python3 tools/bench_workers.py --wasm out/wasm-budget --safari --safari-trace --mib 320 --reuse-module --output out/safari-module
```

换新目录按相反顺序再跑一轮。核实每轮 101 份 PDF，分开核对初稿、100 次编辑的请求 P95、慢请求分布和排队、等待恢复、回传各段。保持可见的普通窗口并记录系统、Safari、工具链和电源状态。

审查方在 **#47** 的 macOS 27.3 arm64、Safari 27.3、emsdk 3.1.69 上提供了两轮反序结果。404 份 PDF 均匹配原生。默认 P95 1742 / 1772 ms，模块复用 2685 / 2698 ms。每轮默认 0 次、复用 49 次额外等待至少 500 ms，出现在第 2、4、…、82 及 85、87、…、99 次。第二轮这 49 次均落在格式摘要异步等待窗口，P95 1002 ms。另一次临时诊断改用创建时摘要和每次前后全字节复核，101 份匹配，39 次慢请求移到进入 Worker 前，排队 P95 999 ms，回传 P95 1 ms。以上仅作为复测线索，不能归因于 SHA 算法，不能当作 #50 或本版本的 Safari 验证。
