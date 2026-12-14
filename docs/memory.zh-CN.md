# 内存核验

在 [Linux 会话](session.zh-CN.md) 与 [浏览器](qualification.zh-CN.md) 的本地准备完成后用全新输出目录运行。默认关闭 320 MiB 试验。CI 启用该档和三次会话编辑。192 MiB 混排压力仅限手动。

```sh
python3 tools/check_memory.py --twins out/twins --session out/session --edits 12 --output out/memory
python3 tools/build_wasm.py --archive out/texlive-source.tar.gz --output out/wasm-budget --compact
python3 tools/check_wasm.py --wasm out/wasm-budget --chromium google-chrome --firefox firefox --compact --floor --output out/budget
```

- `memory.json` 的 `process_peaks_kib` 来自编译进程，分别列出首编、保留辅助文件、干净进程和每次重放的峰值。父引擎与管理器的高水位另存。`idle` 在会话准备后及每次编辑结束后读取管理器和仍存活后代的常驻集，同一时点的总和可能重复计算共享页。采样不完整就不计算首尾差。这里检验固定长度序列，不能证明长期没有内存泄漏。
- `browser.json` 中 `process_rss` 只跟踪本次启动的浏览器及当时可见后代。Linux 约每 200 毫秒读取一次 procfs。若内核未提供 `children`，改用 `ps` 的两列数字获取父子关系，对后代再核实父进程，报告不记录进程号。短命进程可能未被观测。共享映射会重复计入，多进程 RSS 之和既不能代表独占物理内存，也不能精确分摊到 JS、字形缓存或某次操作。不可采样时保留空值，不用 Worker 上限替代。
- 原 64 MiB INITEX 仍测试完整内存复制、拒绝复制后重编与缓存修复。192 MiB 文章仍制格式、首次排版和编辑。`--compact` 为混排从同一批对象另行链接 320 MiB 的固定线性内存，`--floor` 另试 192 MiB。禁止增长，记录整块复制量、清单传输量、格式大小及分步时间。整块复制量不含 MEMFS 写入、PDF 传输和浏览器内部复制。
- 只有明确的 Emscripten 内存不足才能将较小档记为 `oom`。随后同浏览器在新环境重新从头运行 512 MiB 的资源、格式、首次、编辑、运行中取消、损坏缓存及恢复检查。原生和浏览器 PDF 按页比较，重复修订另比字节。全部通过才标记 `recovered`。超时、异常、资源或 PDF 差异仍使实验失败。没有恢复已耗尽内存的引擎实例。
