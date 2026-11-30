# 第 23,993 至 24,000 轮：四路 BOOM 能否重放两个种子的最后八轮？

这里验证的是**固定 Linux ELF 的连续八轮用户态执行**，不是板上的 24,000 轮计时。先让 Linux 客体实际执行前 23,992 轮，再取寄存器和内存快照；原版四路 BOOM RTL 从该架构状态开始重放末八轮。没有导入前 23,992 轮留下的缓存、TLB 或预测器状态，外部存储为 TileLink 行为 RAM，不是 VCU118 的 DDR4。

| 种子 | 末八轮指令数 | 前四轮周期 | 后四轮周期 | 八轮总周期 | 客体 24,000 轮最终 CRC |
|---|---:|---:|---:|---:|---|
| 性能 | 2,695,170 | 652,858 | 635,191 | 1,288,049 | `0x4983` |
| 验证 | 2,698,341 | 657,394 | 639,059 | 1,296,453 | `0xeb93` |

逐轮指令数、周期及有序 PC 指纹见[去敏 JSON](perf-strict-target-tail.json)。模型周期从第 23,993 轮首条指令提交算到结束计时调用提交（不含该调用）。前四轮与后四轮均来自同一次连续回放。不能据此估计全程周期或把目标时钟乘成板分。

## 如何验证没有取错八轮？

- **先确认轮号。** 两个种子在 QEMU 系统客体中都实际跑完 24,000 轮、单上下文、2,000 字节，使用同一份严格对齐 ELF。入口为用户态 `0x10af0`，`x14 = 23992, x25 = 24000`；出口为 `0x10f3a`，两寄存器都为 24000。首轮试验只靠调试器命中次数定位，被验证种子的轮号断言拒绝，未纳入结果。正式采集按寄存器条件停下，并要求入口、出口同属 U 模式和同一 Sv39 地址空间。
- **再比每条指令。** 独立的 QEMU Linux-user 插件记录全程逐轮指令数，与[已封存的 24,000 项序列](perf-strict-target-window.md)比对摘要，再输出末八轮的全部 PC。RTL 从四个 ROB 提交槽重建的序列必须逐种子完全匹配，每轮还要恰有两次链表调用。
- **最后比数据。** 模型走 ROM、MRET 进入 U 模式，直到结束计时调用触发 ECALL。诊断代码核对 32 个整数寄存器槽（计入出口之后三条指令的已知影响）及 3,120 字节可写段、1,728 字节栈、2,000 字节堆，全部相符才由模拟 UART 输出 `K`。表内全程 CRC 由 QEMU 客体输出，**不是 BOOM RTL 输出的 CRC**。本次未改处理器 RTL；只重链接记录该窗口的测试台。不启用 `--target-tail` 时，两个种子的既有四轮重放 RAM 也与归档逐字节相同。

## 离线复核

所需工具与私有模型归档见[四轮重放说明](perf-strict-user-replay.md)和[全程指令计数说明](perf-strict-target-window.md)。`QEMU_PREFIX` 是系统模拟器前缀；`QEMU_USER` 是启用 TCG 插件的独立用户态模拟器。`GUEST`、`ORACLE`、`RUN` 为尚不存在的私有输出目录。以下命令从工程根目录运行，不访问板卡、不改目标 ELF。

```sh
ELF="$RELEASE/coremark-g15-gc-lto-ooo-strict.elf"
python3 scripts/capture-strict-user-guest.py "$RELEASE" "$FW_JUMP" "$QEMU_PREFIX" "$GUEST" --target-tail
python3 scripts/build-strict-user-replay.py "$GUEST" "$ELF" "$CROSS_PREFIX" --target-tail
python3 scripts/test-strict-target-tail.py oracle "$QEMU_USER" "$QEMU_HEADER_DIR" "$ELF" "$ORACLE"
python3 scripts/test-strict-target-tail.py run "$STOCK_KIT" "$STOCK_OBJ" "$VERILATOR_INCLUDE" "$GUEST" "$ORACLE" "$RUN"
python3 scripts/test-strict-target-tail.py review "$GUEST" "$ORACLE" "$RUN" > "$RUN/review.json"
diff -u docs/perf-strict-target-tail.json "$RUN/review.json"
```

## 在恢复版物理输入上复用同一窗口

上表仍是**原版**结果。恢复版可以复用同一客体快照、独立 QEMU 指令序列和出口状态检查，但必须重链接恢复版自己的 `ChipTop` 模型。以下命令读取已归档的原版末八轮运行目录 `STOCK_TAIL`，并使用[恢复版四轮实验](perf-mega175-recovery-fullcore.json)的 `RECOVERY_BUILD`（包含 `obj`、构建与审查记录）；不重跑 QEMU 或重新翻译整核。

```sh
# TAIL_RUN 必须是 MODEL_KIT 的一个尚不存在的同级目录；其父目录应为私有目录。
for mode in run review; do
  nice -n 15 python3 -B scripts/test-mega-recovery-tail.py "$mode" \
    "$STOCK_BOARD" "$RECOVERY_BOARD" "$MODEL_KIT" "$RECOVERY_BUILD" "$VERILATOR_PREFIX" \
    "$ELF" "$GUEST" "$ORACLE" "$STOCK_TAIL" "$TAIL_RUN" || exit 1
done
```

`run` 记录链接对象、两个物理输入及观测器身份，顺序执行两个种子；每个种子都要通过逐指令 PC、逐轮边界和出口状态检查。`review` 从原始观测独立重算，并核对私有 `result.json`。脚本启动或只通过其中一个种子都不构成双种子通过；即使两者均通过，也不产生 VCU118 板测分数。

**恢复版的两种种子均已完成（北京时间 2026-11-28 07:00）。** 在复核模式下重新检查原始 PC、模型 UART、每轮指令/周期及出口状态，再与[此版去敏记录](perf-mega175-recovery-tail.json)比对：

| 23,993–24,000 轮（含首尾） | 实际提交指令 | 八轮合计模型周期 | 恢复版相对原版的逐轮变化 |
|---|---:|---:|---|
| 性能种子 | 2,695,170 | 1,288,049 | 8 轮均为 0 周期 |
| 验证种子 | 2,698,341 | 1,296,453 | 8 轮均为 0 周期 |

两组均逐条匹配独立 QEMU 参考的 PC 顺序，并通过出口寄存器和内存检查。这表明恢复版在这两个**末段窗口**未改变执行结果或周期，不是整个 24,000 轮都在 RTL 上执行，更不是速度提高。归档中的 `0x4983` 和 `0xeb93` 仍只来自完整的 QEMU 来宾运行；模型周期不换算成板上分数。

## 四文件整机候选：24,000 轮目标的最后八轮

在实际进行 175 MHz 实现的四文件设计上，复用了之前已核验的 `ChipTop` 对象，重新链接末八轮观察程序。不是再次执行原四轮测试：从 **23,993 轮开始处**的 Sv39 用户态快照进入，到第 **24,000 轮结束**退出。两套种子分别核对了进出快照、寄存器、内存、观察程序、严格 ELF 和链接对象；译码来源必须与正在实现的物理清单一致。

| 独立的 RTL 用户态窗口 | 性能种子 | 验证种子 |
|---|---:|---:|
| 八轮退休指令数 | 2,695,170 | 2,698,341 |
| 八轮模型周期 | 1,288,049 | 1,296,453 |
| 逐轮周期相对恢复版 | 八轮均相同 | 八轮均相同 |

全部退休 PC 的顺序、模型事件和 UART 终态记录逐字节与已归档的恢复版一致。[结果与输入指纹](perf-mega175-timing-tail.json)。四轮的计数/观察记录、截短或篡改的退休轨迹、保持总周期不变但移了一拍的中间轮界，以及残缺 UART 均被拒绝。**它不是从第 1 轮连续跑到第 24,000 轮，也不是板测。** 结果中的 `0x4983` 和 `0xeb93` 是同一完整 QEMU 来宾作业的 final CRC，仅用于绑定参照，不宣称来自本次 RTL 尾部窗口。

```text
python3 -B scripts/test-mega-timing-pair-tail.py run PHYSICAL_KIT TRANSLATED_KIT VERIFIED_SHORT_RUN VERILATOR ELF TAIL_GUEST TAIL_ORACLE STOCK_TAIL RECOVERY_TAIL FRESH_SIBLING
python3 -B scripts/test-mega-timing-pair-tail.py review PHYSICAL_KIT TRANSLATED_KIT VERIFIED_SHORT_RUN VERILATOR ELF TAIL_GUEST TAIL_ORACLE STOCK_TAIL RECOVERY_TAIL FRESH_SIBLING
python3 -B scripts/test-mega-timing-tail-controls.py TRANSLATED_KIT VERIFIED_SHORT_RUN VERILATOR TAIL_GUEST TAIL_ORACLE STOCK_TAIL FRESH_SIBLING
```
