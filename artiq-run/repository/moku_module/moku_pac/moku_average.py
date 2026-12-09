"""单文件 AVG v3 采集驱动；Python 3.10+，只使用标准库。

唯一入口 acquire()。不依赖 moku、Moku CLI、WebUI 或原项目文件。
前提：设备已部署 Moku:Pro 四槽平台、Slot 1 AVG v3，且已具备
Slot 2 Oscilloscope 仪器文件。本文件不负责首次上传/重新部署 bitstream。

接线：Input 1=测量电压；Ext. Trigger=trigger1；Input 2=trigger2。
每个 trigger1 保存一个窗口平均值；trigger2 冻结整批后才读取。
输出：output_dir 下按编号平铺生成 moku_0001.csv（UTF-8 BOM + CRLF，可直接用
Excel 打开），列为 trigger_index、mean_q16_16、mean_adc_code、mean_voltage_V。
已存在的文件永不被覆盖：每次保存都用下一个编号，旧编号原样保留。

外部设备提供触发：
    result = acquire("192.168.1.100", 100000, 10, r"D:\\data\\moku")

ARTIQ 普通主机端 run() 中调用（不能把 acquire 编译进 @kernel）：
    result = acquire(ip, 100000, 10, output_dir,
                     run_sequence=self.experiment_kernel)
run_sequence 无参数，在 FPGA 配置回读成功后同步执行；其 kernel 发出
trigger1/trigger2，然后返回。未传回调时直接等待外部触发。

默认每次调用会丢弃旧 RAM，开始新实验。失败后用相同参数、相同输出目录
及 resume=True 接收原批次，恢复时不传 run_sequence，避免重复实验。
超时/中断/读取或保存失败不会发送 CLEAR_ACK；初始化时主动清掉的旧数据
无法恢复。若文件已保存但 CLEAR_ACK 回复丢失，异常会给出文件位置。
实际使用时请让本驱动独占设备，关闭其他程序的设备连接。若设备上仍登记着
上次异常退出（进程被强杀等）留下的 API 连接，claim 会失败并给出提示；确认
无人使用时可传 force_connect=True 强制接管，或重启设备清除该登记。
"""
from __future__ import annotations

import csv
import hashlib
import http.client
import io
import json
import math
import os
from pathlib import Path
import secrets
import statistics
import struct
import time
from urllib.parse import urlsplit
import warnings
import zlib

__all__ = ["acquire"]

_CLOCK = 312_500_000
_MAGIC = 0x41564703
_MASK = 0xFFFFFFFF
_BLOCK = 1024
_RANGES = {"400mVpp": ("0dB", 1 / 29925),
           "4Vpp": ("20dB", 10 / 29925),
           "40Vpp": ("40dB", 100 / 29925)}


def acquire(ip, sample_rate, duration_ms, output_dir, *,
            run_sequence=None, voltage_range="4Vpp", timeout=None, resume=False,
            force_connect=False, verbose=False):
    """初始化 -> 可选实验回调 -> 等待 trigger2 -> 读取保存 -> 清 RAM。

    sample_rate: Sa/s；duration_ms: 每个 trigger1 的窗口长度，0 < T <= 1000。
    output_dir: 保存目录。CSV 平铺保存于此，命名 moku_0001.csv、moku_0002.csv …，
                只新建下一个编号，已存在的文件永不被覆盖。
    run_sequence: 无参数函数；配置完成后调用，适合 ARTIQ kernel 方法。
    timeout: 等待 trigger2 的秒数；None 无限等待。从回调返回后开始计时，
             不包含初始化、回调运行和读盘耗时。单次 HTTP 请求另有超时。
    resume: True 只恢复原参数/原 RAM；不允许同时指定实验回调。
    force_connect: 默认 False：设备上只要还登记着别的 API 连接就直接失败。
                   确认设备无人使用时传 True，强制接管并断开原连接；不会
                   重新部署 bitstream（force_deploy 始终为 False）。
    verbose: True 时在等待触发期间向 stdout 打印窗口数/批次/冻结/漏触发，
             状态变化时立即打印，其余每 5 秒一行；默认 False 不打印。
    返回 dict：records、csv_file、csv_sha256、sha256、directory、config、
               batch_id、missed_triggers、ram_cleared 等。
    返回成功前已确认 CLEAR_ACK。此接口完成一批后返回，不自行循环。
    """
    rate, seconds = float(sample_rate), float(duration_ms) / 1000
    if not math.isfinite(rate) or not 1 <= rate <= _CLOCK:
        raise ValueError("sample_rate 必须在 1 到 312500000 Sa/s 之间")
    if not math.isfinite(seconds) or not 0 < seconds <= 1:
        raise ValueError("duration_ms 必须大于 0 且不超过 1000")
    period = round(_CLOCK / rate)
    samples = round(seconds * _CLOCK / period)
    if not 1 <= samples <= _CLOCK or samples * period > _CLOCK:
        raise ValueError("窗口至少包含 1 个采样点，实际时长不能超过 1 秒")
    actual_rate, actual_time = _CLOCK / period, samples * period / _CLOCK
    if not (math.isclose(rate, actual_rate, rel_tol=1e-12) and
            math.isclose(seconds, actual_time, rel_tol=1e-12)):
        raise ValueError(f"参数不能精确实现；最近值为 {actual_rate:.12g} Sa/s、"
                         f"{actual_time * 1000:.12g} ms，请使用实际值")
    if voltage_range not in _RANGES:
        raise ValueError("voltage_range 请选择 400mVpp、4Vpp 或 40Vpp")
    if timeout is not None and (not math.isfinite(float(timeout)) or float(timeout) <= 0):
        raise ValueError("timeout 必须为正数或 None")
    if run_sequence is not None and not callable(run_sequence):
        raise TypeError("run_sequence 必须是无参数可调用对象")
    if resume and run_sequence is not None:
        raise ValueError("恢复原批次时请勿再次传入 run_sequence")
    if not isinstance(force_connect, bool):
        raise TypeError("force_connect 必须为 True 或 False")
    if not isinstance(verbose, bool):
        raise TypeError("verbose 必须为 True 或 False")
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    device = _Device(ip, force_connect)
    try:
        device.connect()
        if resume:
            config = device.info()
            if not device.status()[1] & 8:
                raise RuntimeError("FPGA 尚未启用，不能恢复")
            if (config["period_ticks"], config["window_samples"]) != (period, samples):
                raise RuntimeError("恢复参数与 FPGA 不一致；原 RAM 未清空")
            device.check_inputs(voltage_range)
        else:
            device.reset()
            device.setup_inputs(voltage_range)
            device.setup_scope()
            tag = secrets.randbelow(0x7FFFFFFE) + 1
            device.command(1, {2: period, 3: samples, 4: (599 << 16) | 239, 5: tag})
            config = device.info()
            if (config["period_ticks"], config["window_samples"], config["session_tag"],
                    config["threshold_codes"]) != (period, samples, tag, (599 << 16) | 239):
                raise RuntimeError("配置回读不一致，实验回调未执行")
        initial = device.status()
        if not initial[1] & 8:
            raise RuntimeError("FPGA 未确认启用，实验回调未执行")
        batch = initial[4]
        if run_sequence is not None:
            run_sequence()
        deadline = None if timeout is None else time.monotonic() + float(timeout)
        seen, printed = None, 0.0
        while True:
            status = device.status()
            if verbose:
                now = time.monotonic()
                snapshot = (status[3], status[4], status[1] & 0b11001100, status[7])
                if snapshot != seen or now - printed >= 5:
                    # count only grows on trigger1; frozen only appears on trigger2.
                    print(f"[moku] 已存窗口={status[3]} 批次={status[4]} "
                          f"frozen={bool(status[1] & 4)} 漏触发={status[7]}"
                          + ("" if status[3] else "  <- 还在等 trigger1")
                          + ("" if status[1] & 4 else "  (还在等 trigger2)"), flush=True)
                    seen, printed = snapshot, now
            if status[4] != batch or not status[1] & 8:
                raise RuntimeError("等待期间批次或启用状态改变；未执行清 RAM")
            if (status[1] >> 8) & 255:
                raise RuntimeError(f"FPGA 错误码 {(status[1] >> 8) & 255}")
            if status[1] & 4:
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("等待 trigger2 超时；RAM 保留，可用 resume=True 恢复")
            time.sleep(0.05)
        started = time.monotonic()
        metadata, values = device.read_batch(config, status)
        metadata.update(source="moku_pro", serial=device.serial, firmware=device.firmware,
                        input_range=voltage_range, scale_mode="nominal",
                        volts_per_code=_RANGES[voltage_range][1])
        csv_path, manifest = _save(root, metadata, values)
        try:
            current = device.status()
            device.check_frozen(current, len(values), batch)
            device.command(3, {5: config["session_tag"], 6: batch, 7: len(values)})
            after = device.status()
            # A new trigger can already have produced data after CLEAR_ACK.
            if after[4] != (batch + 1) & _MASK or not after[1] & 8:
                raise RuntimeError("CLEAR_ACK 后批次回读不一致")
        except Exception as exc:
            raise RuntimeError(f"数据已保存于 {csv_path}；清 RAM 未确认成功。"
                               "请保留文件并检查设备，勿盲目开始新实验。") from exc
        return {**manifest, "directory": str(root), "csv_file": str(csv_path),
                "ram_cleared": True, "read_save_clear_seconds": time.monotonic() - started}
    finally:
        device.close()


class _HTTP:
    """Keep one direct HTTP connection. Never retry an uncertain request；唯一
    例外是 _Device.close 里对 relinquish_ownership 的幂等重试。"""
    def __init__(self, address):
        address = str(address).strip()
        if not address or any(c.isspace() for c in address):
            raise ValueError("请输入设备 IP 或主机名")
        if "://" not in address:
            if address.count(":") > 1 and not address.startswith("["):
                address = "[" + address + "]"
            address = "http://" + address
        parsed = urlsplit(address)
        if (parsed.scheme != "http" or not parsed.hostname or parsed.username is not None or
                parsed.password is not None or parsed.path not in ("", "/") or
                parsed.query or parsed.fragment):
            raise ValueError("地址只应包含 http://、主机/IP 和可选端口")
        # Keep raw IPv6 scope IDs, e.g. fe80::1234%37; do not URL-decode %37.
        self.connection = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=30)
        self.key = None

    def request(self, method, path, params=None):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.key:
            headers["Moku-Client-Key"] = self.key
        payload = None if method == "GET" else json.dumps(params or {}, allow_nan=False).encode()
        try:
            self.connection.timeout = 45 if path.endswith("/get_data") else 30
            if self.connection.sock:
                self.connection.sock.settimeout(self.connection.timeout)
            self.connection.request(method, "/api/" + path, body=payload, headers=headers)
            response = self.connection.getresponse()
            key = response.getheader("Moku-Client-Key")
            if key:
                self.key = key
            raw = response.read()
        except (OSError, http.client.HTTPException) as exc:
            self.connection.close()
            raise ConnectionError(f"Moku 请求 {path} 失败；响应可能丢失，未自动重发") from exc
        except BaseException:
            # 例如 Ctrl+C 正好落在请求已发出、正在取响应的时候。必须关掉这条
            # keep-alive 连接：否则连接状态机停在 Request-sent，close() 里的
            # relinquish_ownership 会直接抛 CannotSendRequest 而根本没发出去，
            # 被 close() 吞掉后会话就留在设备上，下次 claim 报
            # API Connection already exists。
            self.connection.close()
            raise
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Moku 请求 {path} 返回非 JSON，HTTP {response.status}") from exc
        if response.status != 200 or not isinstance(body, dict) or body.get("success") is not True:
            code = body.get("code") if isinstance(body, dict) else "INVALID_REPLY"
            detail = body.get("messages") if isinstance(body, dict) else ""
            raise RuntimeError(f"Moku {path}: HTTP {response.status}, {code}, {detail}")
        return body.get("data")

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, params=None):
        return self.request("POST", path, params)


class _Device:
    def __init__(self, address, force_connect=False):
        self.http = _HTTP(address)
        self.force_connect = force_connect
        self.owned = False
        self.scope_ready = False

    def connect(self):
        try:
            self.http.post("moku/claim_ownership", {"force_connect": self.force_connect,
                                                    "force_deploy": False,
                                                    "ignore_busy": False, "persist_state": True})
        except RuntimeError as exc:
            if "API Connection already exists" not in str(exc):
                raise
            raise RuntimeError(
                f"{exc}\n设备上仍登记着一个别的 API 连接（常见于上次进程被强杀、"
                "Moku 应用/WebUI 或其它脚本占着设备）。请先关闭其它客户端；"
                "确认无人使用后可用 force_connect=True 强制接管，"
                "或重启设备清除该登记。") from exc
        self.owned = True
        if not self.http.key:
            raise RuntimeError("设备未返回 Moku-Client-Key")
        self.serial = self.http.get("moku/serial_number")
        self.firmware = self.http.get("moku/mokuos_version")
        self.http.get("moku/platform/4")
        slots = self.http.get("mim/get_instruments")
        if not isinstance(slots, list) or len(slots) != 4 or slots[0] != "CustomInstrument":
            raise RuntimeError("请先部署四槽平台和 Slot 1 AVG v3；本脚本不上传 bitstream")
        if slots[1] not in ("", "Oscilloscope"):
            raise RuntimeError("Slot 2 被其他仪器占用；未替换仪器")
        self.http.get("slot1/custominstrument")
        self.status()
        # Device must already have this instrument file; no CLI/cache/upload.
        self.http.get("slot2/oscilloscope")

    def close(self):
        try:
            if self.owned:
                for attempt in (1, 2):
                    try:
                        self.http.post("moku/relinquish_ownership")
                        break
                    except Exception as exc:
                        # 释放所有权是幂等的：重试不会产生第二次副作用，但漏掉的
                        # 代价是设备一直被占（之后每次 claim 都报 API Connection
                        # already exists）。这是全文件唯一的重试点：换一条全新连接
                        # 再发一次，绕开被打断或已僵死的旧连接。
                        self.http.connection.close()
                        if attempt == 2:
                            warnings.warn(f"释放 Moku 控制权失败：{exc}；设备可能仍登记着"
                                          "本次会话，下次可传 force_connect=True 接管，"
                                          "或重启设备清除该登记。", RuntimeWarning)
        finally:
            self.http.connection.close()

    def status(self):
        reply = self._status_page()
        if reply[0] != _MAGIC:
            # Slot 1 刚被接管/重新激活时，S0 可能短暂读到别的内容（实测在
            # force_connect 踢掉一个残留会话之后出现过一次）。这里只做只读重试，
            # 不重发任何写命令；确认插槽里真的不是 AVG v3 才报错。
            for _ in range(8):
                time.sleep(0.25)
                reply = self._status_page()
                if reply[0] == _MAGIC:
                    break
            else:
                raise RuntimeError(f"需要 AVG v3 (0x41564703)，当前为 0x{reply[0]:08x}")
        return reply

    def _status_page(self):
        reply = self.http.get("slot1/custominstrument/get_status")
        if isinstance(reply, dict):
            reply = reply.get("status", reply.get("statuses", reply))
        if isinstance(reply, dict):
            for keys in ([str(i) for i in range(16)], [f"Status{i}" for i in range(16)],
                         [f"status{i}" for i in range(16)]):
                if all(k in reply for k in keys):
                    reply = [reply[k] for k in keys]
                    break
        if isinstance(reply, list) and len(reply) == 16:
            if all(isinstance(x, dict) and "id" in x and "value" in x for x in reply):
                indexed = {int(x["id"]): x["value"] for x in reply}
                if set(indexed) != set(range(16)):
                    raise RuntimeError("状态寄存器编号不完整")
                reply = [indexed[i] for i in range(16)]
            if all(isinstance(x, int) and not isinstance(x, bool) for x in reply):
                return [x & _MASK for x in reply]
        raise RuntimeError("无法解析 FPGA 状态寄存器")

    def submit(self, opcode, fields, previous_token):
        token = secrets.randbelow(0x7FFFFFFE) + 1
        while token == previous_token:
            token = secrets.randbelow(0x7FFFFFFE) + 1
        fields = {**fields, 1: opcode}
        self.http.post("slot1/custominstrument/set_controls", {
            "controls": [{"idx": k, "value": int(v) & _MASK} for k, v in fields.items()],
            "strict": True})
        # C0 commits the command, always in a separate final request.
        self.http.post("slot1/custominstrument/set_control", {"idx": 0, "value": token, "strict": True})
        return token

    def command(self, opcode, fields=None):
        before = self.status()
        if before[1] & 64:
            raise RuntimeError("FPGA 正在处理读取命令；未提交新命令")
        token = self.submit(opcode, fields or {}, before[2])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = self.status()
            if status[2] == token:
                if (status[1] >> 8) & 255:
                    raise RuntimeError(f"FPGA 拒绝命令 {opcode}，错误 {(status[1] >> 8) & 255}")
                stable = self.status()
                if stable[2] != token or stable[1] & 0xFF40:
                    raise RuntimeError("FPGA 命令确认状态发生变化")
                return stable
            time.sleep(0.002)
        raise TimeoutError(f"FPGA 命令 {opcode} 确认超时；未重发")

    def info(self):
        s = self.command(4)
        d, m, clock, capacity, thresholds, tag, fractional_bits, version = s[8:16]
        if (s[5:7] != [_MASK, 8] or clock != _CLOCK or capacity != 65536 or
                fractional_bits != 16 or version != 3 or not 1 <= d <= _CLOCK or
                not 1 <= m <= _CLOCK):
            raise RuntimeError("AVG v3 配置格式或时钟/容量不匹配")
        return {"period_ticks": d, "window_samples": m, "clock_hz": clock,
                "capacity": capacity, "threshold_codes": thresholds, "session_tag": tag,
                "fractional_bits": fractional_bits, "protocol_version": version,
                "sample_rate": clock / d, "duration_ms": d * m / clock * 1000}

    def reset(self):
        before = self.status()
        after = self.command(8)
        if (after[1] & 0x100FF or after[3] or after[7] or after[5:7] != [0, 0] or
                after[4] != (before[4] + 1) & _MASK):
            raise RuntimeError("RESET_DISARM 回读不一致；未启用采集")

    def connections(self):
        result = self.http.get("mim/get_connections")
        if isinstance(result, dict):
            result = result.get("connections")
        if not isinstance(result, list) or not all(isinstance(x, dict) for x in result):
            raise RuntimeError("内部路由回复无效")
        return result

    def setup_inputs(self, voltage_range):
        # 设备上每次 MIM 路由/前端写入要约 1.1 s，而读回只要几毫秒：先读，只写
        # 不一致的部分；最后仍由 check_inputs 完整校验结果。
        inputs = [{"source": "Input1", "destination": "Slot1InA"},
                  {"source": "Input2", "destination": "Slot1InB"}]
        current = self.connections()
        keep = [x for x in current if x.get("destination") not in ("Slot1InA", "Slot1InB")]
        present = {(x.get("source"), x.get("destination")) for x in current
                   if x.get("destination") in ("Slot1InA", "Slot1InB")}
        if present != {("Input1", "Slot1InA"), ("Input2", "Slot1InB")}:
            self.http.post("mim/set_connections", {"connections": keep + inputs})
        for channel, attenuation in ((1, _RANGES[voltage_range][0]), (2, "40dB")):
            expected = {"impedance": "1MOhm", "coupling": "DC", "attenuation": attenuation}
            actual = self.http.post("mim/get_frontend", {"channel": channel})
            if not isinstance(actual, dict) or any(actual.get(k) != v for k, v in expected.items()):
                self.http.post("mim/set_frontend", {"channel": channel, **expected, "strict": True})
        self.check_inputs(voltage_range)

    def check_inputs(self, voltage_range):
        for channel, attenuation in ((1, _RANGES[voltage_range][0]), (2, "40dB")):
            actual = self.http.post("mim/get_frontend", {"channel": channel})
            expected = {"impedance": "1MOhm", "coupling": "DC", "attenuation": attenuation}
            if not isinstance(actual, dict) or any(actual.get(k) != v for k, v in expected.items()):
                raise RuntimeError(f"Input {channel} 前端不匹配；恢复时请使用原量程")
        pairs = {(x.get("source"), x.get("destination")) for x in self.connections()}
        if not {("Input1", "Slot1InA"), ("Input2", "Slot1InB")} <= pairs:
            raise RuntimeError("输入路由不匹配")

    def setup_scope(self):
        # 同上：路由已经是想要的就不重写（每写一次约 1.1 s）。
        wanted = {f"Slot2In{c}": f"Slot1Out{c}" for c in "ABCD"}
        current = self.connections()
        mapping = {x.get("destination"): x.get("source") for x in current}
        if any(mapping.get(destination) != source for destination, source in wanted.items()):
            keep = [x for x in current if x.get("destination") not in wanted]
            self.http.post("mim/set_connections", {"connections": keep + [
                {"source": source, "destination": destination} for destination, source in wanted.items()]})
        self.http.post("slot2/oscilloscope/set_acquisition_mode", {"mode": "Normal", "strict": True})
        self.http.post("slot2/oscilloscope/set_interpolation", {"interpolation": "Linear", "strict": True})
        sources = self.http.get("slot2/oscilloscope/get_sources")
        if (not isinstance(sources, list) or len(sources) != 4 or
                not all(isinstance(x, dict) and x.get("enabled") is True for x in sources) or
                {x.get("channel"): x.get("source") for x in sources} !=
                {i: f"GenericInput{'ABCD'[i-1]}" for i in range(1, 5)}):
            raise RuntimeError("Slot 2 必须启用四个槽位输入")
        self.http.post("slot2/oscilloscope/set_trigger", {
            "type": "Edge", "source": "ChannelD", "level": 0, "edge": "Rising",
            "mode": "Normal", "hysteresis": .01, "auto_sensitivity": False, "strict": True})
        self.timebase()
        self.scope_ready = True

    def timebase(self):
        self.http.post("slot2/oscilloscope/set_timebase", {
            "t1": -10 * 1024 / _CLOCK,
            "t2": ((_BLOCK + 11) * (2 * 1024 + 8) + 20 * 1024) / _CLOCK,
            "max_length": 16384, "strict": True})

    @staticmethod
    def check_frozen(status, count, batch):
        if not status[1] & 4 or status[3:5] != [count, batch] or status[1] & 64:
            raise RuntimeError("冻结批次或记录数改变；未清 RAM")

    def read_batch(self, config, status):
        count, batch = status[3:5]
        self.check_frozen(status, count, batch)
        if count > 65536 or self.info() != config:
            raise RuntimeError("采集配置/记录数改变；未清 RAM")
        if count and not self.scope_ready:
            self.setup_scope()
        values, refreshed, token = [], False, self.status()[2]
        for first in range(0, count, _BLOCK):
            length = min(_BLOCK, count - first)
            token = self.submit(5, {6: first, 7: length}, token)
            for attempt in range(3):
                frame = self.http.post("slot2/oscilloscope/get_data", {
                    "wait_reacquire": True, "wait_complete": True, "measurements": False, "timeout": 15})
                try:
                    block = _decode_frame(frame, nonce=token, tag=config["session_tag"],
                                          batch=batch, total=count, first=first, count=length)
                    break
                except _FrameError as exc:
                    if attempt == 2:
                        raise RuntimeError(f"连续三帧校验失败：{exc}；RAM 保留") from exc
                    if isinstance(exc, _SamplingError) and not refreshed:
                        self.timebase()
                        refreshed = True
                    # Re-read the same nonce; never issue a second REPLAY here.
            values.extend(block)
        final = self.status()
        self.check_frozen(final, count, batch)
        if (final[1] >> 8) & 255 or (count and final[2] != token):
            raise RuntimeError("最终回放命令确认失败；未清 RAM")
        return {"config": config, "batch_id": batch, "records": count,
                "missed_triggers": final[7], "transport": "scope_byte_frames_v3_crc32"}, values


class _FrameError(RuntimeError):
    pass


class _SamplingError(_FrameError):
    pass


def _runs(values):
    first = 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[first]:
            yield first, i, values[first]
            first = i


def _decode_symbols(symbols):
    if len(symbols) < 24 or len(symbols) % 2:
        raise _FrameError("回放帧不完整")
    coefficients = []
    for channel, zeros, tops in ((0, (1, 2), (0, 3)), (1, (0, 3), (1, 2))):
        zero = statistics.mean(symbols[i][channel] for i in zeros)
        top = statistics.mean(symbols[i][channel] for i in tops)
        step = (top - zero) / 255
        if not math.isfinite(step) or step <= 0:
            raise _FrameError("回放校准电平无效")
        for indices, value in ((zeros, zero), (tops, top)):
            if any(abs(symbols[i][channel] - value) > .2 * step for i in indices):
                raise _FrameError("回放电平不稳定")
        coefficients.append((zero, step))
    payload = bytearray()
    for symbol in symbols:
        for sample, (zero, step) in zip(symbol, coefficients):
            raw = (sample - zero) / step
            code = round(raw)
            if not 0 <= code <= 255 or abs(raw - code) > .2:
                raise _FrameError("回放字节电平无法可靠判定")
            payload.append(code)
    words = struct.unpack(f"<{len(payload)//4}I", payload)
    if words[:3] != (0xFF0000FF, 0x00FFFF00, 0x33475641):
        raise _FrameError("不是 AVG v3 回放帧")
    nonce, tag, batch, total, first, count, missed = words[3:10]
    if not 1 <= count <= _BLOCK or first + count > total or total > 65536:
        raise _FrameError("回放帧地址或长度无效")
    if len(words) != count + 11:
        raise _FrameError("回放帧被截断或重复")
    if zlib.crc32(payload[:-4]) != words[-1]:
        raise _FrameError("回放 CRC 校验失败")
    return {"nonce": nonce, "session_tag": tag, "batch_id": batch, "total": total,
            "first": first, "records": count}, list(struct.unpack(f"<{count}i", payload[40:-4]))


def _decode_frame(frame, *, nonce, tag, batch, total, first, count):
    try:
        channels = [frame[f"ch{i}"] for i in range(1, 5)]
        n = len(frame["time"])
        if n < 96 or any(len(ch) != n for ch in channels):
            raise _FrameError("示波器帧长度不足或四通道未启用")
        if any(v is None or not math.isfinite(v) for ch in channels for v in ch):
            raise _FrameError("示波器返回无效采样值")
    except (KeyError, TypeError) as exc:
        raise _FrameError("需要 ch1–ch4 和 time 数据") from exc
    clock, gate = channels[2:4]
    cmin, cmax, dmin, dmax = min(clock), max(clock), min(gate), max(gate)
    if cmax <= cmin or dmax <= dmin:
        raise _FrameError("未捕获完整回放时钟/门控")
    cmid, dmid = (cmax + cmin) / 2, (dmax + dmin) / 2
    errors = []
    for lo, hi, valid in _runs([v > dmid for v in gate]):
        if not valid or lo == 0 or hi == n:
            continue
        symbols = []
        try:
            for j, (start, end, high) in enumerate(_runs([v > cmid for v in clock[lo:hi]])):
                if high != (j % 2 == 0) or end - start < 3:
                    raise _SamplingError("回放时钟丢失或符号采样点不足")
                margin = max(1, (end - start) // 3)
                a, b = lo + start + margin, lo + end - margin
                if b <= a:
                    raise _FrameError("符号中间无稳定采样点")
                symbols.append(tuple(statistics.median(ch[a:b]) for ch in channels[:2]))
            meta, values = _decode_symbols(symbols)
            expected = {"nonce": nonce, "session_tag": tag, "batch_id": batch,
                        "total": total, "first": first, "records": count}
            if meta != expected:
                raise _FrameError("收到旧批次或旧地址帧")
            return values
        except _FrameError as exc:
            errors.append(exc)
    if errors:
        raise errors[-1]
    raise _FrameError("未找到完整回放帧")


def _write_verified(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise FileExistsError(f"同名文件内容不同，未覆盖：{path}")
    else:
        temp = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
        try:
            with temp.open("xb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            if temp.read_bytes() != data:
                raise OSError("文件写入校验失败；未清 RAM")
            os.link(temp, path)  # Atomic publish without overwriting a file.
        finally:
            temp.unlink(missing_ok=True)
    if path.read_bytes() != data:
        raise OSError("文件读回校验失败；未清 RAM")


def _csv_bytes(metadata, values):
    """同一批数据的 CSV 视图：序号、原始 Q16.16、ADC 码、标称电压。"""
    scale = float(metadata.get("volts_per_code") or 1.0)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["trigger_index", "mean_q16_16", "mean_adc_code", "mean_voltage_V"])
    for index, value in enumerate(values, 1):
        code = value / 65536
        writer.writerow([index, value, code, code * scale])
    return buffer.getvalue().encode("utf-8-sig")


def _numbered_csv(root):
    """下一个编号的 CSV 路径：moku_0001.csv、moku_0002.csv …，只新建不覆盖。"""
    number = 0
    for existing in root.iterdir():
        stamp = existing.stem
        if (existing.is_file() and existing.suffix.lower() == ".csv"
                and stamp.startswith("moku_") and stamp[5:].isdigit()):
            number = max(number, int(stamp[5:]))
    return root / f"moku_{number + 1:04d}.csv"


def _save(root, metadata, values):
    if len(values) != metadata["records"]:
        raise RuntimeError("结果数量不匹配；未清 RAM")
    path = _numbered_csv(root)
    data = _csv_bytes(metadata, values)
    digest = hashlib.sha256(data).hexdigest()
    manifest = {**metadata, "storage_mode": "csv_v1",
                "format": "CSV (UTF-8 BOM + CRLF); mean ADC code = mean_q16_16 / 65536",
                "csv": {"file": path.name,
                        "columns": ["trigger_index", "mean_q16_16", "mean_adc_code",
                                    "mean_voltage_V"],
                        "formula": "mean_voltage_V = mean_adc_code * volts_per_code"},
                "csv_sha256": digest, "sha256": {path.name: digest}}
    _write_verified(path, data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise OSError("CSV 保存后哈希不匹配；未清 RAM")
    return path, manifest
