# 把分支执行连到加载回放：组合逻辑究竟搬到了哪一侧？

四文件设计的布局后物理优化继续处理分支 `valid`、误判和标签网络，旧整机的慢路径曾从这类寄存器经过 D-cache 到 LSU。**被工具处理过的网不等于本版的最差路径**。这次不改运行中的设计，取它封存的实际 `BoomCore`、四个执行槽、两路 D-cache 和八项 MSHR 的命令分类逻辑，比较能保持周期语义的改法。与只观察[两张 B1 掩码](perf-mega175-branch-mask.md)不同，这里既往前追到产生分支结果的运算，又往后追到真正的加载失败输出。

## 先确认实际数据流

- 四路 ALU 的 `valid`、`mispredict` 和 5 位分支标签在同一个 B1 上升沿采样，保留供 B2 使用的 28 个原始位。通过真实 tile 端口核对 B1 的 20 位误判掩码从核心送给 LSU、再传回 D-cache；它不是 20 位 resolve 掩码。下游接入已经核验的四文件版 MSHR 分类、D-cache 两路响应有效位和 LSU 推测 miss 方程。
- 若把 ALU 的判断结果当成输入，原版寄存器 Q 到 LSU miss 为 23 层，提前独热解码后为 22 层，沿前合并误判掩码后为 20 层。但**这不是完整的寄存器边界**。[下游连接与 SAT 结果](perf-mega175-b1-cache-connected.json)包括任意两态输入下共同采样一沿后 71 位一致的证明。将接线换成 resolve、轮转掩码位、漏掉 flush 或使用下一拍的 flush，均有使 LSU miss 不同的反例；四个执行槽的误判位各自都存在影响 LSU miss 的输入情形。
- 再把真正的四个执行单元的分支比较、FU 选择和 lane 0 的 JALR 目标判断连回来。实际 B1 掩码也反馈到各 ALU 的分支有效判断。此时用两种检查：如果本拍逻辑读出相同，则任意一沿之后仍相同；从两份任意的初态出发，先共同采样一次 flush，再采样一沿，结果也相同。两种检查均覆盖双掩码、二进制读出和三个下游输出。错用 resolve 作执行侧反馈、漏掉 JALR 的预测目标无效条件分别出现反例。[带执行反馈的结果](perf-mega175-b1-exec-feedback.json)。其它寄存器读/旁路、FTQ 返回值、cache/LSU 状态仍是切面输入，不代表任意这些组合在 CPU 实际执行中都可达。

## 新改法：先分段运算，再移动误判掩码

比较器分别比较两个 64 位操作数的八个字节，以最高不相等的字节决定无符号小于；有符号判断、分支类别和原有的二进制输出保持。只有支持 JALR 的第 0 路额外把原 64 位加法拆成八段，独立形成各段的产生/传播和，再并入低段进位；**没有截掉高位**，仍使用原先的目标规范地址检查和 bit 0 对齐。ALU 的两态证明包含原分支输出、比较结果、`pc_sel`，以及第 0 路的完整 64 位加法和 40 位 JALR 目标。错删最高字节比较或 bit 31→32 进位都会导致真正的误判决定不同。[算术证明和完整连接映射](perf-mega175-b1-segmented-arithmetic.json)。

| 同一 2,667 位外部数据输入边界，未布局组合原语层数 | lane 0 的 rs1 / rs2 → D | 其余三路操作数 → D | Q → D 反馈 | Q → 两路 D-cache 响应 | Q → LSU miss |
|---|---:|---:|---:|---:|---:|
| 原版 | 71 / 69 | 69 | 8 | 14 / 14 | 25 |
| 原有的标签提前独热解码 | 70 / 69 | 69 | 7 | 12 / 13 | 25 |
| 仅沿前合并四路误判掩码 | 74 / 72 | 73 | 9 | 8 / 9 | 20 |
| 仅分段比较 | 71 / 16 | 16 | 8 | 12 / 13 | 24 |
| 分段比较 + JALR 分段加法，原 B1 | 31 / 16 | 17 | 9 | 11 / 13 | 23 |
| **分段算术 + 沿前合并** | **35 / 19** | **18** | **9** | **9 / 9** | **18** |
| 分段算术 + 两组分别采样、沿后合并 | 33 / 17 | 19 | 9 | 9 / 10 | 22 |
| 分段算术 + JALR 槽单独保留迟到的误判决定 | 32 / 16 | 18 | 9 | 8 / 8 | 19 |

每列对其输入/终点集合分别取最长路径。层数按锁定的 Yosys/ABC `xcup` 映射统计，**把 LUT、专用进位原语和 MUX 各计一层，并非相同的传播延时**。例如原版完整切面含 319 个 `MUXCY` 和 63 个 `XORCY`，粗体候选为 361 和 118 个；不能根据 `71→35` 推断延时减半。粗体候选比原版多 20 个触发器，不是给整机加一级流水。它的 Q→D 反馈为 9 层而非 8 层，FTQ 输入到 D 也从 6 层变为 9 层；其它 cache/LSU 输入到 miss 仍有 24 层。缩短目标段并没有消除所有慢路径。

## 功能检查与取舍

- 三种完整生产 `ALUUnit` 都使用真实 `ALU` 子模块；每种驱动 2,048 个时钟周期，在沿前后各比较一次完整公开输出，对改变的判断还显式检查已知值和独立算术参考。覆盖全部 16 种分支编码、64 个单比特操作数差异，第 0 路覆盖七处字节边界的进位/不进位和 512 个命中、512 个不命中的定向采样。故意漏掉中间进位的版本在 320 个采样点误判结果不同。[完整 ALU 模块测试](perf-mega175-b1-segmented-clocked.json)。
- 在完整 `BoomCore` 父模块上另做时钟级检查，19 种子模块/23 个实例使用真实接口桩，只驱动四路分支结果与 flush，**不驱动被测寄存器或其输出**。原版及四种变换各有 1,536 个时钟沿、3,071 次已知值检查，覆盖各 lane 的全部 32 个标签、重复标签和取消。错误的实时 flush 旁路在第 129 个刺激周期被拒。原版生成器的随机初始化循环在当前 Icarus 版本不能展开，因此不将它报告为随机初始化仿真通过：时钟试验使用 `SYNTHESIS`，在 Verilator 中另核对两种宏的完整父接口和相同的 9 条原有位宽告警，并从真实初始化赋值证明任意共同的 28 位原始初值产生相同掩码；错置初始 flush 有反例。这也不是 FPGA 上电 INIT 的证明。[父模块与初始化核对](perf-mega175-b1-parent-clocked.json)。

**决定：把“分段算术 + 沿前合并”保留为独立的同周期候选，不替换主构建。** [封存清单](perf-mega175-segmented-branch-kit.json)相对正在实现的四文件设计只再改 `BoomCore.sv` 和三种 ALU 父模块，共四份 RTL。549 份 HDL 的顺序、589 个封存成员、CPU 组织、时钟、MIG、约束、ROM 和测试 ELF 都没有变化。已验证的是上面列出的逻辑与模块，不把切面证明当成新候选的整核回归，更不当作 175 MHz 达频或 CoreMark/s。需要先在相同整核快照上核对退休 PC、轮界周期和 UART；是否额外做物理实现要看真实布线路径和可用资源。

```text
python3 -B scripts/test-mega-b1-to-lsu.py KIT NEW_B1 YOSYS
python3 -B scripts/test-mega-b1-alu-window.py KIT NEW_B1 NEW_EXEC YOSYS
python3 -B scripts/test-mega-b1-alu-segments.py KIT NEW_B1 NEW_EXEC NEW_ARITH YOSYS
python3 -B scripts/test-mega-alu-segments-clocked.py KIT NEW_ARITH IVL_ROOT NEW_ALU_TEST
python3 -B scripts/test-mega-b1-clocked-parent.py KIT NEW_B1 IVL_ROOT VERILATOR_BIN YOSYS NEW_PARENT_TEST
python -B scripts/prepare-mega-segmented-branch.py KIT FRESH_FOLLOWON
python3 -B scripts/test-mega-timing-pair-replay.py run PRIVATE_FOLLOWON VERIFIED_FOUR_FILE_SHORT GUEST ELF VERILATOR FRESH_SIBLING --segmented-b1
```

后续把真正返回给 B2 的两级目标寄存器也纳入观察，分别测量预测是否正确与恢复应跳到哪里，见[JALR 预测比较与真实目标的对照](perf-mega175-jalr-return.md)。
