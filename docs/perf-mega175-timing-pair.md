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
