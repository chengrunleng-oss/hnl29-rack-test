from .instrument.signal_generator import SignalGenerator
from .communication.protocol import ParseHandler
from .communication.transports import UDPController
from dataclasses import dataclass
import threading

# ---- 单一配置源 ----
# 实验框架内 -> 读 global_configs.ext_hardware；独立测试 -> 用内置 fallback
try:
    from qmet.global_configs.ext_hardware import ext_hardware as _ext_hw
    _CFG = _ext_hw['TongXiangUW']
except (ImportError, KeyError):
    _CFG = {
        'local_ip': '192.168.1.117',
        'local_port': 60002,
        'dev_ip': '192.168.1.123',
        'dev_port': 60001,
        'timeout': 10,
        'UWHardware': {'uw78': 1, 'uw76': 2},
    }

UW_Ext_hardware = {'TongXiangUW': _CFG}


@dataclass
class TongXiangUWConfig:
    channel: int
    local_ip: str = _CFG['local_ip']
    local_port: int = _CFG['local_port']
    dev_ip: str = _CFG['dev_ip']
    dev_port: int = _CFG['dev_port']
    timeout: float = _CFG['timeout']


def _get_parser():
    global _parser
    if _parser is None:
        _parser = ParseHandler()
    return _parser

_parser = None
transport = None
_transport_config = None

# 每个物理通道在进程内只允许有一个 SignalGenerator。
# 频率/功率缓存必须全局唯一：同一台仪器会被多个 servo、扫描、GUI 面板共用，
# 各自持有独立缓存时，一个使用方改了硬件、另一个仍按自己过期的缓存跳过写入，
# 硬件就悄悄停在别人的设定值上（典型症状：某个 servo 锁不上，另一个没事）。
_generators = {}
_generators_lock = threading.Lock()

def _get_transport(UW_config: TongXiangUWConfig):
    global transport, _transport_config
    requested_config = (
        UW_config.local_ip,
        UW_config.local_port,
        UW_config.dev_ip,
        UW_config.dev_port,
        UW_config.timeout,
    )
    if transport is None:
        transport = UDPController(UW_config.local_ip, UW_config.local_port,
                                  UW_config.dev_ip, UW_config.dev_port,
                                  UW_config.timeout)
        _transport_config = requested_config
    elif requested_config != _transport_config:
        raise RuntimeError(
            "TongXiangUW已使用另一组网络参数初始化；"
            "同一进程中的所有通道必须共享同一设备连接")
    return transport


def create_UwSg(UW_config: TongXiangUWConfig):
    """返回该物理通道在进程内唯一的 SignalGenerator。

    缓存（频率/功率）只有一份，因此设备层「值没变就跳过」的判断重新变得可信：
    谁真正改过硬件，谁的写入就会更新这份缓存；之后需要恢复的一方也能看到差异。

    整段（取连接 + 查表 + 首次创建）都在锁里完成：SignalGenerator 的构造函数会
    走一次 UDP 查询，socket 等待期间会释放 GIL，别的线程可能插进来，两个调用者
    就会各自造出一个对象、把刚建立的那份缓存覆盖掉。
    """
    key = (UW_config.dev_ip, UW_config.dev_port, UW_config.channel)
    with _generators_lock:
        device = _generators.get(key)
        if device is None:
            uw_transport = _get_transport(UW_config)
            parser = _get_parser()
            device = SignalGenerator(parser, uw_transport, UW_config.channel)
            _generators[key] = device
        return device


def close_UwSg():
    """关闭共享UDP连接，供独立测试脚本或进程清理时调用。"""
    global transport, _transport_config
    with _generators_lock:
        _generators.clear()
    if transport is not None:
        transport.close()
    transport = None
    _transport_config = None
