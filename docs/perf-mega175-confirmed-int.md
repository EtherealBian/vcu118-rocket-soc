# 四路 BOOM：只让整数发射队列等待已确认的加载结果

旧版布线中，分支信息经 D-cache/LSU 的 `ld_miss` 到整数队列的槽保留、搬移和操作数就绪位；原整机最差路径含扇出 122 的跨 SLR 网络。正在实现的四文件版已经缩短了部分组合逻辑，但其布局检查点仍有 −6.827 ns 的建立缺口。这个独立实验问的问题是：**能否去掉整数队列对同拍 miss 的依赖，同时保留访存队列的推测唤醒？代价是多少个程序周期？** 不假定旧版的这条路径还是新设计的最差路径。

## 实际改变的仅是一个实例的两个输入

从四文件整机的封存包另起副本；仅在 `BoomCore` 的 `int_issue_unit`（40 槽、四路发射）实例上，把两个 `io_spec_ld_wakeup_*_valid` 置零。整数操作数仍可由两路**正常加载执行响应**唤醒，不是等到 ROB 退休；整数 ALU 的快速唤醒逻辑也未关闭。`mem_issue_unit`（24 槽）的两个预测唤醒输入、两队列正常完成输入、数据标签、LSU 自身和 `ld_miss` 接线全保留。没有把 miss 常量折掉来伪造时序改善，没有改时钟、流水级、存储容量、约束或 ELF。[整机输入差异](perf-mega175-confirmed-int.json)只涉及一个 RTL 文件；这是**会改变调度周期**的微架构备选，不是同周期等价变换，也没有替换正在物理优化的设计。

### 错误取消信号还会改变什么？

- **实际发射槽。** 在完整生产槽上做二态两步 SAT。关闭两个提前通知后，从任意初态经过一个时钟沿，两个操作数的推测标记都清零；在搬入标记也为零时，逐一检查原 `io_ldspec_miss` 的四个使用点，有无 miss 得到同样的局部结果。恢复任一提前通知，或不约束搬入标记，对相应性质都有反例。
- **全部队列。** 保留所有端口和输出，按真实父级接线分别展开、优化完整队列。原版整数队列的 `io_ld_miss` 直接驱动 159 个通用逻辑输入引脚；候选为 **0**，四路发射的 8 个操作数推测标记都成为常零。两路正常完成唤醒的有效位仍各驱动 120 个通用逻辑输入引脚。访存队列仍有 72 个 `io_ld_miss` 输入引脚使用点，两路预测唤醒仍分别有 48 个。这里统计的是通用逻辑引脚，不是 FPGA 物理扇出、LUT 数或延迟。[槽证明与完整队列结构](perf-mega175-confirmed-int-queue.json)。
- **队列之外。** 在实际 `BoomCore` 中沿输出接到显式 miss 门控：8 个整数推测标记为零时，四个整数快速唤醒有效位与四个整数寄存器读发射有效位对**这个显式 miss 输入**均不敏感；两个访存寄存器读发射有效位各自仍有敏感见证。分别放开任一整数推测标记都可得到反例。[门控证明](perf-mega175-confirmed-int-gates.json)。这不排除经正常加载写回或其它逻辑到达相同目的地的路径。
- **真实模块的带时钟对照。** 在两个无内部强制的 40 槽整数队列中给相同激励，一个保留真实 miss，另一个仅在测试夹具中将 miss 固定为零。1,200 拍里检查已知的控制、保留和搬移、有效发射载荷及推测标记；共观察到 1,964 个有效发射 lane 样本，没有搬入位随 miss 改变。两路正常加载唤醒输入分别有效 82 / 72 拍，外部尝试产生推测唤醒 602 / 612 拍。单独恢复 lane 0 或 lane 1 提前唤醒的错误对照，分别在第 4 / 1 个刺激周期出现已知值差异。[带时钟验证](perf-mega175-confirmed-int-clocked.json)。这不是将新旧调度时序宣称等价。

此前三路 Large 的[全面关闭快唤醒实验](perf-large-no-fast-o2.json)使用了另一种处理器组织和 `-O2` 程序，不能用其约 6.78% 的性能种子周期代价代替本候选测量。是否值得做下一份整机实现，要同时看相同严格 ELF 的真实周期差和该候选自己的物理收益。当前无此分支的整机布线或板测成绩。

```text
python -B scripts/prepare-mega-confirmed-int.py FOUR_FILE_KIT FRESH_CONFIRMED_INT_KIT
python3 -B scripts/prove-mega-confirmed-int.py FOUR_FILE_KIT CONFIRMED_KIT YOSYS FRESH_QUEUE_PROOF
python3 -B scripts/prove-mega-confirmed-core-gates.py FOUR_FILE_KIT CONFIRMED_KIT FRESH_QUEUE_PROOF/result.json FRESH_GATE_PROOF YOSYS
python3 -B scripts/test-mega-confirmed-int-clocked.py FOUR_FILE_KIT CONFIRMED_KIT IVL_ROOT FRESH_CLOCKED
python3 -B scripts/test-mega-confirmed-int-replay.py run FOUR_FILE_KIT PRIVATE_CONFIRMED_KIT FOUR_FILE_SHORT_RUN SHORT_GUEST ELF VERILATOR FRESH_SIBLING
```

## 相同指令的实际周期代价

四文件对照及该单文件派生均用同一严格 ELF、单 hart、单上下文、2,000 字节配置。在两个设计中分别重建/复核整核模型。对每个种子取两个独立快照：前四轮，以及从 23,993 轮开始的末八轮。四组的逐条退休 PC、逐轮退休指令数和仿真 UART 终态分别匹配。计时差异则刻意保留，不把本候选误当成同周期等价变换。

| 快照窗口 | 原四文件周期 | 整数仅等正常加载结果 | 增加的周期 | 增幅 |
|---|---:|---:|---:|---:|
| 性能，前四轮 | 653,447 | 679,733 | 26,286 | 4.023% |
| 验证，前四轮 | 657,536 | 684,120 | 26,584 | 4.043% |
| 性能，最后八轮 | 1,288,049 | 1,341,317 | 53,268 | 4.136% |
| 验证，最后八轮 | 1,296,453 | 1,349,154 | 52,701 | 4.065% |

两个种子被观察到的 24 个单轮差值均为正。以末八轮性能窗口为例，要抵消该窗口的周期代价，需要的时钟频率比是 `1,341,317 / 1,288,049 ≈ 1.041356`。这是假设相同工作量的收支平衡条件，**不是估计候选 Fmax，也不是把仿真换算成 CoreMark/s**。[前四轮原始证据指纹](perf-mega175-confirmed-int-replay.json) · [末八轮结果与输入绑定](perf-mega175-confirmed-int-tail.json)。末八轮记录内的长跑 final CRC 来自对应 QEMU 来宾，仅用于确认快照来源。

从同一批观测重新统计包含入口/出口桩的整个用户权限区间，四组“无架构退休”的周期分别增加 29,162、34,480、59,766、69,291，这些数字也可能比窗口总增量大，因为其它退休宽度的周期数同时变化。逐组核对了五个宽度桶的周期和、按宽度加权的退休指令差为零，以及窗口外额外周期差（依次 +1、0、0、−1）。这不是缓存缺失次数。[独立计数对照](perf-mega175-confirmed-windows.json)。

为核对一种会产生周期代价的机制，另用完整队列只分发一条阻塞整数操作：第 3 拍给匹配的预测通知，第 6 拍给正常加载完成。预测成功时，对照第 4 拍可被寄存器读接受，候选在第 7 拍才可接受；若第 4 拍取消，对照和候选均在第 7 拍接受。交叉测试两个预测来源、两个源操作数、两个正常完成来源和两种成功/取消情形，16 组各接受一次；错误目的号的提前和正常唤醒均未导致提前接受。[定向试验](perf-mega175-confirmed-int-directed.json)。三拍差距由这组激励规定，不是对所有加载给出的固定代价。

**当前决定：不为它重启主构建。** 已有证据证明它切断了目标整数队列内的显式 miss 使用，但四个工作负载窗口在同一时钟下都付出了约 4% 的周期代价。只有主设计实际布线还受该路径限制且独立物理实现可补偿这一代价时，才考虑采用。首次软件模型翻译在 1,800,000 KiB 进程虚拟内存上限下报告 `std::bad_alloc`；保留失败目录，以此前同类模型使用过的 1,950,000 KiB 上限在新目录单线程成功重建，没有把失败产物当作通过，也未改变 Vivado 主任务、时钟或约束。

```text
python3 -B scripts/prove-mega-confirmed-int.py FOUR_FILE_KIT CONFIRMED_KIT YOSYS EXISTING_QUEUE_PROOF --check-existing
python3 -B scripts/test-mega-confirmed-dependent.py FOUR_FILE_KIT CONFIRMED_KIT IVL_ROOT FRESH_DIRECTED
python3 -B scripts/test-mega-confirmed-int-replay.py review FOUR_FILE_KIT PRIVATE_CONFIRMED_KIT FOUR_FILE_SHORT_RUN SHORT_GUEST ELF VERILATOR CONFIRMED_SHORT_RUN
python3 -B scripts/test-mega-confirmed-int-tail.py run FOUR_FILE_KIT PRIVATE_CONFIRMED_KIT CONFIRMED_SHORT_RUN VERILATOR ELF TAIL_GUEST TAIL_ORACLE STOCK_TAIL FOUR_FILE_TAIL_RUN FRESH_SIBLING
# 同一参数将 run 改为 review，重验完整结果；再核对退休宽度：
python3 -B scripts/compare-mega-confirmed-windows.py FOUR_FILE_SHORT_RUN CONFIRMED_SHORT_RUN FOUR_FILE_TAIL_RUN CONFIRMED_TAIL_RUN TAIL_ORACLE
```
