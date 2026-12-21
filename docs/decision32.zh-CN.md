# 第三十二轮 · NovaTeX 是否值得继续

**建议停止独立引擎研发，保留可审阅的实验和反例。** 最有希望的 ABauto25 在同一原版的严格配对组中，正文改稿为 1.68 倍，仍低于 2 倍目标。它在 26 页长稿的尾改单例达到 3.41 倍。六份共同通过的完整会话共花 194.39 秒，同原版加 Tenkana 为 103.97 秒。后者有真实的旧稿风险，但本轮没有证据说明用户愿为 NovaTeX 的额外保护承担平台限制和维护成本。V3 相比同二进制关闭该路径，工程等权为 1.11 倍，累计却多花 11.20 秒。

这是交给用户的去留建议。没有执行归档、合并、发行或开启下一轮。优先审阅[方法冻结](../benchmarks/general/round32/plan.md)、[复算入口](../benchmarks/general/round32/README.md)和下列可推翻判断的条件。

## 五条路线

|选择|正确性与等待证据|谁可能受益|维护、许可和协作成本|何时改判|
|---|---|---|---|---|
|继续独立引擎|四条直接路径 462 次字节一致，ABauto25 有 7 次原版回退。没有同时达到首编、正文和长稿目标|需要 Lua 回调、外部依赖与原版输出的本地作者|长期跟进 LuaHBTeX、宏包与 ABI，维护 Linux 专用进程和依赖跟踪，核对 GPL 与依赖分发义务|至少 30 份此前未见的真实工程、独立重复、无静默错稿且含回退和退出仍过三项目标，对成熟驱动也有净收益|
|在成熟项目二开|retex 和 Tenkana 有明显优势，也分别暴露临时文件和依赖盲点。未验证分叉能低成本修好|明确要求快速预览又需完整导出的编辑器团队|上游同步和平台适配持续发生。Tenkana 为 GPL-3.0-or-later，retex 为 CC0 且对贡献来源有严格要求，TeXres 自有代码 MIT 或 Apache-2.0，内置包与字体各有许可|有实际采用方、可维持的许可边界，且已证明上游扩展点无法满足同一需求|
|直接贡献上游|已得到短输入、失败版本和规避条件。尚无接收承诺或端到端修复数据|驱动作者与已有用户|先做独立输入和输出记录，许可与来源逐项审阅，避免给严格独立实现带入第三方细节|接收方确认复现、希望接收此类证据，且维护成本明确时可优先选|
|仅做互补性开发|多次捕获提前 PDF 页树缺项，外写和取消也能区分。现有工具已覆盖不少相邻问题|负责 PDF 自动重载和编辑状态一致性的团队|保持少量黑盒用例仍需维护版本、观测时序和样本授权。无理由再造基准平台|独立使用者能复现，有多项目复用需求，接收方愿意维护时只交付所需用例|
|完全停止|放弃尚未证明普遍存在的新增收益，也停止为追赶成熟方案投入。已知风险有证据留存|维护者可节约时间，现有用户仍可用原版|无新增分叉、运行服务或传递许可负担。已有公开材料的许可义务仍在|出现明确使用者、最小协作范围或足以推翻性能结论的独立新数据再评估|

首选完全停止新增开发。允许将来在新的用户决定下仅分享可复现问题。没有据此认定其他项目适合直接替换原版，也没有把缺少证据当成启动后续项目的理由。

## 比较对象与预登记

[冻结方案](../benchmarks/general/round32/plan.md)在面板结果产生前提交，SHA 前缀 fe324de。主线基线 bfbb5b95e6f3973eeb80a6f5d330f1462359f626。[#112](https://github.com/frangled123/novatex-engine/pull/112) 的 ab2b7c9d25c654c2d2ad1e63b71dad4096664975 只是只读输入。本轮未引入引擎功能，未合并任何待审代码。所有成绩来自这次在一台 Debian 13、Xeon Platinum 8573C、4 CPU 配额、16 GiB 上的实跑。详细哈希、格式和工具见[复现清单](../benchmarks/general/round32/README.md)。没有复用作者宣传数字或旧轮成绩。

* 原版是 [6a300188](../upstream.json) 的 LuaHBTeX 1.24.0，GCC 14.2 O2，LuaLaTeX。二进制 a42d5f5f，格式 0d1844a1。bulk 和 ABauto25 共用 53b3f1cb。withdraw、store、run 共用 52387ef6，分别关闭 V3、启用令牌存储、启用完整宏路径。withdraw 仍开着 bulk 等既有优化。Tenkana 1.1.1 包装同一个原版，快照只存内存。
* [retex 2.11.0](https://gitlab.com/severin-lemaignan/retex/-/tree/afa7d413b4dfb41c4f2035ac07e68571781609ae) 为上游 Linux 发行版 9d4d7dae，在本机 TeX Live 2025 下用自建格式，报告 LuaTeX 1.22 兼容，LaTeX 2024-11-01 patch 2。[TeXres 0.7.10](https://github.com/leoliu0/texres/releases/tag/v0.7.10) 实测文件 d2b937c9，标签指向 802fab26，[发行配方](https://github.com/leoliu0/texres/blob/802fab26ab6a3a068aa0593faee177306daf0e44/.github/workflows/release.yml)给 Linux x64 做 PGO，未独立重建验证训练过程。该文件自报 LuaHBTeX 1.24.0 兼容版本，内置 LaTeX 2025-11-01 与 L3 2026-01-19。[0.7.11 研究提交 b706d4eb](https://github.com/leoliu0/texres/commit/b706d4eb125f0a7e0b77009fd8e33f53c9db31bf)只核对说明，未把研究版 PGO 数字计入。两种外部资源层都与主参照有差异。
* [原创前向引用冒烟](../benchmarks/general/round32/smoke.json)里，retex 默认和只加 --compat=lualatex 都跑两轮并解出 1。只加 --passes=1 或同时加两项均留下 ??。TeXres 的 -lualatex 驱动跑两轮，lualatex 子命令一轮留下 ??。因此单轮只与原版首轮对照。完整构建另用各自的正常驱动，原版和直接候选按辅助状态收敛，书目样例每个请求首轮后再跑 BibTeX。

## 兼容性分母

[逐修订记录](../benchmarks/general/round32/screen.json)含 130 个工程、496 个计划请求。先按修订在新目录跑原版，再与保留状态的原版逐次对照。106 个工程、462 个请求通过，两种原版均无字节差异。另 24 个工程首稿原版或其审计被拒，其后 10 次修改不再运行。筛查在本机分片进行，不用于速度判断。

* [旧清单](https://github.com/frangled123/novatex-engine/blob/ab2b7c9d25c654c2d2ad1e63b71dad4096664975/benchmarks/general/round31/history.json)共 117 份，原 78 份混合工程、29 轮 16 份独立取样和 31 轮 23 份原创，合格 72、7、21 份。100 份的 445 个修订全部回放。17 份拒绝一个也没删。prior 与首错、诊断或 XML 行列并存。beamerexample-seminar 另见 6 号小型大写字体替代，sample-bxjaprnind 需 pLaTeX2e。原版字节相同也不会替缺包、缺字或解析失败开绿灯。
* [新取材](../benchmarks/general/round32/sources.json)包括 ETB 的六份公开模板，其中 book、report 合格。exam 缺 ω，chem 缺 simplekv.tex，lab 缺 mathdesign.sty，paper 单文件缺 references.bib，未代表完整上游工程。独立出版稿 LT News 20、25 合格。Beamer ornate 在本机 LuaLaTeX 被 inputenc 拒绝，retex 清单同名稿面向 pdfLaTeX。权限生效后，补入 retex 已见的两份未改 arXiv 数学稿 0711.2834v1 和 0801.1731v1，均有溢出且坐标 XML 解析失败。未测其余上游稿件。新材料没有用于 NovaTeX 调优，无法证明其他引擎从未见过。另有原创书目和 TRT 方向盒，分别三、两个请求。
* 因此新外部合格材料只有两份模板和两份出版稿，共 12 个修订。retex、Tenkana、NovaTeX 各路在这 12 次严格匹配，TeXres 有 3 次只差资源等，9 次有内容相关字段差异。没有足够证据外推到通用论文、书籍或某一语言群。旧集合还覆盖多文件、数学字体、CJK、幻灯片、表格、TikZ、PGFPlots、Lua 回调与引用。

|路径|全程严格工程 / 106|严格 / 462|仅资源等|版面|内容相关|失败或无法核验|回退|余下未跑|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|原版保留、bulk、withdraw、store、run 各自|106|462|0|0|0|0|0|0|
|ABauto25|104|455|0|0|0|0|7|0|
|Tenkana|87|390|0|0|0|19|0|53|
|retex|88|389|15|20|24|3|0|11|
|TeXres|0|0|199|179|56|6|0|22|

严格要求相同的页数、72 dpi 像素、文字和坐标、字体资源、字形与映射、图片、链接、书签、页标与结构、生成文件和日志摘录。仅资源等表示差异限于字体资源、辅助或日志。内容相关含映射、提取文本或链接变化，分类表示复核优先级，不能按数量指控引擎错误。放宽到上述第二档后，retex、TeXres 的整程匹配数为 92、44。TeXres 的 l3news12 四次都是 4 页，原版均为 3 页。原创 TRT 两个请求中 TeXres 的像素及坐标均不同，文字提取分组也变了。此例不能代表完整阿拉伯文排版。

* 有效原版、四个直接候选及 ABauto25 驱动含回退均为 652 轮、462 份 PDF 字节一致。ABauto25 实际回退 11 轮，stencil-code 四次和 bibliography 三次均为 open-input-set。编辑首轮从正文点恢复 195 次。不能把全跑和启动点恢复也算成正文恢复。
* Tenkana 有 390 次字节一致，含一次无改动零轮，编辑首轮有 288 次从导言或更晚处恢复。另外 16 次无法确认收敛或轮数，2 次超时，1 次书目未解。辅助试验先运行 Tenkana，再显式运行 BibTeX，随后再运行 Tenkana，三版分别 4、1、1 轮，均严格匹配，年份改为 2026 也正确。这一路未参加竞速。
* retex、TeXres 有可审计 PDF 的 449、435 次字节均不同，无可证实仅 xref ID 不同的情况。原生驱动有自动选路和资源差异。对照失败停在首个不可核验请求，余下请求在分母中保留。共享机器负载下 test-microtype 的 TeXres、formula 与 settobox-example 的 Tenkana 各有一次 120 秒上限，未推断单机串行的极限。

## 相同项目交错正反序的实际等待

先筛查，再串行。9 个预定工程中，etb-exam 只有首轮诊断，完整组按原版拒绝保留空位。其余 8 个共 36 个请求，每臂正反各一次，另从新项目独立导出末稿。全组有 638 次会话内实际请求，预定 648 次，另有 144 次导出。[原始顺序与时间](../benchmarks/general/round32/timed.json)可复算。组前后一分负载 0.88–1.66，未清系统页缓存，独立性单位为工程。以下区间按工程重抽 10,000 次，两次执行合并为一个倍率后工程等权。所有组均不足 30 份，只作描述。

表中只用两序全程严格匹配的配对。秒数为同一批工程原版合计与候选合计，含必要轮次、快照、守卫、退出与会话开关。P50、P95 为会话内单次请求秒数，末稿导出单列。加审计列含独立指纹与对照开销，原版也接受同等审计，假定参照已备好。没有把首次写出、局部预览或未解决引用当成交付。

|驱动|工程|原版 / 候选秒|整段倍率与 95% 区间|P50 / P95 秒|变慢工程|加审计倍率|
|---|---:|---:|---:|---:|---|---:|
|原版保留|8|370.23 / 370.23|1.00|4.26 / 11.05|无|1.00|
|bulk|8|370.23 / 291.01|1.36 [1.20, 1.52]|3.34 / 8.69|无|1.29|
|withdraw|8|370.23 / 290.47|1.29 [1.12, 1.45]|3.45 / 8.90|bibliography|1.22|
|store|8|370.23 / 295.36|1.29 [1.15, 1.43]|3.17 / 9.14|无|1.21|
|run|8|370.23 / 301.67|1.39 [1.18, 1.57]|3.06 / 10.80|parabola|1.31|
|ABauto25|7|346.16 / 272.63|1.37 [1.19, 1.57]|2.57 / 9.88|无|1.28|
|Tenkana|6|267.08 / 103.97|2.63 [2.28, 2.99]|1.50 / 4.95|无|2.10|

外部发行包单列。retex 在 7 份严格匹配中 346.16 / 177.83 秒，2.67 [1.94, 3.43]，请求 1.67 / 8.67 秒，无变慢工程，加审计 2.06 倍。书目组仅辅助文件不等。TeXres 没有严格配对。放宽到仅资源等，4 份 187.82 / 191.18 秒，1.03 [0.95, 1.10]，请求 3.07 / 11.18 秒，parabola、tide 变慢。这个子集不能代表其余工程。**严格共同六份**为 tide、logbook、node-callback、pgfplotsexample、etb-report、news25。原版 267.08 秒，bulk 198.31，run 186.03，auto 194.39，Tenkana 103.97，另层 retex 102.50。两个新增外部计时项目上 auto 分别 14.14、32.16 秒，Tenkana 12.09、15.13，retex 7.72、17.50。仅凭两份无法确认用户群。

### 收益来自哪里

|模式|暖单轮|空缓存首编|暖完整首编|全部改稿|仅正文|长稿尾改|独立导出|
|---|---:|---:|---:|---:|---:|---:|---:|
|bulk|1.45|1.09|1.35|1.41|1.32|1.22|1.22|
|withdraw|1.38|1.24|1.26|1.34|1.31|1.54|1.24|
|store|1.37|1.20|1.25|1.30|1.26|1.72|1.18|
|run|1.67|1.19|1.31|1.53|1.46|1.48|1.30|
|ABauto25|未设|1.14|1.11|1.69|1.68|3.41|1.16|
|Tenkana|1.06|无配对|1.83|3.44|3.74|2.24|1.30|
|retex 独立层|2.67|0.88|2.25|2.94|2.97|3.31|2.94|
|TeXres 独立层，仅资源等|0.85|1.38|1.28|1.04|0.81|无配对|1.25|

* 单轮无恢复只比较首轮相同输出，可能带原版同样的缺字或未解引用。9 份，retex 配成 8 份，TeXres 宽松 5 份。空缓存只有 tide、parabola，原版 111.63 秒，run 97.07，retex 113.96，TeXres 76.86。Tenkana 四次均无法确认收敛，仍花了 123.95 秒。暖完整组沿用各自匹配数。长稿尾改仅 26 页 logbook。TeXres 宽松子集按阶段重新匹配。独立导出 16 次中原版与直接候选各 16 次严格匹配，auto 与 retex 各 14，Tenkana 13，TeXres 0，落单不计倍率。
* 仅正文是附加拆分，排除无改动、导言及外部文件，包括 tide 撤销和重做对外部文件的改写。auto 42 次原版 197.29 秒，候选 136.65，等权 1.68 [1.29, 2.19]。长稿尾改 auto 从正文恢复，两次分别 1.57、1.32 秒，原版 4.15、5.70。该单例达到 3 倍。暖首编 bulk 与 run 均值刚越过 1.3，但各自区间下界仅 1.13、1.12，空缓存也未复现。没有一条 NovaTeX 路径同时达到[章程](charter.zh-CN.md)三项门槛。
* run 对 withdraw 的增量为 1.11 [0.92, 1.32]，8 份中 etb-report、logbook、parabola 变慢。parabola 从 66.39 秒增到 100.32，累计等待从 290.47 增至 301.67。store 对 withdraw 为 1.02 [0.92, 1.14]。相对 bulk，run 1.02 [0.93, 1.09]，auto 1.03 [0.92, 1.14]。相对原版的全部收益不能归给 V3。

tide 的请求中位秒数如下。首段、中段、末段、导言和外部文件各只有两次。无改动 Tenkana 两次均零轮。

|驱动|无改动|首段|中段|末段|导言|外部|
|---|---:|---:|---:|---:|---:|---:|
|原版|2.38|2.35|5.60|2.56|5.42|3.15|
|run|2.27|1.58|3.15|1.05|3.22|1.61|
|auto|1.01|1.23|3.93|0.94|4.97|1.25|
|Tenkana|0.04|0.60|0.76|0.52|2.30|0.70|
|retex 独立层|0.45|0.68|0.93|0.46|1.25|0.53|
|TeXres 独立层，仅资源等|3.70|3.07|5.48|2.67|5.43|2.84|

### 用户实际承担的成本

每臂的全部尝试及失败在复算输出 costs。auto 的 72 次含 6 次回退，合计 296.97 秒，按含回退策略为 1.32 倍。Tenkana 的 62 次含 4 次失败，余下 10 次缺测，158.28 秒。parabola 在筛查合格却在两次计时均无法证实收敛。retex、TeXres 各 72 次合计 181.72、362.12 秒。样本和成功率不齐，全体等待不能直接排序。

首命令首次观测到同名 PDF 写完或移入的中位秒数为原版 3.08、bulk 2.14、withdraw 2.23、store 2.06、run 2.00、retex 1.15、TeXres 4.56，各 72 次，Tenkana 0.63 共 56 次。auto 缺这项观测。开关会话 auto 1.83 秒、Tenkana 1.51 秒已计入总数。进程最高 RSS 原版约 326 MiB、run 346、auto 346、Tenkana 326、retex 335、TeXres 367，含启动和测量器继承影响。请求后存活快照集合最高 PSS 分别为 auto 168 MiB 与 Tenkana 128 MiB，不和进程峰值相加。若每次还要独立重建参照，完整面板逐版全新原版另花 285.38 秒一遍，不能省略核验代价或当成用户已有的缓存。

## 哪些问题值得交给社区

[原始控制记录](../benchmarks/general/round32/probes.json)与[复现步骤](../benchmarks/general/round32/README.md)分开提供。下列均为 Linux 上的原创黑盒试验，时钟来自功能检查，不能与计时面板合并。命令中的文件放在私有可丢弃目录，均禁用 shell escape。

1. **依赖集遗漏会给读者一份过期的成品。** 用 `python3 tools/decision_probes.py --emit` 导出 A、B，在同一工程按 A、B、A 重建。lua-read 只换 level.dat，Lua 在导言用 io.lines 读它。Tenkana 1.1.1 开关快照均跑 2、0、0 轮，B 继续显示 North。原版、retex、TeXres、auto、run 都显示 South。另用同一路径按 A、B、强制 B、强制 A 重建，分别缺省和设 `TENKANA_WATCH=dat`。两组的 .fls 均没有 level.dat，两组只在 `tenkana --force` 后得到 South，见 forced。该变量面向额外生成文件后缀。[手册](https://ctan.math.illinois.edu/support/tenkana/tenkana.1)说明了 recorder 和缺失路径的机制。这里重现了[第 13 轮](general.zh-CN.md)的风险。关闭快照仍可能直接命中。
2. **缺失和遮蔽要分别试。** appears 新增 optional.tex，package 用本地 ifthen.sty 遮住系统包，shadow 让工程内 gauge.tex 遮住 TEXINPUTS 的后备文件，撤销时删除。Tenkana 开启快照均正确，禁用快照三次 B 都是零轮旧稿。TeXres 发行驱动在 shadow 的 A 找不到外部文件，与[项目隔离的说明](https://github.com/leoliu0/texres/blob/802fab26ab6a3a068aa0593faee177306daf0e44/ARTIFACTS.md)相符。auto 明示 open-search-set 并交给原版。timestamp 保持文件长度和时间戳，pages 改尾页使引用从 2 到 3 再到 2，各路均看到了预期变化。这不外推到任意依赖图。
3. **PDF 相同无法推断 Lua 写入次数。** writes 在导言和正文分别追加 P 和 B，随写随关。原版、auto、run、Tenkana 关快照首稿两轮 PBPB，retex 和 Tenkana 开快照两轮 PBB。retex 置 `RETEX_NO_SNAPSHOT=1` 两轮恢复 PBPB。TeXres 正常驱动一轮 PB，两次显式 lualatex 为 PBPB。参见 mechanisms，连续改稿比较保留原版的累计事件串。retex 明示只跑一次导言，Tenkana 也提示快照下时间和外部动作的限制。将实验界定为执行契约差异。auto 在该例全跑，没有凭借恢复消除写入成本。
4. **提前发布的文件要能被读取。** later 在第 2 页改 Lua 字符串，仅第 10 页用到。用 `RETEX_CHECKPOINT_MS=1 retex --offline -no-shell-escape --message-format=json --watch control.tex`，每次等 finished 再改。编辑及撤销都能捕获带 EOF 的提前版本，SHA-256 前缀 90ae972f 和 942457d9。多次捕获摘要相同。页数为 10，页树的第 3 至 10 项指向缺失的 11、14、17、20、23、26、29、32 号对象。pypdf 逐项读取失败，MuPDF 提示非页面对象，Poppler 也报告无效子项。完成事件后的文件分别为 bc134760、8f00e72e，末页 South、North，整份 PDF 所查字段与原版一致。默认和 `RETEX_CHECKPOINTS=0` 在这个短稿上没有捕获坏版本。不能据此断言默认路径必然安全或有错。[官方说明](https://gitlab.com/severin-lemaignan/retex/-/blob/afa7d413b4dfb41c4f2035ac07e68571781609ae/docs/manual/chapters/watching.tex)允许先拼旧页、后台复核。这里单独指出暂存期间的页树可读性，未观察到最终文件错误。
5. **驱动选择和实现范围都会影响结果。** 用 diagnostics 的六行 meta 与去掉首行的 nometa 各建新目录，执行 `texres -lualatex -no-shell-escape control.tex`。加 `\DocumentMetadata{uncompress}` 后 0.7.10 报 9 个错误，首个在第 6 行，提示 unexpected use of \pdfextension，退出 1。去掉首行两轮成功。原版和 retex 两稿都能产出。另见 routing，用冻结的 annotations 和 tools-overview 首稿，retex 自动选 pdfLaTeX，前者坐标 XML 解析失败，后者日志未过关。加 `--compat=lualatex` 后两份两轮均通过 PDF 字段复核。metadata 首稿两种模式均过 PDF 检查。按机制单列，主表保留实际默认结果。Tenkana technical 补跑 4 轮后仍提示引用变化，long 补跑 2 轮成功，第一次的轮数判定失败仍保留。
6. **修复、撤销、取消是三种请求。** repair 第 3 行故意写未定义命令。所有受测路径都报错且定位到该行，改回后产出 Ready。cancel 只试原版、retex、TeXres、Tenkana，进入自制 B 的有界中断试验后发 SIGINT，受控地回到 A。中断期间仍可看到上一次 A 的同一文件，四者恢复后各自与 A 字节相同。旧文件存在不能作为 B 交付的证明。未测平台级强退、崩溃持久化和 AB 控制器异步竞态。

### 已有覆盖与剩余价值

* [retex 2.11.0 测试说明](https://gitlab.com/severin-lemaignan/retex/-/blob/afa7d413b4dfb41c4f2035ac07e68571781609ae/docs/manual/chapters/testing.tex)已有宏包套件和 758 项真实文档清单，含 638 篇 arXiv，按退出、日志、页数及通常 150 dpi 像素核对。[TeXres](https://github.com/leoliu0/texres/blob/802fab26ab6a3a068aa0593faee177306daf0e44/docs/internals.md)已有依赖、缺失文件、缓存及 watch 测试。Tenkana 已有导言、章节和行快照。仅设立又一套首编比赛很难增加价值。
* [WasmTex 测试图](https://github.com/corca-ai/wasmtex/blob/f40562d1953b1c80fa0a481badf03d1a140980cf/docs/testing-map.md)已有生命周期、过期结果和 Worker 检查点。[TeXyoN](https://github.com/texyon-org/texyon/blob/891e53dc3d67b32b86ed276785e93b906ed6139a/README.md)有逐键与全量对照，技术栈为 XeTeX。[ETB](https://github.com/prajwal-svm/etb-cross-os/tree/992b4f0d9219f359acf3b20888cdf75241b78fe3)已有跨系统编译成功率，[l3build](https://ctan.org/pkg/l3build)已有宏包回归。这四项按公开说明核对，未运行它们的全套测试。不能以本轮没有搜到某条测试证明它不存在。
* 可能有用的最小交付是把**一次修订中曾经可见的各版 PDF**、结束信号、外部写入和最终结果放在一起的原创反例。前端作者可以复核何时换页，驱动维护者可以复核何时必须全跑。尚未确认有团队要接收或维护。固定发行版仍能复现上述局限，未核实更新开发版已修复，亦未向外部提报。[retex 贡献规则](https://gitlab.com/severin-lemaignan/retex/-/blob/afa7d413b4dfb41c4f2035ac07e68571781609ae/CONTRIBUTING.md)要求严格独立实现。本项目接触过 LuaHBTeX 代码，不应把这里的实现或内部诊断带入该项目。如用户日后决定协作，只考虑新写的独立输入、运行输出与公开规格，先由接收方判断来源和许可。
