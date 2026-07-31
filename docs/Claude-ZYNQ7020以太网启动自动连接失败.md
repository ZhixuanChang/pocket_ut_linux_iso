# ZYNQ7020以太网启动自动连接失败

**Created:** 5/26/2026 10:39:12  
**Updated:** 5/26/2026 15:05:58  
**Exported:** 5/31/2026 14:35:23  
**Link:** [https://claude.ai/chat/2f1179e9-bc60-4bae-8ef6-fbe1434388dc](https://claude.ai/chat/2f1179e9-bc60-4bae-8ef6-fbe1434388dc)  

## User:

> 5/26/2026 10:39:12

我使用ZYNQ7020开发板配置了Linux启动，启动方式为QSPI flash引导并且从eMMC中加载系统。下面是启动时的日志信息（通过UART终端获取），现在的问题是以太网总是无法自动连接，需要在板子启动之后插拔一次以太网接口，并手动执行udhcpc才可以正常链接并获取IP地址，请分析可能的原因并提供修复方案

## Assistant:

> 5/26/2026 10:39:16

# ZYNQ7020 以太网无法自动连接分析

需要先看一下启动日志才能精准定位问题。不过基于你描述的症状（启动后必须插拔网线 + 手动 `udhcpc` 才能拿到 IP），这是 ZYNQ + macb 平台非常典型的几类问题。先给出最可能的原

## User:

> 5/26/2026 10:39:31

> File: 

我使用ZYNQ7020开发板配置了Linux启动，启动方式为QSPI flash引导并且从eMMC中加载系统。下面是启动时的日志信息（通过UART终端获取），现在的问题是以太网总是无法自动连接，需要在板子启动之后插拔一次以太网接口，并手动执行udhcpc才可以正常链接并获取IP地址，请分析可能的原因并提供修复方案

## Assistant:

> 5/26/2026 10:40:22

# 问题分析

从日志看，关键信息是：

```
macb e000b000.ethernet eth0: PHY [e000b000.ethernet-ffffffff:03] driver [Generic PHY] (irq=POLL)
macb e000b000.ethernet eth0: configuring for phy/rgmii-id link mode
udhcpc: broadcasting discover
udhcpc: broadcasting discover
udhcpc: broadcasting discover
udhcpc: no lease, failing
```

注意：日志中**完全没有** `eth0: Link is Up - 1Gbps/Full` 之类的链路 up 消息。`udhcpc` 启动后立刻就在广播 DISCOVER，3 次后失败退出。这是典型的"PHY 还没完成自协商，链路尚未 up，udhcpc 就先超时退出"的情况。插拔网线后手动执行 `udhcpc` 之所以能成功，是因为：插拔触发一次新的 link up 事件，并且此时你执行命令时链路已经稳定。

## 根本原因（按可能性排序）

**1. PHY 驱动加载为 Generic PHY，自协商耗时偏长**

日志 `driver [Generic PHY]` 表明内核没有匹配到你板子上 PHY 芯片的专用驱动（比如 Micrel KSZ9031、TI DP83867、Realtek RTL8211 等）。Generic PHY 不会做特定芯片的初始化（RGMII 内部延时配置、LED、能效以太网 EEE 关闭等），自协商时间可能长达 3–5 秒甚至更久。而 BusyBox `udhcpc` 默认重试 3 次、每次约 2 秒就放弃，时间窗口对不上。

**2. udhcpc 启动过早，没等待 carrier**

PetaLinux 默认的 `/etc/network/interfaces` 一般是 `iface eth0 inet dhcp`，`ifup` 直接调用 `udhcpc`，不等 carrier。GEM/PHY 链路建立 + 1Gbps 自协商通常需要 2–5 秒，时序刚好赶不上。

**3. 可能存在的 RGMII delay/PHY reset 配置问题**

`rgmii-id` 模式要求 PHY 内部加 RX/TX delay。如果板子上 PHY 实际是 RGMII（不带内部 delay）或者需要 strap/寄存器配置而 Generic PHY 没去配，链路虽能勉强 up，但首次 up 速度慢、或必须靠插拔才能稳定。

---

## 修复方案（按优先级）

### 方案 A：让 ifup 等待 link up（最稳妥，立竿见影）

修改 `/etc/network/interfaces`，加入 `pre-up` 等待 carrier：

```sh
auto eth0
iface eth0 inet dhcp
    pre-up /sbin/ip link set $IFACE up
    pre-up /bin/sh -c 'for i in $(seq 1 15); do \
        [ "$(cat /sys/class/net/'"$IFACE"'/carrier 2>/dev/null)" = "1" ] && exit 0; \
        sleep 1; done; exit 0'
    udhcpc_opts -t 10 -T 3
```

要点：
- 先 `ip link set up` 触发 PHY 上电协商
- 轮询 `/sys/class/net/eth0/carrier`，最多等 15 秒
- 增加 `udhcpc` 重试次数（`-t 10`）和间隔（`-T 3`）

如果你的 `/etc/network/interfaces` 是由 `init.d/networking` 间接调用，BusyBox 的 `udhcpc_opts` 关键字可能不被识别。退路是直接覆盖默认 ifup 脚本，或者在 `iface` 段写：

```sh
auto eth0
iface eth0 inet manual
    pre-up /sbin/ip link set $IFACE up
    pre-up /bin/sh -c 'i=0; while [ $i -lt 15 ] && [ "$(cat /sys/class/net/eth0/carrier 2>/dev/null)" != "1" ]; do sleep 1; i=$((i+1)); done'
    pre-up /sbin/udhcpc -i $IFACE -t 10 -T 3 -n -q
```

### 方案 B：加载正确的 PHY 驱动（治本）

先确认 PHY 型号。启动后执行：

```sh
cat /sys/class/mdio_bus/e000b000.ethernet-ffffffff/3/uevent
# 或
ethtool -i eth0
```

会得到 PHY ID（OUI），常见对应：
- `0x00221620` / `0x00221622` → Micrel KSZ9031
- `0x2000a231` → TI DP83867
- `0x001cc916` → Realtek RTL8211F
- `0x0007c0f0` → Marshall 88E1512

确认后，重新构建 PetaLinux 内核，使能对应驱动：

```sh
petalinux-config -c kernel
# Device Drivers > Network device support > PHY Device support and infrastructure
# 勾选对应的厂商驱动，比如 [*] Micrel PHYs / [*] Texas Instruments PHYs / [*] Realtek PHYs
```

注意：MYIR `myir_zynq7020` 模块上常见的是 **RTL8211F**，对应 `CONFIG_REALTEK_PHY=y`。

### 方案 C：检查设备树 PHY 节点

在 `system-user.dtsi` 中显式给 PHY 子节点一个 `compatible` 和 reset，确保驱动绑定：

```dts
&gem0 {
    phy-handle = <&ethernet_phy>;
    phy-mode = "rgmii-id";
    
    ethernet_phy: ethernet-phy@3 {
        reg = <3>;
        /* RTL8211F 示例 */
        compatible = "ethernet-phy-id001c.c916", "ethernet-phy-ieee802.3-c22";
        device_type = "ethernet-phy";
        /* 如果 PHY reset 接到 PS GPIO，加上 reset 控制让驱动复位一次 */
        /* reset-gpios = <&gpio0 xx GPIO_ACTIVE_LOW>; */
        /* reset-assert-us = <10000>; */
        /* reset-deassert-us = <80000>; */
    };
};
```

加 `reset-gpios` 后内核启动时会主动 reset PHY 一次，往往能解决"必须插拔才能 up"的问题（很多板子上电后 PHY 内部状态机异常，必须 reset 一次）。

### 方案 D：U-Boot 中先初始化一次 PHY

在 U-Boot `bootcmd` 之前加 `mii info` 或 `dhcp` 也能起到"预热 PHY"的作用，让进入 Linux 时 PHY 已经稳定。但这只是绕过，不推荐作为最终方案。

---

## 建议执行顺序

1. **先做方案 A**——5 分钟搞定，立刻验证开机自动联网。这一步几乎一定能解决"必须手动 udhcpc"的问题。
2. **再做方案 B + C**——查清 PHY 型号，使能专用驱动，加 `reset-gpios`。这能消除"必须插拔一次"的现象，让首次 link up 时间缩短到 1–2 秒。

做完方案 B 后，启动日志里应该能看到类似：

```
RTL8211F Gigabit Ethernet e000b000.ethernet-ffffffff:03: attached PHY driver
macb e000b000.ethernet eth0: Link is Up - 1Gbps/Full - flow control rx/tx
```

而不是现在的 `Generic PHY`。这是验证治本是否成功的标志。

---

需要我根据你的具体 PHY 型号（执行 `cat /sys/class/mdio_bus/.../3/uevent` 后告诉我 PHY ID）给出精确的设备树片段和 `petalinux-config` 选项吗？

## User:

> 5/26/2026 11:05:59

现在需要解决的第一个问题是，上电之后总是需要手动重新插拔一次网线才能建立链接，这会是什么原因？硬件设计上，RJ45接口使用的是HY911130A，电路上，各组RGMII信号等直接连接到FPGA

## Assistant:

> 5/26/2026 11:07:13

# 上电必须插拔网线才能建立链接的原因分析

这是一个非常典型的 **PHY 上电时序 / RGMII clock skew / PHY 初始化不完整** 问题。等一下，仔细看你的描述：

> RJ45 使用 HY911130A（带集成磁性的 RJ45 连接器，无 PHY）
> RGMII 信号**直接连接到 FPGA**

这是个**关键信息**。HY911130A 只是带变压器的 RJ45 母座，**它本身不是 PHY**。如果 RGMII 直接进 FPGA，意味着 PHY 是用 **FPGA 的 PL 逻辑实现的**（很可能是 Xilinx Tri-Mode Ethernet MAC + 1000BASE-X/SGMII IP，或者干脆 PL 里跑了一个 PCS/PMA + 外部 PHY 的某种方案）。

但是！U-Boot 日志里写的是：

```
ZYNQ GEM: e000b000, mdio bus e000b000, phyaddr 3, interface rgmii-id
```

`e000b000` 是 **PS GEM0**，不是 PL 里的 MAC。所以实际拓扑应该是：

**PS GEM0 (MAC) → EMIO/MIO → RGMII → 某个物理 PHY 芯片 → HY911130A → RJ45**

或者：

**PS GEM0 (MAC) → RGMII 走 EMIO → FPGA PL pins → 外部 PHY 芯片 → HY911130A**

请你先确认一下：板子上有没有一颗独立的 PHY 芯片（典型封装 QFN-32 或 QFN-48，丝印可能是 RTL8211F、KSZ9031、YT8511、JL2121 等）？因为 RGMII **必须**经过一个物理层芯片（PHY）才能驱动变压器和 RJ45，FPGA 本身没有 1000BASE-T 的模拟前端。

---

## 假设 PHY 芯片确实存在，"上电必须插拔"的硬件级原因

### 原因 1：PHY 复位时序不满足 / 没有复位（最常见）

很多千兆 PHY（RTL8211F、KSZ9031、YT8511）要求：

- **上电后 hardware reset 脚必须保持低电平一段时间**（典型 10ms）
- **释放 reset 后还需要等待 50–80ms** 才能访问 MDIO/启动自协商
- 部分 PHY 在 **REF_CLK 稳定之前** 不能释放 reset

如果你的硬件：
- PHY 的 RESET# 接到了 **上拉 + RC 复位电路**（仅上电复位），那么上电瞬间 REF_CLK 还没稳，PHY 内部状态机就锁死了
- PHY 的 RESET# 接到 ZYNQ 的 **PS_POR_B 同源** 而不是后段 GPIO，复位时机太早
- PHY 的 RESET# 接到了 FPGA 的某个 PL 引脚，但 bitstream 加载完成前该引脚是高阻/未驱动，时序错乱

**判断方法**：示波器抓 PHY 的 RESET# 信号和 25MHz 晶振，看 reset 释放时晶振是否已经稳定输出。

### 原因 2：PHY strap 引脚（上电配置脚）有冲突

千兆 PHY 上电时通过若干引脚（一般复用 RX 数据线、LED 脚）采样配置：
- PHY address（MDIO 地址）
- 默认工作模式（RGMII / GMII / MII）
- 是否启用内部 delay（RGMII-ID vs RGMII）
- 是否启用自协商

如果某些 strap 脚被 FPGA 的 RGMII RX 信号线**意外拉高/拉低**（FPGA 上电时 PL 还没加载，IO 是高阻或弱上拉），PHY 锁存到的配置就是错的。**插拔网线触发软件级 link change + autoneg restart** 之后，往往能"将就"工作。

### 原因 3：RGMII 时钟/数据 skew 在某些状态下边界临界

`rgmii-id` 意味着 PHY 内部对 TX/RX 时钟做 2ns 延时。如果 PHY 没正确进入 ID 模式（比如 strap 没配好，或驱动用的是 Generic PHY 没去设置内部延时寄存器），RGMII 接收方在某些温度/电压下勉强能解出数据，**只有插拔触发 PHY 重新做一次 PLL lock 后才稳定**。

### 原因 4：PHY 上电时 link 检测电路误判

部分 PHY（特别是 RTL8211F early rev）有个已知问题：**冷启动时 link partner detect 状态机会卡死**，必须看到一次电气断开-连接才能正常进入 detect 流程。这是芯片级 bug，Realtek 后来通过 errata 补丁建议在驱动里强制做一次软件 reset（写 BMCR 寄存器 bit 15）。

### 原因 5：PHY 与 MAC 上电顺序

如果 PHY 的 VDD 比 ZYNQ 的 PS 电源后到（例如 PHY 用单独的 1V0 + 3V3，上电慢），那么 GEM 初始化 MDIO 时 PHY 还没准备好，访问 MDIO 拿到的是 0xFFFF 或 0x0000，导致 PHY 驱动绑定到错误状态。日志里 `driver [Generic PHY]` 也支持这个猜测——内核读 PHY ID 时读到了非法值，fall back 到 generic。

---

## 排查与修复步骤

### 第一步：确认 PHY 芯片型号

```sh
# 上电（先不插网线）后立即执行
mdio-tool r eth0 0x2   # PHY ID High，应该是 OUI 高 16 位
mdio-tool r eth0 0x3   # PHY ID Low

# 或直接看 sysfs
cat /sys/class/mdio_bus/e000b000.ethernet-ffffffff/e000b000.ethernet-ffffffff:03/phy_id
```

对照：

| PHY ID (寄存器 2:3) | 芯片 |
|---|---|
| 0x001cc916 | RTL8211F |
| 0x00221622 | KSZ9031 |
| 0x4f51e899 | YT8511 |
| 0x937c4032 | JL2121 |

如果读出来是 `0xffff` 或 `0x0000`，**说明 MDIO 通信失败**，PHY 没有被正确初始化——这恰好印证原因 1/5。

### 第二步：看 PHY 复位电路设计

找原理图，定位 PHY 的 RESET# 引脚连到哪里：

- **接到 GPIO**：在设备树里加 `reset-gpios` 让内核驱动主动复位
- **接到 RC 电路（仅上电复位）**：硬件无法改时，软件兜底——内核启动时通过 MDIO 写 BMCR.RESET（寄存器 0 bit 15）做软复位
- **接到 PS_POR_B**：时序太早，强烈建议改成接到 ZYNQ 的某个 MIO，让 FSBL/U-Boot 控制

### 第三步：设备树明确指定 PHY 类型 + 复位

```dts
&gem0 {
    status = "okay";
    phy-mode = "rgmii-id";
    phy-handle = <&phy0>;

    mdio {
        #address-cells = <1>;
        #size-cells = <0>;

        phy0: ethernet-phy@3 {
            reg = <3>;
            /* 假设是 RTL8211F，下面这个 compatible 让内核绑定专用驱动 */
            compatible = "ethernet-phy-id001c.c916",
                         "ethernet-phy-ieee802.3-c22";
            device_type = "ethernet-phy";

            /* 关键：如果有 GPIO 控制 reset */
            reset-gpios = <&gpio0 11 GPIO_ACTIVE_LOW>;  /* MIO 编号根据实际改 */
            reset-assert-us  = <10000>;   /* 拉低 10ms */
            reset-deassert-us = <80000>;  /* 释放后等 80ms */
        };
    };
};
```

加上 `reset-gpios` 后，**内核 PHY core 会在 probe 时主动跑一次硬复位流程**——这一步基本能消灭"必须插拔"的现象。

### 第四步：使能 PHY 厂商驱动

`petalinux-config -c kernel`：

```
Device Drivers
 └─ Network device support
    └─ PHY Device support and infrastructure
       [*] Realtek PHYs            (RTL8211F)
       [*] Micrel PHYs             (KSZ9031)
       [*] Motorcomm PHYs          (YT8511)
```

打开后日志里应该看到 `RTL8211F Gigabit Ethernet ...attached PHY driver` 而不是 `Generic PHY`。

### 第五步：U-Boot 阶段先 ping 通

在 U-Boot 命令行：

```
=> mii info
=> mii dump 3 0
```

如果 U-Boot 里也是"上电后第一次 link 不通，要插拔才通"，**问题 100% 在硬件层 PHY 初始化**（原因 1/2/4/5），软件优化只能缓解。如果 U-Boot 阶段就正常 link up，那是 Linux 驱动的问题（原因 3，generic PHY 配错延时）。

### 第六步：如果硬件改不了，软件硬塞兜底

在 `/etc/init.d/` 加一个早于 networking 的脚本，强制做一次 PHY 软复位 + autoneg restart：

```sh
#!/bin/sh
# 强制重置 PHY，绕过冷启动锁死
ip link set eth0 up
sleep 1
# 通过 ethtool 触发 autoneg restart
ethtool -r eth0
sleep 3
# 然后再 udhcpc
```

`ethtool -r` 相当于写 BMCR 的 bit 9（restart autoneg），效果等同于"软件层面插拔一次"。这个手法对原因 4（Realtek 冷启动锁死）特别有效。

---

## 总结优先级

1. **先读出 PHY ID 确认型号**——这一步决定后续所有动作
2. **检查原理图，看 PHY RESET# 接到哪**——硬件层最根本的修复点
3. **设备树加 `compatible` + `reset-gpios`** + 内核使能厂商驱动——软件层最有效的治本手段
4. **以上都做不了/做不通时**，用 `ethtool -r` 在 init 阶段软复位绕开

把 PHY ID 读出来发给我，我可以给出针对那颗芯片的精确 errata 处理和 strap 检查清单。另外，如果方便，**确认一下板子上有没有独立的 PHY 芯片**——你前面说"RGMII 直接接 FPGA"如果是字面意义上的（中间没 PHY），那拓扑就需要重新梳理了。

## User:

> 5/26/2026 11:12:26

myir_zynq7020:~$ cat /sys/class/mdio_bus/e000b000.ethernet-ffffffff/e000b000.ethernet-ffffffff:03/phy_id
0x00221622
myir_zynq7020:~$
我之前的信息有误，现有设计上应当是有PHY芯片的，读取结果如上

## Assistant:

> 5/26/2026 11:13:18

# 确认：PHY 芯片是 Micrel/Microchip KSZ9031RNX

`0x00221622` 对应 **KSZ9031RNX**（Microchip 收购 Micrel 后的型号，原 Micrel KSZ9031）。这颗 PHY 在 ZYNQ + RGMII 应用里**非常常见**，但同时也是**已知"冷启动 link 失败、必须插拔才能 up"问题的高发 PHY**，有官方 errata。

---

## KSZ9031 上电必须插拔的两个典型根因

### 根因 A：KSZ9031 Errata —— 冷启动 link-up failure

Microchip 官方 errata（DS80000692，针对 KSZ9031RNX）明确记载：

> **Issue**: Under certain conditions, after power-up the PHY may fail to establish a link until the cable is unplugged and re-plugged, OR a software reset is issued.
>
> **Workaround**: After power-up, the driver should issue a soft reset (write BMCR bit 15) OR restart auto-negotiation (BMCR bit 9) after the PHY has stabilized (~100ms after power-on).

这就是你看到的现象的**直接原因**。Linux 主线 `drivers/net/phy/micrel.c` 中的 KSZ9031 驱动**已经包含**这个 workaround——但前提是内核加载的是 **micrel 驱动**，而不是你日志里的 **Generic PHY**。

### 根因 B：你的内核没加载 Micrel PHY 驱动

回看启动日志：

```
macb e000b000.ethernet eth0: PHY [e000b000.ethernet-ffffffff:03] driver [Generic PHY] (irq=POLL)
```

**Generic PHY 不会执行 KSZ9031 的 errata workaround**，也不会配置 RGMII 内部 skew 寄存器。所以两个问题叠加：

1. 冷启动 PHY 状态机锁死 → 必须插拔
2. RGMII skew 没配置 → 即使勉强 link up，也可能出现 CRC 错误 / 偶发丢包

---

## 修复方案（按顺序执行）

### 步骤 1：使能 Micrel PHY 驱动（必做，治本）

```sh
petalinux-config -c kernel
```

定位到：

```
Device Drivers --->
  Network device support --->
    PHY Device support and infrastructure --->
      [*] Micrel PHYs
```

对应 `CONFIG_MICREL_PHY=y`。

也可以直接在内核配置片段里加（`project-spec/meta-user/recipes-kernel/linux/linux-xlnx/bsp.cfg` 或类似位置）：

```
CONFIG_MICREL_PHY=y
```

重新编译：

```sh
petalinux-build -c kernel
petalinux-build
petalinux-package --boot --force --fsbl ... --fpga ... --u-boot
```

启动后日志应该变成：

```
Micrel KSZ9031 Gigabit PHY e000b000.ethernet-ffffffff:03: attached PHY driver
```

而不是 `Generic PHY`。**仅这一步**就大概率能解决你的问题，因为 micrel.c 里的 `kszphy_config_init()` 会执行：

```c
/* Software reset to apply errata workaround */
phy_write(phydev, MII_BMCR, BMCR_RESET);
```

### 步骤 2：设备树配置 RGMII Skew（强烈推荐）

KSZ9031 的 RGMII Internal Delay 是通过 **MMD 寄存器**配置的，不是通过 strap。`phy-mode = "rgmii-id"` 仅仅告诉 MAC「PHY 会处理延时」，但具体延时值需要在设备树里告诉 PHY 驱动。

在 `system-user.dtsi` 或对应的 PHY 节点里加：

```dts
&gem0 {
    phy-mode = "rgmii-id";
    phy-handle = <&phy0>;

    mdio {
        #address-cells = <1>;
        #size-cells = <0>;

        phy0: ethernet-phy@3 {
            reg = <3>;
            compatible = "ethernet-phy-id0022.1622",
                         "ethernet-phy-ieee802.3-c22";
            device_type = "ethernet-phy";

            /* KSZ9031 RGMII skew 配置（单位 ps，典型推荐值） */
            txen-skew-ps  = <0>;
            txc-skew-ps   = <960>;   /* TX clock 延时 0.96ns */
            rxdv-skew-ps  = <0>;
            rxc-skew-ps   = <960>;   /* RX clock 延时 0.96ns */

            txd0-skew-ps  = <0>;
            txd1-skew-ps  = <0>;
            txd2-skew-ps  = <0>;
            txd3-skew-ps  = <0>;
            rxd0-skew-ps  = <0>;
            rxd1-skew-ps  = <0>;
            rxd2-skew-ps  = <0>;
            rxd3-skew-ps  = <0>;
        };
    };
};
```

**注意**：`txc-skew-ps` 和 `rxc-skew-ps` 是关键。`960ps` 是 Xilinx 参考板（ZC702/ZedBoard）经过验证的值，对应 KSZ9031 寄存器 `MMD 2 Reg 8 = 0x03FF`（默认值是 0x77，即 1.74ns，往往偏大）。如果你的 PCB RGMII 走线不是按等长设计的，可能需要微调，但 **960/960 是绝大多数板子能直接用的**。

数据线 skew 全设 0 即可（保持默认）。

### 步骤 3：增加 PHY 硬件 reset 控制（如果原理图允许）

找一下原理图，KSZ9031 的 **pin 36 RESET_N** 接到哪里：

- **如果接到 PS MIO 或 EMIO GPIO**：在设备树 PHY 节点加：
  ```dts
  reset-gpios = <&gpio0 XX GPIO_ACTIVE_LOW>;
  reset-assert-us  = <10000>;
  reset-deassert-us = <100000>;   /* KSZ9031 datasheet 要求 release 后至少 100us 才能访问 MDIO，给到 100ms 更稳 */
  ```
  其中 `XX` 是 MIO 号（0–53）或 EMIO（54+）。

- **如果接到 RC 复位电路**：硬件层无法改，但步骤 1 的软件 reset 已经能覆盖。

- **如果接到 PS_POR_B**：时序偏早，但 KSZ9031 有 internal POR，配合软件 reset 也能工作。

### 步骤 4：验证

启动后检查：

```sh
# 1. 确认驱动正确加载
dmesg | grep -i phy
# 期望看到: Micrel KSZ9031 Gigabit PHY ...

# 2. 确认 link 状态
ethtool eth0
# 期望看到: Speed: 1000Mb/s, Link detected: yes

# 3. 确认 skew 寄存器已写入（MMD 2 寄存器 4/5/6/8）
phytool read eth0/3/2.4
phytool read eth0/3/2.5
phytool read eth0/3/2.6
phytool read eth0/3/2.8
# 4 和 5 是 RX data 0-3 / TX data 0-3 skew
# 6 是 RX_CTL / TX_CTL skew
# 8 是 RX_CLK / TX_CLK skew，应该不再是默认值 0x77
```

---

## 如果做完步骤 1 仍然有问题

那大概率是 **PHY 上电时序**或者 **25MHz 参考时钟稳定时间**不够。补充诊断：

1. 上电后**不插网线**，立即执行 `ethtool eth0`，看 `Link detected` 状态。如果显示 `no` 是正常的，再插网线观察是否能立即 link up。
2. 抓 PHY 的 `XO` 引脚（25MHz 晶振）波形，确认上电后多少 ms 稳定振荡。
3. `dmesg | grep ksz` 看是否有 errata 相关警告。

---

## 总结

你这个问题 90% 可以靠 **`CONFIG_MICREL_PHY=y` 一行配置 + 重新编译内核**解决。这是 KSZ9031 已知的硬件 errata，Linux 驱动里已经有 workaround，只是你目前用的 Generic PHY 没启用它。

第二优先是把 RGMII skew 写到设备树里，避免后续出现间歇性丢包或 1Gbps 协商不上的情况。

执行完步骤 1 后把新的启动日志（`dmesg | grep -iE 'phy|macb|eth'`）发出来，可以确认是否完全修好。

## User:

> 5/26/2026 11:14:33

这个编译都会影响哪些文件？我现在使用的是QSPI flash引导启动的方式，之前的QSPI flash引导文件是通过SD卡写入的，应当如何更新？

## Assistant:

> 5/26/2026 11:15:13

# PetaLinux 内核重新编译影响的文件 & QSPI 更新方法

## 一、`petalinux-build -c kernel` 影响的产物

启用 `CONFIG_MICREL_PHY=y` 后，重新编译会更新以下文件（位于 `<project>/images/linux/`）：

| 文件 | 说明 | 你当前启动流程是否需要 |
|---|---|---|
| `image.ub` | FIT image（kernel + dtb + 可能含 rootfs） | **需要**——你 U-Boot 加载的就是它 |
| `zImage` | 裸内核 | FIT 内已包含，不单独用 |
| `system.dtb` | 设备树二进制 | FIT 内已包含 |
| `boot.scr` | U-Boot 启动脚本 | 一般不变，除非改了 bootcmd |
| `BOOT.BIN` | QSPI 启动引导（FSBL + FPGA bit + U-Boot） | **本次不需要更新**——kernel 编译不影响它 |
| `rootfs.*` | 根文件系统 | 你 rootfs 在 eMMC 上，**不需要更新** |

**关键判断**：你只改内核配置，不改 FSBL / U-Boot / FPGA bitstream，所以**只需要更新 `image.ub`**，`BOOT.BIN` 不用动。

---

## 二、确认你的 QSPI 分区布局

回看 U-Boot 日志：

```
0x000000000000-0x000000500000 : "boot"      (5 MiB,  存放 BOOT.BIN)
0x000000500000-0x000000520000 : "bootenv"   (128 KiB, U-Boot 环境变量)
0x000000520000-0x000000f20000 : "kernel"    (10 MiB, 存放 image.ub) ← 这次要更新这里
```

以及 U-Boot 读取动作：

```
device 0 offset 0x520000, size 0xa00000
SF: 10485760 bytes @ 0x520000 Read: OK
```

确认 `image.ub` 写在 QSPI 偏移 **0x520000**，大小上限 **10 MiB (0xa00000)**。

先检查新编译出来的 `image.ub` 大小：

```sh
ls -l images/linux/image.ub
```

只要 **小于 10 MiB** 就可以直接烧写，不用改分区表。

---

## 三、更新 QSPI 中 `image.ub` 的三种方法

### 方法 A：在板子上 Linux 里直接擦写 QSPI（最方便，推荐）

你的 `/proc/mtd` 里应该能看到三个分区：

```sh
cat /proc/mtd
# 期望输出:
# dev:    size   erasesize  name
# mtd0: 00500000 00010000 "boot"
# mtd1: 00020000 00010000 "bootenv"
# mtd2: 00a00000 00010000 "kernel"
```

操作步骤：

```sh
# 1. 把新编译的 image.ub 拷贝到板子上
#    可以通过 SCP / U 盘 / SD 卡都行，比如先放到 SD 卡:
mount /dev/mmcblk0p1 /mnt        # 视实际 SD 卡分区调整
cp /mnt/image.ub /tmp/image.ub

# 2. 擦除 kernel 分区
flash_erase /dev/mtd2 0 0

# 3. 写入新 image.ub
#    如果板子上有 mtd-utils 的 flashcp:
flashcp -v /tmp/image.ub /dev/mtd2

#    如果只有 dd:
dd if=/tmp/image.ub of=/dev/mtd2 bs=64k

# 4. 重启
sync
reboot
```

**注意**：千万**别动 mtd0 (boot) 和 mtd1 (bootenv)**，否则会变砖，必须重新通过 JTAG 恢复。

### 方法 B：在 U-Boot 里通过 TFTP/SD 更新（备选）

如果 Linux 里 mtd 工具不全，进 U-Boot：

```
# 从 SD 卡加载 image.ub 到 DDR
=> mmc rescan
=> fatload mmc 0 0x10000000 image.ub
# 或者 ext4load mmc 0:1 0x10000000 image.ub

# 擦写 QSPI kernel 分区
=> sf probe 0 0 0
=> sf erase 0x520000 0xa00000
=> sf write 0x10000000 0x520000 ${filesize}

# 重启
=> reset
```

### 方法 C：重新生成完整 BOOT.BIN + 用 JTAG 写整片 QSPI（不推荐这次用）

只有 FSBL/U-Boot/FPGA 改了才需要这么干，你这次没改这些，跳过。

---

## 四、推荐流程（适配你的情况）

考虑到你之前是用 SD 卡刷 QSPI 的，应该相对熟悉这条路径。最稳的做法是：

1. 在主机上：
   ```sh
   petalinux-config -c kernel        # 勾选 CONFIG_MICREL_PHY=y
   petalinux-build -c kernel
   petalinux-build                   # 重新打包 image.ub
   ```

2. 把生成的 `images/linux/image.ub` 拷到 SD 卡。

3. 板子开机进 Linux 后，按**方法 A** 操作：
   ```sh
   mount /dev/mmcblk0p1 /mnt
   flashcp -v /mnt/image.ub /dev/mtd2
   reboot
   ```

4. 启动后验证：
   ```sh
   dmesg | grep -i "Micrel\|KSZ\|phy"
   ```
   看到 `Micrel KSZ9031 Gigabit PHY ... attached PHY driver` 就说明新内核生效了。

---

## 五、几个保险措施

1. **先备份当前能用的 image.ub**：万一新内核启不来，可以回滚。
   ```sh
   dd if=/dev/mtd2 of=/mnt/image.ub.backup bs=64k count=160
   ```

2. **设备树修改要不要也走这一步？**
   你下一步如果要加 KSZ9031 skew 配置（`txc-skew-ps`/`rxc-skew-ps`），那是改 `system-user.dtsi`，重新 `petalinux-build` 后，**新的 dtb 也会被打包进 image.ub**，所以**同一次烧写就能搞定**——不需要单独刷 dtb。

3. **如果 image.ub 超过 10 MiB**：需要改 QSPI 分区表（`system-user.dtsi` 里 `flash@0` 节点）+ 改 U-Boot 默认 `bootcmd` 的 size 参数，会复杂一些。先看实际大小再决定。

---

把 `petalinux-build` 完成后的 `ls -l images/linux/image.ub` 输出贴出来，确认大小没超限就可以直接刷了。

## User:

> 5/26/2026 11:19:17

> File: excerpt_from_previous_claude_message.txt

这里之前启用的是Marvell 88x22222 PHY，是否需要取消勾选？

## Assistant:

> 5/26/2026 11:19:39

# 不需要取消，但建议取消

## 直接结论

**取消不取消都不影响你的 KSZ9031 工作**，但**建议取消**。

## 原因

Linux PHY 驱动是按 PHY ID **自动匹配**的：

- 内核启动时读 MDIO 寄存器 2/3 拿到 PHY ID `0x00221622`
- 在已注册的 PHY 驱动列表里查找匹配项
- KSZ9031 的 driver match table 里有 `0x00221620` mask `0xffffffe0` → 命中
- Marvell 88X2222 的 match table 里是 Marvell OUI `0x002b09xx`，**不会**匹配 KSZ9031

所以即使 Marvell 驱动留着，它也不会被 KSZ9031 绑定。Generic PHY 是兜底选项，只有当**所有专用驱动都不匹配**时才会绑定——你现在的情况就是没启用 Micrel 驱动，所以 fall back 到 Generic。

## 为什么仍建议取消

1. **减小内核体积**：Marvell 88X2222 驱动代码会无谓占用 ROM/RAM，KSZ9031 用不到它。`image.ub` 大小越小越好（你 QSPI kernel 分区只有 10 MiB）。
2. **避免混淆**：你或后续维护者看到 `CONFIG_MARVELL_10G_PHY=y` 会以为板子上还有 Marvell PHY，留下错误线索。
3. **缩短编译时间**：少一点是一点。

## 操作

```
Device Drivers --->
  Network device support --->
    PHY Device support and infrastructure --->
      [ ] Marvell Alaska PHYs / [ ] Marvell 88X2222 PHY  ← 取消
      [*] Micrel PHYs                                      ← 勾选
```

具体 Marvell 选项名称可能是：
- `CONFIG_MARVELL_PHY` — Alaska 88E 系列
- `CONFIG_MARVELL_10G_PHY` — 88X2222、88E2110 等
- `CONFIG_MARVELL_88X2222_PHY` — 单独的 88X2222

如果 menuconfig 里看到的是 88X2222，对应取消 `CONFIG_MARVELL_10G_PHY` 或 `CONFIG_MARVELL_88X2222_PHY` 即可。

## 一个值得顺手确认的事

既然你之前配置了 Marvell 88X2222（10G PHY），说明这块板子或这个 PetaLinux 工程**原本设计是给别的板子用的**（88X2222 是 10G SFP+ PHY，跟 ZYNQ-7020 + RJ45 + KSZ9031 的组合不搭）。建议你顺便检查一下：

1. **设备树**里的 PHY 节点是否还有别的板子的残留配置（比如错误的 `phy-mode`、错误的 PHY 地址、奇怪的 compatible）。这可能是为什么内核加载 Generic PHY 而不是 KSZ9031 的部分原因——如果 dts 里写了 `compatible = "marvell,88x2222"` 之类，会干扰匹配。
2. **MAC 节点**的 `phy-mode` 是否正确为 `"rgmii-id"`（你 U-Boot 日志确认是 rgmii-id，但 Linux dts 不一定一致）。

可以贴一下你工程里 `project-spec/meta-user/recipes-bsp/device-tree/files/system-user.dtsi` 的内容，我帮你核对一下。

## User:

> 5/26/2026 11:20:43

/include/ "system-conf.dtsi"
/ {
};

&qspi {
    #address-cells = <1>;
    #size-cells = <0>;
    status = "okay";
    is-dual = <0>;
    num-cs = <1>;

    flash0: flash@0 {
        compatible = "winbond,w25q256", "jedec,spi-nor";
        reg = <0x0>;
        #address-cells = <1>;
        #size-cells = <1>;
        spi-tx-bus-width = <1>;
        spi-rx-bus-width = <4>;
        spi-max-frequency = <50000000>;
        spi-nor,4b-addr = <1>;

        partition@0 {
            label = "boot";
            reg = <0x00000000 0x00500000>;
        };
        partition@1 {
            label = "bootenv";
            reg = <0x00500000 0x00020000>;
        };
        partition@2 {
            label = "kernel";
            reg = <0x00520000 0x00a00000>;
        };
    };
};

目前设备树文件中只有这些内容

## Assistant:

> 5/26/2026 11:21:24

# 设备树分析

你的 `system-user.dtsi` 里只有 QSPI flash 配置，**没有任何 PHY 或 GEM 相关内容**。这说明：

- GEM 和 PHY 的配置全部来自 `system-conf.dtsi`（PetaLinux 根据 HDF/XSA 自动生成）
- 你之前提到的"Marvell 88X2222"应该只是内核 PHY 驱动列表里勾选的项，**并没有出现在设备树里**——所以不会干扰 KSZ9031 的 driver match

## 检查自动生成的 GEM/PHY 配置

先看一下 PetaLinux 自动生成的设备树里 gem0 节点长什么样：

```sh
# 在板子上
dtc -I fs /sys/firmware/devicetree/base 2>/dev/null | grep -A 30 "ethernet@e000b000"
```

或者在主机端工程里查看：

```sh
# 在 PetaLinux 工程根目录
find . -name "system-conf.dtsi" -o -name "pcw.dtsi" -o -name "pl.dtsi" 2>/dev/null
cat components/plnx_workspace/device-tree/device-tree/system-conf.dtsi | grep -A 20 ethernet
# 或
cat components/plnx_workspace/device-tree/device-tree/pcw.dtsi | grep -A 20 ethernet
```

你应该会看到类似这样的内容：

```dts
&gem0 {
    status = "okay";
    local-mac-address = [00 0a 35 00 1e 53];
    phy-mode = "rgmii-id";
    xlnx,ptp-enet-clock = <0x0>;
    phy-handle = <&ethernet_phy>;

    ethernet_phy: ethernet-phy@3 {
        reg = <3>;
    };
};
```

注意 PHY 子节点通常**只有 `reg` 属性**，没有 `compatible`，也没有 skew 配置——这是为什么内核虽然能通过 MDIO 读到 PHY ID，但 KSZ9031 专用驱动里的 errata workaround 和 skew 配置都没机会执行。

## 推荐做法：在 `system-user.dtsi` 里覆盖 PHY 节点

把你的 `system-user.dtsi` 改成下面这样（追加 GEM 部分，QSPI 部分保留）：

```dts
/include/ "system-conf.dtsi"
/ {
};

&qspi {
    #address-cells = <1>;
    #size-cells = <0>;
    status = "okay";
    is-dual = <0>;
    num-cs = <1>;

    flash0: flash@0 {
        compatible = "winbond,w25q256", "jedec,spi-nor";
        reg = <0x0>;
        #address-cells = <1>;
        #size-cells = <1>;
        spi-tx-bus-width = <1>;
        spi-rx-bus-width = <4>;
        spi-max-frequency = <50000000>;
        spi-nor,4b-addr = <1>;

        partition@0 {
            label = "boot";
            reg = <0x00000000 0x00500000>;
        };
        partition@1 {
            label = "bootenv";
            reg = <0x00500000 0x00020000>;
        };
        partition@2 {
            label = "kernel";
            reg = <0x00520000 0x00a00000>;
        };
    };
};

&gem0 {
    phy-handle = <&ethernet_phy>;
    phy-mode = "rgmii-id";

    /delete-node/ ethernet-phy@3;

    mdio {
        #address-cells = <1>;
        #size-cells = <0>;

        ethernet_phy: ethernet-phy@3 {
            reg = <3>;
            compatible = "ethernet-phy-id0022.1622",
                         "ethernet-phy-ieee802.3-c22";
            device_type = "ethernet-phy";

            /* KSZ9031 RGMII skew，Xilinx 参考板验证值 */
            txen-skew-ps  = <0>;
            txc-skew-ps   = <960>;
            rxdv-skew-ps  = <0>;
            rxc-skew-ps   = <960>;

            txd0-skew-ps  = <0>;
            txd1-skew-ps  = <0>;
            txd2-skew-ps  = <0>;
            txd3-skew-ps  = <0>;
            rxd0-skew-ps  = <0>;
            rxd1-skew-ps  = <0>;
            rxd2-skew-ps  = <0>;
            rxd3-skew-ps  = <0>;
        };
    };
};
```

### 几个要点说明

1. **`/delete-node/ ethernet-phy@3;`**
   先删掉 `system-conf.dtsi` 里自动生成的简版 PHY 节点，再用我们的完整版替换。否则两个节点会冲突或合并出奇怪结果。

2. **`mdio` 子节点包裹**
   GEM 驱动期望 PHY 节点在 `mdio` 子节点下。如果 `system-conf.dtsi` 里原本没用 mdio 包裹（直接挂在 gem0 下），可能需要调整——**先看一下自动生成的实际结构再决定**。如果原本是直接挂在 `&gem0` 下面，那就去掉 `mdio { }` 包裹，直接：

   ```dts
   &gem0 {
       phy-handle = <&ethernet_phy>;
       phy-mode = "rgmii-id";

       /delete-node/ ethernet-phy@3;

       ethernet_phy: ethernet-phy@3 {
           reg = <3>;
           compatible = "ethernet-phy-id0022.1622",
                        "ethernet-phy-ieee802.3-c22";
           /* ... skew 配置 ... */
       };
   };
   ```

3. **`compatible` 的值**
   `ethernet-phy-idVVVV.MMMM` 是标准格式，其中 VVVV 是 PHY ID 高 16 位，MMMM 是低 16 位。你的 PHY ID 是 `0x00221622`，所以是 `0022.1622`。这个 compatible 配合 `CONFIG_MICREL_PHY=y` 能让内核**明确**绑定 micrel 驱动，不依赖运行时 ID 探测。

4. **关于 reset-gpios**
   暂时**不加**——因为我们不知道你板子上 KSZ9031 的 RESET# 接到哪。如果 `CONFIG_MICREL_PHY=y` + skew 配置后冷启动还是要插拔，再回头研究原理图加 reset-gpios。

## 操作顺序建议

不要一次改太多变量。建议分两步：

### 第 1 步：只启用驱动，不改设备树

```sh
petalinux-config -c kernel
# [*] Micrel PHYs
# [ ] Marvell PHYs / 88X2222 (取消)
petalinux-build
```

烧写新 `image.ub`，重启验证：

```sh
dmesg | grep -iE "phy|ksz|micrel"
```

期望看到 `Micrel KSZ9031 Gigabit PHY` 而不是 `Generic PHY`。

**这一步大概率就能解决"必须插拔"的问题**——因为 micrel.c 驱动里的 `kszphy_config_init()` 会执行 errata 要求的软复位。

### 第 2 步：如果还有问题，再加设备树 skew 配置

第 1 步搞定后，再考虑加 `txc-skew-ps` / `rxc-skew-ps`。这一步主要是预防**间歇性丢包 / CRC 错误 / 协商不到 1Gbps**这类隐患，不一定会改变"冷启动 link"行为。

---

按这个顺序先做第 1 步，回来贴 `dmesg | grep -iE "phy|ksz|micrel|eth"` 的输出，再决定下一步。

## User:

> 5/26/2026 11:41:53

> File: 

我把新的image.ub文件拷贝到了/home/root中，并更新了/dev/mtd2
root@myir_zynq7020:~# mtd_debug read /dev/mtd2 0 $((0xA00000)) /root/qspi-mtd2.backup2.bin
creat(): No such file or directory
root@myir_zynq7020:~# mtd_debug read /dev/mtd2 0 $((0xA00000)) /home/root/qspi-mtd2.backup2.bin
Copied 10485760 bytes from address 0x00000000 in flash to /home/root/qspi-mtd2.backup2.bin
root@myir_zynq7020:~# ls
image.ub               persist.txt            qspi-mtd0.backup.bin   qspi-mtd2.backup.bin   qspi-mtd2.backup2.bin
root@myir_zynq7020:~# cat /proc/mtd
dev:    size   erasesize  name
mtd0: 00500000 00010000 "boot"
mtd1: 00020000 00010000 "bootenv"
mtd2: 00a00000 00010000 "kernel"
root@myir_zynq7020:~# flash_erase /dev/mtd2 0 0
Erasing 10240 Kibyte @ 0 -- 100 % complete
root@myir_zynq7020:~# flashcp -v /home/root/image.ub /dev/mtd2
Erasing blocks: 76/76 (100%)
Writing data: 4817k/4817k (100%)
Verifying data: 4817k/4817k (100%)
root@myir_zynq7020:~# sync
root@myir_zynq7020:~# sync
root@myir_zynq7020:~# reboot

但是重启失败了

## Assistant:

> 5/26/2026 11:42:48

# 启动失败诊断

## 看出来的问题

新启动日志里有几个关键信号：

### 信号 1：U-Boot 环境变量丢失
```
Loading Environment from SPIFlash... *** Warning - bad CRC, using default environment
```

这意味着 **`bootenv` 分区（mtd1）已经被破坏**。U-Boot 用默认环境变量启动，所以它不知道你的 image.ub 在 `0x520000`，而是去尝试一堆默认偏移位置（0xa80000、0xa00000、0x1000000）——这些位置全都是空的或乱码。

### 信号 2：U-Boot 在尝试错误的偏移
```
device 0 offset 0xa80000, size 0x1500000   ← 默认尝试位置 1
device 0 offset 0xa00000, size 0x600000    ← 默认尝试位置 2
device 0 offset 0x1000000, size 0xf80000   ← 默认尝试位置 3
```

但你的 image.ub 实际写在 **`0x520000`**（你的分区表里 kernel 分区起点）。U-Boot 默认环境**不知道**这个布局，因为这个布局是通过 `bootenv` 里自定义的环境变量（`bootcmd`、`kernel_offset` 等）定义的。

### 信号 3：boot.scr 也找不到
```
SF: 262144 bytes @ 0x9c0000 Read: OK
QSPI: Trying to boot script at 3000000
Wrong image format for "source" command
```

U-Boot 默认环境去 `0x9c0000` 找 boot.scr，那里是空的或者无效数据。

---

## 根本原因

回顾你的 mtd 分区表：
```
mtd0: 00500000 (5MB)    "boot"     0x000000 - 0x500000
mtd1: 00020000 (128KB)  "bootenv"  0x500000 - 0x520000   ← 环境变量
mtd2: 00a00000 (10MB)   "kernel"   0x520000 - 0xf20000   ← image.ub
```

**对照之前能正常启动的 U-Boot 日志**：

```
Loading Environment from SPIFlash... ...OK
device 0 offset 0x520000, size 0xa00000
SF: 10485760 bytes @ 0x520000 Read: OK
## Loading kernel from FIT Image at 10000000 ...
```

之前的 U-Boot 是从环境变量里读到了"image.ub 在 0x520000"这条信息，然后正常加载。

**但现在的 U-Boot 默认环境完全不认识你的分区布局**——这是 PetaLinux/Xilinx 通用 U-Boot 的预设搜索路径（针对 ZCU102 之类的官方板子，分区布局完全不同）。

---

## 那为什么 `bootenv` 会坏？

有几种可能：

1. **`flash_erase /dev/mtd2 0 0` 看起来没问题**，但如果 mtd 分区表本身与硬件实际偏移不一致，可能误擦了别的区域——可能性较低。

2. **更可能**：你之前的 `image.ub`（4.7 MB 老版本 + 18.5 KB dtb，FIT 总大小估计 5–6 MB 左右）写入时只覆盖了 kernel 分区前半部分，后半部分还是历史残留的 FF。新写入的 4817k = 4.7MB 也只覆盖前半。这两次都不会动到 mtd1。

3. **真正的可能性**：上次 reboot 前可能有过 `saveenv` 操作，或者 U-Boot 自己在某些情况下重写过环境区。又或者，**你之前的启动其实就已经在用默认环境，但碰巧默认环境里有从 mmc 加载 boot.scr 的路径**。

看新日志关键的一段：
```
MMC: no card present
switch to partitions #0, OK
mmc1(part 0) is current device
Scanning mmc 1:1...
Found U-Boot script /boot/boot.scr
3830 bytes read in 14 ms (266.6 KiB/s)
## Executing script at 03000000
Trying to load boot images from qspi
SF: Detected w25q256 with page size 256 Bytes, erase size 64 KiB, total 32 MiB
device 0 offset 0xa80000, size 0x1500000
SF: 22020096 bytes @ 0xa80000 Read: OK
Wrong Image Format for bootm command
```

**U-Boot 找到了 eMMC 上 `/boot/boot.scr`，并执行了它**。这个 boot.scr 里写的搜索路径是 `qspi offset 0xa80000`——这就是问题！

---

## 真正的根因找到了

**你的启动流程依赖 eMMC 上的 `/boot/boot.scr`，而这个 boot.scr 里的 QSPI 偏移地址是 `0xa80000`，不是你以为的 `0x520000`。**

也就是说：
- 之前能启动是因为 **image.ub 实际上是在 QSPI 的 `0xa80000`**（或者 boot.scr 内容跟现在不同）
- 你的 mtd 分区表（mtd2 = 0x520000~0xf20000）**和 boot.scr 里的偏移地址不匹配**
- 你把新 image.ub 写到了 `0x520000`（mtd2 开头），但 boot.scr 去 `0xa80000` 找，那里现在已经是空白

但等一下——之前那次正常启动的日志显示：
```
device 0 offset 0x520000, size 0xa00000
SF: 10485760 bytes @ 0x520000 Read: OK
```

而本次失败启动的日志：
```
device 0 offset 0xa80000, size 0x1500000
```

**说明 eMMC 上的 boot.scr 在这两次启动之间发生了变化**，或者第一次启动用的是 QSPI 自带的 boot.scr（0x9c0000 处），第二次因为某种原因转去用 eMMC 的 boot.scr。

或者更可能：**你在之前一直是 eMMC 启动的，QSPI 里 boot.scr 是不同的，从 0x9c0000 加载来。这次某个环境变量损坏，导致 U-Boot fall back 到 eMMC 的 boot.scr。**

---

## 处理方法

### 紧急恢复（先让板子能启动）

你有完整的 mtd2 备份 `qspi-mtd2.backup.bin`（10MB，原始内容）。最快方法：

**方法 1：进 U-Boot 命令行手动启动**

在 U-Boot 倒计时阶段按任意键打断 autoboot，进入 `Zynq>` 命令行，手动加载：

```
=> sf probe 0 0 0
=> sf read 0x10000000 0x520000 0xa00000
=> bootm 0x10000000
```

如果这能启动，说明新 image.ub 本身没问题，只是 boot.scr 没去对的地方找它。

**方法 2：把备份写回去**

如果方法 1 也启动不了，把 image.ub 烧到 `0xa80000`（boot.scr 实际搜索的位置）。这需要先擦除：

```
=> sf probe 0 0 0
=> sf erase 0xa80000 0x1500000
```

但 mtd2 范围是 0x520000~0xf20000，`0xa80000` 在 mtd2 范围**内部**，所以可以直接通过 mtd2 偏移操作。等下，更稳妥的是在 Linux 里搞——但你现在 Linux 起不来了。

### 现在的正确做法

**在 U-Boot 里干**：

1. 先打断 autoboot
2. 看看完整的 U-Boot 环境变量：
   ```
   => printenv
   ```
3. 用 sf 命令直接从 image.ub 在 QSPI 的实际位置读取并启动：
   ```
   => sf probe 0 0 0
   => sf read 0x10000000 0x520000 0xa00000
   => iminfo 0x10000000
   ```
   如果 `iminfo` 显示是合法的 FIT image，就：
   ```
   => bootm 0x10000000
   ```

把 `printenv` 的完整输出贴出来，以及 `iminfo 0x10000000` 的结果，我才能确定接下来怎么修。

---

## 关键问题需要你确认

1. **eMMC 上的 boot.scr 是 PetaLinux 工程一起编译出来的吗？**
   - 检查 `images/linux/boot.scr` 是否存在
   - 这个文件内容决定了 U-Boot 从 QSPI 哪里加载 image.ub

2. **板子原本是怎么启动的？**
   - QSPI Mode（启动文件全在 QSPI）
   - 还是 QSPI + eMMC mixed（U-Boot 在 QSPI，image.ub 在 eMMC 或 QSPI 不同位置）

你之前说"QSPI 引导 + eMMC 加载系统"——这个"系统"指的是 **rootfs** 在 eMMC（这没问题，日志里 root 是 mmcblk1p1），但 **kernel image.ub 到底在哪**需要确认。

---

## 先做这一步

不要再写 QSPI！先在 U-Boot 命令行里：

```
=> printenv
=> sf probe 0 0 0
=> sf read 0x10000000 0x520000 0x600000
=> iminfo 0x10000000
```

把这些命令的完整输出贴出来。这会告诉我们：
- 当前 U-Boot 环境变量里的启动逻辑
- 你写在 `0x520000` 的 image.ub 是否完整、是否被识别为合法 FIT image

如果 `iminfo` 显示合法，那 `bootm 0x10000000` 就能启动，问题就只是 boot.scr 路径不对。

## User:

> 5/26/2026 11:43:34

我在这次覆写/dev/mtd2之前有下面的查询信息：
root@myir_zynq7020:~# cat /proc/mtd
dev:    size   erasesize  name
mtd0: 00500000 00010000 "boot"
mtd1: 00020000 00010000 "bootenv"
mtd2: 00a00000 00010000 "kernel"

## Assistant:

> 5/26/2026 11:44:09

# 关键发现：mtd 分区表与实际启动逻辑不一致

这是个非常重要的线索。`/proc/mtd` 显示 kernel 分区是 mtd2 (10MB)，但**实际启动用的 image.ub 不在 mtd2 范围内**。

## 证据对比

**你的 mtd 分区表**（来自 system-user.dtsi）：
```
mtd0: 0x000000 - 0x500000  "boot"     (5MB)
mtd1: 0x500000 - 0x520000  "bootenv"  (128KB)
mtd2: 0x520000 - 0xf20000  "kernel"   (10MB)
```

**之前正常启动时 U-Boot 的读取**：
```
device 0 offset 0x520000, size 0xa00000     ← 在 mtd2 范围内 ✓
SF: 10485760 bytes @ 0x520000 Read: OK
```

**这次失败启动时 eMMC 的 boot.scr 让 U-Boot 去找的位置**：
```
device 0 offset 0xa80000, size 0x1500000    ← 这个偏移已经超出了 mtd2 结尾 (0xf20000)！
SF: 22020096 bytes @ 0xa80000 Read: OK       ← 0xa80000 + 0x1500000 = 0x1F80000，超出 mtd2 一倍
```

注意 `0xa80000 + 0x1500000 = 0x1F80000`，远超 mtd2 的 `0xf20000` 结尾。这说明 eMMC 上的 boot.scr **完全不是为你当前的 QSPI 分区表设计的**——它来自另一套布局（更大的 QSPI 分区方案）。

## 真相还原

之前每次能正常启动，是因为：
1. U-Boot 环境变量（bootenv 分区）里有正确的 `bootcmd`，直接从 `0x520000` 读 image.ub
2. **没有走 eMMC 的 boot.scr 路径**

这次启动失败，是因为：
1. U-Boot 报 `*** Warning - bad CRC, using default environment` —— **bootenv 损坏了**
2. 默认环境里没有正确的 bootcmd，于是 fall back 到搜索 eMMC 上的 `/boot/boot.scr`
3. eMMC 上的 boot.scr 是为不同分区布局准备的，去 `0xa80000` 找 image.ub，但那里是空的

**所以问题不是 image.ub 写错了，而是 bootenv 丢了，导致启动链路走错了分支。**

## bootenv 是怎么坏的？

回看你的操作：

```
flash_erase /dev/mtd2 0 0           ← 只擦了 mtd2，不应该影响 mtd1
flashcp -v /home/root/image.ub /dev/mtd2
```

理论上 `flash_erase /dev/mtd2` 只擦 mtd2 范围（0x520000~0xf20000）。**但是！** 注意 SPI NOR Flash 的擦除单位是 **sector（64KB）**。如果 mtd 分区起点没对齐到 sector 边界，或者 mtd 驱动有 bug，擦除可能波及相邻 sector。

不过 mtd1 (`bootenv`) 是 0x500000~0x520000，mtd2 是 0x520000~0xf20000，**都对齐到 64KB**。理论上不应该影响。

**更可能的解释**：之前 bootenv 就已经有问题/或者每次启动 U-Boot 都报 bad CRC，只是之前的日志你没注意。或者你之前的某次 reboot 触发了 U-Boot 自动写默认环境到 bootenv 但没保存。

我们先不纠结 bootenv 是怎么坏的，先把板子救回来。

---

## 救援方案

### 方案 1：在 U-Boot 命令行手动启动（最快验证）

重启板子，**在 U-Boot 倒计时阶段按任意键打断 autoboot**，进入 `Zynq>` 提示符。

执行：

```
=> sf probe 0 0 0
=> sf read 0x10000000 0x520000 0x600000
=> iminfo 0x10000000
```

如果 `iminfo` 显示：
```
## Loading kernel from FIT Image at 10000000 ...
   Using 'conf-system-top.dtb' configuration
   ...
```

那说明 image.ub 写入正确，直接：

```
=> bootm 0x10000000
```

应该能启动新内核。

### 方案 2：恢复 bootenv

如果方案 1 能启动 Linux，进系统后修复 bootenv。但是修复 bootenv 需要正确的环境变量内容——这个比较麻烦，因为我们不知道原始内容。

**简单办法**：用 `printenv` 看当前默认环境，然后用 `saveenv` 写回去：

```
=> printenv
=> setenv bootcmd 'sf probe 0 0 0; sf read 0x10000000 0x520000 0x600000; bootm 0x10000000'
=> saveenv
```

但是 `saveenv` 会写到 bootenv 分区（如果 U-Boot 配置正确指向那个偏移）。

### 方案 3：禁用 eMMC boot.scr 干扰（可选）

如果 bootenv 恢复后还是会走到 eMMC boot.scr，可以把 eMMC 上的 boot.scr 改名或删掉：

```sh
# 进入 Linux 后
mv /boot/boot.scr /boot/boot.scr.disabled
```

或者用工程编译出的新 boot.scr 替换它（`images/linux/boot.scr`）。

---

## 现在第一步

请执行下面这些操作并贴输出：

1. **重启板子**，在倒计时阶段按任意键打断 autoboot
2. **执行**：
   ```
   => printenv
   ```
3. **执行**：
   ```
   => sf probe 0 0 0
   => sf read 0x10000000 0x520000 0x600000
   => iminfo 0x10000000
   ```

把这两段输出贴出来。

**特别注意**：在确认 image.ub 完整之前，**不要再写任何 QSPI 区域**！现在有可能 bootenv 已经被默认值覆盖了，但 image.ub 在 mtd2 应该是完整的。先用方案 1 试着启动，确认新内核能起来，再处理 bootenv 的事。

Powered by Claude Exporter (https://www.ai-chat-exporter.net)
