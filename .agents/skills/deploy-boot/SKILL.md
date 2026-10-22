---
name: deploy-boot
description: Use when deploying pocket_ut BOOT.BIN, boot.scr, and image.ub over passwordless SSH to petalinux@192.168.10.2, or checking whether /home/petalinux/boot matches the local build. Covers file deployment; flashing QSPI and rebooting are separate operations.
---

# Deploy Boot

将开发主机的三个引导文件同步到开发板，先比较 SHA-256，仅替换不同或缺失的文件。

| 项目 | 默认值 |
|---|---|
| SSH | `petalinux@192.168.10.2`，免密登录 |
| 本地源目录 | `/home/chang/pocketut/iso/images/linux` |
| 板端目标目录 | `/home/petalinux/boot` |
| 文件 | `BOOT.BIN`、`boot.scr`、`image.ub` |
| 旧文件备份 | 板端 `backup/YYYYMMDD-HHMMSS/<原文件名>` |

## 执行

先运行只读预检，查看每个文件的 `SAME` / `CHANGE` 状态及备份目录权限：

```bash
python3 ~/.codex/skills/deploy-boot/scripts/deploy_boot.py --check
```

用户要求部署时，预检通过后运行：

```bash
python3 ~/.codex/skills/deploy-boot/scripts/deploy_boot.py
```

技能安装在其他位置时，按当前 `SKILL.md` 所在目录定位脚本。用户另有指定时可通过 `--source`、`--host`、`--destination` 覆盖默认值；不凭空切换到其他构建产物。

部署脚本会固定本地文件快照，仅上传差异文件到板端临时目录，校验上传结果，完成并校验所有必要备份后，逐个原子替换目标文件。最后再次验证三个目标文件的 SHA-256。相同文件保持不动；缺失文件直接补齐。三个文件全部相同则不上传、不建备份。

## 板端约定与权限

- 沿用现有 `backup/<时间戳>/` 结构。新备份保留原文件名；现有 `mtd0.bak` / `mtd2.bak` 是 Flash 原始分区备份，保持原样。
- 时间戳来自开发主机，避免依赖板端未校准的时钟（检查时为 2018 年）。同名备份目录存在即停止，保留旧备份。
- 检查时 `backup` 属于 root、`petalinux` 无写权限，且 `sudo` 需要密码。需要备份但目录不可写时，脚本在替换前停止，不跳过备份、不索取或保存密码。用户可在板端交互终端执行一次：

  ```bash
  sudo chown petalinux:petalinux /home/petalinux/boot/backup
  ```

  此命令只修改备份父目录的所有者，保留已有备份内容与权限。修改后重新预检。
- SSH 使用 `BatchMode=yes`，沿用主机密钥校验。连接或校验失败即停止，不自动重试。若有遗留 `.deploy-boot.lock`，先调查上次操作及是否仍有部署进程，再处理锁。
- 三个文件逐个替换，不构成整体事务。若替换中途失败，报告已输出的备份位置，重新检查目标文件后决定恢复或再次部署。

操作范围是上述三个文件的部署。保留 `rootfs.tar.gz`、`update-flash.sh` 和已有备份；不执行烧写脚本、`flashcp`、MTD 写入、SD 同步或重启。创建或修改技能本身只需只读板端预检，不能据此执行实际部署。

## 验证脚本

```bash
python3 ~/.codex/skills/deploy-boot/scripts/test_deploy_boot.py
```

测试通过本地 shell 替代 SSH 传输，在临时目录验证备份、跳过、缺失文件、备份失败保护和最终校验，不连接开发板。
