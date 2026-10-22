---
name: petalinux-generate
description: Use when asked to configure, build, verify, or package the pocket_ut PetaLinux 2024.2 project (petalinux-config / petalinux-build / petalinux-package, BOOT.BIN, WIC), deploy/copy its built artifacts (BOOT.BIN, boot.scr, image.ub, rootfs.tar.gz) to /mnt/e/pocket_ut, or when its build fails on this Ubuntu 22.04 host (XSCT libtinfo.so.5, sanity check, sstate siginfo errors, PARALLEL_MAKE parse halt).
---

# petalinux-generate

Configure → build → verify → package (BOOT.BIN + WIC) → deploy (`/mnt/e/pocket_ut`) for the `pocket_ut` PetaLinux 2024.2 project (Zynq-7020, QSPI boot + eMMC rootfs). All commands verified working on this host (Ubuntu 22.04, no sudo, PetaLinux at `/home/chang/petalinux/2024.2`, project at `/home/chang/pocketut/iso`).

## Host Prerequisites (already applied — verify, don't redo)

| Fix | Where | Why |
|---|---|---|
| `source settings.sh <install-dir>` **with explicit path arg** | invocation | In non-interactive wrappers `$BASH_SOURCE` is empty → PETALINUX resolves to CWD → `petalinux-build: command not found` |
| `libtinfo.so.5 -> /lib/x86_64-linux-gnu/libtinfo.so.6` symlink | `/home/chang/petalinux/2024.2/components/xsct/lib/lnx64.o/` | XSCT needs libtinfo5; 22.04 ships only 6. Global `LD_LIBRARY_PATH` does NOT work (bitbake server strips it) |
| `SKIP_META_XILINX_TOOLS_SANITY_CHECK = "1"` | `project-spec/meta-user/conf/petalinuxbsp.conf` + one-line bbclass patch in `components/yocto/layers/meta-xilinx-tools/classes-global/sanity-meta-xilinx-tools.bbclass` (upstream bug: skip var only gates the first branch) | The `gcc --print-file-name=libtinfo.so.5` check can't see the symlink and bitbake strips env vars, so only the skip+patch combination passes |

## Configure (threads)

`CONFIG_YOCTO_BB_NUMBER_THREADS="16"` and `CONFIG_YOCTO_PARALLEL_MAKE="16"` in `project-spec/configs/config` — **plain numbers only**. PetaLinux prepends `-j` itself; writing `"-j 16"` yields `PARALLEL_MAKE = "-j -j 16"` → `ValueError: invalid literal for int() with base 10: '-j'` → parse halt. Don't exceed 16 (15 GB RAM → OOM risk).

## Build

```bash
source /home/chang/petalinux/2024.2/settings.sh /home/chang/petalinux/2024.2 && petalinux-build
```

**Known false failure:** first-ever build may print `Tasks Summary: ... all succeeded` but exit non-zero with dozens of `ERROR ... Unable to find file file://...siginfo` lines (network sstate mirror lacks some `.siginfo`). Tasks DID succeed. **Rerun the same command once** — second run hits local sstate, exits 0, and completes the images/linux copy step. Never use `--clean` for this; don't bother adding `SIGGEN_LOCKEDSIGS_SSTATE_EXISTS_CHECK` (present in local.conf all along; does not suppress these fetcher ERRORs). First full build: ~1.5 h at 16 threads (network sstate ~92% hit).

## Verify (mandatory after build — sstate can mask config changes)

```bash
dtc -I dtb -O dts images/linux/system.dtb 2>/dev/null | grep -A3 "partition@"
# expect reg = <0x00 0x800000>, <0x800000 0x40000>, <0x840000 0xdc0000>
grep CONFIG_ENV_OFFSET $(find build/tmp/work -path "*u-boot-xlnx*git/build/.config" 2>/dev/null | head -1)
# expect 0x800000 / REDUND 0x820000 (work dir is rm_work-cleaned; regenerate via
# `petalinux-build -c u-boot -x do_configure`, then read .config)
```

Sizes: `BOOT.BIN` ≤ 8 MiB (typ ~5.0), `image.ub` ≤ 13.75 MiB (typ ~4.7).

**Env offsets are owned by `project-spec/meta-user/recipes-bsp/u-boot/files/bsp.cfg`** (`CONFIG_ENV_OFFSET=0x800000`, `_REDUND=0x820000`, `CONFIG_ENV_SIZE/SECT_SIZE=0x20000`). Upstream `xilinx_zynq_virt_defconfig` defaults to `0xE00000`, which lands INSIDE the kernel partition (mtd2) — every `flashcp image.ub /dev/mtd2` would erase saved env. There is NO "auto-derivation from Flash Settings" (docs §3.1 claim is wrong). After editing bsp.cfg: `petalinux-build -c u-boot` (not signature-locked; rebuilds locally), then repackage BOOT.BIN.

## Package

```bash
# BOOT.BIN = FSBL + bitstream + U-Boot
# bitstream: external Vivado build ../bit/pocket_ut_top.bit — NOT images/linux/system.bit
petalinux-package --boot --fsbl images/linux/zynq_fsbl.elf --fpga ../bit/pocket_ut_top.bit --u-boot images/linux/u-boot.elf --force

# WIC SD image (2 GiB FAT32 'boot' + 4 GiB ext4 'root', fixed sizes, ~6 GiB file)
petalinux-package --wic --bootfiles "BOOT.BIN image.ub"
```

- WIC output: `images/linux/petalinux-sdimage.wic`, kickstart `build/rootfs.wks`. Overwrites in place (no `rm` needed).
- `--wic` may hit the same siginfo false-failure while building `wic-tools` → rerun once, same fix as build.
- No `--imagesdir` flag needed; `--bootfiles "BOOT.BIN image.ub"` is the complete verified invocation.

## Deploy to /mnt/e/pocket_ut (final step)

After packaging, sync the four deployment artifacts — `BOOT.BIN`, `boot.scr`, `image.ub`, `rootfs.tar.gz` — from `images/linux/` to `/mnt/e/pocket_ut` (WSL Windows-drive mount). One command does the whole per-file dance (run from project root):

```bash
.zcode/skills/petalinux-generate/scripts/deploy_artifacts.sh
```

Per file the script: compares md5 against the target and **skips if identical** (DrvFs writes are slow — don't rewrite ~40 MB needlessly); if different, **backs up the old target copy to `/mnt/e/pocket_ut/backup/<timestamp>/` first**, then overwrites with the fresh `images/linux/` file; if the target file doesn't exist, plain copy. Fails loudly if any of the four artifacts is missing from `images/linux/` (build/package first). Idempotent — a rerun with unchanged artifacts skips all four.

## Deployment Caveats

- Board boots QSPI (BOOT.BIN) + eMMC rootfs (`root=/dev/mmcblk1p1` in bootargs). The WIC is a **rescue/provision disk**, NOT a self-contained SD-Linux (kernel mounts eMMC, not SD p2).
- WIC needs a ≥8 GB SD card; write with Etcher/Rufus raw mode.
- After flashing new BOOT.BIN, U-Boot env moves to 0x800000 (mtd1): first boot shows `bad CRC` and stops at `Zynq>` — expected; rebuild env over serial per docs/project-configuration.md §6.3.

## Common Mistakes

| Mistake | Reality |
|---|---|
| `source settings.sh` without path arg in a wrapper shell | PETALINUX → CWD, tool not found. Always pass install dir as arg |
| Fixing libtinfo via global LD_LIBRARY_PATH | Bitbake server strips it; sanity check still fails. Use the in-dir symlink + skip var |
| `CONFIG_YOCTO_PARALLEL_MAKE="-j 16"` | Generates `-j -j 16`, parse halt. Plain `"16"` |
| Treating siginfo ERROR exit as build failure | All tasks succeeded; rerun once. Never `--clean` |
| Trusting defconfig env offsets / "auto-derivation" | bsp.cfg is the single source; 0xE00000 default corrupts layout |
| Blind `cp` of artifacts to /mnt/e without hash check | Rewrites ~40 MB over slow DrvFs every run and clobbers the old copies. Use `scripts/deploy_artifacts.sh` (skips identical, backs up before overwrite) |
