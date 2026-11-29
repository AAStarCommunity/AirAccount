> 创建: 2026-11-29 19:24 +0700（本机时间）
> 修订: 2026-11-29 21:40 +0700 — USB 引导零写入试跑；uuu 改 `-b emmc`；补离线实证与只读探针
> 修订: 2026-11-29 23:10 +0700 — 按 Codex 对抗审查（2 Critical / 9 High / 7 Medium / 1 Low）逐条修正：逐 UUID 探针、停写后同一时点备份、试跑用存储副本、日志按偏移取增量、BOOT_ACK 保留、每板核对 TA、备份清单可校验

# 更换 OP-TEE TA 签名密钥（Stage 1）

适用：3 块 NXP FRDM-IMX93。顺序：

1. 板 B：测试板（kms1，钱包是测试数据），先做；
2. 板 C：第二；
3. 板 A：生产板（kms.aastar.io，在机房），最后做。

三块板的 BSP 都是 **lf-6.18.2-1.0.0**，OP-TEE 是 `nxp-imx/imx-optee-os` 提交 `e7ed997213779e3d1b7417461c5b4847d3230db9`。不要按 lf-6.12.49 来做。

本阶段只把 OP-TEE 里用来验 TA 签名的公钥，从公开的默认钥匙换成我们自己的钥匙。不烧熔丝，不做 `ahab_close`，芯片保持 OEM Open。熔断是 Stage 2，见 `02-ahab-secure-boot-fuse.md`。

## 一页总览

| 阶段 | 做什么 | 写不写 eMMC 系统区 | 失败怎么退 |
|---|---|---|---|
| 0 | 在构建机上核对产物（2026-11-29 已做，见下表） | 不写 | 不涉及板子 |
| 1 | 停掉所有写入方，在同一时点做完整备份，记录现状 | 不写（备份目录除外） | 恢复服务 |
| 2 | **试跑 A**：USB 引导「我们自编、仍信任默认钥匙」的镜像，对**存储副本**跑逐钱包只读探针 | **不写** | 断电，拨回 eMMC 启动，把原存储目录放回 |
| 3 | **试跑 B**：换上新钥匙签的 TA，USB 引导「新钥匙」镜像，跑探针和反向验证 | 只换 rootfs 上一个 `.ta` 文件 | 同上，再把旧 `.ta` 拷回 |
| 4 | 用 uuu 把新 bootloader 写入 eMMC boot 分区，保留原来的 `PARTITION_CONFIG` | 写 boot 分区 | USB 下载模式下把备份的旧 bootloader 写回 |
| 5 | 冷启动复查，恢复服务，健康检查（板 B 另跑 E2E） | 服务开始正常读写 | 见阶段 5 |

阶段 2 和 3 是从 USB 把 bootloader 送进内存直接跑，eMMC boot 分区不动。TEE 存储也只用副本，原目录原样保留，所以读失败时 OP-TEE 即使删掉它认为损坏的对象，删的也只是副本。只有阶段 4 才写 boot 分区。到那时，新镜像已经在这块板、这份 rootfs、这份存储的副本上跑通过两次。

## 目的 / 威胁模型

挡住：

- 有人用公开的 OP-TEE 默认钥匙签一个同 UUID 的恶意 TA，放进 `/lib/optee_armtz`，让 OP-TEE 加载它，进而读我们 TA 的安全存储。现在三块板都信任这把公开钥匙：RSA-4096，RSA-PSS，算法号 `0x70414930`，模数前缀 `E9EE8263`，就是仓库里的 `kms/keys/mx93_ta_sign_lf6.18.pem`。
- 换完之后，用默认钥匙签的 TA 一律被拒。

挡不住（要等 Stage 2）：

- 拿到 root 的人换掉整个 bootloader，也就是连 OP-TEE 一起换掉。TA 公钥嵌在 `tee.bin` 里，`tee.bin` 在 eMMC boot 分区。OEM Open 时 ROM 不要求 OEM 签名。
- root 改 rootfs、改内核、改 U-Boot 环境。
- root 直接改 `/var/lib/tee` 里的密文。密文的钥匙来自 ELE HUK，和 TA 签名钥匙无关。这样做只会损坏存储，读不出钱包。

## 为什么钱包数据不受影响

安全存储的钥匙由 ELE HUK 派生，上下文字符串是 `TEE_for_HUK_ELE`，再经 `CFG_CORE_HUK_SUBKEY_COMPAT` 与 `CFG_CORE_HUK_SUBKEY_COMPAT_USE_OTP_DIE_ID` 派生，然后按 TA 的 UUID 派生。整条链里没有 TA 签名钥匙。我们 TA 的 UUID 不变，是 `4319f351-0b24-4097-b659-80ee4f824cdd`。

成立条件有三个：

1. HUK 和存储相关的开关全部保持 NXP 默认值。已核对：默认钥匙版和新钥匙版的 `conf.mk`、`conf.h` 完全相同；`CFG_IMX_ELE`、`CFG_CORE_HUK_SUBKEY_COMPAT`、`CFG_CORE_HUK_SUBKEY_COMPAT_USE_OTP_DIE_ID`、`CFG_REE_FS_HTREE_HASH_SIZE_COMPAT`、`CFG_REE_FS` 都是 `y`，`CFG_RPMB_FS` 是 `n`。
2. 编译器不同不影响结果。我们用 Ubuntu gcc，NXP 用 Yocto gcc，两边的二进制不可能逐字节相同。阶段 2 的「试跑 A」专门实测这一点。
3. 每一步写入之前都有一份停写后、同一时点的完整备份。

本阶段不改芯片生命周期。HUK 是否会随 OEM Open → Closed 变化，是 Stage 2 的问题，见 02 文档的「HUK 与生命周期」一节。

## 阶段 0　已备好的产物（构建机，2026-11-29）

位置：`build/mx93/optee-ta-key-20261129/`。该目录在 gitignore 里，不进仓库。完整清单见同目录的 `SHA256SUMS`。

| 文件 | sha256 | 说明 |
|---|---|---|
| `nxp-618/imx-boot-imx93-11x11-lpddr4x-frdm-sd.bin-flash_singleboot_gdet_auto` | `9bbf2505bb7f8e39e45313d5862fbbe1179ce506403513b1a5b61fa5be5a95db` | NXP 原厂 lf-6.18.2 FRDM bootloader，2207744 字节。取自主人已下载的 `LF_v6.18.2-1.0.0_images_IMX93EVK.zip` |
| `flash-nxp.bin` | 同上，`9bbf2505…` | 用下面的方法把原厂的三个 A 核镜像重新组装。**结果与原厂逐字节相同**，证明组装方法本身不改任何内容 |
| `tee-raw.default-key.bin` | `87ec1dd616f9c4acbc034843816f089426789efa33ff0c4bdd534de7c5b076e9` | 我们在 `e7ed997` 上自编的 OP-TEE，仍信任默认钥匙 |
| `tee-raw.our-key.bin` | `4d2599700653464df01af54fa7557de4a25577540d17e85a104512269ca1c452` | 同一份源码、同一套参数，只多了 `TA_PUBLIC_KEY` / `TA_SIGN_KEY`。和上一份仅差 509 字节，都在 `0x82cd4` 起的 512 字节公钥模数里 |
| `flash-def.bin` | `b12e482c81c908143ecb3827ba6b99782bfea14134a58bd3f3c428d6f8d2e7c1` | 原厂镜像，只把 TEE 换成 `tee-raw.default-key.bin`。阶段 2 用 |
| `flash-our.bin` | `b0d23fa09f5880abfd2c5f37d207c6926abad3f233dd454e211e1371affc0734` | 原厂镜像，只把 TEE 换成 `tee-raw.our-key.bin`。阶段 3、4 用 |
| `ta-ourkey-4319f351-0b24-4097-b659-80ee4f824cdd.ta` | `696eb5973710542a0660f6e4f4f62613a774692033bf495f6ccfb145eabd65d3` | 板 B 现在跑的 main TA，用新钥匙重签。签名头里的 ELF 哈希仍是 `e0afaddd…`，所以 attestation measurement 不变 |

已做的离线核对：

- 原厂 TEE（APP 容器第 3 项，加载地址 `0x96000000`，长 `0x94000`）里的公钥模数，与默认钥匙逐字节相同。版本串是 `lf-6.18.2-1.0.0-rc1-1-ge7ed99721`。
- `flash-def.bin`、`flash-our.bin` 与原厂相比只有两处不同：
  - APP 容器头里 TEE 那一项的 SHA-384 字段，48 字节，位于 `0x4f930`–`0x4f95f`；
  - TEE 镜像本身。
  
  ELE 固件、SPL+DDR、bl31、U-Boot、容器标志 `0x100010`（gdet_auto）都一字不差。
- 重签的 TA：用新公钥 `verify` 通过，用默认钥匙失败。旧 TA 用新公钥 `verify` 失败。

组装方法。工具是 imx-mkimage `c0debd7c0b4a125bd3ca66bc68f1915882b2bb62`，先执行 `make SOC=iMX9 bin`：

```bash
M=imx-mkimage/mkimage_imx8
F=<输入 flash.bin>        # 原厂文件，或从板上 boot0 按「实际镜像长度」截出的旧 bootloader
$M -soc IMX9 -parse   $F  # 期望：ROM 容器 1（ELE）、ROM 容器 2（SPL）、APP 容器 3 项 0x204E0000/0x80200000/0x96000000
$M -soc IMX9 -extract $F  # 得到 extracted_imgs/app_container1_img{1,2,3}.bin
$M -soc IMX9 -c \
   -ap extracted_imgs/app_container1_img1.bin a55 0x204E0000 \
   -ap extracted_imgs/app_container1_img2.bin a55 0x80200000 \
   -ap <TEE 文件>                              a55 0x96000000 -out app.img
# APP 容器的偏移：按 1 KiB 步进找 tag 0x87 的容器头，原厂文件是 0x4f800
python3 -c "import sys;b=open(sys.argv[1],'rb').read();a=open('app.img','rb').read();open('flash-new.bin','wb').write(b[:0x4f800]+a)" $F
```

每份新输入都先做一次自检：`<TEE 文件>` 用 `extracted_imgs/app_container1_img3.bin`，输出必须和输入逐字节相同。自检通过后才换成我们的 TEE。`img2` 已经是带 `head.hash` 的 `u-boot-hash.bin`，直接用。

钥匙：

- 私钥 `~/.airaccount/ta-signing/ta_sign_rsa4096.pem`，权限 600；公钥是同目录的 `.pub.pem`。三块板共用一把，公钥模数 sha256 前缀 `8a188acbace8f8d7`。
- 私钥不上板、不进仓库、不写进本文。主人另做一份离线备份。
- 私钥丢了也不会丢钱包：可以回退到默认钥匙版的 OP-TEE，再用默认钥匙签 TA。**这只在 OEM Open 时成立。** Stage 2 关断后，bootloader 必须用 SRK 签名；那时丢了 TA 私钥，就要用 SRK 重签整份 bootloader 才能换 TA 钥匙。所以 TA 私钥的离线备份也列进了 Stage 2 步骤 9 的检查单。

## 前置条件和检查清单

- [ ] 板子是 OEM Open，没烧 SRK，没跑过 `ahab_close`。现在的 U-Boot 没编 `CONFIG_AHAB_BOOT`，没有 `ahab_status` 命令，这是正常的。
- [ ] 刷写机是 Mac，用 Homebrew 的 uuu `1.5.243`（`uuu -V` 显示 `libuuu_1.5.243-0-g230f1b1`），直连板子的 USB 下载口 J2。
- [ ] **绝不用 `uuu -b emmc_all`。** `uuu -bshow emmc_all` 显示：只给一个文件时，`_image` 默认就是 `_flash.bin`，脚本会执行 `FB: flash -raw2sparse all _image`，把 bootloader 写到 user 区开头，分区表会被毁掉。本文用自己审过的 `write-emmc.lst`（阶段 4），它和内置的 `emmc` 脚本一样只写 boot 分区，另外保留原来的 BOOT_ACK。
- [ ] 拨码开关 SW1 的读法：本仓库历史记录把 USB 下载写成 `0001`、eMMC 启动写成 `0010`，NXP 手册的表格则按物理开关顺序写成 `1000` / `0100`。两种写法方向相反。**拨码不以数字为准**，每次拨完用现象确认：
  - USB 下载：上电后串口没有输出，Mac 上 `uuu -lsusb` 能看到 `1fc9:014e`；
  - eMMC 启动：串口出现 SPL 和 U-Boot。
- [ ] 串口波特率：板 B 是 57600，设备名形如 `/dev/cu.usbmodem…831`；板 A 是 115200；板 C 先记下来。
- [ ] 顺序是 B → C → A。前一块阶段 5 没通过，不动下一块。
- [ ] 板 A 在机房。阶段 2–4 要有人能拨 SW1、接 USB 和串口，还要主人同意的停机时间。
- [ ] 写 boot 分区只用 uuu，不在 Linux 里用 `dd` 写。从 boot 分区读出做备份可以。
- [ ] 板上每条命令都在 `set -euo pipefail` 的 shell 里执行，任何一条失败就停。每次新登录都重新设置下文的环境变量。

## 阶段 1　停写、备份、记录现状（板子从 eMMC 正常启动）

### 1.1　确认实际路径（只读）

```bash
set -euo pipefail
systemctl cat kms-api.service
systemctl show kms-api.service -p WorkingDirectory -p ExecStart -p Environment -p EnvironmentFiles -p StandardOutput -p StandardError
grep -E '^KMS_DB_PATH=' /etc/airaccount/kms.env 2>/dev/null || true
ls -l /data/kms/kms.db 2>/dev/null || true
```

按 CA 源码（`kms/host/src/api_server.rs` 约第 6332 行）确定实际用的数据库：

1. 环境变量 `KMS_DB_PATH`；
2. 否则，`/data/kms` 存在就用 `/data/kms/kms.db`；
3. 否则用 WorkingDirectory 下的 `kms.db`。

把结论记成 `DB=`。日志目的地也要记下：本仓库的 unit 写的是 `append:/var/log/kms-api.log`，板上若是 `journal` 就记 `journal`。记成 `LOG=`。

再记：

```bash
cat /proc/cmdline                                  # root=…
lsblk; ls -l /dev/mmcblk0boot0 /dev/mmcblk0boot1   # eMMC 应是 mmcblk0
cat /sys/block/mmcblk0/device/name /sys/block/mmcblk0/device/serial 2>/dev/null   # eMMC 身份
dmesg | grep -i optee                              # revision 行
ls -l /lib/optee_armtz/
systemctl list-unit-files --state=enabled | grep -iE 'kms|dirf|dvt|airaccount|update' || true
systemctl list-timers --all | grep -iE 'kms|dirf|dvt|airaccount|update|health' || true
```

`/lib/optee_armtz` 里除我们之外的 TA（NXP 自带示例、pkcs11 等），换钥匙后会加载失败。若有服务依赖它们，停下来告诉主人。

然后在串口上打断 U-Boot 自动启动，只看不改，**不要执行 `saveenv`**：

```text
=> mmc dev 0
=> mmc partconf 0          # 整行记下：BOOT_ACK、BOOT_PARTITION_ENABLE（预期 1 = boot0）、PARTITION_ACCESS
=> printenv                # 整段记下，重点是 mmcdev / mmcroot / fdtfile / bootcmd / 自定义变量
=> boot
```

看串口日志，记下正常启动实际走的是哪条路径：`Running BSP bootcmd` → `Booting from mmc`，还是 `bootflow` / extlinux。

### 1.2　停掉所有写入方

```bash
systemctl disable --now kms-api.service
systemctl disable dirf-repair.service 2>/dev/null || true
# 1.1 列出的 timer（健康检查、更新器等）逐个 disable --now，原状态记到纸上
# 板 A：DVT 节点的 BLS / operator 私钥在 TEE 里，DVT 服务也要停，原状态记下
systemctl is-active kms-api.service || true     # 应是 inactive
```

这里只 disable，不 mask。原因：仓库里的 `kms-api.service` 有 `Requires=dirf-repair.service`，mask 之后手动启动 kms-api 会直接失败。dirf 修复只在 `dirf.db` 小于 512 字节或 `stat` 失败时才执行 `rm -f`。所以每次手动启动 kms-api 之前，先确认 `dirf.db` 存在、不小于 512 字节、sha256 和备份相同。

### 1.3　同一时点完整备份

kms-api 已停，数据库和 TEE 存储都静止了。在这个状态下备份，三份数据在同一时点：

```bash
set -euo pipefail
BOARD=B                                    # 每块板改
DB=/opt/airaccount/kms.db                  # 按 1.1 的结论
D=/root/secboot-backup-$BOARD-$(date +%Y%m%d-%H%M%S); mkdir "$D"; cd "$D"
echo "$D" > /root/secboot-current           # 之后只用这个确切目录，不用通配符

# 钱包清单：从实际数据库只读导出。失败或为空就停
sqlite3 -readonly "$DB" 'select key_id from wallets order by key_id;' > wallets.txt
test -s wallets.txt
if grep -qvE '^[0-9a-f-]{36}$' wallets.txt; then echo '有非 UUID 的行'; exit 1; fi
wc -l < wallets.txt

sqlite3 "$DB" ".backup '$D/kms.db.bak'"      # 一致性备份（WAL 也一并处理）
tar -C / -czf var-lib-tee.tgz var/lib/tee
tar -C / -czf optee_armtz.tgz lib/optee_armtz
for p in opt/airaccount etc/airaccount root/AirAccount data/kms; do
  [ -e /$p ] && tar -C / -czf "$(echo $p | tr / -).tgz" $p
done
dd if=/dev/mmcblk0boot0 of=mmcblk0boot0.img bs=1M
blockdev --getsize64 /dev/mmcblk0boot0 > boot0.size
test "$(stat -c %s mmcblk0boot0.img)" = "$(cat boot0.size)"
(cd /var/lib/tee && find . -type f -print0 | sort -z | xargs -0 sha256sum) > tee-files.sha256
sha256sum $(ls | grep -v '^files.sha256$') > files.sha256
sync
```

把 `$D` 整个目录拷到 Mac，然后在 Mac 上：

```bash
cd <拷回的目录> && shasum -a 256 -c files.sha256
for t in *.tgz; do tar -tzf "$t" >/dev/null; done
test "$(stat -f %z mmcblk0boot0.img)" = "$(cat boot0.size)"
```

任何一条失败，都不进入下一步。

**记下第一次备份。** Mac 上的校验全部通过后，回到板上执行。还原存储快照只认这个指针：

```bash
set -euo pipefail
if [ -e /root/secboot-first ]; then
  cat /root/secboot-first     # 已经有指针：必须是本轮记录表里写的那个目录，而且目录还在；否则停，查清楚再继续
  test -d "$(cat /root/secboot-first)"
else
  cat /root/secboot-current > /root/secboot-first
fi
```

把 `cat /root/secboot-first` 的结果抄进记录表。1.3 失败、按回退删掉备份目录时，如果 `/root/secboot-first` 指向的就是被删的目录，一并删掉它。

**确定板上旧 bootloader 的实际长度。** 不要按原厂文件的长度去截：

在 Mac 上、拷回的备份目录里执行。`M` 是阶段 0 编好的 mkimage，写绝对路径：

```bash
set -euo pipefail
M=<imx-mkimage 目录的绝对路径>/mkimage_imx8
$M -soc IMX9 -parse mmcblk0boot0.img > parse-board.txt
# 最后一个容器（APP 容器）的偏移 + 其中最后一项镜像的 Offset + Size，向上取整到 1 KiB，就是旧镜像长度 L
# 原厂文件 L = 0x4f800 + 0x137800 + 0x94000 = 2207744
L=                     # 填这次从 parse-board.txt 算出的十进制字节数；不填，下一行就中止
test "$L" -gt 0
head -c "$L" mmcblk0boot0.img > old-flash.bin
shasum -a 256 old-flash.bin
# L 之后到 boot0 结尾必须全是 0x00 或全是 0xff；不是就停，说明还有没解释的数据
z=$(tail -c +$((L+1)) mmcblk0boot0.img | LC_ALL=C tr -d '\000' | wc -c)
f=$(tail -c +$((L+1)) mmcblk0boot0.img | LC_ALL=C tr -d '\377' | wc -c)
test "$z" -eq 0 || test "$f" -eq 0
```

- `old-flash.bin` 的 sha256 等于 `9bbf2505…`：板上就是原厂镜像，直接用阶段 0 的 `flash-def.bin` / `flash-our.bin`。
- 不等于：以 `old-flash.bin` 为输入，按阶段 0 的方法重新组装，先做逐字节自检。结构和原厂不同（容器数、偏移、加载地址），就停下来。

### 1.4　旧系统基线探针

启动 kms-api，在旧 OP-TEE 上跑一遍下文的「只读探针」，结果必须通过。这一遍是基线，证明探针本身能用，也证明 API key、日志路径都配对了。跑完 `systemctl stop kms-api.service`。

再确认探针**不改 TEE 存储**。后面「还原后 diff 必须无输出」靠的就是这一点：

```bash
D=$(cat /root/secboot-current)
(cd /var/lib/tee && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$D/tee-files.after-probe.sha256"
diff "$D/tee-files.sha256" "$D/tee-files.after-probe.sha256"
```

`diff` 必须没有输出。有输出就停：记下变了哪些文件，查清是谁写的，再决定是否继续。这时还没写过任何系统区域，停下来不需要回退。

| 可逆？ | 是 |
|---|---|
| 执行前确认 | 串口上没有 `saveenv`；`dd` 的方向是 `if=` 设备、`of=` 普通文件 |
| 失败如何发现 | 任何命令非 0 退出；Mac 上校验失败；`wallets.txt` 为空；基线探针不过；探针前后的 TEE 存储哈希不同 |
| 回退方法 | 删除这次的备份目录；若 `/root/secboot-first` 指向它，一并删除；恢复服务和 timer。到这里还没写过任何系统区域 |

## 只读探针（阶段 1.4、2、3、5 通用）

目的：证明 TA 真的从安全存储里**逐个解密**出了 `wallets.txt` 里的每个钱包。做法是对每个钱包调用 `BeginAuthentication`。CA 会调 TA 的 `GetChallenge`，TA 走 `load_wallet_cached` 读出钱包。这个过程不需要 passkey；即使钱包没有登记凭证，CA 也照样向 TA 请求 challenge。

**坑：TA 出错时，CA 会悄悄回退到主机随机数，HTTP 仍然返回 200**（见 `api_server.rs` 的 `begin_authentication`）。所以只看状态码不算数，必须在**本次新增的日志**里，逐个 UUID 找到成功那一行。

```bash
set -euo pipefail
D=$(cat /root/secboot-current); BOARD=B
LOG=/var/log/kms-api.log        # 1.1 记下的值
# 若 1.1 确认日志在 journal：在下面 systemctl start 之前加一行 T0=$(date '+%Y-%m-%d %H:%M:%S')，
# 并把 tail -c 那一行换成 journalctl -u kms-api.service --since "$T0" -o cat > "$D/probe-log.txt" 
stat -c %s /var/lib/tee/dirf.db | awk '$1<512{exit 1}'
O=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
systemctl start kms-api.service
for i in $(seq 30); do curl -sf http://127.0.0.1:3000/health >/dev/null && break; sleep 2; done
API=http://127.0.0.1:3000
AK=()                           # 板 A、C 是 fail-closed：AK=(-H "x-api-key: $KMS_API_KEY")
# 下面用 ${AK[@]+"${AK[@]}"}：bash 4.4 以前，set -u 下展开空数组会报错，这种写法在各版本都不报错
: > "$D/probe-http.txt"
while read -r kid; do
  code=$(curl -s -o /dev/null -w '%{http_code}' ${AK[@]+"${AK[@]}"} -H 'Content-Type: application/json' \
         -H 'x-amz-target: TrentService.BeginAuthentication' -d "{\"KeyId\":\"$kid\"}" $API/BeginAuthentication)
  echo "$code $kid" >> "$D/probe-http.txt"
done < "$D/wallets.txt"
sleep 2
tail -c +$((O+1)) "$LOG" > "$D/probe-log.txt"
systemctl stop kms-api.service

# 判定：每个 UUID 都是 200，并且恰好有一行“这个 UUID 的 TA nonce”；全程没有 fallback
N=$(wc -l < "$D/wallets.txt")
test "$(grep -c '^200 ' "$D/probe-http.txt")" = "$N"
while read -r kid; do
  test "$(grep -c "using TA-issued challenge nonce for key_id=$kid" "$D/probe-log.txt")" = 1
done < "$D/wallets.txt"
if grep -q 'falling back to host-random challenge' "$D/probe-log.txt"; then echo '出现 fallback'; exit 1; fi
echo "PROBE PASS $N wallets"
```

任何一条判定不成立，脚本都会中止，不会打印 `PROBE PASS`。注意：bash 对以 `!` 取反的命令不触发 `set -e`，所以本文的判定一律写成 `test …` 或 `if …; then exit 1; fi`，不用 `! cmd`。日志文件拿不到，按失败处理。探针会往 REE 侧的 `kms.db` 写 challenge 记录，那是 SQLite，已在 1.3 里备份过，不是 TEE 存储。

## 试跑时的存储副本（阶段 2、3 通用）

OP-TEE `e7ed997` 遇到 `TEE_ERROR_CORRUPT_OBJECT` 时会调用 `remove_corrupt_obj()` 删除对象（`core/tee/tee_svc_storage.c`）。新 OP-TEE 读不出原密文时，原件可能被删。所以试跑只给它一份副本：

```bash
set -euo pipefail
D=$(cat /root/secboot-current)
systemctl stop kms-api.service tee-supplicant@teepriv0.service
mv /var/lib/tee /var/lib/tee.orig                 # 原件改名，不碰内容
mkdir /var/lib/tee && tar -C / -xzf "$D/var-lib-tee.tgz"
chown -R --reference=/var/lib/tee.orig /var/lib/tee; chmod --reference=/var/lib/tee.orig /var/lib/tee
systemctl start tee-supplicant@teepriv0.service
```

试跑结束后，无论成败都还原：

```bash
systemctl stop kms-api.service tee-supplicant@teepriv0.service
rm -rf /var/lib/tee && mv /var/lib/tee.orig /var/lib/tee
(cd /var/lib/tee && find . -type f -print0 | sort -z | xargs -0 sha256sum) | diff - "$D/tee-files.sha256"
```

`diff` 必须没有输出。重复试跑时，每轮都从 tgz 重新解出一份新副本，不在用过的副本上重试。

## 阶段 2　试跑 A：USB 引导 `flash-def.bin`，零写入

目的：验证「我们自己编的 OP-TEE 能读这块板的真实存储」。TA 和钥匙都不变。

在 Mac 上，把脚本和 `flash-def.bin` 放在同一个目录，文件名不带路径。uuu 会把脚本所在目录拼到文件名前。

`usbboot-def.lst`：

```text
uuu_version 1.5.243
SDPS: boot -f flash-def.bin
SDPV: delay 1000
SDPV: write -f flash-def.bin -skipspl
SDPV: jump
FB: ucmd setenv mmcdev 0
FB: ucmd setenv mmcroot <1.1 里 /proc/cmdline 的 root= 部分，如 /dev/mmcblk0p2 rootwait rw>
FB: ucmd setenv fdtfile <1.1 里 printenv 的 fdtfile>
FB: ucmd mmc dev 0
FB: ucmd run loadimage
FB: ucmd run loadfdt
FB: acmd run mmcboot
FB: done
```

依据是 uboot-imx `lf-6.18.2-1.0.0`（`99518e6b`）：

- USB 启动时，`common/autoboot.c` 会加载默认环境并执行 `bootcmd_mfg`。没有 initrd 时它进入 `fastboot 0`，uuu 才能发 `FB:` 命令。
- 默认环境里 `mmcdev=1`（SD 卡）、`mmcroot=/dev/mmcblk1p2`，所以脚本要显式改成 eMMC，并照搬 1.1 记下的值。
- 1.1 看到的正常启动路径如果不是 `bsp_bootcmd → mmcboot`，就按实际路径改写脚本。

操作：

1. 在正常系统里按「试跑时的存储副本」换上副本，然后断电。
2. SW1 拨到 USB 下载，按前置条件里的现象确认。USB 线接 J2，串口开着。
3. 上电，在 Mac 上执行 `uuu usbboot-def.lst`。串口应依次出现：SPL、U-Boot、`Boot from USB for mfgtools`、fastboot、`Booting from mmc ...`、Linux。
4. 登录后执行 `dmesg | grep -i optee`，revision 行仍应含 `e7ed997213779e3d`。
5. 跑只读探针。kms-api 是 disabled 状态，开机不会自启。
6. 断电，SW1 拨回 eMMC 启动。在旧系统里按上文还原原件，`diff` 必须没有输出。

| 可逆？ | **是。** boot 分区没写；TEE 只用了副本 |
|---|---|
| 执行前确认 | 1.3 的备份已在 Mac 上校验通过；1.4 基线探针已通过；kms-api 是 disabled；脚本里写的是 `flash-def.bin` |
| 失败如何发现 | uuu 报错；没进 fastboot；Linux 没起来；探针没有打印 `PROBE PASS` |
| 回退方法 | 断电，拨回 eMMC 启动，还原原件。探针没过就**停在这里**，Stage 1 不再继续，带回 `probe-log.txt` 分析 |

## 阶段 3　试跑 B：换 TA，USB 引导 `flash-our.bin`

### 3.1　确认这块板的 TA 可以复用重签产物

```bash
set -euo pipefail
U=4319f351-0b24-4097-b659-80ee4f824cdd
sha256sum /lib/optee_armtz/$U.ta
```

把这个文件拷到构建机，执行 `sign_encrypt.py display --in <文件>`，记下 `hash:`，也就是 ELF 的 SHA-256。

- 等于 `e0afaddd9f1d2ff155e4a839b990b47b260d2f2ae6968cf91339ab501aee3fa7`：直接用阶段 0 的 `ta-ourkey-….ta`。
- 不等于：说明这块板跑的是另一份 TA。从**这块板自己的** `.ta` 里取出 ELF 来重签。`display` 输出的 `TA offset` 和 `TA size` 就是 ELF 在文件里的位置：

  ```bash
  dd if=<板上 .ta> of=stripped_ta bs=1 skip=<TA offset> count=<TA size>
  sha256sum stripped_ta          # 必须等于 display 里的 hash
  python3 scripts/sign_encrypt.py sign-enc --uuid $U --ta-version 0 --in stripped_ta --out new-$U.ta --key <新私钥>
  python3 scripts/sign_encrypt.py display --in new-$U.ta   # hash 必须仍等于原值
  python3 scripts/sign_encrypt.py verify --uuid $U --in new-$U.ta --key <新公钥>
  ```

  这样新文件和板上原 TA 只差签名封装，业务代码、功能开关、版本完全相同。

### 3.2　换 TA，试跑

在正常系统里执行：

```bash
set -euo pipefail
U=4319f351-0b24-4097-b659-80ee4f824cdd; D=$(cat /root/secboot-current)
NEW=/root/ta-newkey-$U.ta                     # 从 Mac 拷上来
echo "<3.1 记下的新 TA sha256>  $NEW" | sha256sum -c
install -m 0444 "$NEW" /lib/optee_armtz/$U.ta
sha256sum /lib/optee_armtz/$U.ta              # 必须等于新 TA
sync
```

从此刻起，旧的 eMMC bootloader 会拒绝这个 TA。kms-api 是 disabled 状态，没有影响。

然后：

1. 换上存储副本；
2. 断电，拨到 USB 下载；
3. 执行 `uuu usbboot-our.lst`，内容和阶段 2 的脚本相同，只把文件名换成 `flash-our.bin`；
4. 登录后跑只读探针，必须通过；
5. **反向验证**，证明默认钥匙签的 TA 确实被拒：

   ```bash
   set -euo pipefail
   U=4319f351-0b24-4097-b659-80ee4f824cdd; D=$(cat /root/secboot-current); LOG=/var/log/kms-api.log
   OLDSHA=$(tar -xzOf "$D/optee_armtz.tgz" lib/optee_armtz/$U.ta | sha256sum | cut -d' ' -f1)
   tar -xzOf "$D/optee_armtz.tgz" lib/optee_armtz/$U.ta > /lib/optee_armtz/$U.ta
   test "$(sha256sum < /lib/optee_armtz/$U.ta | cut -d' ' -f1)" = "$OLDSHA"
   O=$(stat -c %s "$LOG"); systemctl start kms-api.service; sleep 10
   tail -c +$((O+1)) "$LOG" > "$D/negative-log.txt"; systemctl stop kms-api.service
   grep -E 'ffff000f|TEE_ERROR_SECURITY' "$D/negative-log.txt"     # 必须有：本次启动打开会话被安全拒绝
   install -m 0444 /root/ta-newkey-$U.ta /lib/optee_armtz/$U.ta
   sha256sum /lib/optee_armtz/$U.ta                                  # 必须等于新 TA
   ```

   换回新 TA 后**再跑一次只读探针**，必须通过。

   旧 TA 若还能打开会话，或者日志里看不到这次的拒绝记录，就停下。这说明跑的不是新 OP-TEE，或者组装出了问题。
6. 断电，拨回 eMMC 启动，还原存储原件。这一步之后 `/lib/optee_armtz` 里保留的是新 TA。

| 可逆？ | 是 |
|---|---|
| 执行前确认 | 阶段 2 通过；3.1 已确认 TA 的 ELF 哈希 |
| 失败如何发现 | 探针不过；反向验证没有本次的拒绝记录；换回新 TA 后探针不过 |
| 回退方法 | 断电，拨回 eMMC 启动，还原存储原件，从 `optee_armtz.tgz` 取回旧 TA 并核对 sha256，`systemctl enable --now kms-api` 并恢复 timer |

## 阶段 4　写入 eMMC boot 分区

⚠️ Stage 1 唯一一次写 boot 分区。芯片是 OEM Open，可以随时写回。

go/no-go，**写之前**全部核对：

- 阶段 2、3 在**这块板**上都通过；
- `/lib/optee_armtz/$U.ta` 是新钥匙签的那份；
- Mac 上有这块板的 `mmcblk0boot0.img`、`old-flash.bin`，`shasum -c` 通过；
- 1.1 记下的 `mmc partconf` 是 `BOOT_PARTITION_ENABLE: 1`（boot0）。不是 boot0 就停，先弄清板子从哪里启动；
- 要写的文件是 `flash-our.bin`（`b0d23fa0…`）或按 1.3 重组装、记录在案的那份；
- 脚本是下面这份 `write-emmc.lst`，`<ACK>` 填 1.1 读到的 BOOT_ACK 值（0 或 1）。

`write-emmc.lst`：

```text
uuu_version 1.5.243
SDPS: boot -f flash-our.bin
SDPV: delay 1000
SDPV: write -f flash-our.bin -skipspl
SDPV: jump
FB: ucmd setenv fastboot_dev mmc
FB: ucmd setenv mmcdev 0
FB: ucmd mmc dev 0
FB: flash bootloader flash-our.bin
FB: ucmd mmc partconf 0 <ACK> 1 0
FB: done
```

它和 uuu 1.5.243 内置的 `emmc` 脚本只有两点不同：

- 内置脚本用 `${emmc_ack}`，变量不存在时取 0，会把 BOOT_ACK 清掉。这里显式写回原值。
- 去掉了 `-scan*` 选项。内置 `emmc` 本来就没用它们。

`flash bootloader` 写入的位置，和这块板当初刷原厂镜像时相同，都是 fastboot 的 bootloader 分区。

执行：断电，拨到 USB 下载并确认，上电，`uuu write-emmc.lst`；完成后断电，拨回 eMMC 启动。

写完在串口 U-Boot 里执行 `mmc partconf 0`，必须和 1.1 的记录一致。进 Linux 后，先把 `flash-our.bin` 拷到 `/root/`，再比对：

```bash
set -euo pipefail
N=$(stat -c %s /root/flash-our.bin)
test "$(head -c "$N" /dev/mmcblk0boot0 | sha256sum | cut -d' ' -f1)" = "$(sha256sum /root/flash-our.bin | cut -d' ' -f1)"
echo READBACK OK
```

| 可逆？ | 是（OEM Open） |
|---|---|
| 失败如何发现 | uuu 报错；拨回 eMMC 后串口没有 U-Boot；回读的 sha256 或 partconf 不对 |
| 回退方法 | 把 `write-emmc.lst` 另存为 `write-old.lst`，文件名全部换成 `old-flash.bin`（1.3 截出的完整旧镜像，sha256 已核对），USB 下载模式下执行；拨回 eMMC 启动；从 `optee_armtz.tgz` 取回旧 TA；回读 partconf |

## 阶段 5　冷启动复查，恢复服务

1. 断电，等 10 秒，上电，从 eMMC 启动。
2. 跑只读探针，这次用的是**原件**，必须通过。
3. 恢复服务：
   ```bash
   systemctl enable dirf-repair.service 2>/dev/null || true
   systemctl enable --now kms-api.service
   # timer、DVT 按 1.2 纸上的记录逐项恢复
   ```
4. 健康检查：`/health`、`/version`、`/RollbackCounter`。
5. 板 B：再跑 `kms/test/run-full-e2e.sh`，必须 41/41。E2E 会建钥、签名。板 A、C 不跑 E2E。
6. 板 A：DVT 用 TEE 里的 BLS / operator 私钥做一次签名，确认正常。

回退分两种，动的东西不同，现场不要混用：

- **只回退 bootloader 和 TA**（新 OP-TEE 或新 TA 有问题，但存储完好）：按阶段 4 的回退方法写回 `old-flash.bin`，从 `optee_armtz.tgz` 取回旧 TA。**不碰 `/var/lib/tee`，也不碰 `kms.db`。** 服务恢复后新建的钱包会保留。按设计旧 OP-TEE 也能读它们，因为两版的 HUK 和存储格式相同（见「为什么钱包数据不受影响」）。**这是推断，没有实测**：试跑 A 只测了反方向（我们编的 OP-TEE 读 NXP 原版写的存储）。回退后在原件上跑一次探针；这时探针要用重新导出的 `wallets.txt`。
- **还原 1.3 的存储快照**：只在原件被改坏时用（探针对 1.3 清单里的钱包不过）。快照之后新建的钱包会丢。所以服务一旦恢复、有了新写入，要先停服务、重新做一次 1.3，把现场留作取证，再考虑还原。
  - 还原时用的是**第一次** 1.3 的目录：`$(cat /root/secboot-first)`，它的绝对路径也写在记录表里。重做 1.3 会改写 `/root/secboot-current`，新目录里装的是已经被改坏的存储，只能取证，不能用来还原。

| 失败如何发现 | 探针不过；健康检查失败；E2E 不是 41/41；DVT 签名失败 |
|---|---|
| 回退方法 | 见上面两种回退；存储完好时只用第一种 |

如果原件被改坏，恢复步骤是：

1. 先写回旧 bootloader 和旧 TA；
2. 停 kms-api 和 tee-supplicant；
3. 把坏目录改名留作现场；
4. 核对 `cat /root/secboot-first` 等于记录表里的「第一次备份目录」，不一致就停；
5. 从 `$(cat /root/secboot-first)/var-lib-tee.tgz` 整目录解回；
6. 用同一目录的 `kms.db.bak` 恢复同一批数据库；
7. `cat /root/secboot-first > /root/secboot-current`，让探针用第一次备份里的 `wallets.txt`；
8. 逐个 UUID 跑探针。

## 阶段 6　换下一块板

板 B 阶段 5 全部通过后，板 C 从阶段 1 开始做；板 C 通过后，再做板 A。

每块板都要重新做：路径确认、备份、boot0 长度解析、TA 的 ELF 哈希核对（3.1）、自己的钱包清单、自己的探针。不能假定三块板相同。

板 A 另外需要：停机时间；115200 串口；探针用 API key；停掉并恢复 DVT；做 DVT 签名确认。板 A 当天失败，就回退并停下，不在同一天做 Stage 2。

## 每块板的记录表

指纹和私钥不写进这张表。

| 板子 | 日期 | 第一次备份目录（绝对路径）/ files.sha256 | 旧镜像长度 L / old-flash sha256 | TA 的 ELF 哈希 | 阶段 2 探针 | 阶段 3 探针 / 反向 | partconf 前→后 | 阶段 5 |
|---|---|---|---|---|---|---|---|---|
| B | | | | | PASS N= | PASS / 拒绝码： | | 探针：　E2E：41/41 |
| C | | | | | | | | 探针：　健康： |
| A | | | | | | | | 探针：　健康：　DVT： |

现场补充：DB 路径和 LOG 路径；`/proc/cmdline` 里的 root；fdtfile；正常启动走的路径；eMMC 的 name/serial；`/lib/optee_armtz` 里的其他 TA。

## 已核实 / 仍未核实

已核实（2026-11-29）：

- uboot-imx tag `lf-6.18.2-1.0.0` = `99518e6b6f20cb6a2bf19115e355db9f58100af8` = meta-imx 配方的 SRCREV。
- FRDM defconfig：`CONFIG_FASTBOOT_UUU_SUPPORT=y`、`CONFIG_SYS_MMC_ENV_DEV=1`、`CONFIG_ENV_OFFSET=0x700000`，没有 `CONFIG_AHAB_BOOT`。
- `imx93_frdm.env`：`emmc_dev=0`、`mmcdev=CONFIG_SYS_MMC_ENV_DEV`、`mmcroot=/dev/mmcblk1p2`；`sec_boot=no` 时，`mmcboot` 执行 `booti ${loadaddr} - ${fdt_addr_r}`。
- `common/autoboot.c` 第 471–481 行：USB 启动时加载默认环境，执行 `bootcmd_mfg`；`include/env/nxp/imx_env.env` 的 `bootcmd_mfg` 在没有 initrd 时进入 fastboot。
- uuu 1.5.243 内置 `emmc` / `emmc_all` 脚本的原文（`uuu -bshow`）。
- 原厂 flash.bin 的结构、TEE 公钥、版本串；组装方法能逐字节复原原厂镜像。
- CA：`begin_authentication` 在 TA 失败时回退到主机随机数，成功时打印 `using TA-issued challenge nonce for key_id=<UUID>`；DB 路径的选择顺序；仓库 unit 的日志写到 `/var/log/kms-api.log`。
- OP-TEE `tee_svc_storage.c`：遇到损坏对象时执行 `remove_corrupt_obj()`。

仍未核实，要在板 B 现场确认：

- `usbboot-*.lst` 里的 `FB: acmd run mmcboot` 能否拉起 Linux。不能就断电，什么都没写过。
- `write-emmc.lst` 能否在 1.5.243 下正常执行。语法和内置脚本一样，第一次用在板 B 上。
- 旧 OP-TEE 能否读新 OP-TEE 写的对象（阶段 5 第一种回退依赖它）。是推断，没实测。
- 板上 bash 的版本。探针已写成不依赖 4.4+ 的形式。
- 反向验证时实际报出的错误码字样。
- 板上的 `/proc/cmdline`、fdtfile、partconf、DB 和日志的实际路径。

## 出处

- OP-TEE `e7ed997`：
  - `mk/config.mk`：第 237–241 行是 `TA_SIGN_KEY` / `TA_PUBLIC_KEY`；第 153、159、162、788 行是存储和 HUK 开关的默认值；
  - `core/drivers/crypto/ele/ele.c`：`tee_otp_get_hw_unique_key()`，上下文 `TEE_for_HUK_ELE`；
  - `core/tee/tee_svc_storage.c`：`remove_corrupt_obj()`；
  - `scripts/sign_encrypt.py`：默认算法 `0x70414930`。
- imx-mkimage `c0debd7`：`iMX93/soc.mak` 里的 `u-boot-atf-container.img`、`flash_singleboot_gdet_auto`（`-cntr_flags 0x100010`）、`append_container`（按 1 KiB 对齐）。
- uboot-imx `lf-6.18.2-1.0.0`：`common/autoboot.c`、`include/env/nxp/imx_env.env`、`board/freescale/imx93_frdm/imx93_frdm.env`、`configs/imx93_11x11_frdm_defconfig`。
- 本仓库：
  - `kms/deploy/mx93/dirf-repair.service`、`kms/deploy/mx93/kms-api.service`；
  - `kms/host/src/api_server.rs`：`begin_authentication`、DB 路径选择；
  - `kms/host/src/db.rs`：WAL；
  - `kms/ta/src/main.rs`：`get_challenge` → `load_wallet_cached`；
  - `scripts/mx93-build.sh`：签名钥匙路径写死为默认钥匙。正式切到新钥匙是另一个 PR，本文用重签好的 TA 文件。
