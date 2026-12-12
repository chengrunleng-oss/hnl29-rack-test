import socket
import threading
import time


class UDPController:
    def __init__(self, local_ip='192.168.10.200', local_port=60002,
                 dev_ip='192.168.10.123', dev_port=60001, timeout=1.0,
                 retries=2, retry_delay=0.05, min_command_interval=0.02):
        self.dev_addr = (dev_ip, dev_port)
        self.timeout = timeout
        self.local_addr = (local_ip, local_port)
        self.retries = retries
        self.retry_delay = retry_delay
        self.min_command_interval = min_command_interval
        self.sock = None
        self._lock = threading.Lock()
        self._last_send_time = 0.0

    def _open(self):
        if self.sock is not None:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(self.local_addr)
            sock.settimeout(self.timeout)
        except Exception:
            sock.close()
            raise
        self.sock = sock

    def send_cmd(self, frame: bytes):
        """发送帧并返回应答的原始字节"""
        with self._lock:
            for attempt in range(self.retries + 1):
                elapsed = time.monotonic() - self._last_send_time
                if elapsed < self.min_command_interval:
                    time.sleep(self.min_command_interval - elapsed)

                self._open()
                try:
                    self.sock.sendto(frame, self.dev_addr)
                    self._last_send_time = time.monotonic()
                    while True:
                        resp, sender = self.sock.recvfrom(4096)
                        if sender == self.dev_addr:
                            return resp
                except socket.timeout:
                    self._close_unlocked()
                    if attempt == self.retries:
                        raise TimeoutError(
                            f"UDP接收超时: 设备{self.dev_addr[0]}:"
                            f"{self.dev_addr[1]}，已尝试{attempt + 1}次")
                    print(
                        f"[UDP retry] 设备{self.dev_addr[0]}:{self.dev_addr[1]} "
                        f"第{attempt + 1}次无应答，正在重试")
                    time.sleep(self.retry_delay * (attempt + 1))
                except OSError:
                    self._close_unlocked()
                    raise

    def _close_unlocked(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def close(self):
        """关闭 socket"""
        with self._lock:
            self._close_unlocked()

    def __enter__(self):
        with self._lock:
            self._open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
