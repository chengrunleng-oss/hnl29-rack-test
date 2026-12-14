"""同相微波源硬件测试脚本。"""

import ipaddress
import socket
import sys
sys.path.insert(0, '..')
from TongXiangUW import create_UwSg, TongXiangUWConfig, UW_Ext_hardware
uw78_config = TongXiangUWConfig(
    channel=UW_Ext_hardware['TongXiangUW']['UWHardware']['uw78']
)
uw76_config = TongXiangUWConfig(
    channel=UW_Ext_hardware['TongXiangUW']['UWHardware']['uw76']
)
UwSg = create_UwSg(uw78_config)
Ass_UwSg = create_UwSg(uw76_config)
step = 1e5

def main():
    # ---- 基础信息 ----
    # print("\n===== 设备信息 =====")
    # UwSg.query_device_info()
    # Ass_UwSg.query_device_info()
    # freq_list = [3e9, 10e9]
    # power_list = [18,18]
    # UwSg.load_sweep_points(freq_list, power_list)
    
    # ---- ensure_ready ----
    # print("\n===== 就绪检查 =====")
    # ensure_all()
    # print(UwSg.query_channel_status())
    # UwSg.set_freq_power(freq_hz=5e9, power_dBm=17)
    # Ass_UwSg.set_freq_power(freq_hz=5e9 + step, power_dBm=-10)
    # # test_fixed_point_mode()
    # test_sweep_mode()
    # # ---- 清理 ----
    # UwSg.set_output_state(on=False)
    # Ass_UwSg.set_output_state(on=False)
    # print("\n===== 测试完成 =====")
    delta_freq = 56_543_414.375
    freq1 = 5_432_112_345.678
    freq2 = freq1 + delta_freq
    pow1 = 17
    pow2 = 10

    UwSg.set_fixed_point_mode()
    Ass_UwSg.set_fixed_point_mode()
    UwSg.set_mode(0)
    Ass_UwSg.set_mode(0)
    UwSg.set_freq_power(freq1, pow1)
    Ass_UwSg.set_freq_power(freq2, pow2)

    UwSg.set_output_state(1)
    Ass_UwSg.set_output_state(1)

    print(UwSg.query_channel_status())
    Ass_UwSg.query_channel_status()


def ensure_all():
    UwSg.ensure_ready()
    Ass_UwSg.ensure_ready()

def switch_fre_test():
    # ---- 频率切换测试 ----
    # print("\n===== 频率切换测试 =====")
    # test_seq = [
    #     (3e9, -10),
    #     (4e9, -10),
    #     (5e9, -5),
    #     (8.48e8 + 75e6, -10),  # 848MHz + 75MHz detuning
    # ]

    # for freq_hz, pow_dbm in test_seq:
    #     UwSg.set_freq_power(freq_hz=freq_hz, power_dBm=pow_dbm)
    #     current = UwSg.check_freq_power()
    #     input(f"已切换到 {current[0]/1e6:.3f} MHz, {current[1]:.2f} dBm，按回车继续...")
    pass


def test_fixed_point_mode():
    UwSg.set_fixed_point_mode()
    input('已开启通道,请检查输出，按回车继续...')

def test_sweep_mode():
    freqs = [5e9 + step * i for i in range(2)]
    UwSg.load_sweep_points(freqs)
    UwSg.set_sweep_trigger_mode()
    input('已开启通道,请检查输出，按回车继续...')

main()