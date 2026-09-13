# ARTIQ 变体 JSON（系统描述）参考 —— 供你对照

## 1. 官方 schema（就在你们的 ARTIQ 安装里，最权威）

```
C:\msys64\clang64\lib\python3.14\site-packages\artiq\coredevice\coredevice_generic.schema.json
```

我已把它美化（缩进 1 空格）另存到仓库根目录：**`artiq_system_description_schema.json`**，
直接在里面搜字段名即可。各外设定义的位置：

| 外设 | 位置（美化后的文件） |
|---|---|
| DIO | `"title": "DIO"` 起，约 L218–363 |
| Urukul | `"title": "Urukul"` 起，约 L363–581 |
| Zotino | `"title": "Zotino"` 起，约 L581–末尾 |

顶层字段（schema 里逐个字段的说明）：

| 字段 | 类型/取值 |
|---|---|
| `_description` | string（自由描述） |
| `target` | string —— 目标板（Kasli-SoC 写 `"kasli_soc"`，普通 Kasli 写 `"kasli"`） |
| `variant` | string —— 变体名（会写进 device_db 注释/版本） |
| `min_artiq_version` | string，默认 `'0'` |
| `hw_rev` | string —— 硬件版本（Kasli-SoC 的合法值见 schema 里 `kasli_soc` 块） |
| `drtio_role` | enum `standalone` / `master` / `satellite`，默认 `standalone` |
| `ext_ref_frequency` | number —— 外部参考频率 |
| `rtio_frequency` | number，默认 `125000000.0` |
| `enable_wrpll` | boolean，默认 false |
| `enable_acpki` | boolean，默认 false（仅 Zynq 支持） |
| `acpki_buffer_size` | number，默认 10000 |
| `core_addr` | string —— IPv4 |
| `vendor` / `eui48` / `enable_sata_drtio` / `sed_lanes` | 可选 |
| `peripherals` | array —— 每张卡一个对象 |

required：`target`、`variant`、`hw_rev`、`base`、`peripherals`
（注意 schema 这里仍把已弃用的 `base` 列为必填；实际用 `drtio_role`，你们现有的文件带 `base` 也能过）

---

## 2. 现有可直接对照的 JSON 例子

### 2.1 ARTIQ 自带示例（两个，都在你们安装里）

`...\artiq\examples\kasli_shuttler\kasli_shuttler.json`：

```json
{
    "target": "kasli",
    "variant": "shuttlerdemo",
    "hw_rev": "v2.0",
    "drtio_role": "master",
    "peripherals": [
        { "type": "shuttler", "hw_rev": "v1.1", "ports": [0] },
        { "type": "dio", "ports": [1], "bank_direction_low": "input", "bank_direction_high": "output" }
    ]
}
```

`...\artiq\examples\kasli_songbird\kasli_songbird.json`：

```json
{
    "target": "kasli",
    "variant": "songbird",
    "hw_rev": "v2.0",
    "drtio_role": "master",
    "peripherals": [
        { "type": "songbird", "hw_rev": "v1.1", "ports": [0] }
    ]
}
```

（这两个是**普通 Kasli**，不是 SoC —— ARTIQ 安装包里没有 SoC 的完整示例，SoC 的字段差异只有 `"target": "kasli_soc"` 与其 hw_rev。）

### 2.2 M-Labs 官方在 [artiq#2499](https://github.com/m-labs/artiq/issues/2499) 里贴的 Urukul 示例

（这条同时展示了 **2-EEM 模式** `ports: [9, 10]` 与 **1-EEM 模式** `ports: [11]` 的写法）

```json
{
    "target": "kasli",
    "min_artiq_version": "9.0",
    "variant": "nac3devices",
    "hw_rev": "v2.0",
    "drtio_role": "master",
    "core_addr": "192.168.1.70",
    "peripherals": [
        { "type": "urukul", "dds": "ad9910", "ports": [9, 10], "clk_sel": 2 },
        { "type": "urukul", "dds": "ad9910", "ports": [11], "clk_sel": 2 }
    ]
}
```

### 2.3 我为你们机箱反推的 Kasli-SoC 变体 JSON

文件：**`hnl29_variant_draft.json`**（仓库根目录）

```json
{
    "target": "kasli_soc",
    "min_artiq_version": "9.0",
    "variant": "hnl29",
    "hw_rev": "v1.0",
    "drtio_role": "standalone",
    "core_addr": "192.168.1.74",
    "rtio_frequency": 125000000.0,
    "enable_acpki": false,
    "peripherals": [
        { "type": "urukul", "dds": "ad9910", "ports": [0, 1], "clk_sel": 2, "pll_en": 1, "proto_rev": 9, "synchronization": false },
        { "type": "urukul", "dds": "ad9910", "ports": [2, 3], "clk_sel": 2, "pll_en": 1, "proto_rev": 9, "synchronization": false },
        { "type": "urukul", "dds": "ad9912", "ports": [4, 5], "clk_sel": 2, "pll_en": 1, "proto_rev": 9, "synchronization": false },
        { "type": "urukul", "dds": "ad9912", "ports": [6, 7], "clk_sel": 2, "pll_en": 1, "proto_rev": 9, "synchronization": false },
        { "type": "dio", "ports": [8], "bank_direction_low": "input", "bank_direction_high": "input", "edge_counter": true },
        { "type": "dio", "ports": [9], "bank_direction_low": "output", "bank_direction_high": "output", "edge_counter": false },
        { "type": "dio", "ports": [10], "bank_direction_low": "output", "bank_direction_high": "output", "edge_counter": false },
        { "type": "zotino", "ports": [11] }
    ]
}
```

**验证方法（已做）**：

```bash
artiq_ddb_template hnl29_variant_draft.json -o generated_ddb.py
```

生成的 device_db 与你们 `main_rack/device_db.py` 对比：**通道表 61/61 完全一致**
（通道号 + 设备名都一样；唯一差别是生成版多一个 `core_log`，无关紧要）。

### ⚠️ 两个我猜的字段（重建 gateware 前必须核准）

1. **`ports`（EEM 槽位号）**：通道编号是按"外设顺序"分配的，**与 ports 数字无关**，所以 61/61 一致**并不能证明** ports 猜对了。[0,1]/[2,3]/[4,5]/[6,7]/[8]/[9]/[10]/[11] 只是按最自然的顺序假设；如果实机 EEM 接线不是这样，用这份 JSON 构建的 gateware 会**驱动错误的 EEM 座** → 卡看起来"死掉"。**必须用实机接线或 M-Labs 的原始 JSON 核对。**
2. **`hw_rev`**：`v1.0` 是占位；Kasli-SoC 的合法值请看 schema 里 `kasli_soc` 的定义，或看板子上的丝印。

---

## 3. 最直接的对照办法（不用猜）

你们自己刷的那份 gateware 是用某个 JSON 构建的——**构建产物目录里就带着那份 JSON 和它生成的 device_db**：

```
<你的构建目录>/<variant>.json          ← 你刷机时用的 JSON
<你的构建目录>/device_db.py            ← 由它自动生成的 device_db（权威对照物）
<你的构建目录>/rtio_map.json 之类      ← 通道名映射
```

把那份生成的 `device_db.py` 与 `main_rack/device_db.py` 做 diff：

* 完全一致 → JSON 不是问题，回到"卡/通路"那条线；
* 有差异（尤其 `channel` 号、`sw_device`、`sync_device`、dds 类型）→ **就是配置漂移**，
  拿这份 JSON 重新构建 gateware + device_db 即可修好，不用返修硬件。

线上能搜到的参考（都是 **普通 Kasli** 的，SoC 只差 `"target"` 与 `hw_rev`）：

* [ARTIQ issue #1474 — Schema for JSON hardware description](https://github.com/m-labs/artiq/issues/1474)
* [ARTIQ issue #2499 — Urukuls in 1-EEM and 2-EEM modes cannot be used together](https://github.com/m-labs/artiq/issues/2499)
* [Sinara Kasli-SoC wiki: compiling and flashing](https://github.com/sinara-hw/Kasli-SOC/wiki/compiling-and-flashing)
* [Jayich-Lab wiki: Setup a new Sinara system](https://github-wiki-see.page/m/Jayich-Lab/artiq/wiki/Setup-a-new-Sinara-system)
