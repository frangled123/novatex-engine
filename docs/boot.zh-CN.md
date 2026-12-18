# 第二十三轮 C · 重用启动匹配和编译结果

本阶段用[前一轮独立剖析](arena-startup.zh-CN.md)选取四次 Unicode 匹配及模块编译。只在固定、受审的 Linux x86-64 实验中运行。原版和旧版引擎不加载这些数据。新引擎默认关闭，`NOVATEX_BOOT=P` 只开匹配，`M` 只开模块，`1` 联开，`0` 关闭。未知选项记录回退原因。

## 数据的来源和期限

- [独立构建](../tools/build_boot.py)从原版 LuaHBTeX 1.24.0 的同一 O2 构建取得静态库。固定格式、三棵索引树、引擎、Lua 5.3.6、LPeg 1.0.1 和脚本身份。Lua 和 LPeg 采用 MIT 许可。沿用 TeX Live 的 luaotfload 3.29（GPL v2）及其字体加载代码。上游许可见[已有审查](checkpoints.zh-CN.md#采用的边界)。公开仓库只含改动、摘要、原有发行包复现方法和计量，不分发模块、字节码、字体或 Unicode 数据。
- 两次独立空白启动得到同一匹配记录 `f6272b53…734cc`。临时记录器排除匹配中调用 Lua、扩展回溯栈、非零起点和只消费前缀的情况。仅接受固定记录的完整 SHA-256，另查偏移、尺寸、捕获栈和 ABI。编译器对 8 份核过散列的源文件只做文本编译，禁止二进制输入，不运行模块。链接进只读段的 11,638,930 字节在普通和审计构建中逐字节相同。
- [P](../engine/boot_pattern.h) 仍编译当次 LPeg 模式，比较实际指令、位图、跳转、捕获键和整个主题。只略过已证明为纯操作的匹配阶段。复原本次字符串内的相对位置，使用原捕获数组扩容序列，原版 `getcaptures` 继续执行当次函数、折叠和表构造。四次共 489,056 条记录。主题或程序改变回原解释器。
- [M](../engine/boot_module.h) 保持搜索器、路径、打开及记录次序，在原文件描述符上核对每个字节。成功时用当前路径重建源码名和长度，以同一引擎重建带行号、局部变量和上值名的原型。模块正文照常执行。未匹配、流式输入、模式不适用或读入失败时保留原文件读指针，走原编译器。实际命中 7 份、1,334,394 字节，另一个备选字体加载器未计入。该路径从不执行外部提供的编译缓存。
- 普通文档首次物理取词前关闭两个入口。实际字体、字形、特性、读写、回调与查找仍用各进程自己的 luaotfload，未复用可变表或跨文档 Lua 状态。恢复只核对日志前缀。私有实验未覆盖异构 ABI、发行版自动升级和任意读写者。更换固定数据需重新审查、生成和编译，不能对未知输入直接沿用这批表。

## 字体缓存分歧

[诊断器](../tools/font_order.py)重放上一版的 6 个原版与 2 个全关真空启动。全部 8 份 PDF 字节相同。仅 `xitsmath-regular`、`xitsmath-bold` 的文本表及其编译形式变化。打包器遍历数学字距表时的编号可交换，本批常规体的第 9、10 号和粗体的第 25、26 号互换，直接及间接的角标字距引用相应变化。两种分配都在原版出现。

逐份用固定 Lua 编译器从文本重建剥离调试信息的编译结果，四份都与对应的 .luc 完全相同。另用[受限数据读取器](../tools/unpack_tables.lua)解析纯表字面量，调用原版 `fonts.handlers.otf.readers.unpack`，按排序键编码整个可达对象图，包括值类型与共享引用。没有执行缓存文件。

| 字体 | 打包表 | 字形 | 字距引用 | 解包可达表 | 两种编码的解包摘要前 12 位 |
|---|---:|---:|---:|---:|---|
| 常规 | 641 | 4,559 | 53 | 10,198 | e8fa0974e828 |
| 粗体 | 634 | 2,591 | 48 | 5,880 | 9fd40b2cd4f6 |

两轮分别有 1,284 和 171 项外部读取。包含内容身份的顺序和收据有两个值。本次未发现字形、字距或可见成品差别。继续保留原始不一致、每个版本的顺序摘要及历史拒绝记录，不放宽计时准入。该结论只适用于这里验证过的图及该文稿。

## 正确性和费用

8 份模块均按短路径或超过 255 字节的路径检查调试原型、等时同长替换后的语法错误、恢复后的完整编译结果。Unicode 数据仅改一个名字字节，四次均失效并按原逻辑运行，恢复后四次均重新命中。字体特性与回调样例先用原版填充新增特性，再验证同缓存下默认、零、无效、P、M、联合开关，保留填充记录。bulletin、tide、caption、newsletter 共 23 份修订另按[三路协议](witness.zh-CN.md)验证。

[同机记录](../benchmarks/general/boot.json)包括无探针构建、每次请求的墙钟、全部进程时长、峰值 RSS、写序和同历史收据。普通版一次性派生表和编译模块分别用 3.903、0.492 秒。派生包含构建临时记录器并用固定原版启动空文稿。它们是额外构建成本。运行期无另行生成服务，输入校验、装载、执行、重跑、退出和发布均在墙钟内。更换发行包后若重新制作本版本需再付这笔成本。若将本次一次性 4.395 秒全部计入首次请求，只会更慢。

下表是 110 次交付，串行、正反配对。先在每个工程内取两次时长均值，计算原版除以候选，再对工程等权。本表没有启用 K、Z 或恢复。暖组为 caption、tide、long、newsletter、bulletin。重复启动保留辅助文件，仍是新进程。真空字体缓存为 caption，每次独立创建。时间变化按候选减对照，单位为毫秒。

| 条件 | 模式 | 平均倍率 | 中位倍率 | 相对原版 | 相对全关 | 比原版慢 |
|---|---|---:|---:|---:|---:|---:|
| 暖首编 | P | 1.112 | 1.095 | −275.7 | −289.3 | 0/5 |
| 暖首编 | M | 1.048 | 1.045 | −117.2 | −130.9 | 0/5 |
| 暖首编 | L（P 和 M） | 1.074 | 1.048 | −119.7 | −133.3 | 2/5 |
| 重复启动 | P | 1.014 | 0.990 | −27.1 | −25.2 | 3/5 |
| 重复启动 | M | 1.039 | 1.081 | −69.4 | −67.6 | 2/5 |
| 重复启动 | L | 1.016 | 0.997 | −14.7 | −12.8 | 3/5 |
| 真冷 | P | 1.017 | 1.017 | −62.1 | +76.5 | 0/1 |
| 真冷 | M | 1.076 | 1.076 | −260.2 | −121.6 | 0/1 |
| 真冷 | L | 0.997 | 0.997 | +12.5 | +151.2 | 1/1 |

小样本波动很大。两个模块的收益不能相加。全关暖首编平均倍率 0.953、中位 1.002。没有据此认定关闭成本达标。无恢复目标 1.20 倍也未达到。保留两个可单独关闭的开关和全量负例，在后续完整会话中固定联合方式，避免只选择表中表现最好的一路。

## 复做

沿用[前轮参数数组](arena.zh-CN.md#复核方法)。`$previous` 为第二十二轮普通 O2 构建。应先从同一固定源码构建两版，审计不参与计时。

```bash
python3 tools/build_boot.py "${lab[@]}" --audit --output out/boot-audit
python3 tools/build_boot.py "${lab[@]}" --output out/boot
python3 tools/verify_boot.py "${lab[@]}" "${papers[@]}" --checkpoint out/boot-audit --modes --output out/options
python3 tools/verify_boot.py "${lab[@]}" "${papers[@]}" --checkpoint out/boot-audit \
  --only bulletin --only tide --only caption --only newsletter --output out/combined
python3 tools/verify_prototypes.py "${lab[@]}" --checkpoint out/boot-audit --output out/prototypes
sources=(--ams "$ams" --manuals "$manuals" --guides "$guides")
python3 tools/font_order.py "${lab[@]}" "${sources[@]}" --checkpoint "$previous" --output out/order
python3 tools/boot_cost.py "${lab[@]}" "${sources[@]}" --checkpoint out/boot --output out/cost
python3 tools/boot_results.py --check out/combined --modes out/options --cost out/cost \
  --prototypes out/prototypes --fonts out/order --output out/boot.json
python3 tools/boot_results.py --read benchmarks/general/boot.json
```

同一批冷启动可能碰巧只出现一个排列，届时只能报告实见样本。不得为了取得两个排列改动输入。
