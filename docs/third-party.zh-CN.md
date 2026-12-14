# 第三方来源和再分发审查

对应 [#14](https://github.com/frangled123/novatex-engine/issues/14)。当前交付范围是 NovaTeX 自有代码、公开样例、文档、构建配方和可单独审阅的补丁。项目原创部分使用 [GPL-2.0-or-later](../LICENSE)。补丁含上游上下文，保留原文件的许可和署名。开发依赖由本机提供。仓库不附源码归档、预编译程序、浏览器资源包、字体、宏包、转储格式或生成的 PDF。

## 固定源码

以 [upstream.json](../upstream.json) 中 TeX Live 2026.1 的提交与归档散列为准。[材料摘要](../release/notices.sha256)的 27 个文件名相对于解压后去掉首层目录的根。下表只记本次核对依据和需要履行的事项。核对单份声明不能替代逐文件审查。每次改变上游、依赖、链接方式或交付范围时均须重新核对。

| 组件 | 固定树中的依据及处理 |
| --- | --- |
| LuaHBTeX、MetaPost、Kpathsea | `luatexdir/luatex.h` 声明 GPL 2 或后续版本，部分源码另有声明。`mplibdir/mp.w` 有公有领域说明。`kpathsea/tex-file.c` 和 `COPYING.LESSERv2` 对应 LGPL 2.1 或后续版本。保留来源、修改和许可，核对完整对应源码与重新链接条件。 |
| Lua 5.3、LuaFileSystem、LuaSocket、LuaHarfBuzz、LuaZlib | `lua.h`、各自的 `LICENSE` 或 `README` 含 MIT 类声明，保留各自版权和免责条款。LuaZip 及 slnunicode 指向 Lua 5.0 许可。 |
| HarfBuzz、Graphite2 | 核对各自 `COPYING`。前者采用 Old MIT 等逐文件条款，后者列出 LGPL 2.1 或后续版本、MPL、GPL 2 或后续版本等选择。记录实际选项及静态链接义务。 |
| zlib、libpng、zziplib | 保留 zlib 及 PNG Reference Library License v2 的来源与修改说明。zziplib 的 `plugin.c` 列出 LGPL/MPL 选择，`COPYING.LIB` 附 GNU Library GPL v2。按实际编译单元复核。 |
| FontForge 字体加载代码、unilib、LuaFFI | `fontforge/LICENSE`、`ustring.c` 和 `luaffi/LICENSE` 的 BSD 类条款各有不同，保留版权、条件与免责说明，遵守禁止背书条款。 |
| MD5、pplib 辅助函数 | `web2c/libmd5/md5.c` 保留 Aladdin 声明。`utilmd5.c`、`utilsha.c` 分别保留文件内声明，不能据此推断整个 pplib 的授权。 |

**二进制或浏览器资源包分发前仍有阻断项。** 本次材料未能从 pplib 的 `README.md` 和两个工具文件确认整个库的许可。`luapeg/lpeg.h` 引用未随该目录提供的 `lpeg.html`。`luamd5/md5.c` 的作者说明不足以确认整个 LuaMD5 的分发条件。维护者需补全与固定版本对应的依据，按最终链接清单复查依赖、运行库、补丁上下文、版权通知、对应源码与重建方式。Linux、Windows UCRT64、Apple 工具链和 Emscripten 生成物须分别检查。未完成前仅作本地构建与测试。

## TeX 树、字体与验证工具

- `lualatex.ini`、LaTeX、Lua 模块、BibTeX、TikZ 等来自启用的发行版。核对实际 `.fls`、日志和包级许可，包括 LPPL 版本、修改标识与重命名要求。转储或裁剪为浏览器文件系统不会消除原有义务。格式须在本机重新生成。
- [Linux 安装脚本](../tools/setup-linux.sh)优先使用已安装的 XITS。缺失时按修订 `e2c551983514dfb5e95cf5e6e5754ba9bae4a367` 同时校验常规、粗体和 `OFL.txt`。复查 SIL OFL、保留字体名与嵌入方式。本机 XITSMath-Regular 的 SHA-256 为 `3025792adb0b7072ace08bf5726d341de32f2254612ddec6dd98271a8dd29689`。
- 本机 Latin Modern 的发行说明采用 GUST Font License。`lmroman10-regular.otf` 的 SHA-256 为 `1aa18cfefa58132c52ce5de70db1fd1154201c19cd2b2cdaffba4906a33e6852`。`FandolSong-Regular.otf` 的 SHA-256 为 `a3820003227d4abe31fe28b493200d94a849ccfd078b50a019264f70353020b0`。本次字体元数据只给出了 GNU 许可链接，不能单靠该链接判定具体版本、嵌入例外与再分发条件。以上散列只标识实测文件，不约束其他发行版。
- PDF 验证在开发环境调用 Poppler 命令行工具，使用 [requirements-pdf.txt](../requirements-pdf.txt) 固定的 PyMuPDF 1.26.6 开源 AGPL 路径及 pypdf 6.21.4 的 BSD-3-Clause 路径。分发验证环境或提供服务前须另核对相应源码、许可与通知。本项目不购买商业授权，不提供在线编译服务。

## 复核步骤

先按[发布审核](release.zh-CN.md)核查源码、补丁清单和每一份材料。材料有变化时在独立 PR 中列出来源、差异、修改记录、所选许可和受影响平台，经审阅后再更新摘要。不能用自动刷新校验值代替检查。对外提供任何文件前，另列实际交付内容和每个文件的 SHA-256，清除本地路径、凭据和非公开材料。
