# 同配置发行性能基准

保留[原生双构建](native-build.md)的默认 `-O0` 作为正确性参照。[发布审核](release.zh-CN.md)仍拒绝非标准配方。实验限 Linux GCC，同一台机器、同一份已核对的归档、同一套编译器和链接器、同一配置。每档独立编译原版 LuaHBTeX 与另名候选。两份都无补丁，程序散列应当相同。另测会话时，第三份程序只加会话补丁，沿用这一档的编译和链接选项。默认命令和开关不变。

在启用 TeX 的环境中按[开发指南](development.md)准备依赖和归档。每轮使用全新路径，保留 `build.json`、各自的 `build.log`、格式和测量报告。

```sh
for opt in O0 O2 O3 O3-lto
do
  python3 tools/build_twins.py --jobs 4 --archive out/texlive-source.tar.gz \
    --optimization "$opt" --output "out/twins-$opt" || break
  python3 tools/bench_optimized.py --twins "out/twins-$opt" --output "out/test-$opt" || break
done
```

`O3-lto` 使用 `-O3 -flto=2`。若编译器、归档工具或链接器不支持，记录具体失败并单列该档，禁止降档冒充成功。每份报告保存实际编译和最终链接命令、排序后的命令摘要及各份原始日志的 SHA-256。仅把各自的对象根与构建根换成占位符。拒绝额外优化标志、编译器改变、配置不一致、缺少链接或不同的命令清单。

## 采样单位和边界

- 每次 `--runs` 计一组独立配对。双方使用独立的可写缓存，在全新项目目录首次编译双文件种子。另开项目目录，复用各自预热后的 TeX 缓存再编种子。两次均保留已生成格式和系统层缓存，无清空操作系统页缓存的特权操作。
- 双方从第二个项目连续进行无修改、首段、中段、末段、导言区和外部文件编辑。每步再用原版在空目录重编同一修订。交替测量顺序，保存每次输入、轮次、进程、内存、引用及 PDF 比较结果。单独列出编辑成本和含两次种子的总成本。引擎墙钟时间包括收敛重跑，不含 PDF 阅读器、编译源码或生成格式的时间。
- `--session` 另跑中文数学和 TikZ 四文件工程，每组计入首次编译、会话准备、正文和外部文件变化、撤销、连续读数编辑以及前导依赖失效后的完整回退。保存完整分项报告和摘要。比较基准为同档保留辅助文件重编，另用空目录逐修订核验成品。工作进程的内存按既有[会话说明](session.zh-CN.md)解释，不能把单进程峰值解释成整个进程树。
- 每个样本都检查正确性。P50 使用中位数，至少 20 组才给最近秩 P95。公开性能主张至少 30 组独立配对，按组计算差值中位数并以固定种子重采样 10000 次给出 95% 区间。保留跨零、变慢和回退的结果。测量期间避免其他构建，记录硬件、负载与工具版本。共享 CI 运行一组 `-O0` 正确性检查，不作性能判断。

```sh
python3 tools/build_session.py --jobs 4 --archive out/texlive-source.tar.gz \
  --twins out/twins-O2 --output out/session-O2
python3 tools/bench_optimized.py --twins out/twins-O2 --session out/session-O2 \
  --runs 30 --edits 6 --output out/series-O2
```

编译或核验失败时保留原始日志，停止使用该实验产物，回到未打补丁的正确性参照。公开记录必须同时写明版本、优化等级、实际工作负载和回退次数。
