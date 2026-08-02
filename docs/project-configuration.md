# PetaLinux 工程配置说明 (pocket_ut)

> **文档定位**：本文件是 `pocket_ut` 工程的**权威配置参考**，目标读者为 AI Agent 与嵌入式工程师。
> 它基于当前工程的实际配置，整合了 `docs/` 下三份历史调试记录（启动日志排查、以太网问题、开发板调试）中的全部有效信息，并已**消除原文档中的矛盾与模糊表述**。
> 凡本文与历史记录冲突，以本文为准。

---

## 0. 元信息

| 项 | 值 |
|---|---|
| 工程名 / hostname | `pocket_ut` |
| PetaLinux 版本 | 2024.2（Yocto Scarthgap） |
| 目标 SoC | Xilinx Zynq-7020（`xc7z020`，Cortex-A9 双核，ARMv7 32 位） |
| 参考板 | MYIR myir_zynq7020（核心板 MYC-Y7Z020 + 底板） |
| U-Boot 版本 | 2024.01（`xilinx_zynq_virt_defconfig`） |
| Linux 内核 | 6.6.x（linux-xlnx） |
| 设备树 MACHINE_NAME | `template`（必须为 DTG 数据库已知名，**不可自定义**，否则 device-tree 构建失败） |
| 固件版本 | 1.00 |

---

## 1. 硬件事实（已核实，权威）

### 1.1 处理器与内存
- **DDR**: `ps7_ddr_0`，基地址 `0x0`，大小 `0x40000000` = **1 GiB**（无 ECC）。
  > 注：早期调试记录曾误记为 512MB，实际为 1 GiB，以工程 config 与 U-Boot `DRAM: 1 GiB` 输出为准。
- **U-Boot 文本基址偏移**: `0x4000000`（DDR 内 64 MiB 处）。
- **FIT image 加载地址**: `0x10000000`（DDR 内 256 MiB 处），`qspi_boot` 把 image.ub 读到这里再 `bootm`。

### 1.2 串口
- 控制台：硬件 **UART1**（`ps7_uart_1`，基址 `0xe0001000`），波特率 **115200**，8N1，无流控。
- Linux 逻辑名 **`ttyPS0`**（仅启用 UART1 时，它是 Linux 看到的第一个 PS UART → ttyPS0）。
- FSBL 与 Linux 共用同一 UART1。

### 1.3 以太网
- 控制器：PS **GEM0**（`ethernet@e000b000`），模式 **RGMII-ID**（PHY 内部加收发延时）。
- PHY 芯片：**Micrel / Microchip KSZ9031RNX**，PHY ID `0x00221622`，MDIO 地址 **3**。
- 固定 MAC：`00:0a:35:00:1e:53`。
- RJ45 连接器带集成磁性（HY911130A）。
- **静态 IP**：`192.168.1.100/24`，网关 `192.168.1.1`（详见 §4.6）。

### 1.4 存储
- **QSPI Flash**：**Winbond W25Q256**，**32 MiB**，单 CS、x4 数据线（Quad-SPI 读），参考频率 200 MHz。
  > 注：早期 MYIR BSP 设备树误写 `n25q512a`，实际硬件为 W25Q256，以 U-Boot `SF: Detected w25q256 ... total 32 MiB` 为准。
- **eMMC**（板载，核心模块上）：`mmcblk1`，KIOXIA Q2J54A，约 **4 GiB**。具备 eMMC 特有的 `mmcblk1boot0/boot1/rpmb` 分区（区别于 SD 卡）。rootfs 所在。
- **SD 卡**：`mmcblk0`，可插拔。**仅用作烧录/救援介质**，正常运行不依赖。

---

## 2. 系统启动架构

```
正常运行（QSPI 引导）:
  BootROM ──(从 QSPI mtd0 读 BOOT.BIN)──> FSBL ──> U-Boot
    │
    └─ U-Boot 执行 bootcmd = run qspi_boot
         └─ sf read 0x10000000 0x840000 0xDC0000   (从 QSPI 读 image.ub)
            bootm 0x10000000                         (启动内核+dtb)
               └─ 内核从 eMMC mmcblk1p1 挂载 EXT4 rootfs
```

**关键事实**：
- QSPI 存放 **BOOT.BIN**（FSBL + FPGA bitstream + U-Boot）与 **image.ub**（kernel + dtb，**不含 ramdisk**）。
- eMMC `mmcblk1p1` 存放 **EXT4 根文件系统**。
- SD 卡是「安装盘/救援盘」，平时可拔除。
- Zynq-7000 BootROM **不支持直接从 eMMC 启动**，故引导链固定走 QSPI（BOOT.BIN）+ eMMC（rootfs）。

---

## 3. QSPI Flash 存储布局（最终，权威）

总用量 22 MiB / 32 MiB，余 ~10 MiB 空闲。所有分区 64 KiB 对齐（匹配 W25Q256 erase block）。

| 分区 | label | 偏移 | 大小 | 结束 | 用途 |
|---|---|---|---|---|---|
| mtd0 | `qspi-boot` | `0x000000` | `0x800000` (8 MiB) | `0x800000` | BOOT.BIN |
| mtd1 | `qspi-bootenv` | `0x800000` | `0x40000` (256 KiB) | `0x840000` | U-Boot 环境变量（主+冗余） |
| mtd2 | `qspi-kernel` | `0x840000` | `0xDC0000` (13.75 MiB) | `0x1600000` | image.ub |

### 3.1 U-Boot 环境变量（冗余环境，已启用）
PetaLinux 根据 Flash Settings **自动推导** env 偏移，最终 U-Boot `.config` 中为：
```
CONFIG_ENV_OFFSET       = 0x800000   # 主 env
CONFIG_ENV_OFFSET_REDUND= 0x820000   # 冗余 env
CONFIG_ENV_SIZE         = 0x20000    # 128 KiB（单份）
CONFIG_ENV_SECT_SIZE    = 0x20000    # 128 KiB
```
主+冗余各占 1 个 sect = 128 KiB，合计 **256 KiB**，正好装进 mtd1（`0x800000`–`0x840000`）。
> 冗余环境提供掉电保护：`saveenv` 先写一份校验成功后再标记，避免两份同时损坏。**保留它**，因此 mtd1 必须是 256 KiB 而非 128 KiB。

### 3.2 分区表的来源（重要）
QSPI 的 MTD 分区**不是物理刻在 flash 上**，而是**内核启动时读 dtb 中的 partition 节点**得到。本工程的分区由 `project-spec/configs/config` 的 Flash Settings 生成（dtb 中出现 `qspi-boot/qspi-bootenv/qspi-kernel` 节点）；`system-user.dtsi` 中**不写 partition 节点**，避免两套定义冲突。单一数据源 = config。

### 3.3 四字节地址模式
kernel 分区延伸到 `0x1600000`（22 MiB），**超过 16 MiB**，必须启用 `spi-nor,4b-addr = <1>`，否则无法寻址高半区。

---

## 4. PetaLinux 工程配置详解

### 4.1 主配置 `project-spec/configs/config`（关键项）

```
# 启动参数（手动模式，关闭自动生成）
# CONFIG_SUBSYSTEM_BOOTARGS_AUTO is not set
CONFIG_SUBSYSTEM_USER_CMDLINE="console=ttyPS0,115200 earlycon root=/dev/mmcblk1p1 rw rootwait net.ifnames=0 biosdevname=0"

# 根文件系统：EXT4，根设备 eMMC 第一分区
CONFIG_SUBSYSTEM_ROOTFS_EXT4=y
CONFIG_SUBSYSTEM_SDROOT_DEV="/dev/mmcblk1p1"

# QSPI Flash 分区
CONFIG_SUBSYSTEM_FLASH_PS7_QSPI_0_PART0_NAME="qspi-boot"     SIZE=0x800000
CONFIG_SUBSYSTEM_FLASH_PS7_QSPI_0_PART1_NAME="qspi-bootenv"  SIZE=0x40000
CONFIG_SUBSYSTEM_FLASH_PS7_QSPI_0_PART2_NAME="qspi-kernel"   SIZE=0xDC0000

# 串口 / 网络 / 主 SD
CONFIG_SUBSYSTEM_FSBL_SERIAL_PS7_UART_1_SELECT=y
CONFIG_SUBSYSTEM_SERIAL_PS7_UART_1_BAUDRATE_115200=y
CONFIG_SUBSYSTEM_ETHERNET_PS7_ETHERNET_0_MAC="00:0a:35:00:1e:53"
CONFIG_SUBSYSTEM_PRIMARY_SD_PS7_SD_0_SELECT=y

# 其它
CONFIG_SUBSYSTEM_MACHINE_NAME="template"
# CONFIG_SUBSYSTEM_COPY_TO_TFTPBOOT is not set   # 关闭 TFTP 自动拷贝
```

**bootargs 参数说明**：
- `console=ttyPS0,115200` — 串口控制台（**不可省**，否则无任何输出）
- `earlycon` — 早期内核日志
- `root=/dev/mmcblk1p1 rw rootwait` — eMMC 根文件系统
- `net.ifnames=0 biosdevname=0` — 禁用可预测网卡命名，保持接口名 `eth0`（否则被 udev 改名为 `enx00:0a:35:...`，导致 `/etc/network/interfaces` 失效）

> **关于 `CONFIG_SUBSYSTEM_UBOOT_QSPI_*_OFFSET`（config 中 0xA00000 等）**：这些是 distro_boot 自动偏移，**与本分区布局不一致**，但因启动走自定义 `qspi_boot` 环境变量而非 distro boot.scr，故不影响运行。如需洁癖可手动对齐，但非必需。

### 4.2 设备树 `project-spec/meta-user/recipes-bsp/device-tree/files/system-user.dtsi`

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
        /* 分区由 config 的 Flash Settings 生成，此处不写 partition */
    };
};

&gem0 {
    phy-handle = <&ethernet_phy>;
    phy-mode = "rgmii-id";

    /delete-node/ ethernet-phy@3;

    ethernet_phy: ethernet-phy@3 {
        reg = <3>;
        compatible = "ethernet-phy-id0022.1622",
                     "ethernet-phy-ieee802.3-c22";
        device_type = "ethernet-phy";

        /* KSZ9031 RGMII skew (ps)，Xilinx 参考板验证值 */
        txen-skew-ps = <0>;
        txc-skew-ps  = <960>;
        rxdv-skew-ps = <0>;
        rxc-skew-ps  = <960>;
        txd0-skew-ps = <0>; txd1-skew-ps = <0>; txd2-skew-ps = <0>; txd3-skew-ps = <0>;
        rxd0-skew-ps = <0>; rxd1-skew-ps = <0>; rxd2-skew-ps = <0>; rxd3-skew-ps = <0>;
    };
};
```

**要点**：
- `/delete-node/ ethernet-phy@3;` 先删 DTG 自动生成的简版 PHY 节点，再用带 skew 的完整版替换。**依赖** DTG 生成的节点名为 `ethernet-phy@3`（本硬件已验证）；若首次构建 device-tree 报「节点未找到」，需对照 `components/plnx_workspace/device-tree/.../system-conf.dtsi` 中 gem0 的实际 PHY 节点名调整。
- `txc/rxc-skew-ps = <960>` 是关键，解决千兆链路间歇丢包/协商失败。
- `compatible` 含显式 PHY ID，配合 `CONFIG_MICREL_PHY=y` 明确绑定 micrel 驱动。

### 4.3 内核配置 `project-spec/meta-user/recipes-kernel/linux/linux-xlnx/bsp.cfg`
```
CONFIG_MICREL_PHY=y
```
**为何必须**：KSZ9031 存在官方 errata——冷启动后可能无法建立链路，需驱动在 probe 时发一次软复位（写 BMCR.RESET）。只有 **micrel 驱动**实现此 workaround；若用 Generic PHY 则失效，表现为「上电后必须插拔一次网线才能 link up」。

> QSPI/MTD 相关内核配置（`MTD`、`MTD_SPI_NOR`、`SPI_XILINX_PS_QSPI` 等）由 Zynq 默认 defconfig 已启用（本板能从 QSPI 启动且 `/proc/mtd` 可见即证明），无需额外添加。

### 4.4 U-Boot 配置

`project-spec/meta-user/recipes-bsp/u-boot/files/bsp.cfg`（**当前已正确，无需改动**）：
```
CONFIG_SYS_CONFIG_NAME="platform-top"
CONFIG_BOOT_SCRIPT_OFFSET=0x9C0000
```
`platform-top.h`（include `configs/zynq-common.h`）与 env 偏移（由 config 自动推导到 `0x800000`）共同生效。

**U-Boot 环境变量后端（关键澄清，历史记录的最大混淆点）**：
| 启动介质 | U-Boot 来源 | env 后端 | env 位置 |
|---|---|---|---|
| SD 启动 | SD 卡 BOOT.BIN | **FAT** | SD 卡 `uboot-redund.env`（128 KiB） |
| QSPI 启动 | QSPI mtd0 BOOT.BIN | **SPI flash** | `CONFIG_ENV_OFFSET=0x800000`（mtd1） |

BOOT_MODE 只决定 BootROM 从哪读 BOOT.BIN，**不决定 U-Boot 从哪读 env**。二者独立。这解释了为何「换 SD 上的 image.ub 但分区表没变」——SD 启动时 bootcmd 来自 SD 的 FAT env，直接走 `qspi_boot` 去读 QSPI。

**U-Boot 串口连接提示**：上电后若 PC 串口终端打开较晚，会错过启动日志、看到空白屏。**直接按回车**即出现 `login:` 提示（板子已在等待输入），无需 warm restart。

### 4.5 根文件系统 `project-spec/meta-user/recipes-core/images/petalinux-image-minimal.bbappend`

通过 `IMAGE_INSTALL:append` 加入调试/烧写工具（EXT4 模式下这些在 eMMC rootfs，不计入 image.ub）：
```
e2fsprogs  e2fsprogs-e2fsck  e2fsprogs-mke2fs  e2fsprogs-tune2fs  e2fsprogs-badblocks
dosfstools  mtd-utils  util-linux  ethtool  sudo
```
- `e2fsprogs*` / `dosfstools`：fsck 修复 ext4(eMMC) 与 FAT(SD)
- `mtd-utils`：`flashcp` / `flash_erase` 烧写 QSPI
- `util-linux`：`lsblk`/`blkid`/`mount`
- `ethtool`：PHY 链路状态/速率诊断（如 `ethtool eth0 | grep "Link detected"`）
- OpenSSH 默认已包含（启动日志见 `Starting OpenBSD Secure Shell server: sshd`）

### 4.6 网络配置 `project-spec/configs/init-ifupdown/interfaces`
```sh
auto lo
iface lo inet loopback

auto eth0
iface eth0 inet static
	address 192.168.1.100
	netmask 255.255.255.0
	gateway 192.168.1.1
```
eth0 使用**静态 IP** `192.168.1.100`（掩码 `/24`，网关 `192.168.1.1`）。`CONFIG_SUBSYSTEM_ETHERNET_PS7_ETHERNET_0_USE_DHCP` 已关闭。KSZ9031 冷启动 link-up 问题由内核 micrel 驱动的软复位 workaround 解决（见 §4.3），静态 IP 无 DHCP 超时问题，故不再需要 carrier-wait 钩子。此文件由 PetaLinux 托管机制部署到 rootfs 的 `/etc/network/interfaces`。
> 注意：静态地址不分配 DNS。如需域名解析，在板子上手动写入 `/etc/resolv.conf`（如 `nameserver 192.168.1.1`），或把该文件加入 rootfs recipe 固化。

---

## 5. 构建流程

```bash
cd <petalinux-project>      # 本仓库根目录
petalinux-build
petalinux-package --boot --fsbl images/linux/zynq_fsbl.elf \
    --fpga images/linux/system.bit --u-boot images/linux/u-boot.elf --force
```

**构建后必查**（防命中旧 sstate 导致改动未生效）：
1. 反编译 dtb 确认分区：
   ```bash
   dtc -I dtb -O dts images/linux/system.dtb 2>/dev/null | grep -A2 "partition@"
   # 期望: 0x800000 / 0x40000 / 0xDC0000
   ```
2. 查 U-Boot 实际 env 偏移：
   ```bash
   find build -path "*u-boot-xlnx*/build/.config" 2>/dev/null
   grep -E "CONFIG_ENV_(OFFSET|SIZE|SECT_SIZE)" <path>
   # 期望: OFFSET=0x800000, REDUND=0x820000
   ```
3. 确认产物大小：
   - `BOOT.BIN` 应 ≤ 8 MiB（典型 ~5.0–5.2 MiB）
   - `image.ub` 应 ≤ 13.75 MiB（典型 ~4.8 MiB，仅 kernel+dtb）

> 若 u-boot/device-tree 命中旧缓存，强制重编：
> `petalinux-build -c u-boot -x do_configure`；`petalinux-build -c device-tree -x cleanall && petalinux-build`

---

## 6. 部署流程

### 6.1 镜像大小基线（不会随 PL 设计增长）
- **FPGA bitstream**（全配置）≈ **3.86 MiB**，固定值——与 PL 资源占用率无关（空白设计与塞满一样大）。唯一变化是启用 `BITSTREAM.GENERAL.COMPRESS true` 可压到 ~2–2.5 MiB。
- **BOOT.BIN** = FSBL(~150–200 KiB) + bitstream(~3.86 MiB) + U-Boot(~600 KiB–1 MiB) ≈ **5.0–5.2 MiB**。
- **image.ub** ≈ **4.8 MiB**（kernel+dtb，EXT4 模式无 ramdisk）。

### 6.2 首次部署（SD 救援，打破「鸡生蛋」死锁）
**死锁**：要让 mtd0 变 8 MiB 需新分区表生效，而新分区表在新 dtb 里，但写新 image.ub 到 `0x840000` 又需新分区表已生效。解决：借 SD 启动加载新 dtb。

1. 把新 `BOOT.BIN` + `image.ub` 拷到 SD 卡 FAT 分区。
2. 切 BOOT_MODE 到 SD，从 SD 启动，在 U-Boot 倒计时按键停在 `Zynq>`。
3. 手动加载新 image.ub（其 dtb 含新分区表）：
   ```
   Zynq> fatload mmc 0:1 0x10000000 image.ub
   Zynq> bootm 0x10000000
   ```
4. 进系统后 `cat /proc/mtd` 确认是 `0x800000/0x40000/0xDC0000`。
5. 挂载 SD，备份后烧写 QSPI：
   ```bash
   mount /dev/mmcblk0p1 /mnt/sd
   dd if=/dev/mtd0 of=/mnt/sd/mtd0.bak bs=1M     # 备份
   flashcp -v /mnt/sd/BOOT.BIN /dev/mtd0
   flashcp -v /mnt/sd/image.ub /dev/mtd2
   sync
   ```
6. **首次需将 rootfs 写入 eMMC**：把 `rootfs.tar.gz`/ext4 镜像部署到 `/dev/mmcblk1p1`（mkfs.ext4 后解包，或 dd ext4 镜像）。

### 6.3 U-Boot 环境变量设置（切回 QSPI 后必做）
切 BOOT_MODE 回 QSPI 上电。新 U-Boot 去 `0x800000` 读 env，那里首次是旧数据/空白 → 报 `*** Warning - bad CRC, using default environment` 并停在 `Zynq>`（**预期行为，非故障**）。手动重建：
```
Zynq> setenv qspi_boot 'sf probe 0 0 0 && sf read 0x10000000 0x840000 0xDC0000 && bootm 0x10000000'
Zynq> setenv bootcmd 'run qspi_boot'
Zynq> saveenv
Zynq> reset
```
> **偏移已变**（相对早期 0x520000/0xA00000）：kernel 偏移 `0x840000`，size `0xDC0000`。`sf probe 0 0 0` 三参数（bus cs speed=0 用默认最高频）。

### 6.4 后续镜像更新（已部署后）

| 场景 | 影响范围 | 操作 |
|---|---|---|
| 仅改 PL bitstream（PS 不动） | 只 BOOT.BIN | `petalinux-config --get-hw-description=<new.xsa> --silentconfig` → 重打 BOOT.BIN → `flashcp BOOT.BIN /dev/mtd0` → reboot |
| 改 PS/设备树/内核 | BOOT.BIN + image.ub | 全量 `petalinux-build` → 打包 → `flashcp` mtd0 + mtd2 |
| 仅快速验证 bitstream（不烧 flash） | 重启即失效 | `fpgautil -b system.bit` 或写 `/sys/class/fpga_manager/fpga0/firmware` |

烧写命令（板子上，SSH 或串口）：
```bash
flashcp -v /tmp/BOOT.BIN /dev/mtd0      # 自动 erase+write+verify
flashcp -v /tmp/image.ub /dev/mtd2
```
`flashcp` 写超分区会直接拒绝（`Not enough space`），不会越界损坏。

---

## 7. 关键经验与避坑指南（已澄清）

1. **warm restart ≠ poweroff/reboot**。warm restart 是 CPU 软复位，不通知 OS、不 umount，效果等同异常断电，会把文件系统标 dirty。进入 Linux 后**永远用 `sync && poweroff`（关机）或 `reboot`（重启）**，只在 U-Boot 阶段（rootfs 未挂载）做 warm restart 才安全。
2. **ext4 有 journal（能自动恢复），FAT 没有**。异常断电对 FAT 危害更大。
3. **关机判断**：Zynq 无软件下电路径，`poweroff` 后 CPU 进 WFI，电源 LED 仍亮。看到串口 `reboot: Power down` 或 `System halted`（或 SSH 断开后 ping 不通再等 ~10 秒）即可安全断电。
4. **关机安全操作**：`sync && poweroff`，SSH 提示符返回 ≠ 完成，多等几秒再断电。
5. **KSZ9031 冷启动 link 失败** → 必须用 micrel 驱动（`CONFIG_MICREL_PHY=y`），其软复位 workaround 解决「上电必须插拔网线」。
6. **网卡命名**：务必 `net.ifnames=0`，否则 `eth0` → `enx<MAC>` 导致 interfaces 配置失效。
7. **env 后端随启动介质变化**（见 4.4 表）。SD 启动读 SD 的 FAT env，QSPI 启动读 SPI flash env。
8. **BOOT.BIN 零余量是定时炸弹**：早期 5 MiB mtd0 被 5.2 MiB BOOT.BIN 顶满，现已扩到 8 MiB（余 ~2.8 MiB）。
9. **冗余 env 需 256 KiB**：主+备各 128 KiB，bootenv 分区必须 0x40000。
10. **设备树分区与 config 必须单一数据源**：本工程让 config 主导，dtsi 不写 partition。
11. **MACHINE_NAME 不可自定义**：必须用 DTG 已知名（`template`），否则 device-tree 构建失败（sstate 可能掩盖此失败）。

---

## 8. 验证清单（上板后）

```bash
cat /proc/cmdline      # 应含 root=/dev/mmcblk1p1 ... net.ifnames=0
cat /proc/mtd          # mtd0=0x800000 mtd1=0x40000 mtd2=0xdc0000
ifconfig               # 接口名 eth0（非 enx...），静态 IP 192.168.1.100
dmesg | grep -iE "micrel|ksz|phy"   # 应见 Micrel KSZ9031（非 Generic PHY）
dmesg | grep -iE "fat|ext4" | grep -iE "error|warn|not properly"   # 应无输出
which e2fsck flashcp ethtool         # 工具齐全
```
- SSH：`ssh petalinux@192.168.1.100`（OpenSSH 默认已运行）。
- 网络：PC ↔ 板子双向 ping 通即健康。

---

## 9. 已废弃 / 澄清的早期认识

| 早期（错误/模糊） | 正确（本文权威） |
|---|---|
| DDR 512 MB | **1 GiB** |
| Flash 芯片 n25q512a | **W25Q256 (32 MiB)** |
| rootfs 用 ramdisk (`root=/dev/ram0`) | **eMMC EXT4 (`root=/dev/mmcblk1p1`)** |
| QSPI 分区 5M/128K/10M | **8M/256K/13.75M** |
| env 在 mtd1 @ 0x500000 | env 由 config 自动推导到 **0x800000**（mtd1），冗余 0x820000 |
| mtd1 128 KiB 够用 | 需 **256 KiB**（冗余环境主+备） |
| PHY 用 Generic PHY 即可 | 必须 **CONFIG_MICREL_PHY=y** + 完整 PHY 节点 |
| 「板子无 eMMC」 | **核心模块有 eMMC**（mmcblk1, KIOXIA 4 GiB） |

---

*配置变更均已落入本仓库工作区。本文与 `project-spec/` 实际文件一致。*
