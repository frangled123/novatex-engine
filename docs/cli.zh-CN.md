# 本地开发者预览

本地源码工具的版本为 `0.1.dev7`。该编号只用于识别开发构建，未创建发布或标签。预览包只装一个名为 `novatex-dev.pyz` 的 Python 源码归档。不会安装 TeX 引擎、模板、字体或系统命令，不改 PATH、发行版或注册表。请保留用于安装的源码版本供核验和卸载。查看[外部依赖与许可范围](third-party.zh-CN.md)。

## 安装和卸载

按[开发环境说明](development.md)准备 Python、固定 PDF 阅读器、Poppler 和已有 TeX Live。在同一 Python 环境运行。Windows 可用 `python` 代替 `python3`。下面用 `out` 举例，安装位置和构建文件都要用新路径。普通用户即可。若要继续编译自己的工程，最后再执行卸载命令。

```sh
python3 -c "from pathlib import Path; Path('out').mkdir(exist_ok=True)"
python3 tools/package_preview.py build out/check.pyz
python3 tools/package_preview.py install out/local-tools
python3 -I out/local-tools/novatex-dev.pyz --version
python3 -I out/local-tools/novatex-dev.pyz --doctor
python3 -I out/local-tools/novatex-dev.pyz benchmarks/edits/main.tex --output out/tide-result
python3 tools/package_preview.py uninstall out/local-tools
```

`build` 只生成本地复核副本。重复构建固定成员顺序、时间戳、权限、换行和无压缩编码。归档包含 Python 源码、GPL 文本、第三方说明、阅读器要求与逐项 SHA-256 清单。没有捆绑第三方代码。`install` 拒绝占用已有目录。`uninstall` 仅移除和当前构建逐字节相同的归档及其空目录，遇到其他文件、符号链接或内容不符会停止。它不会移除编译输出、Python 环境或单独构建的复核副本。

## 编译自己的工程

```sh
python3 -I out/local-tools/novatex-dev.pyz paper/report.tex --output verified-paper --full
python3 -I out/local-tools/novatex-dev.pyz paper/report.tex --output verified-paper --candidate lualatex --timeout 240
```

使用可信、自包含工程，根目录为入口所在目录。入口不必命名为 `main.tex`。支持相对子目录、外部章节与既有 TeX Live 查找。选择与源码目录互不包含的专用输出目录，首次运行由工具创建。该目录只属于这份入口，后续成功后覆盖其中同名成品。编译和校验在临时副本内完成。保留原版 `lualatex`，禁用 shell escape、socket 和实验环境开关。不自作主张启用 Linux 会话或切换 TeX 引擎。输出 JSON 报告修订、引擎选择、原版版本、输入清单摘要、各轮耗时、末轮警告、页数和 PDF 摘要。进度与错误在标准错误中，失败返回非零状态。

默认 `--full` 先在干净副本内用原版收敛，再独立完整排版，检查辅助状态、外写、末轮警告、记录器可见的输入指纹与读取顺序、页数、像素、文本位置、字形和导航。`--candidate` 显式指定受信任且兼容 LuaLaTeX 命令行的可执行程序。候选不可用、编译失败或输出有差异会记录原因并回退到原版再排。参照失败、未收敛、校验未通过、超时或修订已变时保留原有 PDF。正在使用的输出目录拒绝第二个写入者。进程崩溃后可能留有锁或临时目录，请确认没有写入者后再检查，工具不会擅自删除未知文件。`--timeout` 给排版和替换设置时限，阅读器调用另有独立超时，返回控制可能稍晚。不会用上次 PDF 或未核验草稿代替失败的编译。

此工具仅用于本机受信任的文件系统和项目。TeX 与 Lua 执行不是安全沙箱。输入会被多次执行，请勿用于依赖外部副作用或含不受信任代码的工程。可处理源码内的图片和输入文件，排除已有同名成品和常用辅助文件。记录器无法枚举所有直接从 Lua 打开的外部资源。它不自动运行 Biber、BibTeX、索引工具、外部图形程序或任意构建脚本。不跟随工程中的符号链接，不保留历史辅助文件。无法保证跨机器或非确定性输入可重复。报告中的诊断可能包含本机路径与源码片段，请留在本机。

## 验证

```sh
python3 tools/check_preview_install.py --output out/verify-preview
```

离线构建两份归档并逐字节比较。在新的空目录、独立安装前缀和隔离模式的 Python 中，使用现有依赖，重命名公开双文件工程的入口，把外部章节移到子目录。验证正常构建、候选不存在、只对候选改变第一页文字后的回退、恢复、错误行号、锁冲突、拒绝写回源码与卸载。另有单测检查改过的安装和额外用户文件。

## 写稿期间的显式选择

```sh
python3 -I out/local-tools/novatex-dev.pyz paper/report.tex --output verified-paper --native
python3 -I out/local-tools/novatex-dev.pyz paper/report.tex --output verified-paper --preview
python3 -I out/local-tools/novatex-dev.pyz paper/report.tex --output verified-paper --preview --audit --cancel-file out/stop
```

|选项|输出目录内的文件|保证|
|---|---|---|
|`--native`|`.novatex/native.pdf`|本机原版正常排版，单路，`verified=false`|
|`--preview`|`.novatex/preview.pdf`|未核验试读，`status=unverified`|
|默认或 `--full`|`report.pdf`|两个独立干净副本严格核对，`verified=true`|
|`--preview --audit`|先试读，再输出正式文件|同一请求、锁、修订和期限，正式核验仍从头执行|

只消费本次成功返回的路径及其 `revision`。失败时保留上次输出，旧文件的存在不能表示新请求成功。开启审计后，标准错误先输出一行带修订号的预览 JSON，成功后标准输出才返回正式结果。同步审计额外花费一次预览的时间。仅需成品时使用默认模式。触碰 `--cancel-file` 指定的路径可在两轮间或替换前取消。正在执行的调用可等到该轮返回，进程超时受 `--timeout` 约束。并发写同一输出目录会失败。使用旧版 CLI 时换一个新输出目录，避免它因未知文件拒绝运行。

每次实际排版在 `calls` 中记录路径、轮次、触发原因、毫秒和结束判定。初次读辅助文件、辅助字节改变、引擎要求重排和已稳定分别记录。单路对正文只有字面文字、无引用的标准 article 核对辅助文件中仅有空操作及最后页数记录后可一次排版完成。宏调用、输入文件、标签及非平凡辅助文件仍要求收敛。所有模式检查日志、页数、字形轨迹、像素、文本位置和导航，单路没有独立参照，不能输出正式文件。`inspect_ms` 为读取 PDF、收集依赖和结果的时间，`publish_ms` 含最后一次输入复核和替换。`elapsed_ms` 从工具预检后的请求开始，外部基准另计进程启动及退出。

```sh
python3 tools/bench_daily.py --runs 30 --output out/daily
python3 tools/bench_daily.py --references --output out/daily-refs
```

五路串行轮换，每个修订另验页面、字形和引用。可以给 `--baseline` 指定用 #52 的安装脚本本地构建的可信源码归档，默认用当前严格模式。原版两路计从写入变更到排版收敛，单列保留辅助文件与干净目录。CLI 各路从启动独立进程到退出，含工具检查、排版、读取结果和发布。基准的额外跨路比对不计入用户等待。分别报告首编、编辑、整段总时间和有足够样本时的配对区间。

## 受控的编辑会话

已确认 TeX 安装、搜索配置、字体环境和本机文件系统在本次编辑期间保持稳定时，才显式选择此模式。它只生成未核验的预览。同一会话只服务一个入口并持续持有其输出锁。无需服务器。关闭输入流结束会话后再执行正式构建。

```sh
python3 -I out/local-tools/novatex-dev.pyz "field notes/讲义 甲.tex" --output out/field --preview --stable-session
```

输入 `1` 并回车。收到一行 JSON 后保存一次新的编辑，再输入 `2`，依次递增。每次请求都以当时磁盘上的文件为准。在脚本中同样要等待回复，使用 `seq` 和 `revision` 识别对应的预览。失败返回 `status=failed` 的单行 JSON，停止使用旧预览。重复或倒序请求被拒绝并丢弃工作树。每轮结束或发布前检查取消文件，下一次请求前须解除取消条件。更换 CLI 时重启会话。

- `cold` 使用新私有目录。支持完整、字面引用的 article 输入树和下述受限中文数学输入树。限制为 64 个 UTF-8 文件、每个至多 256 KiB。支持子目录、常规文本、节、标签、前后引用及显式换页。未使用 Linux 的 fork、C 进程状态或外部导入的辅助文件。
- `retained` 在同一目录继续排版。保留上次实际生成的辅助状态，只有经过检查的文件可以再读。变更触发的引用、页码和辅助文件仍需收敛。增删、重排、其他文件、资源或查找变化、工具变化及损坏会丢弃旧状态。无法取得充分记录时可以完成本次排版并停用后续复用。
- `result` 表示同一存活进程重新核实输入树、已记录资源、字体、格式、查找结果、私有工作树和已显示草稿后，无需排版。它仍是试读，不重写成品或晋升为已核验 PDF。
- 其他宏包、外图、动态 Lua、时间随机数、写操作等超出白名单的工程走普通单路排版。任意 Lua 能绕开记录器，实际排版也可能多次运行用户代码，仍限受信任且可重复执行的项目。环境变化不能完全观测时不要声明稳定。

`setup_ms` 记录准备私有状态的主要读取成本。`guard_ms` 和 `discard_ms` 报告准入复核与丢弃时间。CLI 不为复用额外排版。以本次冷排为成本基准，只有节省的实际工作可抵消准备支出。累计估算欠款达到一次冷排后暂停三次请求，失效时未收回一半冷排成本可触发两次暂停。该估算不作为性能结论。`request_ms` 包含工具预检及状态处理。`tools/check_stable.py` 从进程外测量另计启动与传输。

```sh
python3 tools/check_stable.py --runs 30 --output out/live-measurement
python3 tools/check_stable.py --faults --output out/live-fallback
```

第一条命令直接操作中文和空格路径的多文件工程，分别比较正常修改、无修改、页码传播、结构变化、撤销重做和破坏恢复。原版对照用相同输入和 `main.tex` 作业名。额外测试拒绝旧序号、报错、恢复及正在运行的 CLI 被替换。第二条实际更换同名包、图像及字体，核对 Lua 外写与独立全编。不要混合计入吞吐量。

## 分解实际等待并试验并行检查

`--overlap-checks` 只配合 `--native` 或未审计的 `--preview`。默认、候选、正式核验和 `--audit` 拒绝该开关。两次工具检查各用至多四个线程执行独立版本探测和内容散列。在准入的 `--stable-session` 中，末轮排版结束后另用一个线程收集私有目录与查找结果，同时读取 PDF。退出检查前等待观察线程，发布前再核对私有目录、工具、输入、辅助输出、PDF、取消和期限。`observer_ms` 与 PDF 检查有重叠，只有等候它的 `join_ms` 计入 `inspect_ms` 的末段。没有跨请求跳过工具或查找检查。证据不足的会话在 `evidence_issue` 记录不含路径的原因码。开关只用于试验，繁忙主机上并发也可能延长等待。

用同一仓库的 #56 提交 `9d5ea8ba74edd2b9bd0a5983051a2690287f4d9c` 及其打包脚本生成 `out/baseline.pyz`，保留本次工作目录。下面的命令只在交错比较时接受该基准的固定归档摘要。选择新的输出目录。

```sh
python3 tools/bench_editor.py --baseline out/baseline.pyz --case simple --runs 30 --output out/simple
python3 tools/bench_editor.py --baseline out/baseline.pyz --case session --runs 30 --output out/session
python3 tools/bench_editor.py --baseline out/baseline.pyz --case holdout --output out/holdout
python3 tools/bench_editor.py --baseline out/baseline.pyz --case canopy --output out/canopy
python3 -I tools/trace_preview.py out/baseline.pyz out/session/input/main.tex --output out/profile --preview --stable-session
```

最后一条是独立串行诊断。按会话说明逐次提交序号、编辑，结束时关闭标准输入。首条请求请立即送入，启动项包含等待首次输入。`phases.ns` 为嵌套扣除后的互斥墙钟，`typeset` 包含 TeX 进程内部的辅助读写。`.aux` 是包装层的辅助文件读取，`.manifest` 含依赖读取和散列。`source` 对应源树，`work-scan` 和 `directory-scan` 记录目录迭代，`publish` 是扣除其余项目后的发布及请求管理。`calls` 记录调用次数，`binary_bytes` 只统计 Python 通过 Path 二进制读取得到的字节，不等于设备流量。父进程还要计入解释器、协议和退出等剩余时间。

每一组的三条路径按六种排列轮换，真实编辑和无修改分别轮换。简单稿和两篇中文稿每次重新启动 CLI，三页稿用两个独立会话。`comparison.json` 逐次记录修订、次序、原版保留辅助正常收敛、#56 和新开关的结果。计时从共同落盘后开始，CLI 从启动或写入请求到拿到完整响应，整段另计最终退出。两版使用相同的轻量入口转交工具清理前已有的辅助及外写摘要，未启用分段探针。原版含既有单进程内存计量启动器。原版峰值为引擎单进程高水位，Linux 上 CLI 是约 50 ms 采样的进程树 RSS 和，可能漏峰并重复计算共享页，其他平台缺测。额外跨路复读和逐页校验在计时外。逐修订比对像素、文本位置、字形、导航、页码、警告、辅助和可见写入。有至少 30 对时对同修订比值及差值的中位数做一万次配对重采样，报告 95% 区间。总时间含首编、回退、重排和退出。只用实际修改判断修改提速，试读不能代替正式成品。

## 中文数学稿与复用失效

[回声测距讲义](../benchmarks/echo/main.tex) 用中文解释声程公式，第二页从子目录读入一次读数和误差估计。它采用固定的 `ctexart` 导言设置，使用 UTF8、Fandol、`amsmath`、`unicode-math` 和 `XITSMath-Regular.otf`。准入依据是导言、整棵输入树及正文语法，可以更换文件名、内容、章节和读数。文字之外支持成对的行内和行间公式，数学命令限于 [源码列出的子集](../tools/novatex_state.py)。中文及数学字体均须有实际嵌入记录。其他导言、无法完整识别的公式、额外文件、动态 Lua、显式外写仍回到普通冷编。

```sh
python3 tools/bench_editor.py --baseline out/baseline.pyz --case math --runs 30 --output out/echo-pairs
python3 tools/check_preview_install.py --output out/echo-install
```

第一条命令在同一修订上轮换三路，用户编辑仅改外部文件，每次同时修改读数和计算结果。另计初次、三次无修改及最后的撤销。第二条在安装后的真实会话中分别对英文和中文稿执行冷启动、无修改、等长修改并恢复原时间戳、撤销、旧请求与取消。`Session trace` 按顺序给出决策、排版次数及原因。若同一修订按证据命中则排版次数必须为零。编辑和撤销都必须排版，核对改动确实改变了字形和像素，撤销后恢复原稿语义。

冷编缺少证据时报告 `retired=incomplete-evidence` 并附 `evidence_issue`。保留辅助的排版若丢失依赖证据或查找顺序变化，丢弃该次结果并从新目录冷编，`discarded_calls` 的调用也保留在 `calls` 和总时间中。发布前私有文件遭并发改写会令请求失败。不要把工具的受信环境假设用于不可信工程或并行更新的 TeX 安装。

### 多文件查找

`kpsewhich -progname=lualatex -all` 按顺序返回所有命中。固定源码的 Kpathsea 6.4.2 在非末项缺失时输出空行，末项缺失只增加退出码。旧工具可能完全不输出空行。解析器同时接受 LF 和 CRLF，仅在空行数与退出码相容时把空行当作缺失标记。非空行逐个核实，保留路径里的空格。检查请求名列表、退出码、原始响应字节、别名与实际目标、工具与每个资源的内容。原始路径只留在进程内。非法编码、无法解开的路径、缺少类或必要字体、工具警告、异常退出和超时都不会建立命中。

可用 `python3 tools/check_stable.py --faults --output out/lookup-faults` 在能取得完整证据的本机复核。它先验证宏包、图片、字体与动态 Lua 外写的冷编，再通过私有 `TEXINPUTS` 让同名类文件出现在更早的目录，原子替换成等长新内容并还原修改时间，然后移除。三步都要求丢弃旧状态并检查实际页面文字。无需改动发行版目录。

## 导言结束处的引擎会话

`--engine-session DIR` 默认关闭。它要求 `--preview`，自动开启稳定会话，沿用上面的受信输入和稳定发行版约束。不得与正式核验或同步审计组合。只写 `.novatex/preview.pdf`，回复仍为 `unverified`。关闭输入流后，另用默认模式或 `--full` 独立生成正式成品。已有的 `--stable-session` 不需要新引擎。

在 Linux 上使用仓库固定的源码归档、同一套编译器与 TeX Live。构建和安装均使用新目录。`DIR` 指向本机受信的实验构建，包含绝对路径，不能搬移或从不可信来源下载。安装包本身仍然只有 Python 源码和随附说明。

```sh
python3 tools/build_twins.py --archive out/texlive-source.tar.gz --jobs 4 --optimization O2
python3 tools/build_session.py --archive out/texlive-source.tar.gz --jobs 4
python3 tools/package_preview.py install out/inline-cli
python3 -I out/inline-cli/novatex-dev.pyz project/main.tex --output out/reading \
  --preview --engine-session out/session --overlap-checks
```

按前述协议一次发送一个递增的请求号。每次保存后再发下一个请求。命令会核对本机记录、启动脚本、实际二进制、基线和格式文件。运行中发现工具被替换会拒绝发布，需修复安装并重启。macOS 和 Windows 记录 `linux-only`，Linux 缺少兼容的实验构建时记录 `session-unavailable`，均继续按稳定会话处理。没有跨主机快照。

### 输入和退回

仅考虑上文中文数学语法内的完整项目。`\begin{document}` 必须单独占一行并有 LF 或 CRLF，字节串只出现一次。主文件可以直接写正文，子文件可放在子目录。自定义输入搜索覆盖、无法识别的内容、动态 Lua 和外部写入不进入此引擎路径。普通文章仍按稳定会话处理。导言、输入次序、依赖查找、字体、程序、私有文件或上一次预览发生变化时，重新建立证据或拒绝请求。受信安装包含宏包、字体缓存及搜索配置。录入清单不能证明任意 Lua 程序没有读取其他文件。

1. 首轮正常排版。在必要的第二轮开始时，仅把私有主文件写到该换行处。引擎在请求下一物理行、尚未执行行过滤器时，核对普通文件、逻辑位置、内核偏移和实际长度。要求主输入位于最外层、无活动 Lua 调用、垂直模式、未出页、单线程、四个预期句柄和不超过 512 MiB 的进程高水位。另核对录入清单中的本地输入与格式。准备成本计入当次请求。
2. 保留暂停的父进程。在同一私有文件上恢复本次全部字节，父进程按保存的位置截断并复位输出，复位主文件偏移，用 `fork` 启动一次性子进程。此时首行及其后正文都未被 TeX 或标准库预读。子进程继续原来的行读取逻辑，独立改变 Lua、排版和 PDF 状态。每次等到子进程成功退出，验证日志、录入清单和辅助文件前缀，检查收敛、完整 PDF 和实际输入。作者的文件始终只读。
3. 只要辅助摘要改变或日志要求重排，就退出父进程，用新辅助文件正常补足轮次。下次适用请求才重新准备。描述符、协议或子进程异常时丢弃本次尝试，在新目录从头编译。保留失败轮次和耗时。取消、过期、重复序号和输入竞争会拒绝请求，保留上次成品。关闭标准输入会回收父进程及私有工作区。
4. `engine_session.decision` 的 `prepare` 包含本次初始化，`hit` 表示实际重新排版，`result` 只用于同修订，`fallback` 附原因。`prepare_ms`、`resume_ms` 都已计入对应调用。`retired` 记录必须继续排版的原因，父子高水位各自记录，不能相加当作独占内存。

### 串行对照

先用 `python3 tools/check_inline.py --faults --output out/inline-faults` 检查错误恢复。将 #58 提交 `dd2f57b7f6ed584053f31566665587b68049a4cd` 用其安装脚本独立构建成 `out/58.pyz`。基准校验归档散列。真实配对期间不要运行其他本机任务。

```sh
for project in echo grid session holdout canopy; do
  python3 tools/bench_prefix.py --baseline out/58.pyz --case "$project" \
    --runs 30 --output "out/inline-$project" || exit 1
done
```

同机、同源、同档、同格式和同一已建立的字体缓存。每次落盘后串行轮换原版保留辅助、#58 安装版、当前候选关闭复用、候选开启复用及当前安装版使用原版的严格核验。三个预览都开稳定会话和并行只读检查。严格核验每次启动独立进程并在两个新目录编译，单列正式成品时间。直接原版计到正常收敛，CLI 从启动或提交请求到完整响应。轻量记录器只转交清理前已生成的辅助和外写摘要。逐次核对文字、字形、位置、像素、导航、页码、辅助、警告和可见写入，额外跨路复核不计入请求。共享 CI 只跑短回归。

`echo` 和独立的[方格纸讲义](../benchmarks/grid/main.tex)各测 30 次主文件改稿与 30 次外部改稿，每一步只改一个文件并要求像素改变。另测首编、无改动、撤销、导言变动和退出。`session` 为三页稿，`holdout` 和 `canopy` 为四页与九页复杂稿，使用各自的短历史。`comparison.json` 保存次序、修订、轮次、各阶段耗时、证据摘要和差异。沿用上文配对统计和 RSS 口径。不足 20 次不报 P95，不足 30 对不报区间。`totals_ms` 计入全部请求和退出。`break_even` 只累计首编、真实改稿及退出，取累计净节省从此保持为正的首个改稿次数，未达到时返回空值。

### 真实改稿与依赖查找

在上述安装命令的 `--engine-session out/session --overlap-checks` 后加 `--parallel-lookups` 启用。省略即关闭。正式成品与同步审计拒绝该开关。在已准入且有引擎边界的 Linux 会话中，将同一轮 `kpsewhich -all` 的有序名字分成三个连续区段，每段末尾都查必需的 `article.cls`。各段的类文件序列必须相同。按请求次序保留每段的名字、完整返回字节、缺项和状态码。工具与所有发现路径仍复核真实目标和文件内容。不同阶段之间不缓存查询，也不跳过一次完整 PDF 检查。

`lookup_groups` 的 3、1、0 分别表示分组查找、普通查找和未进入查找。任何一组超时、报错或证据不全都不能据此复用。前置证据改变时冷编，复用后的证据改变时计入废弃尝试并独立重编。仍要求发行版和搜索环境稳定。三次进程启动会增加负载，不能证明在所有机器上有利。自定义搜索、动态 Lua、外部写入等限制不变。

在已按上文构建同源引擎的 Linux 主机上复测。每个输出目录只用一次。先运行正确性检查，再单独做诊断，最后串行计时。长测、跟踪及破坏性反例只在本地运行。

```sh
set -e
mkdir out/src59
git archive 3fe16e18dc0a392a64d211af66a27cfcd5c49017 | tar -x -C out/src59
python3 out/src59/tools/package_preview.py build out/59.pyz
python3 tools/check_inline.py --faults --output out/lecture-faults
for probe in memory phases; do
  for project in shuttle loom echo grid; do
    python3 tools/profile_lecture.py --twins out/twins --engine out/session \
      --baseline out/59.pyz --probe "$probe" --case "$project" --output "out/$probe-$project"
  done
done
for project in shuttle loom; do
  python3 tools/bench_prefix.py --lecture --short --baseline out/59.pyz \
    --case "$project" --output "out/short-$project"
done
for project in shuttle loom echo grid session holdout canopy; do
  python3 tools/bench_prefix.py --lecture --baseline out/59.pyz --runs 30 \
    --case "$project" --output "out/lecture-$project"
done
```

[渡船排班](../benchmarks/shuttle/main.tex)从首章引用末页。每组按次序修改主文、检票口和末章的观测数据及推导。撤销后追加四十条记录，正文自然增加一页，再撤销。检验页数、首页可读页码与 `.aux` 标签均从 8 到 9 再回到 8。[织带样卡](../benchmarks/loom/main.tex)独立留出，修改正文与嵌套测量文件。两稿均有无修改、导言失效和恢复。短序列从冷启动独立执行一组，长序列执行三十组。既有五稿沿用原修订。先固定轨迹，`comparison.json` 中的 `plan` 绑定按序排列的操作和实际源码摘要。每一修订在一台机器上按编辑类别轮换下列五路，含冷启动、初始化、废弃重试和退出。

| 路径 | 执行内容 |
| --- | --- |
| `retained` | 直接调用同源原版，保留辅助文件至收敛 |
| `baseline` | #59 安装版，开启引擎会话及并行只读检查 |
| `off`、`current` | 同一个新安装包、同一引擎配置，分组查找分别关闭、开启 |
| `strict` | 新安装版 `--full`，同源原版在两个新目录独立收敛，单独计时 |

读回每份完整 PDF，用上面的逐页及文档检查，另比较辅助文件、警告与工作目录内可观察的额外写入。报告保存各自摘要和差异，摘要本身不能代替这些检查。`groups.edits` 对两份新稿和 echo、grid 仅合并各类重复真实编辑。短历史不外推。盈亏平衡沿用上面的成本定义，四页与九页复杂稿计入全部五次修改。正式计时不扫描进程树。

`probes.json` 仅用于定位。`phases` 需要本机 `strace` 和跟踪自有子进程的权限。只跟踪父引擎，用首次输出截断、创建子进程和成功等待的边界估计复位、创建及子进程区间。其余协议与复核留在 `resume`。启动时跟踪扰动大，缺分界记为 `missing_splits`。`ns` 只给前台各嵌套调用的独占时间，包含等待，和为 `wall_ns`。请求外计时 `ms` 另含启动及响应传输等。后台 `parallel_work_ns` 已与前台重叠，不加入总账。`read_bytes` 只统计 Python 的 `Path.read_bytes`，不代表磁盘流量。

`memory` 以约 50 毫秒间隔对原版引擎树或安装版 CLI 树做相同的 Linux `smaps_rollup` 扫描。用父子关系和启动时刻复核身份，区分 CLI、引擎、子进程和其他工具。各项先按同一扫描求和再分别取峰值。RSS 会重复计算共享页，PSS 按共享者分摊，私有页计干净、脏及私有大页。顺序扫描并非原子快照，可能漏掉短进程。保留各次耗时、缺样、响应后驻留及退出后观察到的进程是否消失。没有可靠样本时留空。采样运行不用于加速结论。

### 段落设置与辅助文件

`--layout-aux` 默认关闭。它只适用于同一个受信工程的稳定预览，不能与审计或正式成品组合。它不依赖 Linux 的进程快照。按上文的请求协议运行，去掉这一个开关即可撤销。

```sh
python3 tools/package_preview.py install out/layout-cli
python3 -I out/layout-cli/novatex-dev.pyz "project/main.tex" --output out/layout \
  --preview --stable-session --layout-aux
```

支持原有的普通文章或固定中文数学导言，在 `\begin{document}` 前允许一至两条形如 `\setlength{\parindent}{1.5em}` 或 `\setlength{\parskip}{4pt}` 的指令。长度限非负字面量，整数一至两位，小数至多两位，单位限 `pt`、`em`、`ex`、`mm`。正文和逐层输入仍须全部符合原语法。新增、删除或改变设置时，去掉设置的主文件及其余源文件必须相同。若同时改正文，先冷编。保留同样设置时可以正常改正文和子文件。自定义搜索覆盖、未识别的宏包、用户宏、动态 Lua、外部写入和任意旧工程辅助文件均不在适用范围内。仍须信任工具链和发行版，语法检查不提供沙箱。

每次在复用前检查输入顺序、运行环境、工具、私有文件、上次预览、依赖清单、查找顺序及命中内容。只接受本会话上次完整收敛后产生的唯一 `.aux`，要求摘要相符，大小不超过 1 MiB，逐行只含规定的起始记号、节目录行、数字节标签和末页记录。其他文件即使扩展名相同也不能据此执行。退出既有引擎，清理旧私有目录，再把核验过的字节和本次源文件写入新目录。每次都启动普通引擎，按日志与辅助文件内容决定是否再排，重新检查完整 PDF 和依赖。发现后置查找证据失效时丢弃尝试，另起目录冷编。输入竞争、取消或编译错误会拒绝发布，保留上次好结果。退出会话时清理私有目录。

`layout_aux` 记录 `seeded`、`cold`、`discarded`、`inactive` 或不支持原因。`engine_session.reason=layout-only` 表示没有复用引擎。设置没有改变且前后都不含设置指令时，按原有会话路径执行。预览仍为 `unverified`，只有另外请求 `--full` 才执行独立双路核验。

#### 本地复测

沿用上文同源 `-O2` 的 Linux 构建及字体缓存。先把 #60 的准确版本安装到独立目录。每次使用全新的输出目录，串行运行。故障检查使用本机 LuaLaTeX，含同名类文件优先级、等长替换并还原时间戳、损坏的辅助文件、含空格路径、撤销、取消和错误定位。

```sh
set -e
mkdir out/src60
git archive 93663e28e52d6b84ecb1a5ea000707eee47022fc | tar -x -C out/src60
python3 out/src60/tools/package_preview.py install out/cli60
set -- --twins out/twins --engine out/session --baseline out/cli60/novatex-dev.pyz
python3 tools/check_layout.py --output out/layout-faults
for c in sundial holdout canopy; do
  python3 tools/bench_layout.py "$@" --memory --case "$c" --output "out/layout-memory-$c"
done
for c in holdout canopy; do
  python3 tools/bench_layout.py "$@" --diagnose --case "$c" --output "out/layout-cold-$c"
done
for t in 1 2 3; do
  for c in holdout canopy sundial shuttle loom session; do
    python3 tools/bench_layout.py "$@" --trial "$t" --case "$c" --output "out/layout-$c-$t"
  done
done
for c in grid echo; do
  python3 tools/bench_layout.py "$@" --case "$c" --output "out/layout-$c"
done
for c in shuttle loom; do
  python3 tools/bench_layout.py "$@" --sustained --case "$c" --output "out/layout-long-$c"
done
```

`comparison.json` 保存每次修订、次序、工具和源码摘要、轮次、差异及耗时。沿用原始短历史，另有独立的[影长观测稿](../benchmarks/sundial/main.tex)，分三页介绍模型、读数及误差。每次改稿轮换六路，三次独立短会话按轮换表隔行取序。持续改稿的每类编辑每六次覆盖所有位置和相邻先后关系。`retained` 是原版保留辅助，`clean` 是原版每次全新目录。`baseline` 是 #60 安装版。`off` 与 `on` 使用同一份当前安装版，仅后者加 `--layout-aux`。三路预览均开启引擎会话、重叠检查和分组查找。`strict` 独立启动当前安装版，使用原版做两次全新构建，其轮数合计两路。每次都相对 `clean` 做完整 PDF 和可见写入检查，另存完整文件散列和逐字节诊断 `byte_comparison`。只有文件长度相同且差异完全落在 `startxref` 所指交叉引用流字典的两个固定长度十六进制标识符内，才记录 `xref-id-only`。这种情况仍算字节不同，不能替代任一原有检查。读回各路成品的跨路比较不计入请求耗时。

`totals` 含会话退出。`parts_ms` 将每次请求分成首轮、后续调用、前置检查、丢弃、检查成品、建立证据、发布和余项。余项包含进程与协议等开销。重叠观察与子进程恢复时间不重复相加。短历史仅作配对描述。`--memory` 另跑上述 Linux 进程树采样。`--diagnose` 只对两份带外写稿跑原版两路和 #60，在原六次请求后追加无修改与撤销，逐轮记录辅助文件、外部依赖与 `main.events` 摘要。诊断的依赖和外写检查耗时仅指额外读回，写入本身包含在引擎时间内。每 10 毫秒尝试观察 `.aux` 首次为空的时刻，近似定位启动到正文附近的耗时。该区间包含引擎启动和依赖加载，不能单独归因于导言，漏采时为空。两种观察均不参与性能配对。
