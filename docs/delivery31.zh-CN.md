# 第三十一轮 · V3 宏执行

基线为 #108 合入后的 bfbb5b95e6f3973eeb80a6f5d330f1462359f626，树 52818b4a416244dc45679d7e4b5cc8dbfde887f5。按 [upstream.json](../upstream.json) 固定 LuaHBTeX 1.24.0 的源码、已有 GCC O2 对照与生成资源。仅在私有 Linux x86-64 构建中试验。默认关闭，原命令和预览的选择不变。每层在对应提交上复现，后续构建输入变更会使前一层的就地复核失败。

## 31A · 令牌存储与参数寿命

[上一轮](delivery30.zh-CN.md)的参数复制和遍历仍有明显成本。这里首先把创建、发布、回收交给同一个[编号存储区](../engine/v3store.h)。格式中的宏、扫描器、Lua 和新参数均直接使用原有八字节单元，原始编号可以立即对外可见。空闲链优先，其次按序使用连续空白区。保留原有链接、引用计数和可观察的复用次序，因此碎片仍会存在。参数栈每槽增加尾编号和长度共八字节，剥掉外层括号后再发布。弹栈时一次接回整段。审计版调用已有 Rust 校验器，按原链检查长度、尾编号和终止符。

存储耗尽时按原版增长逻辑容量并仅清零新增部分，物理预留额外一半，最多 1,048,576 个单元。大申请失败就尝试精确分配，仍失败则走原版报错。跨扩容只保存编号。栈表申请失败、非法选择、已有 K、F、流式或检查点执行者、初始化模式会明确报告回退。跟踪、Lua 重入和中断时原匹配器继续可用。清除 NOVATEX_V3 或设为 0 可关闭本轮逻辑。要撤去重链接和代码布局变化，直接换回上轮对照。

[审计记录](../benchmarks/general/round31/store.json)中，候选 f9609f961dc2，去除改动后与原版 a42d5f5f1aa5 逐字节相同，依赖账本 f11dfb3b840a。12 次输入共 24 轮，同目录原版逐次对照 PDF 字节、像素与语义、轮数、辅助文件、读写顺序和 Lua 标记。共发布及回收 9,222,740 段、118,410,361 词。含去掉的括号在内，125,402,082 次复用和 3,565,543 次新分配，仅 27,992,274 次紧邻前一编号。长参数含 342,000 个字符，首轮三次逻辑扩容只需一次物理预留。四次 Lua 取号、跨工程回放一致。早期样例因循环输出未分段出现溢出版面，已分段并从头复验。

中文、数学、TikZ、引用、字形回调、对齐、参数跨帧、重定义、分组恢复、Lua 重入和宏跟踪均在样本内。四种故障的第 3 行位置和上下文一致，真实 SIGINT 在第 4 行终止。跨工程回放使用独立进程。分配失败在独立 C 控制中注入，ASan 和 UBSan 也只覆盖该控制。没有证明任意 Lua 扩展或持久进程安全。审计开销和内存峰值不用于推算加速。

## 复现

沿用[上轮环境](delivery30.zh-CN.md)的 lab、sources 数组与已核验的原版。每次选新目录。

```bash
r=out/recheck31
mkdir -p "$r"
python3 tools/build_vthree.py "${lab[@]}" --audit --output "$r/a"
python3 tools/verify_vthree.py "${lab[@]}" --checkpoint "$r/a" --level store --output "$r/check-a"
gcc -std=c11 -Wall -Wextra -Werror -O2 -fsanitize=address,undefined -no-pie \
    -Iengine tests/vthree_control.c -o "$r/control"
UBSAN_OPTIONS=halt_on_error=1 "$r/control"
python3 -m unittest discover -s tests -p 'test_vthree*.py' -v
```
