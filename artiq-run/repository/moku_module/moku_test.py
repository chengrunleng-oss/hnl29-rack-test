"""最小调用示例：给 Ext. Trigger / Input 2 送 TTL 触发，收一批平均值。

流程：RESET_DISARM -> CONFIG_ENABLE -> 等 trigger2 冻结 -> 读回 -> 保存 -> CLEAR_ACK。
按一次 Ctrl+C 即可（finally 会释放设备所有权）；不要用 taskkill /F 或直接关窗口。
"""
from repository.moku_module.moku_pac.moku_average import acquire
from artiq.experiment import *
import datetime

IP = "fe80::7269:79ff:feb0:900%4"      # 4 = 本机以太网网卡的编号（不是 37）
OUTPUT = r"C:\msys64\home\GS\artiq-test\temp-rack\moku_output"
TIMESTAMP = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
OUTPUT = f"{OUTPUT}\\{TIMESTAMP}"

Moku_PARAMS = dict(
    ip=IP,
    sample_rate=100000,                # Sa/s（必须能精确实现，否则直接报 ValueError）
    duration_ms=10,                    # 每个 trigger1 的采样窗口，0 < T <= 1000 ms
    output_dir=OUTPUT,
    voltage_range="4Vpp",              # Input 1 量程：400mVpp / 4Vpp / 40Vpp
    timeout=None,                        # 等 trigger2 的秒数；None = 无限等
    verbose=True,                      # 打印 已存窗口/批次/frozen/漏触发
)


class moku_test(EnvExperiment):
    def build(self):
        print("start build")
        self.setattr_device('core')
        self.setattr_device('scheduler')

        setattr(self, 'trig1', self.get_device('ttl8'))
        setattr(self, 'trig2', self.get_device('ttl9'))
        self.cycle = 100
        self.pulse_length_us = 100
        print("end build")

    @rpc
    def run_moku(self, extra):
        acquire(**Moku_PARAMS, **extra)

    @kernel
    def run_kernel(self):
        self.core.reset()
        self.core.break_realtime()
        for i in range(self.cycle):
            with sequential:
                with parallel:
                    self.trig1.pulse(self.pulse_length_us * us)
                    delay(25*ms)
            # delay(1*ms)
        # self.trig1.pulse(self.pulse_length_us * us)
        # delay(1*ms)
        self.trig2.pulse(self.pulse_length_us * us)

    def run(self):
        print("start run")
        with parallel:
            self.run_moku(force_connect=False)
            with sequential:
                delay(1*s)
                self.run_kernel()
            # self.run_kernel()


# try:
#     result = self.run_moku(force_connect=False)
# except RuntimeError as exc:
#     # 只有设备上还登记着别的 API 连接（上次被强杀 / WebUI 等占着）时才需要强制接管。
#     if "API Connection already exists" not in str(exc):
#         raise
#     print("设备上有残留会话，改用 force_connect=True 强制接管…", flush=True)
#     result = run(force_connect=True)
# except TimeoutError as exc:
#     raise SystemExit(
#         f"{exc}\n"
#         "FPGA 里的窗口没有被清掉：把 timeout 调大，或用 resume=True 再等同一批，\n"
#         "例如 run(resume=True, timeout=300)，不要重新开始新实验。")

# print("records :", result["records"])
# print("csv     :", result["csv_file"])
# print("sha256  :", result["csv_sha256"])
# print("missed  :", result["missed_triggers"])
