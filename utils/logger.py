"""
日志配置模块
提供标准化的日志输出,支持控制台和Logstash输出
"""
import logging
import socket
import json
import os
import sys
from logging.handlers import SocketHandler
from datetime import datetime
from typing import Optional


class LogstashFormatter(logging.Formatter):
    """Logstash格式化器,输出JSON格式日志"""

    def __init__(self, service_name: str):
        super().__init__()
        self.service_name = service_name
        self.hostname = socket.gethostname()
        self.pid = os.getpid()

    def format(self, record):
        # 构建与Spring Boot Logstash格式一致的JSON
        log_data = {
            "@timestamp": datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z',
            "logLevel": record.levelname,
            "serviceName": self.service_name,
            "pid": str(self.pid),
            "thread": record.threadName,
            "class": record.name,
            "rest": record.getMessage(),
            "hostname": self.hostname
        }

        # 添加异常信息
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        # 添加额外的字段
        if hasattr(record, 'extra_fields'):
            log_data.update(record.extra_fields)

        return json.dumps(log_data, ensure_ascii=False)


class ConsoleJsonFormatter(logging.Formatter):
    """控制台JSON格式化器"""

    def __init__(self, service_name: str):
        super().__init__()
        self.service_name = service_name

    def format(self, record):
        log_data = {
            "timestamp": datetime.utcnow().isoformat() + 'Z',
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage()
        }

        # 添加异常信息
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        # 添加额外的字段
        if hasattr(record, 'extra_fields'):
            log_data.update(record.extra_fields)

        return json.dumps(log_data, ensure_ascii=False)


class LogstashHandler(SocketHandler):
    """Logstash处理器"""

    def __init__(self, host: str, port: int):
        super().__init__(host, port)
        self.formatter = None

    def makePickle(self, record):
        """
        重写makePickle方法,发送格式化后的JSON字符串
        而不是pickle序列化的对象
        """
        message = self.format(record)
        # 添加换行符,Logstash需要
        return (message + '\n').encode('utf-8')


def setup_logging(
    service_name: str,
    log_level: str = 'INFO',
    enable_logstash: bool = False,
    logstash_host: Optional[str] = None,
    logstash_port: Optional[int] = None,
    use_json_console: bool = True
):
    """
    设置日志系统

    Args:
        service_name: 服务名称
        log_level: 日志级别(DEBUG, INFO, WARNING, ERROR, CRITICAL)
        enable_logstash: 是否启用Logstash
        logstash_host: Logstash主机地址
        logstash_port: Logstash端口
        use_json_console: 是否使用JSON格式输出到控制台
    """
    # 获取根logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level.upper()))

    # 清除已有的handlers
    root_logger.handlers.clear()

    # 控制台Handler
    console_handler = logging.StreamHandler(sys.stdout)

    if use_json_console:
        # JSON格式控制台输出
        console_formatter = ConsoleJsonFormatter(service_name)
    else:
        # 传统格式控制台输出
        console_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )

    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)

    # Logstash Handler
    if enable_logstash and logstash_host and logstash_port:
        try:
            logstash_handler = LogstashHandler(logstash_host, logstash_port)
            logstash_handler.setFormatter(LogstashFormatter(service_name))
            root_logger.addHandler(logstash_handler)
            logging.info(f"Logstash日志已启用,目标: {logstash_host}:{logstash_port}")
        except Exception as e:
            logging.warning(f"无法连接到Logstash: {e},仅使用控制台日志")

    return root_logger


def get_logger(name: str = None) -> logging.Logger:
    """
    获取logger实例

    Args:
        name: logger名称

    Returns:
        Logger实例
    """
    return logging.getLogger(name or __name__)


def log_with_extra(logger: logging.Logger, level: str, message: str, **extra_fields):
    """
    记录带额外字段的日志

    Args:
        logger: logger实例
        level: 日志级别(debug, info, warning, error, critical)
        message: 日志消息
        **extra_fields: 额外的字段

    Example:
        log_with_extra(logger, 'info', 'User login', user_id=123, ip='192.168.1.1')
    """
    extra = {'extra_fields': extra_fields}
    getattr(logger, level.lower())(message, extra=extra)


# 默认日志记录器(将在main.py中初始化)
logger = get_logger("homework3")
