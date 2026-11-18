import pkgutil
import importlib
import os
from processor.base import Processor

class ProcessorFactory:
    # processor_name 클래스 속성으로 등록 — data_layer_api/job_options.py 의 AST 스캔과 같은 규칙
    processors = {}

    @classmethod
    def load(cls):
        # 현재 파일(factory.py)이 위치한 디렉토리 기준 스캔
        current_dir = os.path.dirname(__file__)

        for _, module_name, _ in pkgutil.iter_modules([current_dir]):
            if module_name in ("base", "factory"):
                continue

            module = importlib.import_module(f"processor.{module_name}")

            for obj in module.__dict__.values():
                if isinstance(obj, type) and issubclass(obj, Processor) and obj != Processor:
                    if obj.processor_name:
                        cls.processors[obj.processor_name] = obj()

    @classmethod
    def get(cls, name: str):
        if not cls.processors:
            cls.load()
        if name not in cls.processors:
            raise ValueError(f"등록되지 않은 프로세서입니다: {name}")
        return cls.processors[name]
