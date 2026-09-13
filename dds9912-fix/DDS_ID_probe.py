'''
DDS identity cross-probe: test EVERY channel with BOTH protocols.

背景/为什么要交叉测：
实测结果里，device_db 声明为 AD9912 的 6 路读回全是 0xFFFF/0x0000（芯片无应答），
而同一条 CPLD->DDS 通路在 urukul0 的 4 路 AD9910 上完全正常（AUX_DAC 读回 0x7F7F）。
剩下两种可能：
  (a) 板子的真实型号与 device_db 的标注不符（例如 urukul1 其实是 AD9912、urukul2/3 其实是 AD9910）
  (b) 那几块板子的 DDS 侧确实没有应答（供电 / 被 hold 在 reset / 没时钟 / 芯片缺失）
本实验对每一路都用两套协议各测一次，用原始 SPI 序列（照抄 artiq 驱动，不依赖 device_db 的 class）：

  AD9912 协议：16 位指令(读位 0x8000, 长度-1 在 bit13..14)
               写 SER_CONF(0x000)=0x99 -> io_update -> 读 0x003 两字节
               期望 0x1982 或 0x1902
  AD9910 协议：先 8 位地址、再 32 位数据；读时地址最高位置 1
               先写 CFR1(0x00)=0x00000002 (SDIO input only，回读的前置条件！)
               再写 AUX_DAC(0x03)=0x1234 -> io_update -> 读回 0x03
               期望低字节 0x34（读完写回 0x7F7F 恢复 CPLD 的标记）

判定：哪套协议有正确应答，那一路就是哪种芯片；两套都没应答 = 板级问题。

为什么分成两个 kernel 方法：ARTIQ 编译器不能统一
(numpy.int?, AD9912) 和 (numpy.int?, AD9910) 这种混合列表元素类型，
所以必须按声明类型分成两个同类型列表（reset_all_DDS.py 也是这么做的）。
两段循环体是逐字相同的，只是列表不同。

输出同时 (1) 打印 (2) 追加写入本文件旁边的 DDS_ID_probe_report.txt（ASCII，逐行 flush）。

kernel 时序规矩：rpc 之后必须 break_realtime；每次 RTIO 输入之后必须 delay。
'''
import os
from numpy import int64
from qmet import *
from artiq.coredevice import urukul, spi2 as spi
from artiq.coredevice.urukul import (urukul_sta_proto_rev, urukul_sta_rf_sw,
                                     urukul_sta_pll_lock, urukul_sta_ifc_mode,
                                     urukul_sta_smp_err, urukul_sta_drover)

VALID_AD9912_IDS = (0x1982, 0x1902)
CFG_RST_BIT = 42                # proto_rev 9 的 CFG_RST（DDS 硬复位）位；proto_rev 8 是 19
AD9912_SER_CONF = 0x000
AD9912_PRODIDH = 0x003
AD9910_AUX_DAC = 0x03
AD9910_CFR1_INIT = 0x00000002   # SDIO input only, MSB first
                                # (= ARTIQ set_cfr1() 的默认值，最后一项 | 2)
                                # 不先写这一条，AD9910 的回读是垃圾
AD9910_MARKER = 0x7F7F          # CPLD 初始化时写进 AUX_DAC 的存在标记
AD9910_TESTVAL = 0x1234         # 交叉测试写入值，低字节 0x34

REPORT_NAME = "DDS_ID_probe_report.txt"


def _sta_str(sta):
    return ("sta: proto_rev=%d rf_sw=0x%X pll_lock=0x%X ifc_mode=0x%X "
            "smp_err=0x%X drover=0x%X"
            % (urukul_sta_proto_rev(sta), urukul_sta_rf_sw(sta),
               urukul_sta_pll_lock(sta), urukul_sta_ifc_mode(sta),
               urukul_sta_smp_err(sta), urukul_sta_drover(sta)))


class DDS_ID_Probe(EnvExperiment):
    """Cross-probe each DDS channel with both AD9910 and AD9912 protocols"""

    def build(self):
        # 只用 core：本探针不需要 scheduler，去掉后也能用 artiq_compile 离线编译检查
        self.setattr_device("core")

    def prepare(self):
        ddb = self.get_device_db()
        self.names, self.declared, self.devdb = [], [], []
        for name in loc_hardware:
            entry = loc_hardware[name]
            if entry.get("type") != "DDS":
                continue
            dev = entry["dev_db"]
            if dev not in ddb:
                self._emit("SKIP %s: %s not found in device_db" % (name, dev))
                continue
            self.names.append(name)
            self.declared.append(ddb[dev]["class"])
            self.devdb.append(dev)
        # 必须按类型分成两个同类型列表（ARTIQ 不能统一混合列表元素类型）
        self.cfg9912 = [(i, self.get_device(loc_hardware[n]["dev_db"]))
                        for i, n in enumerate(self.names)
                        if self.declared[i] == "AD9912"]
        self.cfg9910 = [(i, self.get_device(loc_hardware[n]["dev_db"]))
                        for i, n in enumerate(self.names)
                        if self.declared[i] == "AD9910"]
        self._emit("cross-probe of %d DDS channels (%d declared AD9912, %d declared AD9910)"
                   % (len(self.names), len(self.cfg9912), len(self.cfg9910)))
        for i, n in enumerate(self.names):
            self._emit("   [%2d] %-26s %-13s declared=%s"
                       % (i, n, self.devdb[i], self.declared[i]))
        # 报告 IO_UPDATE 走的是哪条路：TTLOut = Kasli 的 EEM TTL；
        # RegIOUpdate = CPLD 内部 CFG 位（device_db 里 io_update_device = None 时）
        try:
            dev_obj = (self.cfg9912 or self.cfg9910)[0][1]
            self._emit("IO_UPDATE implementation in use: %s"
                       % type(dev_obj.io_update).__name__)
        except Exception as e:
            self._emit("IO_UPDATE implementation: could not determine (%s)" % e)

    # ---- 输出：打印 + 写文件 ----
    def _open_report(self):
        if getattr(self, "report_path", None) is not None:
            return          # 只截断一次：prepare 里的通道表不能被 run 清掉
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.getcwd()
        self.report_path = os.path.join(here, REPORT_NAME)
        try:
            with open(self.report_path, "w", encoding="ascii", errors="replace") as f:
                f.write("DDS_ID_Probe cross-probe report %s\n"
                        % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        except Exception as e:
            print("WARN: cannot open report file: %s" % e)

    def _emit(self, text):
        print(text)
        if getattr(self, "report_path", None) is None:
            self._open_report()
        try:
            with open(self.report_path, "a", encoding="ascii", errors="replace") as f:
                f.write(text + "\n")
                f.flush()
        except Exception as e:
            print("WARN: report file write failed: %s" % e)

    # ---- kernel 通过 @rpc 调用 ----
    @rpc
    def announce(self, i):
        self._emit("   --> %-26s %-13s declared=%s"
                   % (self.names[i], self.devdb[i], self.declared[i]))

    @rpc
    def report(self, i, chip_select, id9912, aux9910, sta):
        ok9912 = id9912 in VALID_AD9912_IDS
        ok9910 = (aux9910 & 0xff) == (AD9910_TESTVAL & 0xff)
        self._emit("       chip_select=%d" % chip_select)
        self._emit("       AD9912 proto: prodid=0x%04X  %s"
                   % (id9912, "OK -> this IS an AD9912" if ok9912
                      else "no answer as AD9912"))
        self._emit("       AD9910 proto: write 0x%04X read 0x%08X  %s"
                   % (AD9910_TESTVAL, aux9910,
                      "OK -> this IS an AD9910" if ok9910
                      else "no answer as AD9910"))
        self._emit("       " + _sta_str(sta))

    # ---- kernel ----
    @kernel
    def probe_declared_9912(self):
        for (i, dds) in self.cfg9912:
            self.announce(i)                     # 规矩 1：rpc 放最前
            self.core.break_realtime()           # 规矩 1
            # ---------- 先给 DDS 芯片一次硬复位（CPLD 的 CFG_RST 位脉冲）----------
            # Urukul/AD9910 有"卡死直到复位"的已知问题（ARTIQ #1141）：卡死时芯片对
            # 任何 SPI 都不应答，看起来就像"芯片不在"。复位后如果还能应答，就说明
            # 是卡死而不是硬件坏。
            dds.cpld.cfg_write(dds.cpld.cfg_reg | (int64(1) << int64(CFG_RST_BIT)))
            delay(2 * ms)
            dds.cpld.cfg_write(dds.cpld.cfg_reg & ~(int64(1) << int64(CFG_RST_BIT)))
            delay(20 * ms)
            # ---------- AD9912 协议 ----------
            dds.cpld.io_rst()
            delay(10 * ms)
            dds.cpld.init()
            delay(10 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 16,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9912_SER_CONF << 16)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(0x99 << 24)
            dds.io_update.pulse(2 * us)
            delay(50 * us)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 16,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write((AD9912_PRODIDH | (1 << 13) | 0x8000) << 16)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END | spi.SPI_INPUT,
                                  16, urukul.SPIT_DDS_RD, dds.chip_select)
            dds.bus.write(0)
            id9912 = dds.bus.read()
            delay(1 * ms)                        # 规矩 2
            # ---------- AD9910 协议 ----------
            dds.cpld.io_rst()
            delay(10 * ms)
            dds.cpld.init()
            delay(10 * ms)
            # CFR1 = SDIO input only：AD9910 回读的前置条件（ARTIQ set_cfr1 的默认值）
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(0x00 << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_CFR1_INIT)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_AUX_DAC << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_TESTVAL)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write((AD9910_AUX_DAC | 0x80) << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END | spi.SPI_INPUT,
                                  32, urukul.SPIT_DDS_RD, dds.chip_select)
            dds.bus.write(0)
            aux9910 = dds.bus.read()
            delay(1 * ms)                        # 规矩 2
            # 把 AUX_DAC 写回 CPLD 的标记值，保持原状
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_AUX_DAC << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_MARKER)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            sta = dds.cpld.sta_read()            # RTIO 输入
            delay(1 * ms)                        # 规矩 2
            self.report(i, dds.chip_select, id9912, aux9910, sta)
            delay(10 * ms)

    @kernel
    def probe_declared_9910(self):
        for (i, dds) in self.cfg9910:
            self.announce(i)                     # 规矩 1：rpc 放最前
            self.core.break_realtime()           # 规矩 1
            # ---------- 先给 DDS 芯片一次硬复位（CPLD 的 CFG_RST 位脉冲）----------
            # Urukul/AD9910 有"卡死直到复位"的已知问题（ARTIQ #1141）：卡死时芯片对
            # 任何 SPI 都不应答，看起来就像"芯片不在"。复位后如果还能应答，就说明
            # 是卡死而不是硬件坏。
            dds.cpld.cfg_write(dds.cpld.cfg_reg | (int64(1) << int64(CFG_RST_BIT)))
            delay(2 * ms)
            dds.cpld.cfg_write(dds.cpld.cfg_reg & ~(int64(1) << int64(CFG_RST_BIT)))
            delay(20 * ms)
            # ---------- AD9912 协议 ----------
            dds.cpld.io_rst()
            delay(10 * ms)
            dds.cpld.init()
            delay(10 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 16,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9912_SER_CONF << 16)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(0x99 << 24)
            dds.io_update.pulse(2 * us)
            delay(50 * us)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 16,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write((AD9912_PRODIDH | (1 << 13) | 0x8000) << 16)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END | spi.SPI_INPUT,
                                  16, urukul.SPIT_DDS_RD, dds.chip_select)
            dds.bus.write(0)
            id9912 = dds.bus.read()
            delay(1 * ms)                        # 规矩 2
            # ---------- AD9910 协议 ----------
            dds.cpld.io_rst()
            delay(10 * ms)
            dds.cpld.init()
            delay(10 * ms)
            # CFR1 = SDIO input only：AD9910 回读的前置条件（ARTIQ set_cfr1 的默认值）
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(0x00 << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_CFR1_INIT)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_AUX_DAC << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_TESTVAL)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write((AD9910_AUX_DAC | 0x80) << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END | spi.SPI_INPUT,
                                  32, urukul.SPIT_DDS_RD, dds.chip_select)
            dds.bus.write(0)
            aux9910 = dds.bus.read()
            delay(1 * ms)                        # 规矩 2
            # 把 AUX_DAC 写回 CPLD 的标记值，保持原状
            dds.bus.set_config_mu(urukul.SPI_CONFIG, 8,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_AUX_DAC << 24)
            dds.bus.set_config_mu(urukul.SPI_CONFIG | spi.SPI_END, 32,
                                  urukul.SPIT_DDS_WR, dds.chip_select)
            dds.bus.write(AD9910_MARKER)
            dds.io_update.pulse(1 * ms)
            delay(1 * ms)
            sta = dds.cpld.sta_read()            # RTIO 输入
            delay(1 * ms)                        # 规矩 2
            self.report(i, dds.chip_select, id9912, aux9910, sta)
            delay(10 * ms)

    def run(self):
        self._open_report()
        self._emit("=== cross-probe start ===")
        self.core.reset()
        self.probe_declared_9912()
        self.probe_declared_9910()
        self._emit("=== cross-probe done; report file: %s ===" % self.report_path)
