# 第二十四轮 B · Unicode 属性转换和 LPeg 位置捕获

依赖 [A](layout24.zh-CN.md)。在 luaotfload-unicode 和 lua-uni-parse 中，UnicodeData 的码点通过 LPeg 捕获调用 Lua 的 tonumber。前轮 P 只能省去匹配，构建属性和字体元数据时仍要进行大量转换。这一轮在 Lua 5.3 的 luaD_precall 内给原生转换增加 `NOVATEX_UNICODE=1`。保留真实 Lua 函数、调用帧、钩子、返回值调整和垃圾回收。只在首次文稿输入前、C 函数指针确实等于内置 tonumber、无调试钩子、首参为 1 至 6 位大写 ASCII 十六进制短字符串且第二参数为整数 16 时直接写入整数结果。最大值为 0xffffff。其他输入走固定原实现，包括符号、空格、小写、浮点进制、异常和同名替换。没有引入新脚本、反序列化外部缓存或跨进程保留表对象。沿用固定版本 Lua 和 LPeg 的 MIT 许可实现。

首版要求恰好两个实参，在两个实际启动进程上均为 0 次直接转换、103,969 次退回。采样显示码点转换还有额外参数。原版指定进制时只读第 1 和 2 项，多余参数仍由原返回逻辑清理。修订后，新路径单开及与 P/M 合开，每轮直接转换 98,718 次，退回 5,251 次。只证明减少 C 库调用次数。没有对单个函数做计时推断。

LPeg 的 lp_poscapture 构造空的 Cposition 时显式将 key 置零，早于 correctkeys 和 codecapture。pushcapture 的这个分支只由当前位置与主题起点计算返回值。保持 nv_same_program 和旧的四份数据不变。独立合成行配合 Cp 与 Carg，在 auxemptycap 人为预填 0 和 0xbebe。未修版保留 bebe，修订后均为 0000。位置 29 和额外实参 77 保持，任一捕获键变一位均拒绝。该确定性修复也适用于新候选的关闭模式。

[审计记录](../benchmarks/general/unicode24.json) 由 `tools/verify_unicode24.py` 生成，使用 A 的参数约定。普通和 ASan 单独编译 LPeg、ldo 和 lbaselib 探针，其他依赖沿用固定库。完整引擎用 Latin Modern、数学、特性、组合和预组合字符、回调对照四种开关，完整 PDF 和语义证据一致。未对整个引擎启用 ASan，未验证可变字体的全部轴组合。
