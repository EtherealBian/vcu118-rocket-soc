# 四文件 BOOM：内存吃紧时，怎样保住同一设计的布线证据？

以下前七阶段记录采于 175 MHz 主作业仍在运行时；后续终止与恢复见文末。本轮没有因内存压力杀掉主进程、放宽时序或更换 bitstream。这里分清三件事：已经写盘的 placement、Vivado 正在内存中修改的网表，以及尚未产生的 routed checkpoint。

## 第一轮物理优化到底改善了哪一项？

以下数字来自四文件作业**第一次显式** `phys_opt_design -directive Explore`。每一行都要求有对应的阶段开始、实际 `Estimated Timing Summary`、原生结束校验和及累计耗时；后续日志增长不会改变这段前缀。阶段 1 的 TNS 是这次优化初始化时的估计，**不是**上一次 DCP 内嵌的 −503,276.344 ns。

| 已完成阶段 | WNS (ns) | TNS (ns) |
|---|---:|---:|
| 1：初始化 | −6.827 | −503,212.970 |
| 2：跨 SLR 优化 | −6.827 | −501,452.363 |
| 3：扇出优化 | −6.818 | −498,919.748 |
| 4：单单元放置 | −6.766 | −497,121.131 |
| 5：多单元放置 | −6.761 | −475,182.169 |
| 6：重连 | −6.761 | −470,342.115 |
| 7：关键单元优化 | **−6.706** | **−468,914.019** |

从阶段 1 到 7，WNS 改善 0.121 ns，TNS 改善 34,298.951 ns。阶段 5 对 TNS 的改善为 21,938.962 ns，对 WNS 仅为 0.005 ns。阶段 7 从 30 个候选中报告优化了 16 个网络：11 项复制合计创建 27 个实例，另 5 项替换驱动；9 项明确未复制，另外 5 个候选没有逐项结果。这里的已处理网络不是按路径余量排名的起点/终点，不能认定复制某一根网就获得了全部改善。**不据此强制复制未被选中的网。** [已核对的日志前缀、阶段和复制数](perf-mega175-physopt-pass-one.json)。这些仍是未布线估计，既不是新保存的阶段 7 网表，也不是可上板成绩。

## 故障恢复只在有证据时放行

已用在跑的真实四文件作业验证：`inspect` 返回 `preserve_primary`；`verify-source` 可只读核实已保存 DCP 的 CRC、SHA-256、顶层、器件、工具版本、原生操作序列、会话来源和四组 XDC 指纹。尝试启动恢复会在创建目录、领取一次性凭据或启动 Vivado **之前**拒绝。**在这次活动进程检查时没有启动或预约恢复。后续只有在异常退出被独立证实之后才显式启动了一次诊断，见文末。**

| 状态 | 可采取的动作 |
|---|---|
| 主进程或工作进程仍在、仅有开始记录、用户中止、状态不明、已到北京时间 12 月 1 日 09:00 | 不启动恢复。不会为挪出资源而结束任何进程。 |
| 有更新的 DCP 但未确认写完、阶段不连贯、约束指纹不同、不可解释的工具错误、DRC 错误 | 不退回一个看似可用的旧文件；人工检查原始证据。 |
| 主作业确已异常退出，存在明确分配失败诊断，或指定的 Windows 原生异常码，没有任何已布线 DCP | 在时间、容量均充足时，可**显式**选择一次新的离线诊断布线。原生异常码不等于已经查明内存故障。 |
| 有已布线检查点，但终止后报告不完整 | 只允许重新打开该 checkpoint 收集报告，不再 `route_design`。有完整报告标记则先审现有报告。 |

从最新完整的 `placed_before_physopt`、`placed_after_physopt` 或 `post_place` 中选一个。从前两个恢复时，分别不执行原配方尚未完成的“布局后物理优化/功耗优化”或“功耗优化”，需要在恢复凭据中明确记下；不把诊断分支当成相同实施策略的 A/B。布线仍使用原器件与原时钟的 `route_design -directive Explore`，先保存名为 `routed_diagnostic.dcp` 的网表，再报告；不写 bit，不访问 JTAG/UART。原目录保留不动，一次性领取标记仅写在原作业的私有驱动日志目录。启动还需 12 GiB 可用物理内存、18 GiB 提交余量连续三个样本，且诊断布线至少留出 4 小时 15 分钟、纯报告至少 30 分钟。这是保护门槛，不是耗时承诺。所有新进程仍由同一绝对截止时间的独立 Windows Job Object 约束。

## 报告不是通过标记

已对原版**确实布过线的** VCU118 检查点做解析回归，没有再开 Vivado。498,213 个可布网络全通、0 路由错误，但全芯片 WNS 为 −9.237 ns、164,801 个建立端点违反；6 条 Critical CDC、135 条 DRC Warning、5 个输入和 6 个输出缺 I/O delay，故不能把“布通”误当成签核。审查器按时钟组和全芯片分别对账 setup/hold/pulse，交叉检查覆盖表、CDC 摘要/明细、默认 DRC 与方法学摘要/明细、总线偏斜及 CPU↔MIG 时钟关系。此处的旧数字**不替代四文件版的同次报告**。诊断结果不会生成任何硬件放行凭据；即使数值表没有红项，仍要检查实际例外作用域、跨域机制和板级接口。

```text
# 只读：RUN、DRIVER_LOG_DIR、DEADLINE_LOG_DIR 必须是原机同一次四文件运行的位置。
python -B scripts/recover-mega-timing-pair.py inspect RUN DRIVER_LOG_DIR DEADLINE_LOG_DIR
python -B scripts/recover-mega-timing-pair.py verify-source RUN DRIVER_LOG_DIR DEADLINE_LOG_DIR
python -B scripts/review-mega-pair-physopt-pass.py RUN DRIVER_LOG_DIR/full.log
python -B tests/test_pair_recovery.py
# 主线真正写完相应组的报告后：
python -B scripts/review-mega-pair-route-evidence.py current RUN DRIVER_LOG_DIR/full.log pre-final
python -B scripts/review-mega-pair-route-evidence.py current RUN DRIVER_LOG_DIR/full.log final
# 仅在 inspect 明确准入且再次核查后才考虑；目标固定为 RUN 的全新同级目录 RUNNAME-diagnostic-once。
python -B scripts/recover-mega-timing-pair.py execute RUN DRIVER_LOG_DIR DEADLINE_LOG_DIR --out FRESH_DIAGNOSTIC_SIBLING --vivado VIVADO_BAT
python -B scripts/recover-mega-timing-pair.py --review-diagnostic COMPLETED_DIAGNOSTIC_SIBLING
```

测试分别使用真实历史 DCP/报告、改坏的报告片段，以及不会启动任何硬件工具的 Tcl 桩。模拟切换只验证动作顺序和拒绝分支，不是对四文件版本已经执行过故障恢复的证明。

## 11 月 30 日 20:09：主作业异常结束，诊断分支从哪里接续？

主作业于北京时间 **20:09:01** 异常结束。进入第 12 阶段时没有保存新的 `placed_after_physopt`，也没有 `post_place` 或路由检查点。最后一个完整的阶段 11 内存估计为 WNS **−6.565 ns**、TNS **−464,872.486 ns**，它不是一份可恢复的网表。最后可复核的网表仍是 15:31 保存的 `placed_before_physopt.dcp`，内嵌 WNS **−6.827 ns**。

Windows 系统资源耗尽事件 2004 在 **20:07:56** 记录了同一 Vivado 进程及其创建时间；当时系统可提交余量约 **255.586 MiB**，该 Vivado 的提交量为 **51,576.160 MiB**。独立守护器记录了受管进程树非零退出 `0xC00000FD`，原工作进程没有来得及记录 Vivado 自身的退出码。原实现目录出现了相同原生 PID、与终止时间一致的**空转储**。这几项证明了同一次异常退出确实与严重资源压力同时发生，**不能据此声称已取得 Vivado 调用栈，或确定就是某个分配函数崩溃**。主日志、工作进度、守护日志都保留原样。

首次检查按预期返回“终止证据不完整”，没有拿单独的退出码当恢复许可。增加的窄范围核查只接受这次原始三份终止记录的固定指纹，并从原机的 Windows 事件服务只读查询事件 2004，逐项匹配进程名、PID、进程创建时间、剩余提交量、终止时间和原目录中的转储名；任一缺失都不使用该恢复通道。仍须确认两个原进程均已退出、用户未中止、没有半写的更新 DCP、时间和资源门槛满足；`0xC00000FD` **没有**加入通用 Vivado 故障白名单。

**20:38 已领取且仅领取一次诊断作业。** 同版四文件网表的所有 ZIP 成员 CRC、DCP SHA-256、顶层/器件、三个真实任务（综合、逻辑优化和布局）及四组序列化 XDC 的指纹重新核验通过。它随后在全新目录打开该 DCP 并真正进入 `route_design -directive Explore`，没有重新综合或布局，没有改 RTL 和约束。相对原配方，此分支**没有采用未完成的布局后物理优化，也没有执行功耗优化**，不应当作完整原配方的结果。不要将 −6.565 ns 写成它的起点或路由余量。[去敏终止/恢复凭据](perf-mega175-diagnostic-start.json)。

诊断作业仍在北京时间 12 月 1 日 09:00 强制收尾；另将本次新作业树的提交内存限制为 **40 GiB**，以免再次耗尽系统。若主机可提交余量低于 2 GiB，立即停止这棵树；低于 4 GiB 或可用物理内存低于 1 GiB 持续 20 秒，也只停止该树，不触碰其他进程，不调整系统页面文件，不自动重试。此门槛可能让诊断本身失败，不能预先承诺结果。只有路由完成、检查点完整并取到同次报告后才能讨论实际余量；**该诊断作业没有生成或下载 bitstream 的权限**。

```text
python -B scripts/review-mega-emergency-route-start.py ORIGINAL_RUN ORIGINAL_DRIVER ORIGINAL_GUARD DIAGNOSTIC_RUN
python -B tests/test_megaphys_incident.py
```
