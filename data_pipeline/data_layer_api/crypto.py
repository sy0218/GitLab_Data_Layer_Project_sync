"""패스워드 암호화 원시 연산 — Fernet 대칭키. 정책 판단은 service.py 담당."""

from cryptography.fernet import Fernet, InvalidToken

from data_layer_api.settings import settings


class PasswordCipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())  # 키 형식 오류면 기동 시점에 실패

    def encrypt(self, plain: str) -> str:
        return self._fernet.encrypt(plain.encode()).decode()

    def decrypt(self, token: str) -> str:
        """암호문 → 평문. 외부(Kafka Connect)로 실제 값을 넘겨야 할 때만 쓴다."""
        return self._fernet.decrypt(token.encode()).decode()

    def is_encrypted(self, value: str) -> bool:
        """이 키로 복호화되는 Fernet 토큰인지. prefix 검사가 아니라 실제 복호화로 판별한다."""
        try:
            self._fernet.decrypt(value.encode())
        except (InvalidToken, ValueError, TypeError):
            return False
        return True


cipher = PasswordCipher(settings.collector_crypto_key)
