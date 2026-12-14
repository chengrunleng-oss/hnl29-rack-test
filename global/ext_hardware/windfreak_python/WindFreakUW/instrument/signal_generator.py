from ..windfreak import SynthHD
import time


class SignalGenerator:

    def __init__(self, synth: SynthHD, channel: int):
        self.synth = synth
        self._check_channel(channel)
        self.channel = channel
        # 初始化时查询硬件并缓存
        self._freq_hz, self._power_dBm = self._query_freq_power()

    @property
    def _ch(self):
        """当前通道的 SynthHDChannel 对象"""
        return self.synth[self.channel]

    # ---- 查询 ----

    def _check_mode(self):
        trig = self.synth.trigger_mode
        sweep =self.synth.sweep_enable
        print(f"[_check_mode] WindFreak 通道 {self.channel}: trigger_mode = {trig}, sweep_enable = {sweep}")
        return trig, sweep

    def check_freq_power(self):
        """返回本地缓存的频率和功率（不查询设备）。"""
        return self._freq_hz, self._power_dBm

    def query_freq_power(self):
        """查询设备的当前频率和功率，并刷新本地缓存。

        与 TongXiangUW 的同名方法保持一致：缓存是进程级共享的，
        实验开始时调用一次可以清掉其他进程留下的过期值。
        """
        return self._query_freq_power()

    def _query_freq_power(self):
        """查询设备的当前频率和功率（实际硬件查询）。"""
        freq_hz = self._ch.frequency
        power_dBm = self._ch.power
        self._freq_hz, self._power_dBm = freq_hz , power_dBm
        print(f"[_query_freq_power] WindFreak 通道 {self.channel} 当前实际频率和功率: {freq_hz / 1e9:.6f} GHz, {power_dBm:.2f} dBm")
        return freq_hz, power_dBm

    def query_status(self):
        """查询通道锁定状态"""
        locked = self._check_lock_status()
        enabled = self._check_enable()
        freq_hz,power_dBm = self._query_freq_power()
        print(f"[query_status] WindFreak 通道 {self.channel} 状态: {'锁定' if locked else '未锁定'}, "
              f"[query_status] 输出{'开启' if enabled else '关闭'}, "
              f"[query_status] {freq_hz / 1e9:.6f} GHz, {power_dBm:.2f} dBm")
        return {
            'locked': locked,
            'enabled': enabled,
            'frequency': freq_hz,
            'power': power_dBm,
        }

    def read_trig_level(self):
        """读取 TRIG pin 当前电平（v3.29+ 固件）。"""
        dev = self.synth._dev
        dev.write(b'I\n')
        resp = dev.readline().decode().strip()
        level = 'HIGH' if resp == '1' else 'LOW'
        print(f"WindFreak TRIG pin: {level}")
        return resp == '1'
    
    def _wait_for_lock(self, timeout_s=5.0, label="PLL"):
        """等待当前通道 PLL 锁定，超时返回 False。"""
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            if self._check_lock_status():
                print(f"[wait] {label} 锁定成功")
                return True
        time.sleep(0.1)
        print(f"[wait] {label} 锁定超时")
        return False
    
    def _check_lock_status(self):
        """检查 PLL 锁定状态，返回 True/False。"""
        locked = self._ch.lock_status
        return locked
    
    def _check_enable(self):
        enable = self._ch.enable
        return enable
    
    def _check_ref(self):
        ref_mode = self.synth.reference_mode
        ref_freq = self.synth.reference_frequency
        return ref_mode, ref_freq

    # ---- 设置 ----;

    def set_freq_power(self, freq_hz, power_dBm):
        """设置频率（Hz）和功率（dBm），同步更新本地缓存。
        若频率和功率均未变化则跳过通讯。"""
        if self._freq_hz == freq_hz and self._power_dBm == power_dBm:
            return
        # print(f"[set_freq_power] 设置 WindFreak 通道 {self.channel} 频率和功率: {freq_hz / 1e9:.9f} GHz",f"{power_dBm:.2f} dBm")
        self._ch.frequency = freq_hz
        self._ch.power = power_dBm
        self._freq_hz = freq_hz
        self._power_dBm = power_dBm

    def set_freq(self, freq_hz):
        """设置频率（Hz），保持功率不变（使用本地缓存）。"""
        if self._freq_hz != freq_hz:
            self.set_freq_power(freq_hz, self._ch.power)

    def set_power(self, power_dBm):
        """设置功率（dBm），保持频率不变（使用本地缓存）。"""
        if self._power_dBm != power_dBm:
            self.set_freq_power(self._ch.frequency, power_dBm)

    def set_output_state(self, on: bool):
        """打开/关闭射频输出"""
        current_state = self._ch.enable
        if on == current_state:
            return
        print(f'[set_output_state] 正在设置 WindFreak 通道 {self.channel} 输出 {'开启' if on else '关闭'}')
        if current_state != on:
            self._ch.enable = on
        print(f"[set_output_state] 当前 WindFreak 通道 {self.channel} 输出 {'开启' if on else '关闭'}")

    # ---- 模式切换 ----

    def set_fixed_point_mode(self):
        """切换到固定点频模式：关闭 sweep，禁用 trigger。"""
        self.synth.trigger_mode = 'disabled'
        self.synth.sweep_enable = False
        # print(f"[set_mode] WindFreak 通道 {self.channel} 已设为固定点频模式")

    def set_sweep_trigger_mode(self):
        """开启 TTL 触发扫描模式 (高电平触发)。

        Y1 → TRIG 高电平有效，sweep_cont=True 等待触发。
        需要先调用 load_sweep_points() 配置扫描列表。
        """
        self.synth.trigger_mode = 'single frequency step'
        self.synth._dev.write(b'Y1\n')         # 高电平触发（v3.29+ 固件）
        # self.synth.sweep_enable = True
        # print(f"[set_mode] WindFreak 通道 {self.channel} 已设为 TTL 触发扫描模式 (高电平)")


    # ---- 扫描列表 ----

    def load_sweep_points(self, freq_list_hz, power_list_dBm=None):
        """加载扫描频率列表（及可选功率列表）并配置硬件。

        TTL 触发模式：TRIG pin 上升沿 → 同时切换到下一频点和功率。
        不依赖定时器，完全由外部 TTL 信号控制。

        Args:
            freq_list_hz:   频率列表 (Hz)，限定恰好 2 个点
            power_list_dBm: 功率列表 (dBm)，可选。如提供则须与 freq 等长
        """
        grid_hz = 1.0
        self._validate_sweep_list(freq_list_hz)
        f1, f2 = freq_list_hz[0], freq_list_hz[1]
        f1 = float(round(f1 / grid_hz) * grid_hz)
        f2 = float(round(f2 / grid_hz) * grid_hz)

        # 写入线性 sweep 参数
        self.synth.write('sweep_type', 0)                     # 线性
        self.synth.write('sweep_freq_low', min(f1,f2) / 1e6)          # 起始 = 第一个点
        self.synth.write('sweep_freq_high', max(f1,f2) / 1e6)         # 终止 = 第二个点
        self.synth.write('sweep_freq_step', abs(f2 - f1) / 1e6)  # 步长 = 两点间距
        self.synth.write('sweep_direction', 0 if f1 > f2 else 1)  # 0=high→low, 1=low→high; 保证第一跳到 f1
        self.synth.write('sweep_time_step', 0.7)            # 触发下一个脉冲所需要的ttl信号长度（实际还需要额外多0.2ms).最小值没测出来，目前0.7ms是可以的，用1ms脉冲触发下一个；TRIG 去抖，不自动多跳
        self.synth.write('sweep_single', False)           # g0=不启动扫描，等 TRIG 触发

        # 功率扫描（可选）
        if power_list_dBm is not None:
            self._validate_sweep_list(power_list_dBm)
            p1, p2 = power_list_dBm[0], power_list_dBm[1]
            # power_low 绑定 sweep_freq_low, power_high 绑定 sweep_freq_high
            # 升序: low=f1, high=f2 → p_low=p1, p_high=p2
            # 降序: low=f2, high=f1 → p_low=p2, p_high=p1
            if f1 < f2:
                self.synth.write('sweep_power_low', p1)
                self.synth.write('sweep_power_high', p2)
            else:
                self.synth.write('sweep_power_low', p2)
                self.synth.write('sweep_power_high', p1)
            self.set_freq_power(f1, p1)
            # print(f"[load_sweep_points] WindFreak 通道 {self.channel} 扫描列表: "
            #       f"[load_sweep_points] [{f1 / 1e6:.6f} MHz/{p1:.1f} dBm, {f2 / 1e6:.6f} MHz/{p2:.1f} dBm], "
            #       f"[load_sweep_points] TTL 触发切换")
        else:
            self.set_freq(f1)
            # print(f"[load_sweep_points] WindFreak 通道 {self.channel} 扫描列表: "
            #       f"[load_sweep_points] [{f1 / 1e6:.6f}, {f2 / 1e6:.6f}] MHz, TTL 触发切换")

    def _validate_sweep_list(self, freq_list_hz):
        """验证扫描列表格式：必须是恰好 2 个点。

        Raises:
            ValueError: 点数不为 2
        """
        if len(freq_list_hz) != 2:
            raise ValueError(
                f"扫描列表必须恰好 2 个点 (当前 {len(freq_list_hz)} 个)。"
                f"WindFreak 线性 sweep 仅支持等距两点。")

    # ---- 就绪检查 (外参考 10MHz + 固定点频) ----
    
    def ensure_ready(self):
        # 1. 确保输出开启（锁定检查前必须）
        self.set_output_state(True)

        # 2. 检查/配置外参考
        ref_mode, ref_freq = self._check_ref()
        if ref_mode != 'external' or abs(ref_freq - 10e6) > 1e2:
            print("[ensure_ready] 切换到外参考 10 MHz...")
            self.synth.reference_mode = 'external'
            self.synth.reference_frequency = 10e6
            time.sleep(0.1)
            if not self._wait_for_lock(timeout_s=5, label="外参考"):
                print("[ensure_ready] 外参考锁定失败，降级到内参考 27 MHz")
                self.synth.reference_mode = 'internal 27mhz'
                self.synth.reference_frequency = 27e6
                time.sleep(0.1)
                if not self._wait_for_lock(timeout_s=5, label="内参考"):
                    raise RuntimeError(f"通道 {self.channel} PLL 无法锁定（内/外参考均失败）")
        else:
            # 已处于外参考，仍需验证锁定状态
            if not self._wait_for_lock(timeout_s=2, label="外参考复查"):
                print("[ensure_ready] 外参考模式下失锁，尝试内参考...")
                self.synth.reference_mode = 'internal 27mhz'
                self.synth.reference_frequency = 27e6
                time.sleep(0.1)
                if not self._wait_for_lock(timeout_s=5, label="内参考"):
                    raise RuntimeError(f"通道 {self.channel} PLL 无法锁定")

        # 3. 设置为固定点频模式
        if self._ch.channel_spacing != 0.1:
            self._ch.channel_spacing = 0.1
            print("设置channel spacing为, 0.1")
        self.set_fixed_point_mode()
        return True

    def _check_channel(self, channel):
        if channel < 0 or channel > 1:
            raise ValueError(f"无效的 WindFreak 通道 {channel}，请使用 0 或 1")