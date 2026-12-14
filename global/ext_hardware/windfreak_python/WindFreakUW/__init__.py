from .instrument.signal_generator import SignalGenerator
from .windfreak import SynthHD
from dataclasses import dataclass
import threading

# ---- 单一配置源 ----
try:
    from qmet.global_configs.ext_hardware import ext_hardware as _ext_hw
    _CFG = _ext_hw['WindFreakUW']
except (ImportError, KeyError):
    _CFG = {
        'com_port':  
            '/dev/ttyACM0', 
            # 'COM3',
        'UWHardware': {
            'uw78': 0,
            'uw76': 1},
    }

UW_Ext_hardware = {'WindFreakUW': _CFG}


@dataclass
class WindFreakUWConfig:
    channel: int
    com_port: str = _CFG['com_port']


_synth = None

# 每个物理通道在进程内只允许有一个 SignalGenerator，理由同 TongXiangUW：
# 频率/功率缓存必须全局唯一，否则一个使用方改了硬件、另一个会按过期缓存跳过写入。
_generators = {}
_generators_lock = threading.Lock()


def _get_synth(com_port: str):
    """获取或创建 SynthHD 单例（共享同一个串口连接）。"""
    global _synth
    if _synth is None:
        _synth = SynthHD(com_port)
        _synth.init()
        print(f"WindFreak 首次初始化完成: {_synth.model}, com={com_port}")
    return _synth


def create_UwSg(UW_config: WindFreakUWConfig):
    """返回该物理通道在进程内唯一的 SignalGenerator（缓存只有一份）。"""
    synth = _get_synth(UW_config.com_port)
    key = (UW_config.com_port, UW_config.channel)
    with _generators_lock:
        device = _generators.get(key)
        if device is None:
            device = SignalGenerator(synth, UW_config.channel)
            _generators[key] = device
        return device
