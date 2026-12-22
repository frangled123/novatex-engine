# 三个 LuaLaTeX 最小复现案例

[English](README.md) · [原始观察记录](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/benchmarks/general/round32/probes.json) · [试验与复算方法](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/benchmarks/general/round32/README.md)

三个案例均来自第 32 轮原创输入。原记录使用 Linux x86-64、LuaHBTeX 1.24.0、Tenkana 1.1.1、retex 2.11.0 和 TeXres 0.7.10。其他版本需单独核验。

在本目录打开终端，使用已经安装的工具。每个案例从新的临时目录开始，同一案例的连续修改保留工作目录。输入只读写案例内文件。先检查源码，保持 shell escape 关闭，检查完成后清理临时目录。复现无需编译 NovaTeX。

## 1. 只修改 Lua 读取的外部数据

[A 稿](lua-read/A/) · [B 稿](lua-read/B/) · 记录键 `lua-read`

以下命令使用 LuaLaTeX 和 Poppler 的 `pdftotext`。全程保持主文件不变，仅替换 `level.dat`。

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/lua-read/A/control.tex" .
for rev in A B A
do
  cp "$cases/lua-read/$rev/level.dat" .
  lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break
  pdftotext control.pdf -
done
cd "$cases"
```

原版应依次显示 **North → South → North**。另起空目录，将循环内的编译行替换为 `tenkana -v lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break`。本轮 Tenkana 在 B 稿执行零轮，仍显示 North。添加 `--no-snapshots` 后也观察到相同现象。保留 B 稿，执行 `tenkana --force lualatex -no-shell-escape control.tex` 后显示 South。

## 2. 核对导言和正文的实际写入次数

[A 稿](writes/A/) · [B 稿](writes/B/) · 记录键 `writes` 和 `mechanisms`

导言每次执行追加 P，正文每次执行追加 B。文件名为 `audit.events`，每次写完立即关闭。

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/writes/A/"* .
for pass in 1 2
do
  lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break
  cat audit.events
  printf '\n'
done
cd "$cases"
```

原版一轮后得到 `PB`，两轮后得到 `PBPB`。用 A 稿分别在空目录执行[各驱动命令](README.md#2-count-writes-as-well-as-pages)。retex 和开启快照的 Tenkana 均执行两轮，记录为 `PBB`，关闭快照后为 `PBPB`。TeXres 此例默认只跑一轮，得到 `PB`。请同时记录轮数和写入顺序。若要测试改稿，保留日志，只将 `note.tex` 换成 B 再换回 A。

## 3. 分开检查提前预览与最终 PDF

[A 稿](later/A/) · [B 稿](later/B/) · 记录键 `preview-dense`、`preview-default` 和 `preview-off`

第 2 页设置 Lua 变量，第 10 页才显示。依次用原版编译 A、B、A，运行 `pdftotext -f 10 -l 10 control.pdf -`，末页应依次出现 **End North. → End South. → End North.**

准备好 retex 的离线资源后，用以下命令开始监听。

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/later/A/control.tex" .
printf '%s\n' "$work" "$cases"
RETEX_CHECKPOINT_MS=1 retex --offline -no-shell-escape --message-format=json --watch control.tex
```

在另一个终端把上方打印的两个路径依次赋给 `work` 和 `cases`。等首次 `finished` 后，开始监测并另存 `control.pdf` 的不同版本。用下方命令换成 B。等下一次 `finished` 后把命令中的 B 改成 A 再执行。最后按 Ctrl+C 停止监听。

```sh
cp "$cases/later/B/control.tex" "$work/next.tex" && mv "$work/next.tex" "$work/control.tex"
```

[原始捕获方法](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/tools/decision_probes.py#L86-L182)按文件变更保留含 EOF 标记的版本，结束后逐项检查 PDF 页树。1 毫秒检查点间隔下，两次改动的提前版本都缺少第 3–10 页的页面对象。完成事件后的文件均有 10 页，末页内容正确。默认间隔和 `RETEX_CHECKPOINTS=0` 对照未捕获同类异常。若错过短暂版本，不能据此确认问题已修复。

## 复核与分享

请列出平台、版本、命令、修改内容、实际执行轮数、可见文字或写入序列，并注明观察的是提前版本还是最终文件。分享前核对接收项目的贡献规则。样例沿用仓库的 [GPL-2.0-or-later 许可](../LICENSE)。
