# JALR：预测是否命中，与真正要返回的地址是两个结果

[上一轮](perf-mega175-b1-alu-to-lsu.md)将 64 位分支比较和 JALR 加法分段。这次从那份**独立封存候选**派生，不改正在实现的四文件整机。第 0 路 ALU 既比较 FTQ 的预测，又必须交出真实的 40 位跳转目标。`BoomCore` 的 `b2_jalr_target_REG` 和 `b2_jalr_target` 两级无条件正沿寄存器接收这个目标。即使预测错了，也不能把预测值当成返回值。

## 两个独立改动

**直接验证预测。** 令 `a` 为 `rs1`，`b` 为真实展开的立即数，`p` 为预测地址。若第 i 位预测正确，则该位的进位输入为 `(a_i XOR b_i) XOR p_i`，输出为 `(a_i AND b_i) OR ((a_i XOR b_i) AND NOT p_i)`。对 bit 1–38 并行核对相邻位的进位，并要求 bit 1 的进位来自 `a_0 AND b_0`。JALR 要求预测目标 bit 0 为零，但计算进位时不能丢掉两个操作数的 bit 0。只有低位检查成立，才使用推得的第 39 位进位验证预测高位。FTQ 有效位、CFI 索引和分支选择条件均未变。

**缩短真实地址的高位判断。** 保留真正的低位和及 bit 38 的真实进位。立即数高 25 位都是同一个符号位，因此和的高段只可能是 `a[63:39]` 本身、加一或减一，按 25 位回绕。并行判断结果是全零、全一还是两者都不是，即可精确产生原目标第 39 位；不假定输入地址已经规范化。**从预测反推的进位不进入返回地址。**

反例：`rs1=0`，立即数 `−1`，预测目标 `0`。正确返回值为 `0xfffffffffe`。如果错误地用预测进位产生返回地址，可得到 `0x7ffffffffe`，但两种电路都报告预测错误。这个故障版本对任意两态输入都能通过只检查 `mispredict` 的证明，却不能通过返回地址检查。[实际 ALU 反例与证明](perf-mega175-jalr-predicate-fault.json)。

## 两级真实目标寄存器都保留的局部比较

| lane 0 的未布局 `xcup` 映射 | rs1 → 误判输出（层） | rs1 → 目标首级 D（层） | 预测地址 → 误判输出（层） | 任意输入 → 目标首级 D（层） | LUT 原语 |
|---|---:|---:|---:|---:|---:|
| 上一轮的分段设计 | 31 | 28 | 6 | 29 | 460 |
| 仅改真实目标高位判断 | 30 | 26 | 7 | 27 | 434 |
| 仅改预测比较 | 18 | 28 | 11 | 29 | 564 |
| 两项都改 | **17** | **22** | **9** | **23** | **480** |

只改比较时，误判输出看似明显变浅，但真实目标仍是 28 层。两项都改时，真实目标也变浅，代价是预测地址到误判输出多 3 层、局部多 20 个 LUT 原语。四版均检查了对齐造成的两个常零位及其余 78 个目标触发器；第二级每个 D 都直接来自第一级对应的 Q，预测地址到真实目标 D 没有路径。这里把 LUT、进位原语和 MUX 各计一层，不是 ns，也不是完整 B1/LSU 路径或整机时序。[全部路径组和指纹](perf-mega175-jalr-return-map.json)。

## 验证与结论

- 在比真实立即数更宽的空间内（高段符号和低 39 位独立任取），证明预测比较与完整加法、地址规范化及相等比较一致，真实目标也相同。递增、递减越过高位边界的模型均可满足。在实际 ALU 上，三个派生分别证明分支输出、无符号比较、PC 选择、完整 64 位和与返回目标不变。忽略预测 bit 0、漏掉 bit 0 进位、判断错高位回绕都能改变真正的误判输出。[两态 SAT 记录](perf-mega175-jalr-predicate-proof.json)。
- 在完整 ALU 和真实 ALU 子模块上驱动 4,192 拍，比较公开输出，另外用独立的 64 位求和核对返回目标、误判及两级寄存结果。96 个精确目标与 3,840 个单比特错误目标覆盖 40 个预测位；另有 256 拍核对有效位与 CFI 索引等元数据。四种符号/低位进位组合均出现。三个故障版本分别在 32、192、156 个沿前/沿后采样中给出错误预测决定。[时钟级测试](perf-mega175-jalr-return-clocked.json)。
- 在包含 2,667 位外部数据输入的四 ALU、B1 反馈和 D-cache/LSU 切面中，也接回了真实的两个返回寄存器。四份连接源已展开并通过一致性检查；[记录](perf-mega175-jalr-full-prepared.json)的映射字段为空，表示**尚无这一大边界的测量**，不能拿局部表代填。首次局部技术映射在载入不用的 RAM 支持库时因 140,000 KiB 进程上限中止；未使用其输出。对这些无存储器的 ALU 切面统一停用 BRAM 与分布式 RAM 推导后，以相同内存上限完成对照。离线复核拒绝了对调第二级两个目标位和将 FTQ 预测位接至目标 D 的受损网表。

**保留为独立备选。** 在整机物理优化期间没有再开 Vivado，未替换主线。还要看完整连接边界、实际 FTQ 路径的余量及同器件的布线结果，才值得决定是否采用；没有新的 FPGA 频率或 CoreMark 成绩。

```text
python3 -B scripts/test-mega-jalr-predicate.py FOUR_FILE_KIT SEGMENTED_KIT FRESH_PROOF YOSYS --proof-only
python3 -B scripts/test-mega-jalr-predicate-clocked.py FOUR_FILE_KIT SEGMENTED_KIT FRESH_PROOF IVL_ROOT FRESH_CLOCKED
python3 -B scripts/test-mega-jalr-return-control.py SEGMENTED_KIT FRESH_PROOF YOSYS FRESH_NEGATIVE
python3 -B scripts/map-mega-jalr-return.py SEGMENTED_KIT FRESH_PROOF FRESH_LOCAL_MAP YOSYS
python3 -B scripts/map-mega-jalr-return.py SEGMENTED_KIT FRESH_PROOF FRESH_LOCAL_MAP YOSYS --review
python3 -B scripts/test-mega-jalr-predicate.py FOUR_FILE_KIT SEGMENTED_KIT FRESH_CONNECTED YOSYS --reuse-proof FRESH_PROOF --prepare-only
# 资源足够时，另选全新目录并去掉 --prepare-only，才是完整连接映射。
```
