import ipaddress
import socket
import sys
sys.path.insert(0, '..')
from TongXIangUWController.TongXiangUW import create_UwSg, TongXiangUWConfig

config = TongXiangUWConfig(
    channel = 3
)
UwSg_TongXiang = create_UwSg(config)


from windfreak_python.WindFreakUW import create_UwSg, WindFreakUWConfig, UW_Ext_hardware
wf_config = WindFreakUWConfig(
    channel = 1
)
wf_config_extra = WindFreakUWConfig(
    channel = 0
)

wg = create_UwSg(wf_config)
wg_extra = create_UwSg(wf_config_extra)


freq1 = 7.453_243_432_648e9
delta_freq = 63.123_456_789_876e6
freq2 = freq1 + delta_freq

pow1 = 17
pow2 = 10

wg.ensure_ready()
wg_extra.ensure_ready()
UwSg_TongXiang.set_mode(0)

UwSg_TongXiang.set_freq_power(freq1, pow1)
wg_extra.set_freq_power(freq2, pow2)
# wg.set_freq_power(freq2, pow2)




UwSg_TongXiang.set_output_state(1)
wg.set_output_state(1)