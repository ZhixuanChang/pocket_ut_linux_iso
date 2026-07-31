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
