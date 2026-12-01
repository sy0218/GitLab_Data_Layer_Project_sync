from cryptography.fernet import Fernet
from airflow.sdk import Variable

def get_fernet_client():
    # Airflow Variable에서 실시간으로 암호화 키 로드.
    # 이 키는 data_layer_api/crypto.py 가 쓰는 .env COLLECTOR_CRYPTO_KEY 와 동일해야 한다
    # (airflow.conf → register_airflow_variables.sh 가 같은 값으로 등록).
    secret_key = Variable.get("collector_crypto_key")
    return Fernet(secret_key.encode())

def try_decrypt(cipher_text: str) -> tuple[str, bool]:
    """복호화 시도 → (사용할 값, 암호화되어 있었는지).

    실패해도 예외를 올리지 않고 원문을 그대로 돌려준다(평문 row 도 수집은 계속).
    False 를 받은 호출부가 job 정보와 함께 경고 로그를 남길 책임을 진다.
    """
    if not cipher_text:
        return cipher_text, False
    try:
        fernet = get_fernet_client()
        return fernet.decrypt(cipher_text.encode()).decode(), True
    except Exception:
        # Fernet 토큰이 아님(=평문) 또는 키 불일치
        return cipher_text, False
