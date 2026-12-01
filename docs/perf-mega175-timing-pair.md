# 四路 BOOM 175 MHz：把两条慢路径的修改放入同一整机

这次测的是一个完整设计，而不是把两个局部延时相加。从[恢复版](perf-mega175-routed-recovery.md)派生独立的物理输入，继续用 VCU118 的单 hart、四路 BOOM、128 项 ROB 和 5.714 ns CPU 时钟。**当前没有这份改版的布线余量或实板分数。**

| 改动 | 在同一候选中实际替换的模块 | 取舍 |
|---|---|---|
| 取指 | `BoomFrontend` 和 `ICache`：提前比较历史，为两个候选 PC 分别形成两个 bank 行号，再选最终行号 | [未布局等价电路](perf-mega175-f3-history.md)里，预测方向到两个行号从 39/30 层变为 18/18 层。与只改历史相比，PC 增加两层；这不是 RAM 的实际延时。 |
| 加载回放 | `BoomMSHRFile` 和 `BoomMSHR`：在各 MSHR 内预判命令能否接收，把结果送给原仲裁逻辑 | [局部布线路径](perf-mega175-mshr-ready.md)中，最差到 LSU miss 减少 0.573 ns，但分支掩码到 miss 只减少 0.127 ns；另一路 RPQ 变慢 0.476 ns。没有把 miss 推迟一拍或关闭推测唤醒。 |

[589 个成员的封存记录](perf-mega175-timing-pair.json)限定只改这四个 RTL 文件。CPU 宽度、时钟、复位、引脚、DDR、编译器及基准均未改；没有新增假路径、多周期约束或禁用检查。对照作业使用自己的不可变输入继续运行。

**连线与工程复核。** 两份完整 `ChipTop` 分别经 Verilator 展开，读取同序 549 个 HDL 文件。各有 542 个模块定义和 1,364 个实例节点；检查了两个取指行号、晚选择信号、两个 bank 的 16 个数据 RAM 行地址、8 个 MSHR 及两条请求通道。刻意把 F3 行号接到回退行号，检查器拒绝。两版的 146 条 timescale 和 68 条位宽扩展告警逐项一致，没有当作无告警。[展开结果](perf-mega175-timing-chiptop.json)。这不等于整芯片时序或功能等价证明。

Vivado 2024.2 创建了真实 FPGA 顶层工程，包含 549 份 HDL 和两个顶层 IP。PLL、MIG 及 191 份选定生成输入的名称和内容指纹与恢复版一致，三份板级约束的加载顺序、用途也已核实。[原生工程记录](perf-mega175-timing-project.json)。`close_project` 后重开 `.xpr`，虽然综合文件集合相同，但 MIG 内部的实际编译顺序发生变化；该捷径已被拒绝。另起全新项目连续执行同一配方，在进入 `synth_design` 之前复核，**676 项实际综合输入顺序相同**。正式作业也从新的目录连续执行，不把预检的停止点当作综合完成。

**运行与验收。** 物理工作进程先等待对照 Vivado 的真实进程句柄结束，再要求至少 12 GiB 可用物理内存和 18 GiB 提交余量，并复核输入签名。这里只排一次，不杀对照作业，也不循环重试失败实现。在布局后、布局后物理优化后分别保留 DCP；初次布线和最终物理优化的报告分开。即使时序数字均为正，驱动也不生成或下载 bitstream。必须用同一最终 DCP 核查布通网络、setup/hold/pulse width、约束覆盖、CDC、DRC，不能用旧版或局部数字签核。

## 复现

`BASE` 为恢复版，`BACKEND` 为先前[已封存的后端候选](perf-mega175-mshr-candidate.json)，`PAIR`、`INIT`、`CHECK_FRESH`、`RUN`、`LOGS` 分别是不同的新目录。原始工程/厂商产物不公开。

```text
python -B scripts/prepare-mega-timing-pair.py BASE BACKEND PAIR
python3 -B scripts/check-mega-timing-chiptop.py BASE PAIR VERILATOR_BIN FRESH_XML
vivado -mode batch -source scripts/implement-mega-timing-pair.tcl -tclargs init PAIR INIT
vivado -mode batch -source scripts/implement-mega-timing-pair.tcl -tclargs verify-fresh PAIR CHECK_FRESH INIT
python -B scripts/review-mega-timing-project.py BASE BACKEND PAIR INIT
pwsh -File scripts/run-mega-timing-pair.ps1 -Base BASE -Backend BACKEND -Candidate PAIR -Prepared INIT -Run RUN -DriverDir LOGS -Vivado VIVADO_BAT -ReferencePid LIVE_REFERENCE_PID
```

单独的功能回归使用新候选的完整 `ChipTop`、确定的严格 ELF 和相同用户态快照，以原恢复版的逐条退休 PC、UART 输出、事件与每轮周期作对照。它不复用旧的候选模型，不产生 CoreMark/s：

```text
python3 -B scripts/test-mega-timing-pair-replay.py run PRIVATE_PAIR VERIFIED_RECOVERY_RUN GUEST ELF VERILATOR FRESH_SIBLING
python3 -B scripts/test-mega-timing-pair-replay.py review PRIVATE_PAIR VERIFIED_RECOVERY_RUN GUEST ELF VERILATOR FRESH_SIBLING
```

本机实际运行记录（北京时间 2026-11-30）：独立新工程的综合顺序比较已通过；同一已保存工程重开的顺序检查则按预期拒绝。正式候选工作进程已进入等待对照作业的阶段，**未据此记作新综合已经执行**。同时已从该候选的封存输入开始单线程重建整核功能模型。检查点保存点和阻止出 bit 的逻辑还可用独立 Tcl 解释器运行 `scripts/test-mega-timing-flow.tcl` 测试；这个测试不调用布局器，也不是物理验收。

后续：整核两组四轮回归已完成；恢复版布局检查点显示新的重命名忙表路径，四文件改版已进入实际综合。见[布局样本、独立忙表改版与本轮截止策略](perf-mega175-deferred-busy.md)。

## 四文件整机实际综合完成

2026-11-30，Vivado 2024.2 的 `synth_design` 和 `opt_design -directive Explore` 均正常完成，写出了新的整机 `post_synth`、`post_opt` 检查点，随后进入全局布局。审查读取两份 DCP 的完整 ZIP、顶层、器件、工具 build 和原生任务历史；还核对了实际 `full` 调用、生成工程、549 项有序 HDL、767 条模块展开完成记录以及 15 个有序 XDC 解析作用域。与恢复版对应，实际触及的文件中正好四份 RTL 变化、其余 645 份内容一致。

综合表 LUT1–LUT6 原语总数 **454,871 → 452,334（−2,537）**，FDRE **+198**、MUXF7 **+544**、MUXF8 **+129**；RAMB18E2 和 RAMB36E2 仍分别为 17、210 个。[同次综合的资源表和两个检查点指纹](perf-mega175-timing-synthesis.json)。这是综合 primitive 数，不是布局后 CLB 利用率，不等于达频。MIG 复位例外确已写入此综合网表，也不等于 CDC 已签核。当前不能用上一次恢复版布局余量替代四文件设计的时序。

```text
python -B scripts/review-mega-pair-synthesis.py BASE_KIT BASE_RUN BASE_LOG TIMING_PAIR_KIT ACTUAL_RUN ACTUAL_LOG APPROVED_INIT VIVADO_INSTALL
```

## 175 MHz 整机第一次同阶段布局对照

四文件设计完成 `place_design -directive Explore`，已保存进入显式 `phys_opt_design` **之前**的完整 DCP。以下 WNS/TNS 只取两个 `Fully Placed` 检查点各自内嵌的 QoR 记录，**不是布线后时序**。对照版从已验证的 `post_opt` 重开；四文件版在一个新工程中连续执行。器件、时钟、两线程及指令相同，每个设计只有一次完整的布局样本。不能把差值归因于某个单独 RTL 文件。

| 布局检查点内的估计 | 恢复版对照 | 正在实现的四文件设计 | 四文件减对照 |
|---|---:|---:|---:|
| 最差建立余量 WNS | −8.387 ns | **−6.827 ns** | +1.560 ns |
| 总负建立余量 TNS | −637,985.875 ns | **−503,276.344 ns** | +134,709.531 ns |

布局器在第 4.1.1.3 阶段另打印了 −6.832 ns，之后还有复制和最终清理；不能用这个较早的数替代 DCP 内的 −6.827 ns，也不要求两者相等。对照版以前从 DCP 重开计算得到的 TNS 也不是本表的数据源。两个内嵌摘要均未给出保持余量；空白不是保持通过。新 checkpoint SHA-256 为 `1b14768b5c293550bb80a18e9bf74f78bb1cffe6d15228edb6d40ec9dde69031`。[阶段、运行日志前缀、两个网表指纹和逐 SLR 数据](perf-mega175-timing-placement.json)。

**拥塞位置发生了变化。** 全器件向北的全局拥塞区域尺寸仍为 32×32；逐 SLR 看，对照版 SLR0 为 32×32，四文件版则是 SLR1 为 32×32。向东的长线拥塞区域从 4×4 变成 16×16，而向南从 32×32 降至 1×1。这些是布局器给出的区域尺寸，不是线路数或占用率；不能说所有方向都改善。

**同时观察到的存储器变化属于 D-cache，而非 I-cache。** 在布局器的全局布局物理优化表中，原版 `BRAM Register` 一行是 0；四文件版对 16 个 D-cache RAM 实例各执行了 64 个寄存器的 `pushed out` 操作，共 1,024 个。逐个按实例层次核对 `BoomDuplicatedDataArray`：均为第二个读口（编号 1），覆盖 8 个 way；每个 way 使用两个 64 位半字组成 128 位，共用写入数据。它描述工具将寄存器推出 BRAM 的物理变换，不是增加缓存容量或 CPU 流水级，也没有证据把 1.560 ns 全归功于它。

**当前决定：让同一构建继续物理优化和布线，不上板，不为样本中的拥塞区域加硬约束。** 残余建立缺口仍有 6.827 ns；仅凭这份 QoR 表无法识别改版的最差起终点。待同一设计产生已布线的 CPU 路径和覆盖/CDC/DRC 报告，再决定应改互连、前端或回放逻辑。四文件设计在目标轮数末尾的[独立功能窗口](perf-strict-target-tail.md)已通过，也不替代物理签核。

```text
python -B scripts/review-mega-pair-placement.py REF_PLACED_DCP REF_LOG FOUR_FILE_PLACED_DCP FOUR_FILE_LOG FOUR_FILE_KIT
python -B scripts/test-mega-pair-placement-review.py REF_PLACED_DCP REF_LOG FOUR_FILE_PLACED_DCP FOUR_FILE_LOG FOUR_FILE_KIT
```

布局后第一次显式物理优化的前七个阶段及其 WNS/TNS 取舍、资源故障时的只读检查与限时恢复条件，见[阶段边界与诊断恢复](perf-mega175-route-contingency.md)。

另一项保持周期语义的独立候选把分支执行的 64 位比较与 JALR 运算分段，并把误判掩码的合并移到已有采样沿。已验证执行反馈、缓存取消逻辑及完整 ALU/父模块边界，尚无该候选的整核时序或板测结果，见[执行到加载回放的连接实验](perf-mega175-b1-alu-to-lsu.md)。

原主进程在资源耗尽事件附近异常退出。最后完整的四文件布局检查点已重新打开，限时、限内存的独立诊断分支已开始布线，参见[终止证据、跳过的原配方步骤及适用边界](perf-mega175-route-contingency.md)。此时没有布线后成绩。

12 月 1 日从该布局检查点独立读取了 160 个 CPU 建立端点，并针对实际最慢的浮点写回路径派生、验证了单写口候选。见[布局路径与 FP W0 写回实验](perf-mega175-fp-writeback.md)。
