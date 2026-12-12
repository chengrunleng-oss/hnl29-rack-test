from abc import ABC, abstractmethod

class ParseHandler(ABC):
    @abstractmethod
    def build_frame(self, cmd_type: int, data: bytes,
                    seq=None, src: int = 0, dst: int = 0) -> bytes:
        pass
    
    @abstractmethod
    def parse_frame(self, frame: bytes, expected_cmd=None,
                    expected_seq=None) -> tuple:
        pass

    # @abstractmethod
    # def parse_response(self, frame: bytes, expected_cmd=None,
    #                    expected_seq=None):
    #     pass
