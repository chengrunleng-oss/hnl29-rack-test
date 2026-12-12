from abc import ABC, abstractmethod

class transport(ABC):

    @abstractmethod
    def send_cmd(self, frame: bytes) -> bytes:
        pass
