# 本地开发者预览

本地源码工具的版本为 `0.1.dev0`。该编号只用于识别开发构建，未创建发布或标签。预览包只装一个名为 `novatex-dev.pyz` 的 Python 源码归档。不会安装 TeX 引擎、模板、字体或系统命令，不改 PATH、发行版或注册表。请保留用于安装的源码版本供核验和卸载。查看[外部依赖与许可范围](third-party.zh-CN.md)。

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
