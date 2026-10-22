#!/bin/sh
# update-flash.sh — 将 /home/petalinux/boot 下的镜像烧写到 QSPI（可选同步 SD）
#
# 用法（板上执行，需 root）:
#   sudo sh /home/petalinux/boot/update-flash.sh          # BOOT.BIN + image.ub + boot.scr
#   sudo sh /home/petalinux/boot/update-flash.sh image.ub # 只烧 image.ub
#   sudo sh /home/petalinux/boot/update-flash.sh BOOT.BIN
#   sudo sh /home/petalinux/boot/update-flash.sh boot.scr # 只同步 SD 启动分区
#
# 行为:
#   - mtd 分区按名字(/proc/mtd)定位，不硬编码编号:
#       qspi-boot(mtd?)   <- BOOT.BIN
#       qspi-kernel(mtd?) <- image.ub
#   - 烧写前把当前 flash 内容 dd 备份到 backup/<时间戳>/（可回退）
#   - 尺寸校验交给 flashcp：超分区写入会被直接拒绝（Not enough space），
#     不会越界；flashcp -v 自带 erase+write+verify
#   - boot.scr 复制到 SD 启动分区 /run/media/boot-mmcblk0p1（未挂载则跳过）
#   - 不自动 reboot，烧完确认无误后手动重启
set -eu

BOOT_DIR=/home/petalinux/boot
SD_BOOT=/run/media/boot-mmcblk0p1
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_DIR="$BOOT_DIR/backup/$STAMP"

[ "$(id -u)" = 0 ] || { echo "ERROR: 需要 root（sudo）运行"; exit 1; }

# 按 /proc/mtd 里的分区名找 mtd 设备：grep 带引号匹配，避免 qspi-boot
# 误中 qspi-bootenv；cut 取冒号前的设备名
mtd_by_name() {
    grep "\"$1\"" /proc/mtd | cut -d: -f1 | sed 's!^!/dev/!'
}

# 烧写一个文件: $1=文件 $2=分区名
flash_one() {
    f=$1; part=$2
    dev=$(mtd_by_name "$part")
    [ -n "$dev" ] || { echo "ERROR: /proc/mtd 中找不到分区 $part"; exit 1; }
    [ -f "$BOOT_DIR/$f" ] || { echo "ERROR: $BOOT_DIR/$f 不存在"; exit 1; }

    echo "== 备份当前 $part ($dev) -> $BACKUP_DIR =="
    mkdir -p "$BACKUP_DIR"
    dd if="$dev" of="$BACKUP_DIR/${dev#/dev/}.bak" bs=1M 2>/dev/null

    echo "== flashcp $f ($(wc -c < "$BOOT_DIR/$f") B) -> $part ($dev) =="
    flashcp -v "$BOOT_DIR/$f" "$dev"
}

sync_bootscr() {
    [ -f "$BOOT_DIR/boot.scr" ] || { echo "!! boot.scr 不存在，跳过"; return; }
    if [ -d "$SD_BOOT" ]; then
        echo "== 同步 boot.scr -> SD 启动分区 $SD_BOOT =="
        cp -f "$BOOT_DIR/boot.scr" "$SD_BOOT/boot.scr"
        sync
    else
        echo "!! SD 启动分区未挂载（$SD_BOOT），跳过 boot.scr"
    fi
}

TARGET=${1:-all}
case "$TARGET" in
    BOOT.BIN) flash_one BOOT.BIN qspi-boot ;;
    image.ub) flash_one image.ub qspi-kernel ;;
    boot.scr) sync_bootscr ;;
    all)
        flash_one BOOT.BIN qspi-boot
        flash_one image.ub qspi-kernel
        sync_bootscr
        ;;
    *) echo "用法: $0 [all|BOOT.BIN|image.ub|boot.scr]"; exit 1 ;;
esac

sync
echo
echo "完成。备份在 $BACKUP_DIR（回退: flashcp <备份文件> /dev/mtdN）"
echo "确认无误后重启生效: sudo reboot"
