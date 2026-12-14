# 原生与浏览器兼容矩阵

下表保留首次验收时的能力边界。Windows 11 ARM64 后续已通过[发行包实测](https://github.com/frangled123/novatex-engine/actions/runs/49187054922/job/151313288847)。该项使用同一份二进制内容，固定源码的原生双构建和同机模拟对照按[独立步骤](ci-platforms.zh-CN.md)另验，结论见对应 PR。

[首次源码实测](https://github.com/frangled123/novatex-engine/actions/runs/49188360974/job/151317424899)中，Clang 23.1.7 分别构建的 ARM64 参照和候选通过 PDF、编辑、错误和回退检查。两者共核实 73 个计时引擎进程。四组同机对照另各核实 20 个原生和模拟进程。该作业中选择 Bash 的单测失败，作业整体记为失败。[后续复测](https://github.com/frangled123/novatex-engine/pull/31)以修正后的提交为准。

对应 [#13](https://github.com/frangled123/novatex-engine/issues/13)，以 [#27 七平台日志](https://github.com/frangled123/novatex-engine/pull/27)为原生基线。表中通过仅限当次测试内容。平台名称、目标文件、实际进程架构、内存口径、跳过和回退都要分别核对。每次变更的逐平台复测与失败重试记录放在相应 PR。所有工作流继续适用[公开仓库免费边界](ci-platforms.zh-CN.md)。

| 环境 | 已证实 | 回退、缺口或测试范围 |
| --- | --- | --- |
| Ubuntu 24.04 x64 | GCC，固定源码双构建、全部实验、Linux 会话和隔离 | 管理器不可用时完整重编，限受信任的固定样例 |
| Ubuntu 24.04 ARM64 | 原生 GCC、LuaHBTeX、双构建和核心回归 | 强制管理器不可用，未在此平台验收会话恢复 |
| macOS 15 Apple Silicon、Intel 和 macOS 26 Apple Silicon | 原生 Apple Clang、LuaHBTeX 和双构建，分开检验 Mach-O | 请求 Linux 会话时按 `linux-only` 回退 |
| Windows Server 2025 x64 | 原生 MSVC 探针，MinGW UCRT64 双构建和回调适配 | 完整重编，跳过 POSIX 启动器 |
| Windows 11 ARM64 | 原生 ARM64 MSVC 探针，x64 模拟执行的 Python、TeX 与 Poppler | 原生 ARM64 引擎构建未支持，完整重编，跳过 POSIX 启动器 |
| Linux x64 上的 Chromium、Firefox | 固定源码 WASM，双文件 INITEX、浏览器内生成格式的 LuaLaTeX 文章和混合图文 | 单独计资源、Worker、线性内存与 PDF。未支持会话恢复 |

原生核心集含中文、XITS 数学、TikZ、语义、六组编辑、真实错误位置和失败重试。Linux 浏览器现已核验三组公开输入，分别是双文件 INITEX、在浏览器内生成格式的 LuaLaTeX 文章、使用 Fandol 中文、XITS 数学和 TikZ 的两页混排。混排还核验取消、损坏字体的选择性重取和恢复。原生 Windows ARM64 双构建已有后续实测，见表前记录和各 PR。下文单列审查方在一台 Mac 上使用临时适配器及直接运行 Darwin 配方和 Safari 手动入口的两次实测。云端没有独立运行 Safari。未覆盖任意用户项目、全量 TeX Live、移动端或 Windows 浏览器。共享运行器数据只作功能及资源证据。

## 原生复测

按[开发指南](development.md)准备后，运行与托管作业相同的系统引擎检查。

```sh
python3 tools/check_platform.py --limits --output out/limits
```

先在有空格的目录中强制完整重编，与全新工程核对两轮两页及前向引用。检查取消令牌、真实的第 9 行错误及修复。额外的 `--limits` 步骤使用三个控制。

1. 文件名含空格、重音字符和汉字。探测大小写与规范等价形式能否指向同一文件，验证同目录替换。
2. 在 TeX 执行正文中的 Lua 代码并写出就绪文件后终止正在等输入的直接子进程。确认已经退出、拒绝过期请求、上次核验的 PDF 保持原样。没有让引擎启动外部命令，不推断任意进程树的回收能力。
3. 把引擎的输入缓冲区限制为 4096，读取一条超过 8192 字节的注释，要求容量诊断、失败退出和真实的部分辅助文件。取消发布，保持源码和目录不变，移除命令行限制，重新排版。与另一个新目录的完整构建逐页核对并原子替换。记录源文件与工作目录的逻辑字节数、恢复耗时、轮数和单进程内存峰值。此上限只控制 TeX 的输入缓冲区，未对本机进程施加操作系统级内存限额。

## 浏览器复测

使用一次性 Linux x64 构建区、原生[同源程序](native-build.md)、可执行的主机 TeX 工具、Emscripten、LLVM、Node、GNU make 和本机浏览器。Linux 上可用发行版的 `emscripten` 开发包。先确认 `emcc -v` 的目标为 `wasm32-unknown-emscripten`。每条输出路径都需是新目录。可只指定一个已安装的浏览器，报告对另一个标记 `not-requested`。托管检查要求两者都可用。

```sh
python3 tools/build_wasm.py --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_wasm.py --chromium google-chrome --firefox firefox --output out/browser
```

- 校验归档的 SHA-256 和 Git 提交后重新解压。仅在静态交叉构建目录内去掉上游五个生成的 configure 脚本中七条缺失变量名的 `='-fPIC'` 语句。严格匹配数量并记录前后摘要。三种 Worker 使用同一批 wasm32 对象，分别链接固定的 64、192 和 512 MiB 线性内存。按链接顺序分别保存入口和模块。常规程序和系统格式保持原样。
- 在相应探测前先构建归档内的 zlib 和 Kpathsea。前者使 libpng 能检查 `z_const`，在已测环境只改变了五份配置头。后者使 web2c 的链接探测能找到库。缺少它时会误加 `-DNO_DEBUG`，改变 `kpse_fopen_trace` 调用，实测影响 24 个目标文件。两种模块的字节数都相同，哈希各自不同。交叉构建检查 `ZLIB_CONST` 和实际链接探测结果。
- Ubuntu 24.04 上的 Emscripten 3.1.6 配合 Clang 15 时，旧链接默认值会丢失改名后的入口。链接时若有 `__main_argc_argv` 就显式导出。三次链接都检查生成的 `callMain` 函数定义。仅有指向缺失函数的赋值必须拒绝。最终以浏览器内实际运行结果为准。
- 临时回环服务器仅按清单响应固定样例、测试脚本和生成资源。按校验值核对引擎和依赖。每次使用独立的临时浏览器配置，在受测浏览器自己的沙箱里运行。只测试受信任的公开输入。任务不访问托管编译服务，不在用户浏览器载入文稿，不导出虚拟文件系统。测试结束删除临时配置和缓存，无持久化 Actions 缓存或上传。
- [INITEX](../benchmarks/wasm/main.tex) 使用 Computer Modern。记录首次从本机读取的资源正文大小、同 Worker 完整重编、新 Worker 的 Cache API 命中、拒绝损坏缓存并重新获取唯一损坏条目。下载量仅统计清单内资源，不含驱动、协议和浏览器启动。核对资源请求次数，不用耗时推断缓存命中。
- 逐个新建引擎实例和 MEMFS，检查首次排版、外部文件读数 64 改为 71、第 2 行未定义命令、修正重试、Lua 发出运行标记后终止 Worker、新 Worker 恢复及缓存损坏后重编。实际限制线性内存增长，记录完整复制的字节数和时间并校验复制内容。复制预算为零时直接完整重编，记录 `copy-budget`。没有把复制的内存用作状态快照。线性内存、复制缓冲、JS、虚拟文件和浏览器进程的开销不同。
- [LuaLaTeX 文章](../benchmarks/wasm/article.tex) 按同机原生格式和文章的实际读取记录收集所需的公开 TeX Live 资源。同名不同内容直接拒绝。按清单准备 Latin Modern 和小型配置。浏览器从 `lualatex.ini` 生成自己的格式，后续两个新实例各自装载同一个浏览器格式。验证两次读数、印出的页码、字体和文本，并拒绝静默回退到 OT1。原生和浏览器之间不交换编译好的格式、Lua 缓存或运行状态。
- 首次试验中，64 MiB 足够完成 INITEX。用相同内存上限生成本机 TeX Live 的 LuaLaTeX 格式时发生 OOM。缺少格式时 Kpathsea 尝试启动 `mktexfmt` 也遇到浏览器没有 `fork`。改用独立的 192 MiB 链接，在 Worker 中显式生成格式。此值只代表已测配置，没有测出最低需求。重新生成的格式哈希可不同，同一次使用的格式必须保持不变。
- [混合图文](../benchmarks/wasm/survey.tex) 使用两页原创样例，同时检查 Fandol 宋体、XITS 数学梯度与偏导符号、TikZ 曲线及站点读数编辑。默认参数栈在加载 amsmath 时用尽，增加参数栈后 192 MiB 在本机 Chromium 中耗尽。仅混合文稿额外使用 [survey.cnf](../benchmarks/wasm/survey.cnf) 和独立的 512 MiB 链接。此上限包含引擎线性内存，不是浏览器进程的峰值或最低要求。
- 混合文稿编译中取消一次，丢弃 Worker。损坏浏览器私有缓存中的 XITS 字体，要求新 Worker 仅重取该字体，重新生成本地格式，重编后与首次 PDF 逐字节相同。字体只从已安装的本地 TeX 环境按确切文件名读入。没有向用户分发字体与宏包。公开发布资源前仍需单独核对许可。
- 按实际可执行程序分别记录 Chromium、Google Chrome 和 Firefox。另有下文的 macOS Safari 手动入口。没有实测 Safari 时应列为未覆盖，不能用其他 WebKit 浏览器的结果代替。参见[可选的 320 MiB 混排实验、内存采样和低内存回退](memory.zh-CN.md)。
- 本机同一次测试用相同的 PDF 读取器对照浏览器和固定源码原生参照。逐页检查 120 DPI 像素、文字、位置、页面和语义，另报 PDF 字节是否相同。重复浏览器修订要求字节一致。浏览器内生成的 `.fmt`、字体、宏包、模块、日志和报告都留在忽略的 `out/`。禁止将本地生成物直接作为发行包。

停用实验时直接使用原生 LuaLaTeX 在新目录完整重编。默认浏览器检查失败时报告错误并丢弃 Worker。可选低内存试验仅在明确内存耗尽后检查本机完整回退。不会自动把源码传给其他机器。

## 在本机 Mac 手动核验 Safari

审查方在 Apple Silicon、TeX Live 2026、Emscripten 3.1.69 和 Safari 27.2 上以临时适配器配合原客户端、Worker 和验证逻辑，观察到三组 16 项操作、10 份 PDF 与同机原生逐字节相同。混排清单 27036587 字节，一次加载、制格式、正文、编辑分别为 293、1521、7803、7964 ms，缓存损坏后只重取 XITS 548096 字节。

随后审查方在一台 Apple Silicon、macOS 27.2.1、Safari 27.2、MacTeX 2026 和 Emscripten 3.1.69 的机器上直接运行了 `b06e1846`，构建和核验均加 `--compact`。普通窗口的 22 项操作通过，13 份 PDF 与同机原生逐字节一致。两档混排修复时均命中 226 项，只重取 XITS 548096 字节。另两次无痕窗口试验都在 INITEX 缓存核验失败，尽管各自返回的五份 PDF 摘要均正确。上述结果只描述审查方的实测环境，未采集 Safari 进程 RSS，也不代表后续修订的验收。

使用无空格路径、已安装的 Apple 命令行工具、GNU make、MacTeX、Poppler、Python PDF 环境、Emscripten 和本机 Safari。确认 `emcc -v` 报告 wasm32 目标，`emar`、`emranlib`、对应的 LLVM 工具和 Node 已在 PATH，SDK 所需的 `EM_CONFIG` 等变量已配置。保留已有的固定源码归档 `out/texlive-source.tar.gz`。输出路径每次使用新目录。若已有核验过的同机原生双构建，替换下面的 `out/mac-native` 并略过前两条命令。

```sh
python3 tools/build_twins.py --archive out/texlive-source.tar.gz --output out/mac-native --jobs 4
python3 tools/check_twins.py --build out/mac-native --output out/mac-checks
python3 tools/build_wasm.py --darwin --archive out/texlive-source.tar.gz --output out/mac-wasm --jobs 4
python3 tools/check_wasm.py --twins out/mac-native --wasm out/mac-wasm --safari --output out/mac-safari
```

1. Darwin 选项只在 macOS 启用。configure 与每次 make 显式传入 `AR=emar RANLIB=emranlib`。检查 Graphite2、HarfBuzz 库头、大小、成员列表及首个对象的 WASM 签名。Apple ar 产生的 96 字节空库必须在链接前失败。原版文章子进程设 `max_print_line=1024`，继续严格检查完整的 `lmroman10-regular.otf` 标识和出现顺序。
2. 仅支持 `/usr/local/texlive/年份` 的系统 MacTeX。核对实际安装根、发行树、系统配置与变量目录。公开发行树之外仅允许 `texmf-config/tex/generic/tex-ini-files/pdftexconfig.tex` 和 `texmf-var/tex/generic/config/language.dat`。要求原生 `.fls` 记录路径与当前 `kpsewhich` 首选路径相同，拒绝链接跳转、遗漏或同名替代。不同的 `pdftexconfig.tex` 可以改变纸张大小。不要从另一棵树补同名文件，或开放整个配置、变量和用户目录。
3. 在本机 Safari 中使用**单独的普通窗口或临时普通配置**。按终端提示依次打开三个随机的 `http://127.0.0.1` 地址，每条只打开一次。等待报告回传后关闭该标签，再看终端结果。每组最多等待 10 分钟。无需远程自动化、端口转发或外部站点。驱动检查系统 Safari 版本及请求标识以减少误操作，不检测是否处于无痕模式。只服务本轮内存清单，Cache Storage 名含本轮随机路径，正常退出时只删除本轮缓存。手动 Safari 不采集进程 RSS。
4. 检查 `out/mac-safari/browser.json` 的 `checked` 和各组 `browsers.safari.status`。默认应各有 7、3、6 条操作，合计 10 份 PDF。若在构建和核验两条命令中都加 `--compact`，需要打开四个地址，依次核验 INITEX、文章、320 MiB 和 512 MiB 混排。两档混排均通过时共有 7、3、6、6 条操作和 13 份 PDF。逐页差异须为空，另看 `same_bytes`，不能把仅语义一致写成字节相同。

### 缓存未通过时

INITEX 需要三个 Worker 依次全量加载、全部命中、仅重取损坏的 `station.tex`。在审查方的普通窗口中，`(hits, downloaded, repaired)` 依次为 `(0, 11538007, 0)`、`(8, 0, 0)`、`(7, 34, 1)`。资源大小由实际清单决定。两次无痕测试中，三个 Worker 均为 `(0, 11538007, 0)`，服务端也收到每个资源三次请求。即使 PDF 正确，这种情况仍须保持 `checked=false` 和 `status=failed`。缺少缓存复用证据不能算命中。资源摘要不符、修复数量错误和服务端计数不一致也会失败。

无痕窗口或浏览器策略可能使不同 Worker 无法共享 Cache Storage。看到 `No cross-Worker cache reuse` 时，在 `browsers.safari` 下核对 `error`、`result.loads` 和 `result.requests`。保留失败目录，在单独的普通窗口使用新的输出目录重试。沿用原来的 `--compact` 选择。保持系统隐私设置不变。若策略仍限制缓存共享，请记录失败和环境，无需上传本机清单或生成物。

```sh
python3 tools/check_wasm.py --twins out/mac-native --wasm out/mac-wasm --safari --output out/mac-safari-retry
```
