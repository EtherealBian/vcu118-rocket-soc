# 12 月 1 日继续：从四文件 BOOM 的实际布局追到浮点写回端口

新一轮使用原四文件设计的 `placed_before_physopt.dcp`（SHA-256 `1b14768b5c293550bb80a18e9bf74f78bb1cffe6d15228edb6d40ec9dde69031`）。上一轮诊断布线由主机关机中断，没有可接续的路由 DCP。因此从**已布局**而非已布线的状态继续：先在独立 Vivado 进程中保存 160 个不同 CPU 捕获端点和其中 12 条逐段明细，再在另一个新进程中 `route_design -directive Explore`。没有重跑综合、布局或原来中断的 `phys_opt_design`，未更改 175 MHz、单 hart、四路布局输入或约束。该诊断不写 bit、不连接硬件。新作业保留 40 GiB 作业树上限、主机可用内存保护和独立超时，不复用已结束的定时任务。

## 同一检查点重开的结果

| 完整四文件设计，未布线、重新打开后计时 | 最差余量 | 总负余量 | 违反端点 / 总端点 |
|---|---:|---:|---:|
| 建立 | −6.827 ns | −503,217.281 ns | 140,882 / 370,782 |
| 保持 | −0.371 ns | −51.336 ns | 1,402 / 370,080 |
| 脉宽 | +0.143 ns | 0.000 ns | 0 / 166,065 |

原来 DCP 内嵌的是 **−503,276.344 ns** 的 TNS；上表是重新打开后独立运行 `report_timing_summary` 的数字，不混用。在这个保存点有 494,307 个未布通网络和 7 个有显式缺口的网络。布线报告另存，不能用该布局报告签核。

**最差路径已换终点。** 从 `core/brinfos_2_valid_reg/C` 到 `core/FpPipeline/fregfile/regfile_ext/Memory_reg[21][51]/D` 共 13 层，数据延时 11.896 ns，其中 10.986 ns（92.4%）来自互连。最长的一段是 `_FPUUnit_io_resp_valid`：报告扇出 155，本段估计 4.264 ns，跨 SLR1 → SLR0。这里仅统计数据段，不把启动/捕获时钟的跨区混入。第二条路径来自 MSHR 地址位，到整数寄存器堆，余量 −6.824 ns，只相差 0.003 ns。

160 个不同终点中，63 个在整数物理寄存器堆，9 个在浮点物理寄存器堆，26 个在整数重命名忙表、18 个在整数空闲表。两次同条件布局的前 160 项间只有 12 个同名捕获端点，**没有**名称完全相同的启动/捕获组合。因此，不能把 WNS 的 1.560 ns 改善说成某条固定路径缩短了相同时间。[逐项核验的端点、真实/估计连线与指纹](perf-mega175-placed-hotspots.json)。

## 独立改动：只拆浮点寄存器堆的一个迟到的写端口

从 `FPUUnit` 的结果有效位，经 `FPUExeUnit_1` 与 `FpPipeline` 的实际限定条件，到浮点寄存器堆父模块写口 3。父模块按反序接入平面 RAM：这个端口实际是 **W0**，同址写的优先级最低。只优化 W0，W1–W3 仍在原时钟沿写原存储。取指、整数堆、FPU 运算和正在布线的设计均未修改。

- W0 在原上升沿采样有效位、7 位地址和 65 位数据，并独立记下当拍是否有更高优先级端口写同址。有效位前面不再串接碰撞判断。
- 六个原有异步读口在下一拍看到的是：如果未冲突的待写记录命中读地址，就返回记录中的值；否则读存储。故从读者看，W0 仍在原时钟沿生效。下一沿再将上拍 W0 写入存储；同沿的 W1–W3 写仍按原优先级覆盖它。未写过的字和禁用的读口不被定义为零。
- 代价是额外保存 74 位和六个读口的选择逻辑，碰撞比较对 W0 地址增加负担。只隔离这个 RAM 内的 W0 有效路径，没有消除浮点结果在核心其余位置的负载，更不能用 4.264 ns 直接推算整机 WNS。

**验证。** 对任意选定的 7 位物理地址，投影真实写入顺序，证明初始对应状态及任意一步的 65 位逻辑字和六个命中读口等价；归纳步不把前一拍待写记录限定为空。另有 W0/W3 同址异值的可满足见证。用两份完整实际 RAM 和独立影子存储在 Icarus 上运行 4,096 个时钟沿、61,452 次读口检查，覆盖所有 128 个地址、16 个同时写使能组合和沿间改读地址。漏掉优先级冲突、漏一个读口旁路或登记错地址，均产生形式反例并被仿真拒绝。证明是二态写控制；未声称任意未知写使能在硅或仿真中有确定含义。[全字证明和测试](perf-mega175-fp-writeback-proof.json)。

在单个数据列、全部 128 个地址及六读四写端口的同约束技术映射中，W0 有效位可达的寄存器捕获数从 **128 → 1**，到捕获端的最长组合原语链从 **3 → 0**。这不是物理扇出，也不是 65 位寄存器堆的绝对面积。W0 地址到寄存器的最长路径则从 3 层增到 4 层，待写状态也引入新的 4 层寄存器反馈。[单列结构与代价](perf-mega175-fp-writeback-column.json)。

新候选是[单独封存的 589 成员设计](perf-mega175-fp-writeback-kit.json)，只替换 `regfile_128x65.sv`，549 个 HDL 文件顺序不变。已重新编译该候选的完整 ChipTop 并独立复核[严格 CoreMark 的两个四轮用户态快照](perf-mega175-fp-writeback-replay.json)。性能种子为 653,447 个模型周期、1,347,261 条退休指令；验证种子为 657,536 个模型周期、1,348,735 条退休指令。每一轮的周期、全部退休 PC 的顺序、模型事件与仿真 UART 都与四文件对照一致。这不是 24,000 轮板测，也不能证明经常使用了这个浮点写口。为专门覆盖浮点使用场景，已另开 CPU 模型测试：从复位经仿真 UART 装入既有的整数/浮点运算载荷，检查正常回执以及只改一条期望值指令的负控。启动此项不记为通过。下一次比较应以新旧两份的完整实现和受影响读路径为准。

### 复核与运行

每个新输出目录只使用一次。Windows 上指定本机 Vivado 2024.2 和 Python 3.11+；WSL 中使用记录的 Icarus 及 Yosys/ABC。下列命令不接触板卡。

~~~text
python -B scripts/run-mega-placed-route.py PLACED_DCP FRESH_RUN VIVADO_BAT ISO_TIME_BUDGET_WITH_OFFSET
python -B scripts/review-mega-placed-hotspots.py PLACED_DCP FRESH_RUN REFERENCE_PLACEMENT_CAPTURE
# 仅在新的路由完整结束后，用相同参数加 --routed，审查路由报告；它不提供写板许可。
python3 -B scripts/test-mega-fp-writeback-retime.py FOUR_FILE_KIT FRESH_PROOF YOSYS IVL_ROOT
python3 -B scripts/map-mega-fp-writeback-retime.py FOUR_FILE_KIT FRESH_PROOF FRESH_MAP YOSYS
python -B scripts/prepare-mega-fp-writeback.py FOUR_FILE_KIT FRESH_FP_KIT
python3 -B scripts/test-mega-timing-pair-replay.py run PRIVATE_FP_KIT VERIFIED_FOUR_FILE_REPLAY GUEST ELF VERILATOR FRESH_SIBLING --fp-writeback
python3 -B scripts/test-mega-fp-writeback-pins.py run PRIVATE_BASE BASE_SHORT PRIVATE_FP_KIT FP_SHORT VERILATOR ARCHIVED_FP_FIXTURES FRESH_SIBLING
~~~
