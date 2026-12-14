# 跨平台验收与免费运行器

本规范从 0.6 起适用于每个后续里程碑。0.9 仍单独验收各平台能力、浏览器和资源预算。所有改动通过分支和按依赖排列的 PR 进入独立评审。共享 CI 只核对行为和资源记录，不能证明速度提升。

## 调度边界

仅当事件的仓库全名是 `frangled123/novatex-engine`、编号为 `1494887121`、可见性为 `public` 且私有标志为假时调度。每个作业都有这道条件。仓库转私有或无法判断时停止调度。所有作业只有读取源码的权限，不保留检出凭据。禁止持久化 Actions 缓存、上传制品、添加密钥、扩大权限、自动充值、使用付费或大型运行器。作业只使用运行器随附的软件和公开构建依赖，临时数据随作业结束丢弃。

新增标签前必须同时查看 [GitHub 官方公共仓库标准标签表](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) 与 [Actions 计费规则](https://docs.github.com/en/billing/concepts/product-billing/github-actions)。若无法确认某标签在公共仓库免费，跳过它并在 PR 中解释。不能将同系列的其他型号或预览标签自动加入。2026 年 12 月 13 日在已有的 Ubuntu 24.04 官方作业中[核对了两个来源及其内容摘要](https://github.com/frangled123/novatex-engine/actions/runs/49130470507/job/151132117905)。下表 7 个标签都列在公共仓库标准表中。计费说明确认公共仓库的标准托管计算免费，大型运行器在公共仓库仍会计费。

| 范围 | 标签 | 实际检查 |
| --- | --- | --- |
| 完整 | `ubuntu-24.04` | Linux x64，系统与原生差分、全部实验和故障注入 |
| 核心 | `macos-15` | Apple Silicon，Clang 和原生双构建 |
| 核心 | `windows-2025` | Windows x64，MSVC 探针、TeX Live 和 MinGW 双构建试验 |
| 扩展 | `ubuntu-24.04-arm` | Linux ARM64，GCC 和原生双构建 |
| 扩展 | `macos-15-intel` | macOS Intel，Clang 和原生双构建 |
| 扩展 | `windows-11-arm` | ARM64 编译器、MSYS2 原生发行包，单列 x64 模拟路径及固定源码目标 |
| 扩展 | `macos-26` | 新系统 Apple Silicon，Clang 和原生双构建 |

完整 Ubuntu 回归保留。平台工作流只在工具、样例、测试、依赖、引擎、工作流或路线变更的 PR，以及显式手动检查时运行。涉及引擎、补丁、原生构建、平台适配、进程与计量、依赖、CI 或里程碑的变更扩展到已核验的第二组。用合并检出相对第一父提交的文件清单判断，仅输出布尔值。两个标签数组均为工作流中的固定常量。矩阵同时最多两个作业，一个平台失败后其他平台仍会继续。分支更新取消旧运行。范围判定限时 5 分钟，平台作业限时 60 分钟，Ubuntu 完整作业单独限时。

## 环境与可复查结果

- 每台主机对照自己的 TeX、字体、宏包、格式和 PDF 读取器。记录编译器和产生的 C 程序目标、宿主与 Python 架构、LuaHBTeX 版本与架构，以及实际解析到的 Fandol、XITS、Unicode 数学与 TikZ 文件哈希。POSIX 使用引擎内的 `os.uname().machine` 区分通用二进制的运行架构，Windows 使用 `IsWow64Process2` 和 PE 机器类型。ARM64 上的 x64 程序单列模拟结果。
- Linux 使用现有无交互安装步骤。macOS 与 Windows 在一次性工作区内安装便携 TeX Live，核验安装包的 SHA-512，按需增加 LuaTeX、中文、数学和绘图库。Apple Silicon 用 Homebrew 的 Poppler。Intel Mac 和 Windows 从公开 conda-forge 频道安装对应系统的 x64 Poppler。离开作业不保留下载缓存。系统发行版随镜像或镜像站更新，需报告实际版本。
- 在当前平台运行单元测试、六份基础文档、PDF 语义用例及六对编辑。错误样例要求第 9 行未定义命令、嵌套调用和退出码都匹配。另在带空格的目录模拟无可用管理器，核对完整回退的两页、前向引用、输入顺序和逐页输出。保留最近核验的 PDF，拒绝取消的发布请求。在出错目录修正源文件并重编，与新目录逐项比较后才替换成品。
- Linux 会话仍单独核验。非 Linux 的会话请求会在创建进程、访问 `/proc` 和服务管道之前返回 `linux-only`。Linux 上没有进程文件系统或管理器时记录不同原因。非 Linux 没有验证写时复制恢复。通用回退只运行原生完整编译。
- POSIX 对指定子进程用 `wait4` 读峰值 RSS，macOS 从字节换算为 KiB。Windows CPython 在关闭句柄前用 `K32GetProcessMemoryInfo` 读取直接启动进程的峰值工作集。Windows 虚拟环境的 Python 启动器会另起进程，内存控制直接启动基础解释器，以进程编号和 32 MiB 驻留量下限核验测量对象。两种统计口径分别报告。超时终止直接启动的 Windows 进程，未验证任意进程树的回收。基准关闭 shell escape 和套接字。
- 用 `upstream.json` 固定的归档 SHA-256 和 Git 提交验证源码。Unix 上两次独立构建并生成一个共用格式，macOS 选用 Clang。Windows x64 在已有 MSYS2 时用 UCRT64 工具链分别构建两个 PE，不复用其他平台的输出。Windows 直接传递程序名和格式参数，跳过只能在 POSIX 上执行的包装器单测。Windows ARM64 另行验证源码构建，单列可运行的控制组。

## Windows 11 ARM64 原生验收

保留此前的 x64 模拟对照与原生 MSVC 探针。两者通过仍需另验引擎。1.0 要求用固定归档独立生成两个 ARM64 程序，完成同机 PDF 差分。禁止用模拟程序或预编译发行包填补源码构建失败。各步骤分别检查退出码，原生失败必须在作业中可见。

在一次性 Windows 11 ARM64 作业按 `tools/setup_portable.py` 准备共享只读 TeX 树和独立的 x64 对照后，执行 `python -u tools/windows_package.py`。脚本使用运行器 MSYS2，缺失时下载带日期的官方 x64 基础工具并验证 SHA-256。仅用 pacman 从 CLANGARM64 仓库安装[发行包](https://packages.msys2.org/packages/mingw-w64-clang-aarch64-texlive-bin)。核实 [MSYS2 ARM64 说明](https://www.msys2.org/docs/arm64/)及[构建配方](https://github.com/msys2/MINGW-packages/blob/master/mingw-w64-texlive-bin/PKGBUILD)。Bash、Python 和 Poppler 可以单独模拟，日志记录实际类型。

使用绝对路径调用 `luahbtex.exe` 和 `lualatex.exe`。进程必须在自己的 Lua 解释器中应答，检查句柄对应的路径、`IsWow64Process2`、`ProcessMachineTypeInfo`、PE 机器码 `0xAA64` 和非系统 DLL 的来源与架构。单独生成格式和缓存，验证实际的字体、类文件及 Lua 模块。按 120 DPI 比较基础、引用、中文、XITS 和 TikZ，保留完整报告在 `out/arm-package/`，仅向日志打印脱敏摘要。发行包试验通过只说明该包可在此环境运行。

### 固定源码与同机测量

在同一台一次性 Windows 运行器上，完成便携发行版装配后执行：

```powershell
python tools/platform_ci.py --fetch-source
python -u tools/windows_twins.py
```

`windows-2025` 保留 UCRT64 的 GCC 和 G++。`windows-11-arm` 使用 CLANGARM64，另选 CLANG64 的 x64 Clang 作同机模拟对照。三棵对象树只共享已核实的输入，分别配置、编译、链接和运行 zziplib 尺寸与读写检查。使用相同 `-O0` 和 GNU C17、C++17 模式。记录工具包版本、目标三元组、编译器及生成程序的 SHA-256。工具脚本可模拟执行，未经核实的程序不能作参照。

在每种架构下用本次编译的程序生成独立格式及私有缓存。同架构两份程序共用这一格式。引擎只允许相应工具链目录与系统目录，调用绝对路径，禁止自动创建格式。每轮计时直接读取子进程的映像、机器类型和 PE。先核实两程序的解析、嵌入字体、完整文档、语义、六对编辑，再用候选进行 Linux 专用会话回退、错误位置和重试。失败应检查相应对象树下的 `build.log`。任何失败都要单列，模拟路径不能填补原生失败。

同机对照仅使用两个架构的源码参照，四组中各先行两次。每组为每种架构建立新字体缓存，第一次完整编译三页原稿，接着在保留目录和全新目录分别完整编译同一末段修订。两种目录的先后次序在后两组交换。首次编译计入首次字体准备，未清空操作系统文件缓存，格式生成另列。每次检查实际格式路径、缓存来源、修订、轮数、输入和 PDF。除各自格式散列外，输入清单与读入顺序也须相同。`out/win/same-host.json` 和日志列出逐次轮数、完整与首轮毫秒、直接进程峰值工作集 KiB，以及中位数、最小值、最大值和绝对中位差。不同指令集、运行库和模拟开销不可分离，样本量也不足以推断稳定加速。

## 复测

完整 Ubuntu 作业用 `tools/check_platform.py --output out/portability --snapshot-catalog` 查询 CTAN 和 TeX Live 目录，记录 #6 的 Linux 快照对照工具 Tenkana 是否有安装或发行记录。目录失败单列为不可用。此查询不下载执行工具，不将目录命中当作恢复成功。其他平台和默认本机命令不查询目录。

macOS 对两个 Mach-O 文件保留各自的完整 SHA-256。对于单一架构的 64 位小端文件，另核对目标文件、段和节的哈希，并在内存副本中只将 UUID 和代码签名载荷置零后比较。这个诊断不参与验收，不修改文件，也不放宽真实输入和 PDF 的比较。其他差异仍须追查。

macOS 设置 `ZERO_AR_DATE=1`。在实际 Xcode 工具链上先试链接一个小程序，只有生成文件、退出成功且无警告时，才给参照与候选同时加入 `-Wl,-reproducible`。否则记录原因，沿用默认链接参数。日志另检查最终链接命令有没有收到该参数。编译器接受选项并不能证明产物逐字节相同。

Windows 的 MSYS2 需要先从原归档取出一个比符号链接晚出现的目标文件，随后解开整个归档并比较两者的内容。两个 MinGW 构建均使用 GNU C17 和 C++17，保持与 GCC 14 参照相同的语言版本。选用上游的 `luahbtex.exe` 目标，若 libtool 生成了启动器则直接取 `.libs` 下的程序。依赖安装成功时独立运行核心回归与原生检查，任何一项失败都会使该作业失败。

Windows x64 的 GCC 16.2 拒绝把 32 位长度和返回值的 UCRT 读写函数直接赋给 zziplib 的 64 位回调。两份程序都通过该库预留的 `_zzip_read` 与 `_zzip_write` 接口使用 [UCRT 适配](../engine/zzip-ucrt.h)，只对 `plugin.o` 预包含该头文件。保留类型检查，不改归档内容或引擎源码。超过 `INT_MAX` 的单次请求返回 `-1` 和 `EINVAL`。用[控制程序](../tests/zzip_control.c)分别链接实际静态库，检查往返读写、定位和边界拒绝。该平台需要这项依赖适配，不能算作完全无适配的上游构建。

在已安装相应编译器、TeX Live、Poppler 和 [PDF 读取器](development.md) 的主机上运行。选择主机实际架构 `x64` 或 `arm64`，输出目录需未占用。

```sh
python tools/platform_ci.py --arch x64
python tools/check_platform.py --output out/standalone-platform
```

原生对照先使用 `python tools/platform_ci.py --fetch-source` 核验上游归档。在 Unix 上按[同源构建说明](native-build.md)构建并运行 `python tools/check_twins.py`。Windows x64 的一次性托管作业运行 `python tools/windows_twins.py`，此命令会在现有 MSYS2 中安装编译依赖。没有 MSYS2 时仅报告缺失，不给出原生双构建通过结论。

PR 按平台列出运行链接、提交、环境、测试通过与失败、跳过项、回退原因、未支持项和后续复测命令。注明实际执行架构、工具缺失与仍未测试的能力。工作流绿色不能替代检查作业日志。
