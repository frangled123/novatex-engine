# 第 32 轮复核入口

本目录只收录测量数据、来源、试验登记和自写的最小输入。评估见[中文报告](../../../docs/decision32.zh-CN.md)。先读 [plan.md](plan.md)，登记提交 `fe324de`。准备阶段已核对 CLI 及输入安全性。登记中无法下载的两篇 arXiv 在权限生效后按上游摘要补入首稿筛查，不加入计时。未从筛查结果增删计时工程。

## 只复算

在仓库根目录用 Python 3.12 标准库。无需拉取实验分支、下载文档、运行二进制或连接网络。

```bash
python3 tools/decision.py
python3 tools/decision.py --stage first
python3 tools/decision.py --stage edits
python3 tools/decision.py --stage body-only
python3 tools/decision.py --stage requests
python3 tools/decision.py --projects tide --stage middle
python3 tools/decision.py --common auto run tenkana retex
python3 tools/decision.py --stage tail
python3 tools/decision.py --stage export --audit
python3 tools/decision.py --phase single
python3 tools/decision.py --phase empty
python3 tools/decision.py --base withdraw
python3 tools/decision.py --surface --policy
python3 -m unittest discover -s tests -p test_decision.py -v
```

脚本先核对全部分母、轮换和反序、修订、差异及字节分类，再按 --projects 取工程或按 --common 求指定驱动的匹配交集。screen 与 rejected 始终覆盖全清单。timed 给出可比子集和逐项匹配名单。costs 统计所选工程的所有运行，包括失败，不含独立导出。body-only 为补充拆分，核对面板逐版源码后剔除导言和外部文件的改写，其中包括 tide 对外部文件的撤销和重做。比较时两序必须均满足要求。

* [screen.json](screen.json) 按工程索引。group 为原分组，prior 为历史原版拒绝原因，revisions 为有序的修改名、输入 SHA-256。按文件名排序、文件内容摘要后用 [revision](../../../tools/review_corpus.py) 合成。jobs 先逐版全新原版 clean，再保留状态 stock，再依次为 retex、texres、auto、tenkana、run、withdraw、store、bulk。原版失败保留首处证据，驱动失败在该工程停止，剩余请求计缺测。各方产出的不同 PDF 都独立分析，相同字节在同一筛查工程内复用 PDF 解析结果。不能用功能筛查的时间做排名。
* [timed.json](timed.json) 每组 baseline 为逐版全新原版，runs 按实际串行顺序，正序轮换起点后在全新会话反序。full 有追加的独立全新 export，single 只取首稿单轮，empty 用空的私有可写缓存。各组 load 为前后 1、5、15 分钟主机负载。计时阶段每次重新解析。rows 内 ns 从引擎请求前开始，含驱动、必要轮次、控制器、发布副本与退出。输入落盘、私有缓存布置、独立旁路审计 audit 以及每段 open、close 分记。单位纳秒。proc 依次为一次命令墙钟、Linux 进程高水位 KiB、该命令开始到首个同名 PDF 关闭写入或移入的时间。null 为未观测。该事件不保证可读或有新内容。bib 为单独的 BibTeX 调用，外部驱动内部调用包括在其进程里，bibMention 只表示日志提及。pss 或 resident.pss 为输出后的存活集合 KiB。高水位包括启动影响，不能简单相加或当作常驻集。
* [probes.json](probes.json) 是独立的可丢弃历史。watch、versions、preview-dense 为重复捕获，preview-default 和 preview-off 为机制对照。seen 为从编辑起到观察的时间和文件摘要。tree 按 PDF 页树遍历，missing 后接缺失的对象编号。文件有 EOF 且页数非零也可能无效。后续只对完整页树调用末页文本提取。cancel 依次给出初稿、中断和重建的状态与字节摘要。mechanisms 中单轮 retex 由适配器自动禁用快照，nosnap 表示额外显式设置。
* 每个顶层工程或观测组有独立的 hashes 表。fields 首位为页数，其后为从零起的 SHA-256 索引，依次是 PDF、纸张、文本、词坐标、像素、字体、字体资源、字体运行段、映射、字形几何、链接、页标签、书签、结构、图片、字体内部 GID、生成文件与日志选摘。cancel 的 restored 仅保留 PDF 部分。差异 diff 不含 PDF 字节和 GID。bytes 的 xref-id-only 为严格限定的两处文件 ID 差异，other 仍需逐项判断。生成文件核对项目及驱动辅助目录顶层普通文件的名称和内容，排除输入、PDF、日志、fls、SyncTeX 与 blg。日志提取 Warning、Overfull、Underfull、缺字、错误、NV32 标记，另执行既有的 BAD 和 REPEAT 检查。此处不证明全部诊断、任意 Lua 系统调用、原始字形程序或无障碍语义相同。
* 比较基准默认 stock。整段 session 含开关会话，独立导出另计。requests 拆成单次请求。first 含开会话，beginning 为 tide 首段编辑。edits 排除首稿和 unchanged，含撤销重做。其他可指定 unchanged、middle、last、tail、preamble、external。--audit 加上事后审计，--policy 另纳入经核对的回退，--surface 另纳入仅文件、日志或字体资源不同的结果。均排除改稿零轮。区间以工程为抽样单元，种子 3204。P95 取最近秩。null 无足够配对，不能补零。modes 为每轮路径，auto 的 guard 依次为守卫纳秒、原因、保存数、失效数。full 从头执行，init 恢复启动点，body 恢复正文点。Tenkana 的 plain 是无快照路径。选用整个驱动与内部成功恢复须分别解释。

## 重新执行实验

需要独立、非特权、无私有资料的 Linux x86-64 测试目录。脚本仅适用这里已审阅且校验了内容的公开集合。运行时禁止联网、shell escape 和外部动作。脚本还用 libseccomp 拒绝非本地 socket 创建，用私有 HOME、临时目录及缓存，依赖 pidfd、inotify 和 /proc。该限制不能安全接收任意不可信的 TeX 或 Lua 程序。原始第三方资料、辅助文件、完整命令输出均留在本机 out/，不再分发。预留全新目录，不要覆盖既有测量。

1. 按[开发说明](../../../docs/development.md)、[25](../../../docs/delivery25.zh-CN.md)、[29](../../../docs/delivery29.zh-CN.md)、[30](../../../docs/delivery30.zh-CN.md)准备工具链、公开发行文档、已固定的 O2 原版及探针。环境和资源摘要见 [identity.json](identity.json)。原版及同一格式沿用第 3 轮，bulk 和账本来自 [25 的普通构建](../../../docs/bulk25.zh-CN.md)。[Tenkana 1.1.1](../../../docs/review.zh-CN.md) 用此前核验的 TeX Live r81466，路径 out/round12/vetted/tenkana。脚本检查五个专用二进制、原版及格式，其他主机重新构建时应单列身份差异。不要用强行改写摘要的方式混入本批。
2. 第 31 轮固定头仅作分离检出，按其 [31C](https://github.com/frangled123/novatex-engine/blob/ab2b7c9d25c654c2d2ad1e63b71dad4096664975/docs/delivery31.zh-CN.md) 在独立输出目录构建普通版。其 history.json 摘要为 `31fd31a6c885fef3786916b54248ed152ab0dafa20182cde3dabdf41d1e3340d`。以下示例以既有构建已在原位置为前提。源码使用精确 SHA，无需改动 main 或任何待审分支。

```bash
D=out/round32
mkdir -p "$D/get"
git worktree add --detach "$D/input31" ab2b7c9d25c654c2d2ad1e63b71dad4096664975
lab=(--twins out/round3/lab/out/O2 --probe out/round14/trace --docs "$DOCS" --dist "$DIST")
sources=("${lab[@]}" --guides out/round22/public/usr/share/doc/texlive-doc/latex
         --pictures out/round23/public/usr/share/doc/texlive-doc
         --ams out/round19/read --manuals out/round21/public)
```

3. 仅用公开固定资源。把 [retex 2.11.0](https://gitlab.com/api/v4/projects/87761629/packages/generic/retex/2.11.0/retex-2.11.0-x86_64-linux.tar.gz) 的 retex 和 [TeXres 0.7.10](https://github.com/leoliu0/texres/releases/download/v0.7.10/tex-suite-v0.7.10-linux-x86_64.tar.gz) 的 tex-suite-linux-x86_64/bin/texres 放到 `$D/get/`，勿安装或运行包内其他程序。包 SHA-256 分别为 `e174d48ee11854c22e8b77aec30e203b16a0892b17ae58c5a5a62b4621d3e292`、`a43b5ee8762c41da2824a877b082f6c2550e22193c3d46b20a17363f2fbd88c1`，程序摘要在 [PINS](../../../tools/decision_lab.py)。
4. [ETB 固定目录](https://github.com/prajwal-svm/etb-cross-os/tree/992b4f0d9219f359acf3b20888cdf75241b78fe3) 的 catalog.json 与 [sources.json](sources.json) 对照，只取六个 path，按去掉 etb- 前缀的短名放入 get/，例如 exam.tex。另三项为发行包内 gzip，核对解压摘要。仅对本地副本按 offset 插入 ! 后再还原。按 [retex 清单](https://gitlab.com/severin-lemaignan/retex/-/blob/afa7d413b4dfb41c4f2035ac07e68571781609ae/corpus/manifest.toml) 核验 [0711.2834v1](https://arxiv.org/src/0711.2834v1) 与 [0801.1731v1](https://arxiv.org/src/0801.1731v1) 的原始 gzip 到 get/ 下同名无扩展名文件。两篇只复核原始首稿。
5. 暖格式准备只用 [smoke.json](smoke.json) 中的原创 demo.tex。在独立目录取 source 原样写入，用私有 HOME、临时目录及指向 `$D/smoke/cache` 绝对路径的 XDG_CACHE_HOME，固定 SOURCE_DATE_EPOCH=1700000000，FORCE_SOURCE_DATE=1，执行 `retex --offline --verbose -no-shell-escape demo.tex`。每个 variation 在不同目录测试，TeXres 取代命令名并使用给定子命令或选项和 -no-shell-escape。手册对照和试验标志见脚本 external。正式运行换用 identity.json 中的时间。暖缓存从固定原版字体树及 retex 预建格式复制，项目缓存每会话独立，空缓存组仍保留预编原版格式、系统页缓存及 TeXres 内置资源。

```bash
python3 -B tools/decision_lab.py prepare "${sources[@]}" --output "$D"
python3 -B tools/decision_probes.py --emit
python3 -B tools/decision_probes.py
python3 -B tools/decision_probes.py --versions
python3 -B tools/decision_lab.py screen3 4
python3 -B tools/decision_lab.py timed
python3 tools/decision.py "$D/compact" --pack "$D"
```

单独复现某一反例可给 decision_probes.py 加 lua-read、package、shadow、appears、timestamp、pages、writes、later 或 repair。仅导出原创 A、B 内容使用 --emit，无需实验环境。shadow 需在项目下层搜索路径提供定义 Lower 的 gauge.tex。timestamp 须保持 value.tex 时间戳。控制组做 A 到 B 再到 A，删除不存在于下一版本的文件。每次在私有可丢弃目录运行。单独重跑 later 后可执行 --versions，对照密集、默认、禁用页面检查点。--watch 观测受调度影响，不能保证抓到每次覆盖。

## 补充诊断与边界

* 正式计时前先完成 130 个工程的筛查。功能阶段最多用四个本机进程，先前七份记录写完后在工程边界恢复，并让每个进程接管 Tenkana 分离的子进程，避免容器 init 未回收退出状态。最后六份交给已经空闲的本机进程，未重取已完成成绩。冒烟和预检不进入样本。计时组使用同一个进程串行发起。驱动或审计中止时，保留局部文件，只有完整的 JSON 才能用于复算。
* probes 中除主流程外，versions 是增加末页取样后的单独一次密集捕获，使用 --versions 可复核。forced 是 lua-read 的两次附加历史，分别不设置环境变量和设置 TENKANA_WATCH=dat。按 A、B、强制 B、强制 A 发起，在后两条命令的 tenkana 后加 --force。registered 取 control.fls 中有无 level.dat。
* diagnostics 的 meta、nometa 含原创 source。用原版、retex、TeXres 各自完整命令编译 control.tex。long 和 technical 是仅重跑 Tenkana 首稿的轮数与日志。routing 只验三个工程首稿，retex 原生命令与加 --compat=lualatex 的版本分别用新目录。diff 在此只含 PDF 部分，未比较辅助文件，不追加配对。causes 仅为原版首稿另取的日志片段和计数。bib-rtl 在每个书目修订分别执行常规 Tenkana、bibtex bibliography、常规 Tenkana，passes 为两次 TeX 总轮数，另以原版、retex、TeXres 重跑 rtl。所有补充结果均不覆盖筛查原值，无需跑这些诊断即可复算主表。
* 运行环境、模板授权或资源获取条件变化时应保留实际缺项。缺少受检来源会停止完整配方，仍可用已发布的摘要复算。本轮对照用固定分发树和工具，不能当作 macOS、Windows 或不同版本上游的实测结果。
