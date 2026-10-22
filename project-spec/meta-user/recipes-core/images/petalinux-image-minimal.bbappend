# Rootfs additions derived from the debugging records:
#  - e2fsprogs / dosfstools: fsck for ext4 (eMMC) and FAT (SD)
#  - mtd-utils: flashcp / flash_erase to write QSPI from Linux
#  - util-linux: lsblk, blkid, mount and friends
#  - ethtool: link-state probe used by the eth0 pre-up carrier-wait hook
#  - sudo: allow non-root admin during board bring-up
#
# With EXT4-on-eMMC rootfs these live on the eMMC partition, not in image.ub.
IMAGE_INSTALL:append = " e2fsprogs"
IMAGE_INSTALL:append = " e2fsprogs-e2fsck"
IMAGE_INSTALL:append = " e2fsprogs-mke2fs"
IMAGE_INSTALL:append = " e2fsprogs-tune2fs"
IMAGE_INSTALL:append = " e2fsprogs-badblocks"
IMAGE_INSTALL:append = " dosfstools"
IMAGE_INSTALL:append = " mtd-utils"
IMAGE_INSTALL:append = " util-linux"
IMAGE_INSTALL:append = " ethtool"
IMAGE_INSTALL:append = " sudo"
# pocket_ut UIO 集成（prj/board/petalinux-integration-task.md）：
#  - pocket-uio: uio_pdrv_genirq 的 of_id 注入 + 开机自动加载配置
#  - modutils-initscripts: /etc/init.d/modules，开机逐行 modprobe /etc/modules
#    （本镜像为 sysvinit，/etc/modules-load.d 单独不生效）
#  - libgcc: 应用收尾 pthread_cancel 需要 libgcc_s.so.1（缺它仅打印告警）
IMAGE_INSTALL:append = " pocket-uio"
IMAGE_INSTALL:append = " modutils-initscripts"
IMAGE_INSTALL:append = " libgcc"
