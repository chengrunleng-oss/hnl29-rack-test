from functools import reduce
from operator import xor
import struct
import threading


class ParseHandler:
    """Encode and decode the TongXiang binary UDP protocol."""

    MIN_STANDARD_FRAME_SIZE = 13
    COMPACT_ACK_FRAME_SIZE = 9

    def __init__(self, Frame_HEAD: bytes = b'\x7B\x7B',
                 Frame_TAIL: bytes = b'\x7D\x7D',
                 DEV_TYPE: int = 0x06) -> None:
        self.Frame_HEAD = Frame_HEAD
        self.Frame_TAIL = Frame_TAIL
        self.DEV_TYPE = DEV_TYPE
        self._sequence = 0
        self._sequence_lock = threading.Lock()

    def _calc_checksum(self, payload: bytes) -> int:
        """payload 包含：设备类型 + 命令类型 + 流水号 + 源地址 + 目的地址 + 数据长度 + 数据内容"""
        return reduce(xor, payload, 0)

    def next_sequence(self) -> int:
        """返回下一个16位流水号，线程安全并自动循环。"""
        with self._sequence_lock:
            self._sequence = (self._sequence + 1) & 0xFFFF
            return self._sequence

    def build_frame(self, cmd_type: int, data: bytes,
                    seq=None, src: int = 0, dst: int = 0) -> bytes:
        """构建一条完整的命令帧"""
        if seq is None:
            seq = self.next_sequence()
        if not 0 <= cmd_type <= 0xFF:
            raise ValueError(f"命令类型超出1字节范围: {cmd_type}")
        if not 0 <= seq <= 0xFFFF:
            raise ValueError(f"流水号超出2字节范围: {seq}")
        if not 0 <= src <= 0xFF or not 0 <= dst <= 0xFF:
            raise ValueError("源地址和目的地址必须在0~255范围内")
        if len(data) > 0xFFFF:
            raise ValueError(f"UDP数据区过长: {len(data)} 字节")

        body = struct.pack('<B', self.DEV_TYPE)          # 设备类型
        body += struct.pack('<B', cmd_type)         # 命令类型
        body += struct.pack('<H', seq)              # 流水号
        body += struct.pack('<B', src)              # 源地址
        body += struct.pack('<B', dst)              # 目的地址
        body += struct.pack('<H', len(data))        # 数据长度（小端）
        body += data                                # 数据内容
        chk = self._calc_checksum(body)
        return self.Frame_HEAD + body + struct.pack('<B', chk) + self.Frame_TAIL

    def frame_sequence(self, frame: bytes) -> int:
        """从标准请求/响应帧中读取流水号。"""
        if len(frame) < 6:
            raise ValueError("帧过短，无法读取流水号")
        return struct.unpack('<H', frame[4:6])[0]

    def _validate_envelope(self, frame: bytes) -> bytes:
        if not isinstance(frame, (bytes, bytearray)):
            raise TypeError("响应帧必须是 bytes")
        if len(frame) < self.COMPACT_ACK_FRAME_SIZE:
            raise ValueError(f"响应帧过短: {len(frame)} 字节")
        if frame[:2] != self.Frame_HEAD or frame[-2:] != self.Frame_TAIL:
            raise ValueError("帧头或帧尾错误")

        content = bytes(frame[2:-3])
        chk_recv = frame[-3]
        chk_calc = self._calc_checksum(content)
        if chk_recv != chk_calc:
            raise ValueError(f"校验错误: 收到{chk_recv:02X}, 计算{chk_calc:02X}")
        return content

    def _parse_frame(self, frame: bytes, expected_cmd=None, expected_seq=None):
        """解析应答帧，返回 (cmd_type, seq, data) 或抛出异常"""
        if len(frame) < self.MIN_STANDARD_FRAME_SIZE:
            raise ValueError(f"标准响应帧过短: {len(frame)} 字节")
        content = self._validate_envelope(frame)
        if len(content) < 8:
            raise ValueError("标准响应帧内容区不足8字节")

        dev_type = content[0]
        cmd_type = content[1]
        seq = struct.unpack('<H', content[2:4])[0]
        data_len = struct.unpack('<H', content[6:8])[0]
        actual_data_len = len(content) - 8

        if dev_type != self.DEV_TYPE:
            raise ValueError(
                f"设备类型错误: 收到0x{dev_type:02X}, 期望0x{self.DEV_TYPE:02X}")
        if data_len != actual_data_len:
            raise ValueError(
                f"数据长度错误: 声明{data_len}字节, 实际{actual_data_len}字节")
        if expected_cmd is not None and cmd_type != expected_cmd:
            raise ValueError(
                f"响应命令错误: 收到0x{cmd_type:02X}, 期望0x{expected_cmd:02X}")
        if expected_seq is not None and seq != expected_seq:
            raise ValueError(
                f"响应流水号错误: 收到{seq}, 期望{expected_seq}")

        data = content[8:]
        return cmd_type, seq, data

    def _parse_compact_ack(self, frame: bytes):
        """解析设备设置命令返回的紧凑应答帧。

        协议示例中的成功帧为 ``7B 7B AA 00 xx xx chk 7D 7D``。
        其中0xAA表示应答、第二字节0表示成功。后两字节由固件使用，
        不强制解释为请求流水号。
        """
        if len(frame) != self.COMPACT_ACK_FRAME_SIZE:
            raise ValueError(f"紧凑应答长度错误: {len(frame)} 字节")
        content = self._validate_envelope(frame)
        if len(content) != 4:
            raise ValueError("紧凑应答内容长度错误")

        marker, result = content[0], content[1]
        detail = struct.unpack('<H', content[2:4])[0]
        if marker != 0xAA:
            raise ValueError(f"未知紧凑应答标识: 0x{marker:02X}")
        if result != 0:
            raise RuntimeError(f"设备设置失败: 状态0x{result:02X}, 详情0x{detail:04X}")
        return {'marker': marker, 'result': result, 'detail': detail}

    def parse_frame(self, frame: bytes, expected_cmd=None, expected_seq=None):
        """解析标准响应或设置命令的紧凑应答。"""
        if len(frame) == self.COMPACT_ACK_FRAME_SIZE:
            return self._parse_compact_ack(frame)
        return self._parse_frame(
            frame, expected_cmd=expected_cmd, expected_seq=expected_seq)
