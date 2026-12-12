import math
import struct
from numbers import Real

from .interfaces.protocol import ParseHandler
from .interfaces.transport import transport


class SignalGenerator:
    """TongXiang multi-channel microwave source driver.

    The public methods intentionally mirror the WindFreak backend so the
    experiment layer can switch sources without device-specific branches.
    """

    MIN_FREQ_HZ = 2e9
    MAX_FREQ_HZ = 18e9
    MIN_PULSE_NS = 100
    MAX_PULSE_NS = 1_000_000_000
    MAX_LIST_ADDRESSES = 256

    MODE_FIXED = 0
    MODE_PULSE = 1
    MODE_SWEEP = 2

    LIST_TRIGGER_POINT = 0
    LIST_TRIGGER_SINGLE = 1
    LIST_TRIGGER_WHOLE = 2

    MODE_NAMES = {
        MODE_FIXED: '点频',
        MODE_PULSE: '脉冲调制',
        MODE_SWEEP: '扫频',
    }

    def __init__(self, protocal: ParseHandler, transport: transport,
                 channel: int) -> None:
        """绑定协议、UDP传输和物理通道，并从设备读取初始频率与功率。

        创建对象会立即访问真实设备；如果网络不通或设备不回复，构造会失败。
        """
        self.protocal = protocal
        self.transport = transport
        self._check_channel(channel)
        self.channel = channel
        self._list_loaded = False
        self._list_length = 0
        self._list_trigger_source = None
        self._list_trigger_mode = None
        self._freq_hz, self._power_dBm = self._query_freq_power()

    # ------------------------------------------------------------------
    # Protocol helpers
    # ------------------------------------------------------------------

    def _query(self, command, payload=b'', expected_length=None):
        """发送查询帧并返回数据区；校验命令类型及可选的数据长度。"""
        request_data = bytes([command]) + payload
        frame = self.protocal.build_frame(0x00, request_data)
        response = self.transport.send_cmd(frame)
        _, _, data = self.protocal.parse_frame(
            response, expected_cmd=command)
        if expected_length is not None and len(data) != expected_length:
            raise ValueError(
                f"命令0x{command:02X}响应长度错误: "
                f"收到{len(data)}字节, 期望{expected_length}字节")
        return data

    def _set(self, command, payload):
        """发送设置帧并等待设备ACK；无回复或执行失败时抛出异常。"""
        frame = self.protocal.build_frame(command, payload)
        response = self.transport.send_cmd(frame)
        return self.protocal.parse_frame(response, expected_cmd=command)

    def _channel_payload(self):
        """把当前通道号编码为协议要求的单字节数据。"""
        return bytes([self.channel])

    def _check_response_channel(self, data):
        """确认查询响应属于当前通道，防止误用其他通道的回包。"""
        if not data:
            raise ValueError("设备响应缺少通道号")
        if data[0] != self.channel:
            raise ValueError(
                f"响应通道错误: 收到{data[0]}, 期望{self.channel}")

    @staticmethod
    def _format_version(raw):
        """把协议中的低位在前两字节版本号格式化为“主版本.次版本”。"""
        if len(raw) != 2:
            return 'unknown'
        return f"{raw[1]}.{raw[0]:02d}"

    @classmethod
    def _validate_frequency(cls, freq_hz, name='频率'):
        """检查频率是否为有限数值且位于设备的2~18 GHz范围内。"""
        if not isinstance(freq_hz, Real) or not math.isfinite(freq_hz):
            raise ValueError(f"{name}必须是有限数值")
        if not cls.MIN_FREQ_HZ <= freq_hz <= cls.MAX_FREQ_HZ:
            raise ValueError(
                f"{name}{freq_hz / 1e9:.9f} GHz超出范围 "
                f"({cls.MIN_FREQ_HZ / 1e9:g}~{cls.MAX_FREQ_HZ / 1e9:g} GHz)")
        return float(freq_hz)

    @staticmethod
    def _pack_frequency(freq_hz):
        """把Hz频率转换为协议使用的8字节无符号mHz整数。"""
        return struct.pack('<Q', int(round(freq_hz * 1000)))

    @staticmethod
    def _unpack_frequency(raw):
        """把协议的8字节mHz整数转换为Hz浮点数。"""
        return struct.unpack('<Q', raw)[0] / 1000

    @staticmethod
    def _pack_power(power_dBm):
        """按“功率dBm * 10 + 1500”编码为2字节无符号整数。"""
        if not isinstance(power_dBm, Real) or not math.isfinite(power_dBm):
            raise ValueError("功率必须是有限数值")
        encoded = int(round(power_dBm * 10 + 1500))
        if not 0 <= encoded <= 0xFFFF:
            raise ValueError(f"功率{power_dBm} dBm无法编码为协议的2字节数值")
        return struct.pack('<H', encoded)

    @staticmethod
    def _unpack_power(raw):
        """把协议的2字节功率值解码为dBm。"""
        return (struct.unpack('<H', raw)[0] - 1500) / 10

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def query_device_info(self):
        """查询整机信息（0x01），返回型号、日期、编号及软硬件版本字典。"""
        data = self._query(0x01)
        if len(data) < 29:
            raise ValueError(f"设备属性响应过短: {len(data)} 字节")

        info = {
            'model': data[:20].split(b'\x00', 1)[0].decode(
                'ascii', errors='replace'),
            'production_date': struct.unpack('<H', data[20:22])[0],
            'product_number': data[22],
            'hardware_version': self._format_version(data[23:25]),
            'software_version': self._format_version(data[25:27]),
            'logic_version': self._format_version(data[27:29]),
        }
        print(
            f"同相设备 {info['model']}, 生产日期{info['production_date']}, "
            f"编号{info['product_number']}, "
            f"硬件T{info['hardware_version']}, "
            f"软件S{info['software_version']}, "
            f"逻辑H{info['logic_version']}")
        return info

    def query_status(self):
        """查询全机状态（0x10），返回全部5个通道的锁定、模式及开关。

        这是硬件实时回读，不使用本地缓存。列表扫描开启时，固件可能只在
        ``mode`` 中显示扫频，而普通扫频状态位 ``sweep`` 仍为0。
        """
        data = self._query(0x10, expected_length=25)
        status = {}
        messages = []
        for i in range(5):
            channel_status = {
                'lock': data[i],
                'mode': data[i + 5],
                'output': data[i + 10],
                'pulse': data[i + 15],
                'sweep': data[i + 20],
            }
            status[f"channel_{i + 1}"] = channel_status
            messages.append(
                f"通道{i + 1}: "
                f"{'锁定' if channel_status['lock'] == 1 else '未锁定'}, "
                f"{self.MODE_NAMES.get(channel_status['mode'], '未知模式')}, "
                f"输出{'开' if channel_status['output'] == 1 else '关'}, "
                f"脉冲{'开' if channel_status['pulse'] == 1 else '关'}, "
                f"扫频{'开' if channel_status['sweep'] == 1 else '关'}")
        # print("同相微波通道状态:\n" + "\n".join(messages))
        return status

    def query_channel_status(self):
        """调用全机状态查询，并只返回当前通道的状态字典。"""
        return self.query_status()[f"channel_{self.channel}"]

    def query_ref_source(self):
        """查询参考源（0x80），返回10 MHz和1.6 GHz的内/外参考状态。

        当前协议只支持查询，驱动不能通过软件切换参考源。
        """
        data = self._query(0x80, expected_length=2)
        ref_10M = '外参考' if data[0] == 0x01 else '内参考'
        ref_1p6G = '外参考' if data[1] == 0x01 else '内参考'
        print(f"同相设备参考源: 10 MHz={ref_10M}, 1.6 GHz={ref_1p6G}")
        return ref_10M, ref_1p6G

    def query_output_state(self):
        """查询当前通道RF输出开关（0xA0），返回布尔值。"""
        data = self._query(0xA0, self._channel_payload(), expected_length=2)
        self._check_response_channel(data)
        return data[1] == 0x01

    def query_pulse_state(self):
        """查询当前通道脉冲调制开关（0xA1），不代表触发源或工作模式。"""
        data = self._query(0xA1, self._channel_payload(), expected_length=2)
        self._check_response_channel(data)
        return data[1] == 0x01

    def query_sweep_state(self):
        """查询普通线性扫频开关（0xA2），不等同于B1列表扫描开关。"""
        data = self._query(0xA2, self._channel_payload(), expected_length=2)
        self._check_response_channel(data)
        return data[1] == 0x01

    def query_mode(self):
        """查询工作模式（0xA3）：0点频、1脉冲调制、2扫频。"""
        data = self._query(0xA3, self._channel_payload(), expected_length=2)
        self._check_response_channel(data)
        mode = data[1]
        if mode not in self.MODE_NAMES:
            raise ValueError(f"设备返回未知工作模式: {mode}")
        return mode

    def query_freq_power(self):
        """查询硬件点频参数（0xA4），刷新缓存并返回``(Hz, dBm)``。"""
        return self._query_freq_power()

    def _query_freq_power(self):
        """执行0xA4硬件查询并更新本地频率、功率缓存。"""
        data = self._query(0xA4, self._channel_payload(), expected_length=11)
        self._check_response_channel(data)
        freq_hz = self._unpack_frequency(data[1:9])
        power_dBm = self._unpack_power(data[9:11])
        self._freq_hz, self._power_dBm = freq_hz, power_dBm
        print(
            f"同相通道{self.channel}当前频率和功率: "
            f"{freq_hz / 1e9:.9f} GHz, {power_dBm:.2f} dBm")
        return freq_hz, power_dBm

    def query_pulse_param(self):
        """查询脉冲周期和宽度（0xA5），以ns字典返回。"""
        data = self._query(0xA5, self._channel_payload(), expected_length=9)
        self._check_response_channel(data)
        return {
            'period_ns': struct.unpack('<I', data[1:5])[0],
            'width_ns': struct.unpack('<I', data[5:9])[0],
        }

    def query_sweep_param(self):
        """查询普通线性扫频的起点、终点和步进（0xA6），单位为Hz。"""
        data = self._query(0xA6, self._channel_payload(), expected_length=25)
        self._check_response_channel(data)
        return {
            'start_hz': self._unpack_frequency(data[1:9]),
            'stop_hz': self._unpack_frequency(data[9:17]),
            'step_hz': self._unpack_frequency(data[17:25]),
        }

    def query_pulse_trigger_mode(self):
        """查询脉冲调制触发源（0xA7），返回``internal``或``external``。

        该设置只选择触发来源；进入脉冲调制还需设置MODE_PULSE并打开A1。
        """
        data = self._query(0xA7, self._channel_payload(), expected_length=2)
        self._check_response_channel(data)
        return 'external' if data[1] == 0x01 else 'internal'

    def check_freq_power(self):
        """返回本地缓存的``(Hz, dBm)``，不发送命令、不验证硬件状态。"""
        return self._freq_hz, self._power_dBm

    # ------------------------------------------------------------------
    # Basic settings
    # ------------------------------------------------------------------

    def set_output_state(self, on: bool):
        """设置RF输出开关（0xA0）；不改变工作模式、频率或调制状态。"""
        self._set(0xA0, self._channel_payload() + bytes([1 if on else 0]))
        print(f"设置同相通道{self.channel}输出{'开启' if on else '关闭'}")

    def set_freq_power(self, freq_hz, power_dBm):
        """用一次0xA4命令同时设置点频频率和功率，并同步本地缓存。

        参数单位分别为Hz和dBm。若两者与缓存完全相同则不发送命令；需要
        强制核对设备实际值时，应调用 :meth:`query_freq_power`。
        """
        freq_hz = self._validate_frequency(freq_hz)
        power_dBm = float(power_dBm)
        self._pack_power(power_dBm)
        if self._freq_hz == freq_hz and self._power_dBm == power_dBm:
            return

        payload = (
            self._channel_payload()
            + self._pack_frequency(freq_hz)
            + self._pack_power(power_dBm)
        )
        self._set(0xA4, payload)
        self._freq_hz = freq_hz
        self._power_dBm = power_dBm
        # print(
        #     f"设置同相通道{self.channel}频率和功率: "
        #     f"{freq_hz / 1e9:.9f} GHz, {power_dBm:.2f} dBm")

    def set_freq(self, freq_hz):
        """只修改频率，功率取本地缓存值；内部仍发送完整0xA4参数。"""
        if self._freq_hz != freq_hz:
            self.set_freq_power(freq_hz, self._power_dBm)

    def set_power(self, power_dBm):
        """只修改功率，频率取本地缓存值；内部仍发送完整0xA4参数。"""
        if self._power_dBm != power_dBm:
            self.set_freq_power(self._freq_hz, power_dBm)

    def set_mode(self, mode):
        """选择工作模式（0xA3），但不自动打开对应的调制/扫描开关。

        ``0``为点频、``1``为脉冲调制、``2``为扫频。工作模式、功能开关和
        触发源是三个独立设置，例如外部脉冲调制还需A7选择外触发并打开A1。
        """
        if mode not in self.MODE_NAMES:
            raise ValueError("工作模式必须是0-点频、1-脉冲调制或2-扫频")
        self._set(0xA3, self._channel_payload() + bytes([mode]))
        print(f"设置同相通道{self.channel}模式: {self.MODE_NAMES[mode]}")

    def _set_pulse_state(self, on: bool):
        """打开或关闭脉冲调制功能（0xA1）；不选择模式，也不选择触发源。"""
        self._set(0xA1, self._channel_payload() + bytes([1 if on else 0]))

    def _set_sweep_state(self, on: bool):
        """打开或关闭普通线性扫频（0xA2）；列表扫描应使用B1接口。"""
        self._set(0xA2, self._channel_payload() + bytes([1 if on else 0]))

    def _set_pulse_param(self, period_ns, width_ns):
        """设置脉冲周期和宽度（0xA5），单位ns。

        该函数只写参数，不进入脉冲模式、不开启调制，也不选择内外触发。
        """
        period_ns = int(period_ns)
        width_ns = int(width_ns)
        if not self.MIN_PULSE_NS <= period_ns <= self.MAX_PULSE_NS:
            raise ValueError("脉冲周期必须在100 ns~1 s范围内")
        if not self.MIN_PULSE_NS <= width_ns <= self.MAX_PULSE_NS:
            raise ValueError("脉冲宽度必须在100 ns~1 s范围内")
        if width_ns > period_ns:
            raise ValueError("脉冲宽度不能大于脉冲周期")
        payload = (
            self._channel_payload()
            + struct.pack('<I', period_ns)
            + struct.pack('<I', width_ns)
        )
        self._set(0xA5, payload)

    def _set_pulse_trigger_mode(self, external: bool):
        """选择脉冲调制触发源（0xA7）：True外部TTL，False内部触发。

        该函数只选择“由谁触发”。完整外触发脉冲调制还必须调用
        ``set_mode(MODE_PULSE)``和``_set_pulse_state(True)``。
        """
        self._set(0xA7, self._channel_payload() + bytes([1 if external else 0]))

    def _set_sweep_param(self, start_hz, stop_hz, step_hz):
        """设置普通线性扫频参数（0xA6），三个频率参数单位均为Hz。

        该函数不启动扫频，也不配置B0~B4列表扫描。
        """
        start_hz = self._validate_frequency(start_hz, '扫频起始频率')
        stop_hz = self._validate_frequency(stop_hz, '扫频结束频率')
        if not isinstance(step_hz, Real) or not math.isfinite(step_hz):
            raise ValueError("扫频步进必须是有限数值")
        if not 0 <= step_hz <= self.MAX_FREQ_HZ:
            raise ValueError("扫频步进必须在0~18 GHz范围内")
        if start_hz != stop_hz and step_hz == 0:
            raise ValueError("起始和结束频率不同时，扫频步进不能为0")
        payload = (
            self._channel_payload()
            + self._pack_frequency(start_hz)
            + self._pack_frequency(stop_hz)
            + self._pack_frequency(step_hz)
        )
        self._set(0xA6, payload)

    # ------------------------------------------------------------------
    # WindFreak-compatible fixed/list-trigger modes
    # ------------------------------------------------------------------

    def set_fixed_point_mode(self, channel_status=None):
        """关闭列表, 启用的调制功能。

        可传入刚查询的通道状态以减少一次网络查询。该函数负责清理B1列表、
        A2普通扫频和A1脉冲调制，并在需要时把A3工作模式设为MODE_FIXED。
        它不会改变当前频率、功率或RF输出开关。
        """
        # if channel_status is None:
        #     channel_status = self.query_channel_status()
        # self._set_list_scan_state(False)
        # if channel_status['sweep'] != 0:
        #     self._set_sweep_state(False)
        # if channel_status['mode'] != self.MODE_PULSE:
        #     self.set_mode(self.MODE_PULSE)
        # if self.query_pulse_trigger_mode() != 'external':
        #     self._set_pulse_trigger_mode(external = True)
        # if channel_status['pulse'] == 0:
        #     self._set_pulse_state(True)
        self._pulse_modulated_mode_entry(pulse_modu_switch = True, channel_status = channel_status)
        print(f"同相通道{self.channel}已设为固定点频模式")

    def _pulse_modulated_mode_entry(self, pulse_modu_switch : bool, channel_status = None):
        '''
        该模块作为是否开启外部触发的脉冲调制的统一接口。
        调用该函数时，如果pulse_modu_switch为True，则开启外部触发的内部脉冲调制模式；
        反之，则关闭，此时需要外部额外的的ttl开关作为switch。
        '''
        if channel_status is None:
            channel_status = self.query_channel_status()

        self._set_list_scan_state(False)
        if channel_status['sweep'] != 0:
            self._set_sweep_state(False)

        if pulse_modu_switch:
            # self._set_list_scan_state(False)
            # if channel_status['sweep'] != 0:
            #     self._set_sweep_state(False)
            if channel_status['mode'] != self.MODE_PULSE:
                self.set_mode(self.MODE_PULSE)
            if self.query_pulse_trigger_mode() != 'external':
                self._set_pulse_trigger_mode(external = True)
            if channel_status['pulse'] == 0:
                        self._set_pulse_state(True)
            print(f"同相通道{self.channel}已开启脉冲调制")
        else:
            # self._set_list_scan_state(False)
            # if channel_status['sweep'] != 0:
            #     self._set_sweep_state(False)
            if channel_status['mode'] != self.MODE_FIXED:
                self.set_mode(self.MODE_FIXED)
            if channel_status['pulse'] != 0:
                self._set_pulse_state(False)
            print(f"同相通道{self.channel}已关闭脉冲调制")


    def set_sweep_trigger_mode(self):
        """启用B0列表的外部TTL逐点触发播放。

        必须先调用 :meth:`load_sweep_points`。本函数依次设置A3扫频模式、
        B2外部触发源、B3点触发模式和B1列表开关。配置完成后的每个物理TTL
        脉冲由设备本地处理，设备不会为每次跳频发送网络回复。
        """
        if not self._list_loaded:
            raise RuntimeError("尚未加载扫描列表，请先调用load_sweep_points()")
        
        # self._pulse_modulated_mode_entry(pulse_modu_switch = False)

        self.set_mode(self.MODE_SWEEP)
        self._set_list_trigger_source(external=True)
        self._set_list_trigger_mode(self.LIST_TRIGGER_POINT)
        self._set_list_scan_state(True)
        print(
            f"同相通道{self.channel}已设为TTL外部点触发列表扫描模式 "
            f"({self._list_length}点)")

    def _set_list_scan_state(self, on: bool):
        """打开或关闭列表扫描（0xB1）；协议编码与常规布尔值相反。"""
        # 0xB1与普通扫频0xA2的布尔编码相反：0=打开，1=关闭。
        self._set(0xB1, self._channel_payload() + bytes([1 if on else 0]))

    def _set_list_trigger_source(self, external: bool):
        """设置列表扫描触发源（0xB2）：True外部TTL，False内部触发。"""
        self._set(0xB2, self._channel_payload() + bytes([1 if external else 0]))
        self._list_trigger_source = 'external' if external else 'internal'

    def _set_list_trigger_mode(self, mode):
        """设置列表触发方式（0xB3）：点触发、单列表触发或整列表触发。

        主实验使用``LIST_TRIGGER_POINT``，即每个有效TTL推进一个列表点。
        """
        if mode not in (
                self.LIST_TRIGGER_POINT,
                self.LIST_TRIGGER_SINGLE,
                self.LIST_TRIGGER_WHOLE):
            raise ValueError("列表触发模式必须是0-点触发、1-单列表或2-整列表")
        self._set(0xB3, self._channel_payload() + bytes([mode]))
        self._list_trigger_mode = mode

    def _set_list_address_range(self, start_address, stop_address):
        """设置列表播放的首末地址（0xB4），合法地址为0~255且首地址不大于末地址。"""
        if not 0 <= start_address < self.MAX_LIST_ADDRESSES:
            raise ValueError("列表起始地址必须在0~255范围内")
        if not 0 <= stop_address < self.MAX_LIST_ADDRESSES:
            raise ValueError("列表结束地址必须在0~255范围内")
        if start_address > stop_address:
            raise ValueError("列表起始地址不能大于结束地址")
        self._set(
            0xB4,
            self._channel_payload() + bytes([start_address, stop_address]))

    def _write_list_entry(self, address, freq_hz, power_dBm, hold_time_ns):
        """把一个离散点写入指定B0地址。

        B0原生描述一段线性扫描；这里使用``start=stop=freq``、``step=0``将其
        退化为单个任意频率/功率点，驻留时间单位为ns。
        """
        freq_hz = self._validate_frequency(freq_hz, f'列表地址{address}频率')
        hold_time_ns = int(hold_time_ns)
        if not 0 <= address < self.MAX_LIST_ADDRESSES:
            raise ValueError("列表地址必须在0~255范围内")
        if not 0 <= hold_time_ns <= 0xFFFFFFFF:
            raise ValueError("列表驻留时间必须能以4字节ns数值表示")

        # 每个地址写为退化扫描段：start=stop=freq、step=0，
        # 这样点触发时每个列表地址对应一个确定的频率/功率点。
        payload = self._channel_payload()
        payload += self._pack_frequency(freq_hz)      # 起始频率
        payload += self._pack_frequency(0)            # 频率步进
        payload += self._pack_frequency(freq_hz)      # 结束频率
        payload += self._pack_power(power_dBm)        # 起始功率
        payload += self._pack_power(power_dBm)        # 结束功率
        payload += struct.pack('<I', hold_time_ns)    # 驻留时间(ns)
        payload += bytes([address])                   # 列表地址
        if len(payload) != 34:
            raise AssertionError(f"列表参数编码长度错误: {len(payload)}")
        self._set(0xB0, payload)

    def load_sweep_points(self, freq_list_hz, power_list_dBm=None,
                          hold_time_ns=1_000_000):
        """加载1~256个任意顺序的TTL触发频率/功率点。

        频率单位为Hz，不要求等距或单调。功率列表省略时，各点沿用当前缓存
        功率；提供时长度必须与频率列表一致。函数先关闭旧列表，逐地址写入
        B0，再用B4限定播放范围，并把点频参数设为列表第一个点。

        本函数只“装载列表”，不会进入扫频模式或启用外部触发；之后还需调用
        :meth:`set_sweep_trigger_mode`。
        """
        self._validate_sweep_list(freq_list_hz)
        frequencies = [
            self._validate_frequency(freq, f'列表第{i + 1}点频率')
            for i, freq in enumerate(freq_list_hz)
        ]

        if power_list_dBm is None:
            powers = [self._power_dBm] * len(frequencies)
        else:
            if len(power_list_dBm) != len(frequencies):
                raise ValueError(
                    f"功率列表长度({len(power_list_dBm)})必须与频率列表"
                    f"长度({len(frequencies)})一致")
            powers = [float(power) for power in power_list_dBm]
            for power in powers:
                self._pack_power(power)

        # 配置期间先关闭列表扫描，避免写地址时硬件正在播放旧列表。
        # self._set_list_scan_state(False)
        # self._pulse_modulated_mode_entry(pulse_modu_switch = False)
        
        for address, (freq_hz, power_dBm) in enumerate(
                zip(frequencies, powers)):
            self._write_list_entry(
                address, freq_hz, power_dBm, hold_time_ns)
        self._set_list_address_range(0, len(frequencies) - 1)

        self._list_loaded = True
        self._list_length = len(frequencies)
        # self.set_freq_power(frequencies[0], powers[0])
        print(
            f"同相通道{self.channel}已加载{len(frequencies)}点列表: "
            f"{frequencies[0] / 1e9:.9f} GHz -> "
            f"{frequencies[-1] / 1e9:.9f} GHz")

    def _validate_sweep_list(self, freq_list_hz):
        """检查扫描列表具有长度且点数位于1~256范围内。"""
        if not hasattr(freq_list_hz, '__len__'):
            raise TypeError("扫描频率必须是可计算长度的序列")
        point_count = len(freq_list_hz)
        if not 1 <= point_count <= self.MAX_LIST_ADDRESSES:
            raise ValueError(
                f"扫描列表需要1~{self.MAX_LIST_ADDRESSES}个点 "
                f"(当前{point_count}个)")

    def read_trig_level(self):
        """兼容WindFreak接口的占位函数；同相协议不能读取TRIG实时电平。"""
        raise NotImplementedError(
            "同相协议仅支持设置/查询触发源和触发模式，"
            "不支持读取TRIG引脚实时电平")

    # ------------------------------------------------------------------
    # Experiment readiness
    # ------------------------------------------------------------------

    def ensure_ready(self):
        """实验前检查并尝试恢复当前通道到可用的固定点频状态。

        函数会打开RF输出，清理脉冲/扫频/列表模式，然后确认PLL锁定；参考源
        只查询并警告，因为协议不能软件切换。返回值只表示锁定、输出和点频
        状态满足要求，目前不会因使用内参考而返回False。
        """
        channel_key = f"channel_{self.channel}"
        channel_status = self.query_status()[channel_key]
        changed = False

        if channel_status['output'] != 0x01:
            print(f"[ensure_ready] 同相通道{self.channel}输出未开启，正在开启")
            self.set_output_state(True)
            changed = True

        if (channel_status['mode'] != self.MODE_PULSE
                or channel_status['pulse'] != 0x01
                or channel_status['sweep'] != 0x00):
            print(f"[ensure_ready] 同相通道{self.channel}工作模式不正确，恢复点频")
            self.set_fixed_point_mode(channel_status=channel_status)
            changed = True

        ref_10M, ref_1p6G = self.query_ref_source()
        if ref_10M != '外参考' or ref_1p6G != '外参考':
            print(
                f"[ensure_ready] 警告：同相设备参考源10MHz={ref_10M}, "
                f"同相设备参考源1.6GHz={ref_1p6G}")

        if changed:
            channel_status = self.query_status()[channel_key]

        ready = (
            channel_status['lock'] == 0x01
            and channel_status['output'] == 0x01
            and channel_status['mode'] == self.MODE_PULSE
            and channel_status['pulse'] == 0x01
            and channel_status['sweep'] == 0x00
        )
        if ready:
            print(f"[ensure_ready] 同相通道{self.channel}就绪")
        else:
            print(
                f"[ensure_ready] 同相通道{self.channel}未就绪: "
                f"{channel_status}")
        return ready

    def _check_channel(self, channel):
        """检查物理通道号是否位于设备支持的1~5范围。"""
        if channel < 1 or channel > 5:
            raise ValueError(f"无效的同相微波通道{channel}，请使用1~5")
