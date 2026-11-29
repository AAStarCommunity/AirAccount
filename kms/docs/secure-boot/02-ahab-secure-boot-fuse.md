> 创建: 2026-11-29 19:24 +0700（本机时间）
> 修订: 2026-11-29 22:05 +0700 — USB 引导零写入先试；保持 gdet_auto；写明 ELE/bl31/DDR 来源；SRK 熔丝 ECC 一次写；lf-6.18.2 源码复核
> 修订: 2026-11-29 23:30 +0700 — 按 Codex 对抗审查重写：新增「HUK 与生命周期」硬门槛（板 B 先关、证明旧钱包仍可解密才放行 C/A）；烧前离线核对签名产物内嵌 SRK 表；用 `fuse sense` 做空白检查；方案 A 的 OS 容器构建、加载与认证路径；Closed 后恢复包与演练；`ahab_close` 失败即冻结；srktool 参数修正；检查单只保留一份

# AHAB 安全启动与熔丝（Stage 2）

适用：3 块 NXP FRDM-IMX93。BSP 是 **lf-6.18.2-1.0.0**。U-Boot 的事实以 uboot-imx tag `lf-6.18.2-1.0.0`（提交 `99518e6b6f20cb6a2bf19115e355db9f58100af8`）为准。mkimage 以 `c0debd7c0b4a125bd3ca66bc68f1915882b2bb62` 为准。

前提是 Stage 1 已完成，见 `01-ta-signing-key.md`：三块板跑的都是嵌着新 TA 公钥的 `tee-raw.our-key.bin`（`4d259970…`），而且都通过了 Stage 1 的逐钱包探针。下文说的「只读探针」「存储副本」「USB 引导脚本」「`write-emmc.lst`」，都按 Stage 1 的写法来做。

**SRK 熔丝（bank 16，word 0–7）不可逆，`ahab_close` 不可逆。** OTP 只能把 0 写成 1，没有命令能把 OEM Closed 退回 OEM Open。

**指南里的熔丝值是指南作者机器上的例子，禁止写进任何板子**（`doc/imx/ahab/guides/mx8ulp_9x_secure_boot.txt` 第 429–436 行）。要烧的值只能来自你自己的 `SRK_1_2_3_4_fuse.bin`。

三块板没有全部放在操作员手边时，不做任何 `fuse prog`，也不做 `ahab_close`。

## 目的 / 威胁模型

挡住：

- 拿到 Linux root 的人换掉 eMMC boot 分区里的 SPL、ATF、U-Boot 或 OP-TEE。关断以后，OEM 容器必须用这套 SRK 签名：
  - ROM / ELE 认证 SPL 所在的容器；
  - `CONFIG_AHAB_BOOT` 打开以后，SPL 再认证第三个容器（ATF、U-Boot、`tee.bin`）。
  
  所以 Stage 1 换进去的 TA 公钥，从这时起不能再被悄悄换掉。
- 方案 A 下，内核和 DTB 也在签过名的 OS 容器里。

挡不住：

- rootfs，以及 `/lib/optee_armtz` 里的 TA 文件。假 TA 是靠 Stage 1 嵌进 OP-TEE 的公钥拒掉的，不是靠 SRK。
- U-Boot 环境变量。它不在容器哈希里，可以影响后面加载什么。方案 A 的保护只覆盖「最终执行的 `booti` 认证了容器」这一条路径，见步骤 5c。
- 方案 B 下的内核和 DTB。
- ELE 固件本身。它由 NXP 签名，OEM 不重签。

不要跑 `ahab_lock`、`ahab_commit`、`ahab_return_lifecycle`；不要手动写 bank 0；不要改 GDET 容器标志。

## HUK 与生命周期（关断前必须读）

OP-TEE `e7ed997` 的 `tee_otp_get_hw_unique_key()` 用上下文 `TEE_for_HUK_ELE` 向 ELE 请求派生密钥，见 `core/drivers/crypto/ele/ele.c`。所有钱包、BLS 私钥和 operator 私钥的安全存储都由这个 HUK 加密。

ELE 的派生结果会不会随 OEM Open → OEM Closed 改变，**公开资料互相矛盾**：

- NXP 社区一则问答说，进入 OEM CLOSED/LOCKED 后派生出的密钥是这台设备特有的，连 NXP 也无法重算。这是论坛答复，不是正式文档。
- NXP 知识库的「i.MX93 HSM keystore」测试总结说：目前所有 GA 版 Sentinel 固件做 HSM keystore 的密钥派生时都不使用生命周期，OEM_OPEN 下建的 keystore 在 OEM_CLOSED 下可以直接用，并特别指出这一点和早期 SECO 器件不同。不过它讲的是 HSM keystore，不一定覆盖 OP-TEE 用的这个派生接口。
- i.MX93 的安全参考手册（SRM）要签 NDA。主人以个人身份申请，已被 NXP 拒绝，所以拿不到正式依据。

既然拿不到依据，就用板 B 实测，并把结果设成硬门槛：

1. **板 B 先关断。** 它的钱包是测试数据，丢了可以接受。
2. 板 B 关断后冷启动，在**原件**上跑 Stage 1 的逐钱包只读探针。必须对关断前已存在的每一个钱包都打印 `PROBE PASS`。这一步证的是「读」。
   - **2b.** 再在板 B 上跑 `kms/test/run-full-e2e.sh`，必须 41/41。E2E 会新建钥匙、签名、写入安全存储，证的是 Closed 状态下的「写」。
   - 然后重新导出 `wallets.txt`（这时包含 E2E 新建的钥匙），**断电冷启动**，再跑一次只读探针，新旧钱包必须全部 PASS。这一步证的是「Closed 下写的，冷启动后还能读」。
3. 第 2 步不通过，说明 HUK 随生命周期变了（第 2b 步不通过，也按这一条处理，先不放行 C、A）：
   - 板 B 的旧钱包作废；
   - **板 C、板 A 一律不关断，保持 OEM Open**；
   - 板 A 要关断，必须先另立方案，在 Open 状态下把生产资产迁移出去：用户钱包走社交恢复，DVT 的 BLS / operator 私钥轮换并在链上重新注册。
4. 第 2、2b 步都通过，也只说明「这一版 ELE 固件、这一颗芯片修订」不受影响。板 C、板 A 动手前必须确认：
   - 芯片修订和 ELE 固件版本与板 B 相同。这两项在步骤 6 的 U-Boot 启动信息里抄下来；
   - 板 A 上 TEE 托管的业务密钥另有恢复路径。也就是说，即使关断后读不出，也可以通过轮换恢复业务。

## 主人必须先做的决定

在任何 `fuse prog` 之前，主人书面选定方案 A 或方案 B，并填写下表。没有书面选择，就停在 OEM Open。

打开 `CONFIG_AHAB_BOOT` 会有两个效果（已在 lf-6.18.2 核对）：

- `imx93_frdm.c` 的 `board_late_init()` 每次启动都执行 `env_set("sec_boot","yes")`；
- `cmd/booti.c` 第 186 行起，`booti` 只接受容器地址。

### 方案 A（建议）

内核和 DTB 打进 OS 容器，用同一套 SRK 签名，文件名是 `os_cntr_signed.bin`，放在 FAT 启动分区（`mmcpart=1`）。

代价：

- 以后每次换内核或 DTB 都要重新签名。
- 签坏了，板子进不了 Linux；bootloader 不受影响，可以用恢复包修，见步骤 10。
- Closed 之后，恢复用的镜像也必须是这套 SRK 签的。

### 方案 B

给 U-Boot 打本地补丁：仍然认证第三个容器，但 `booti` 继续启动未签名的 `Image`。只保护 bootloader 和 OP-TEE。

本文不附补丁。补丁要另外评审，并且先在板 B 上（OEM Open、熔丝全 0）走通 Linux，才能讨论烧录。

| 项 | 记录 |
|---|---|
| 选择 | A / B |
| 日期 / 主人 | |
| 方案 B 补丁 sha256 | |
| 板 A 业务密钥的恢复路径（HUK 一节第 4 条） | |

## 前置条件

- [ ] Stage 1 在 B、C、A 上都完成，记录表里都是 `PROBE PASS`。
- [ ] 三块板都在操作员手边，拨码、USB、串口都够得着。
- [ ] 生命周期是 OEM Open，bank 16 还没写过（步骤 6 用 `fuse sense` 核对）。
- [ ] 主人已填写上一节的表。
- [ ] CST 由主人登录 nxp.com 下载，版本号记下来。DDR 固件 `firmware-imx-8.31` 也由主人下载，下载时由主人自己接受 EULA。
- [ ] 签名算法用 ECC P-384 / SHA-384。熔丝里存的是 SRK 表的 SHA-256，256 bit，正好 8 个 word。
- [ ] SRK 钥匙离线备份两份：CA 和 SRK1–4 的私钥、`key_pass.txt`、四张证书、`SRK_1_2_3_4_table.bin`、`SRK_1_2_3_4_fuse.bin`、CST 版本号、全部 CSF。
- [ ] 拨码按 Stage 1 的规则：不认数字，认现象。
- [ ] 写 boot 分区只用 Stage 1 的 `write-emmc.lst` 写法，绝不用 `uuu -b emmc_all`。
- [ ] 每块板都重新进入维护状态，并重新做 Stage 1 的 1.2（停掉所有写入方）和 1.3（同一时点备份）。Stage 1 结束时服务已经恢复，之后可能有过新的写入。dirf 修复、timer、DVT、kms-api 全部 disable，记下原状态。签名镜像第一次启动和第一次以 Closed 状态启动时，这些服务都不能先于人工核对跑起来。

## 准备（不碰 OTP）

### 步骤 1　离线生成 4 把 SRK

在不联网的机器上，进入 CST 的 `keys/` 目录，运行 `./ahab_pki_tree.sh`。按下列回答：

- 不用已有 CA；
- 用椭圆曲线；
- 曲线 `p384`，摘要 `sha384`；
- 有效年限由主人定；
- SRK 证书的 CA flag 答 `n`。答 `y` 会生成 SGK 树，本阶段不用。

生成的证书必须正好 4 张，文件名都含 `sha384_secp384r1`。平时只用 SRK1（index 0）签名。

| 可逆？ | 是 |
|---|---|
| 失败如何发现 | 证书不是 4 张；文件名对不上；CA flag 做成了 SGK |
| 回退方法 | 整套删掉，重新生成 |

### 步骤 2　生成 SRK 表和 fuse 文件

在一个**新建的空目录**里运行。这样旧的 table/fuse 文件不会让 `cmp` 误判通过：

```bash
set -euo pipefail
OUT=$(mktemp -d); cd "$OUT"
C=<crts 目录>
"$C/../linux64/bin/srktool" -a -d sha256 -s sha384 \
  -t SRK_1_2_3_4_table.bin -e SRK_1_2_3_4_fuse.bin -f 1 \
  -c "$C/SRK1_sha384_secp384r1_v3_usr_crt.pem,$C/SRK2_sha384_secp384r1_v3_usr_crt.pem,$C/SRK3_sha384_secp384r1_v3_usr_crt.pem,$C/SRK4_sha384_secp384r1_v3_usr_crt.pem"
openssl dgst -binary -sha256 SRK_1_2_3_4_table.bin | cmp - SRK_1_2_3_4_fuse.bin
test "$(stat -c %s SRK_1_2_3_4_fuse.bin 2>/dev/null || stat -f %z SRK_1_2_3_4_fuse.bin)" = 32
od -An -t x4 SRK_1_2_3_4_fuse.bin
```

四个证书必须写在**同一个带引号的参数**里，用逗号连接，中间不能有空格或换行。拆成多个参数的话，srktool 只会收到第一张证书。

`od -t x4` 在小端主机上打印出的 8 个 word，就是 `fuse prog` 要用的值。不要加 `--endian=big`。

把 8 个 word 抄到纸上，由第二个人对着屏幕念一遍。纸上写明「禁止使用指南 429–436 行的示例」。

### 步骤 3　编带 AHAB 的 SPL/U-Boot，组装 flash.bin

在 `configs/imx93_11x11_frdm_defconfig` 里加一行 `CONFIG_AHAB_BOOT=y`。这一项**同时影响 SPL 和 U-Boot**：

- SPL：`spl_imx_container.c` 第 104–106 行和第 194–195 行开始认证第三个容器；
- U-Boot：多出 `ahab_*` 命令，`booti` 改为只接受容器。

选方案 B 的，先打上已评审的补丁。

组装用的输入：

| 输入 | 来源 | 核对 |
|---|---|---|
| `mx93a1-ahab-container.img` | 原厂 flash.bin 用 `-extract` 抽出的 `ahab-container.img`，NXP 已签名，不重签 | `6016b12fd5867d52d042969b3cd7fee6cc6e12d12491a1d7c4553e7022f7322d` |
| `bl31.bin` | 原厂 `app_container1_img1.bin` | `7fcea852b7e3168343729256c4083904a2f82cc28ea3221c1fbe2f40241fde36` |
| `lpddr4_{i,d}mem_{1,2}d_v202201.bin` | `firmware-imx-8.31`，主人下载 | 记录 sha256 |
| `u-boot-spl.bin`、`u-boot.bin` | 上面这份 U-Boot 新编出来的 | 记录 sha256 |
| `tee.bin` | Stage 1 的 `tee-raw.our-key.bin` | `4d2599700653464df01af54fa7557de4a25577540d17e85a104512269ca1c452` |

容器标志**保持 `gdet_auto`**。这是三块板现在用的、也是 Stage 1 验证过的值：

```bash
make SOC=iMX9 REV=A1 TEE=tee.bin flash_singleboot_gdet_auto
```

日志里的 `-ap` 列表必须包含 tee，parse 出来的标志必须是 `0x100010`。

### 步骤 4　签名

偏移以这次 mkimage 打印的为准，不要抄 CSF 模板里的数字，也不要抄本文。

1. **第三个容器**：用 `doc/imx/ahab/csf_examples/csf_uboot_atf.txt` 的结构，把 `Offsets` 换成生成 `u-boot-atf-container.img` 时日志里的「容器头」和「签名块」两个偏移。另外三项照抄：
   - `Source index = 0`
   - `Revocations = 0x0`
   - `Source set = OEM`
   
   `Revocations = 0x0` 表示不吊销任何 SRK，签名只用 SRK1。**SRK1 泄露或丢失后如何切到 SRK2–4（吊销位、新签名、熔丝），Stage 2 不处理，需另立文档。** SRK2–4 的私钥照样按步骤 1 离线保管，那份文档要用到。

   执行 `./cst -i csf_uboot_atf.txt -o signed-u-boot-atf-container.img`。把输出改名回 `u-boot-atf-container.img`，再重跑步骤 3 的 make，得到整份 `flash.bin`。
2. **SPL 容器**：用 `csf_boot_image.txt` 的结构，偏移取这次日志里的值，执行 `./cst -i csf_boot_image.txt -o signed-flash.bin`。不要对 ELE 容器跑 CST。
3. **方案 A 的 OS 容器**：在**单独的目录**里运行 `make SOC=iMX9 REV=A1 KERNEL_DTB=<板上实际用的 dtb，例如 imx93-11x11-frdm.dtb> flash_kernel`。`soc.mak` 的默认 DTB 是 EVK 的，所以必须显式指定。Image 和 DTB 取自这块板 FAT 分区上正在用的文件，并记录 sha256。
   
   这个目标的输出也叫 `flash.bin`，先改名成 `flash_os.bin`，再交给 `csf_linux_img.txt` 结构的 CSF 签名，输出命名为 `os_cntr_signed.bin`。加载地址见 `soc.mak` 第 35–36 行：Image `0x80400000`，DTB `0x83000000`。

### 步骤 4b　烧熔丝之前，离线核对签名产物（硬门槛）

`make parse_container` 只会解析 `flash.bin`，不是最终产物。下面的核对必须直接对最终文件做：

```bash
mkimage_imx8 -soc IMX9 -parse signed-flash.bin       # 看得到 ELE / SPL / bl31 / U-Boot / tee，标志 0x100010
mkimage_imx8 -soc IMX9 -parse os_cntr_signed.bin     # 方案 A
```

再用 NXP SPSDK（`pip install spsdk`，版本号记下来）解析签名块：

```bash
nxpimage ahab parse -f mimx9352 -b signed-flash.bin -o parsed/     # 子命令和参数以所装版本的 --help 为准
```

要求：

- SPL 容器、第三个容器（方案 A 还有 OS 容器）都带签名块；
- 每个签名块里内嵌的 SRK 表，算出的 SHA-256 与 `SRK_1_2_3_4_fuse.bin` 逐字节相同；
- 签名索引是 0，签名验证通过。

任何一条做不到或对不上，都不进入熔丝操作。

## 每块板的操作（依次做板 B、板 C、板 A）

### 步骤 5　Open 状态下试跑，再写入（熔丝仍是 0）

**5a　USB 引导，零写入。** 按 Stage 1 的写法写 USB 引导脚本，镜像换成 `signed-flash.bin`；TEE 存储换成副本。

- 方案 A：先在 Linux 里把 `os_cntr_signed.bin` 复制进 FAT 启动分区。原来的 `Image` 保留，所以这一步可以撤回。脚本末尾改成：

  ```text
  FB: ucmd setenv mmcdev 0
  FB: ucmd setenv mmcroot <同 Stage 1>
  FB: ucmd mmc dev 0
  FB: ucmd run loadcntr
  FB: ucmd auth_cntr ${cntr_addr}
  FB: ucmd ahab_status
  FB: acmd run mmcboot
  ```

  `mmcboot` 在 `sec_boot=yes` 时直接执行 `run auth_os`，也就是 `booti ${cntr_addr}`，不会自己去加载容器，所以前面要先 `run loadcntr`（见 `imx93_frdm.env` 第 52–59 行）。`auth_cntr` 是这个版本 U-Boot 提供的认证命令（`ele_ahab.c` 第 882 行）。
- 方案 B：按补丁说明的启动路径写。

熔丝还没烧，ELE 会报 SRK 哈希不匹配的事件，但在 Open 状态下照样能启动。把 `ahab_status` 的原文抄下来。进 Linux 后跑只读探针，必须是 `PROBE PASS`。

失败就断电，拨回 eMMC 启动，还原存储原件。到这里什么都没写过。

**5b　写入 eMMC。** 用 `write-emmc.lst` 的写法，文件名换成 `signed-flash.bin`，`<ACK>` 填 Stage 1 记下的 BOOT_ACK 值。写完回读：

- `mmc partconf 0`；
- boot0 前面与 `signed-flash.bin` 等长的部分，sha256 必须一致。

**5c　从 eMMC 冷启动，确认实际走的路径。** 串口记录完整的启动日志，确认实际执行的是认证容器的那条 `booti`：

- 方案 A：日志里能看到 `Authenticate OS container at …`，而且没有任何路径加载了裸 `Image`。

FRDM 默认的 `bootcmd` 会先跑 `bootflow scan -lb`，然后才是 `bsp_bootcmd`。如果实际走的是 bootflow / extlinux，就要确认它最终调用的 `booti` 也经过了容器认证（`CONFIG_AHAB_BOOT` 下 `booti` 只接受容器）。确认不了，就把方案 A 的保护承诺收窄成「只覆盖 bsp 路径」，并写进记录。

然后在原件上跑只读探针。

| 可逆？ | 是（熔丝仍是 0，Open 状态） |
|---|---|
| 回退方法 | 用 `write-emmc.lst` 的写法写回 Stage 1 的 `flash-our.bin`；方案 A 再把 FAT 分区里的 `os_cntr_signed.bin` 删掉 |

### 步骤 6　冷上电，核对芯片身份和熔丝空白

在同一个串口会话里依次执行：

```text
（冷上电，抄下 U-Boot 横幅里的 CPU 型号/修订行，以及 ELE 固件版本行）
=> ahab_status          # Lifecycle: 0x00000008, OEM Open
=> fuse sense 16 0 8    # 必须 8 个 word 全是 0
=> fuse read 16 0 8     # 仅供诊断；与 sense 不同就停
=> printenv enable_ele_shd   # 应该不存在。存在的话，fuse read 读的是影子寄存器
```

板号要和串口设备名、芯片身份对上。三块板的 CPU 修订和 ELE 版本必须一致，至少要和已经关断的板 B 一致。

### 步骤 7　烧 8 个 SRK word

⚠️ **不可逆。**

每个 word 之前确认：

1. 主人在场，串口只接这一块板；
2. 纸上的值来自步骤 2，第二个人刚核对过；
3. 步骤 4b 和步骤 5 在这块板上已通过，步骤 6 的读数全 0；
4. 操作员写下 `GO <板号> word <n>`。

```text
=> fuse prog 16 0 <word0>     # 会问 Really perform this fuse programming? <y/N>，答 y。不要加 -y
=> fuse sense 16 0 1
...（word 1 到 7 同样，一次一个）
=> fuse sense 16 0 8
```

已在 lf-6.18.2 源码核对的硬约束（`drivers/misc/imx_ele/fuse.c` 的 `fuse_prog()`）：

- **每个 word 只能写一次。** 源码注释是 “iMX9 OTP can protect ECC fuse”。回读不对时，**绝对不能对同一个 word 再写一次**。先断电冷启动，用 `fuse sense` 再读。还不对，这块板就永久停在 OEM Open，另外两块板也不再烧。
- **值为 0 的 word 不写。** 函数对 0 值直接返回 `-EINVAL`，而 word 本来就是 0。

**烧到一半断电、串口断开或会话中断时**（下面是按最保守原则定的操作规则，不是源码核对结论，也没在真机上复现过）：

1. 不要接着打命令。断电，冷启动，用 `fuse sense 16 0 8` 读全部 8 个 word，抄到纸上。
2. 定义 k：**纸上最后一个 `GO <板号> word <n>` 里的 n**。不用回读结果来推 k。
3. 第 0 到 k−1 个 word 必须和步骤 2 的值逐个一致。
4. 第 k 个 word 的读数必须等于目标值，才算烧成。读到 0 或其他值都按失败处理：冻结这块板和后面所有板，不再烧。半途写入可能已经动过 ECC，读到 0 也不能证明它还是空白。要不要再试，先查清原因，并经主人单独批准。目标值为 0 的 word 本来就不写，也不会出现在 `GO` 记录里，所以 k 不会落在它上面。
5. 第 k+1 到 7 个 word 必须全部读到 0。有任何一个不是 0，说明有一次写入没记在纸上，冻结。
6. 第 3、4、5 条都满足，才从第 k+1 个 word 往下续烧，每个 word 照常先写 `GO`。这三条读数代替步骤 6 的「全 0」门槛，记进记录表。
7. 第 3 条不满足，按「每个 word 只能写一次」那条处理：这块板永久停在 Open，另外两块也不再烧。

### 步骤 8　烧完后冷启动，确认没有事件

断电再上电，不能只执行 `reset`：

```text
=> ahab_status
Lifecycle: 0x00000008, OEM Open
No Events Found!
```

方案 A 要在 `auth_cntr` 认证 OS 容器**之后**再看一次 `ahab_status`，仍必须是 `No Events Found!`，因为 OS 容器的认证发生在 `booti` 阶段。

进 Linux，在原件上跑只读探针。

**恢复演练（Open 状态下的最后一次机会）：** USB 引导 `signed-flash.bin`，同样必须没有事件。这份文件和方案 A 的 `os_cntr_signed.bin` 就是关断后的恢复包，见步骤 10。

有任何事件都不关断。Open 状态下仍可以写回 Stage 1 的未签名镜像继续使用。

### 步骤 9　关断（`ahab_close`）

⚠️ **不可逆。** 执行前逐条核对检查单（本节唯一一份，打印出来贴在工位上）：

| # | 检查 | B | C | A |
|---|---|---|---|---|
| 1 | 串口只接这一块板，板号与芯片身份对上 | | | |
| 2 | `Lifecycle: 0x00000008, OEM Open` | | | |
| 3 | `fuse sense 16 0 8` 与 `od -t x4` 一致，且不是全 0 | | | |
| 4 | 冷启动 `No Events Found!`；方案 A 在 OS 认证之后也是 | | | |
| 5 | 步骤 4b 的离线核对通过（内嵌 SRK 表哈希等于 fuse 文件） | | | |
| 6 | 这份 tee 就是 Stage 1 验证过的 `4d259970…` | | | |
| 7 | 5c 确认了实际启动路径；在原件上跑只读探针结果是 PASS | | | |
| 8 | 恢复包（签名 bootloader、签名 OS、恢复步骤）已有两份离线备份 | | | |
| 9 | SRK 私钥和 `key_pass.txt` 有两份离线备份；Stage 1 的 TA 签名私钥（`ta_sign_rsa4096.pem`）也有两份离线备份。关断后丢了 TA 私钥，就要用 SRK 重签整份 bootloader 才能换 TA 钥匙 | | | |
| 10 | 没有用指南 429–436 行的示例值 | | | |
| 11 | **板 C、板 A 专用：** 板 B 关断后：只读探针 PASS；`run-full-e2e.sh` 41/41；重新导出 `wallets.txt` 并断电冷启动后，探针对新旧钱包全部 PASS；恢复演练 PASS（HUK 一节第 2、2b 步，步骤 10）；CPU 修订和 ELE 版本与板 B 相同 | — | | |
| 12 | **板 A 专用：** 业务密钥的恢复路径已经书面确认 | — | — | |
| 13 | 纸上写着 `GO CLOSE <板号>` | | | |

```text
=> ahab_close
```

lf-6.18.2 实际打印的提示（`ele_ahab.c` `confirm_close()` 第 505–518 行）是：`Warning: Please ensure your sample lifecycle is OEM Open state, … without any ELE events reported.`，接着是 `Really perform this operation? <y/N>`。指南里抄的 “NXP closed state / SECO events” 是旧文字。

`do_ahab_close()` 会先检查生命周期是不是 `0x8`，然后调用 `ele_forward_lifecycle(8, …)`，成功时打印 `Change to OEM closed successfully`。它**不会**替你检查 SRK、镜像或事件，这些都靠上面的检查单。

成功后断电再上电：

```text
=> ahab_status
Lifecycle: 0x00000020, OEM closed
No Events Found!
```

i.MX93 用的是非 95/94 分支：`LC_OEM_OPEN 0x8`、`LC_OEM_CLOSED 0x20`（`ele_ahab.c` 第 464–466 行）。源码打印的是小写的 `OEM closed`。

然后进 Linux，在原件上跑只读探针，结果按「HUK 与生命周期」一节判定。

**`ahab_close` 失败：** 立即冻结这块板和后面所有板的操作。保存完整串口输出、ELE 响应码，以及第一次读到的事件。先查清失败原因，冷启动后把检查单从头完整重过一遍，经主人单独批准才能再试。不能因为「还是 Open」就直接重试。

### 步骤 10　Closed 后的恢复包与演练（板 B 必做，通过后才放行 C、A）

恢复包，两份离线：

- `signed-flash.bin` 及其 sha256；
- 方案 A：`os_cntr_signed.bin` 及其 sha256；
- 下面这份 uuu 恢复脚本（FAT 分区坏了也能修）：

```text
uuu_version 1.5.243
SDPS: boot -f signed-flash.bin
SDPV: delay 1000
SDPV: write -f signed-flash.bin -skipspl
SDPV: jump
FB: ucmd setenv fastboot_dev mmc
FB: ucmd mmc dev 0
FB: download -f os_cntr_signed.bin
FB: ucmd fatwrite mmc 0:1 0x82800000 os_cntr_signed.bin ${fastboot_bytes}
FB: done
```

`0x82800000` 是 defconfig 里的 `CONFIG_FASTBOOT_BUF_ADDR`，环境里没有设 `fastboot_buffer` 时，download 就写到这个地址（`fb_common.c` 第 241 行）。`fastboot_bytes` 由 `fb_fsl_command.c` 第 400 行在下载后设置。

整个 FAT 分区坏了的情况，本文不覆盖，需要另外准备一份签名的 user 区镜像。

在**板 B（Closed）**上依次演练：

1. 把 FAT 里的 `os_cntr_signed.bin` 改名，制造故障，确认进不了 Linux；
2. 拨到 USB 下载，用恢复脚本写回；
3. 拨回 eMMC 冷启动，`No Events Found!`，进 Linux；
4. 跑只读探针。

再演练一次「USB 下载 `signed-flash.bin`」能在 Closed 状态下被接受。

最后按 HUK 一节第 2b 步做一遍：跑 `kms/test/run-full-e2e.sh`，必须 41/41；重新导出 `wallets.txt`（包含 E2E 新建的钥匙）；断电冷启动；再跑只读探针，新旧钱包必须全部 PASS。

以上全部通过，才放行板 C。

### 步骤 11　换下一块板

板 C、板 A 都从步骤 5 开始做。板 A 另外需要停机时间，并恢复 DVT。

## 记录表

不写私钥、口令和 fuse 原值。

| 板子 | CPU 修订 / ELE 版本 | signed-flash sha256 | os_cntr sha256 | 烧前 sense 全 0 | 烧后 sense = od | Closed 冷启动 | 关断后探针 | E2E 41/41 + 冷启动后探针 | 恢复演练 |
|---|---|---|---|---|---|---|---|---|---|
| B | | | | | | | | | |
| C | | | | | | | | — | — |
| A | | | | | | | | — | — |

CST 版本、SPSDK 版本、方案选择、方案 B 补丁的 sha256：

## 已在 lf-6.18.2 核对（2026-11-29）

- tag `lf-6.18.2-1.0.0` = `99518e6b`。
- `ele_ahab.c`：i.MX93 分支第 464–466 行的生命周期编码；`display_life_cycle()` 打印 `OEM Open` 和 `OEM closed`；`confirm_close()` 第 505–518 行；`do_ahab_close()` 第 520–548 行；`auth_cntr` 第 882 行。
- `arch/arm/mach-imx/Makefile` 第 101 行：`obj-$(CONFIG_AHAB_BOOT) += ele_ahab.o`；`imx9/Kconfig` 的 `AHAB_BOOT` 菜单项是 “Support i.MX9 AHAB features”。
- `common/spl/spl_imx_container.c` 第 104–106 行和第 194–195 行，都在 `#ifdef CONFIG_AHAB_BOOT` 下。
- `imx93_frdm.c`：`board_late_init()` 设置 `sec_boot`。`cmd/booti.c` 第 186 行起：只接受容器。
- `imx93_frdm.env`：`cntr_file=os_cntr_signed.bin`（第 34 行）；`loadcntr`、`auth_os`（第 52–53 行）；`mmcboot` 在 `sec_boot=yes` 时执行 `run auth_os`（第 58–59 行）；`bsp_bootcmd` 在 `sec_boot=yes` 时先 `run loadcntr` 再 `run mmcboot`。
- `drivers/misc/imx_ele/fuse.c`：`fuse_prog()` 拒绝 0 值；ECC 注释；`fuse sense` 走 ELE 读取。`cmd/fuse.c`：`confirm_prog()` 会问 `<y/N>`。
- mkimage `c0debd7` 的 `iMX93/soc.mak`：`KERNEL_ADDR` / `KERNEL_DTB_ADDR` 在第 35–36 行；`flash_kernel` 在第 316 行；`parse_container` 在第 325 行，只解析 `flash.bin`；`gdet_auto` 对应 `-cntr_flags 0x100010`。
- uuu 1.5.243 内置 `emmc_all` 会写 user 区（`uuu -bshow`）。

## 仍未核实

- ELE 派生密钥是否随生命周期变化。公开资料矛盾，拿不到 SRM，靠板 B 实测（见上文）。
- SRK 吊销与切换流程（SRK1 → SRK2–4）。不在本文范围，另立文档。
- 「烧到一半被打断」时，被打断那个 word 的读数可能出现的情况。续烧规则按最保守处理，没在真机上复现过。
- OEM Closed 状态下，USB 下载是否只接受签名镜像。步骤 10 在板 B 上实测。
- SPSDK `nxpimage ahab parse` 在所装版本下的确切参数和输出字段。
- i.MX93 A1 的勘误、GDET 熔丝状态、配套的 CST 版本号。
- bootflow / extlinux 路径在 `CONFIG_AHAB_BOOT` 下的实际行为，由步骤 5c 现场确认。
- `csf_examples/*.txt` 和 `sign_os_cntr.txt` 的具体行号（文件在 `doc/imx/ahab/` 下，已确认存在）。

## 出处

- uboot-imx `lf-6.18.2-1.0.0`：
  - `doc/imx/ahab/guides/mx8ulp_9x_secure_boot.txt`：第 427 行、第 429–436 行（禁止使用的示例值）、第 448、460、470 行；
  - `arch/arm/mach-imx/ele_ahab.c`、`drivers/misc/imx_ele/fuse.c`、`cmd/fuse.c`、`cmd/booti.c`、`common/spl/spl_imx_container.c`、`board/freescale/imx93_frdm/`、`configs/imx93_11x11_frdm_defconfig`。
- imx-mkimage `c0debd7`：`iMX93/soc.mak`。
- OP-TEE `e7ed997`：`core/drivers/crypto/ele/ele.c` 里的 `tee_otp_get_hw_unique_key()`。
- HUK 与生命周期（矛盾的两份公开资料）：
  - https://community.nxp.com/t5/i-MX-Processors/i-MX93-confidentiality-of-ELE-derived-keys/td-p/2247535
  - https://community.nxp.com/t5/i-MX-Processors-Knowledge-Base/Test-summary-on-i-MX93-HSM-keystore/ta-p/1727948
- 社区答复只作参考，不作为烧录依据：
  - https://community.nxp.com/t5/i-MX-Processors/IMX93-AHAB-SecureBoot-SRK-TABLE/m-p/2072783
  - https://community.nxp.com/t5/i-MX-Processors/ahab-close-error/m-p/2053283
