import logging
import paramiko
import os
from .base import Collector

logger = logging.getLogger(__name__)

class SftpCollector(Collector):
    def collect(self, config: dict) -> str:
        host = config.get("host")
        port = config.get("port", 22)
        username = config.get("username")
        password = config.get("password")
        remote_path = config.get("remote_path")
        local_path = f"/tmp/sftp_{os.path.basename(remote_path)}"

        logger.info("%s 서버 연결 시도 중...", host)

        transport = paramiko.Transport((host, port))
        transport.connect(username=username, password=password)
        sftp = paramiko.SFTPClient.from_transport(transport)

        logger.info("%s -> %s 다운로드 중...", remote_path, local_path)
        sftp.get(remote_path, local_path)

        sftp.close()
        transport.close()
        return local_path
