from motor.motor_asyncio import AsyncIOMotorClient
from typing import Optional
import os


class Database:
    """数据库单例类"""
    _client: Optional[AsyncIOMotorClient] = None
    _db = None
    
    @classmethod
    def init_db(cls, mongodb_url: str, database_name: str):
        """初始化数据库连接"""
        cls._client = AsyncIOMotorClient(mongodb_url)
        cls._db = cls._client[database_name]
        print(f"✅ MongoDB connected: {database_name}")
    
    @classmethod
    def get_db(cls):
        """获取数据库实例"""
        if cls._db is None:
            raise Exception("Database not initialized. Call init_db() first.")
        return cls._db
    
    @classmethod
    async def close_db(cls):
        """关闭数据库连接"""
        if cls._client:
            cls._client.close()
            print("✅ MongoDB connection closed")
    
    @classmethod
    def get_collection(cls, collection_name: str):
        """获取集合"""
        return cls.get_db()[collection_name]


# 便捷函数
def get_agents_collection():
    """获取 agents 集合"""
    return Database.get_collection("agents")


def get_executions_collection():
    """获取 executions 集合"""
    return Database.get_collection("executions")


def get_sessions_collection():
    """获取 sessions 集合"""
    return Database.get_collection("sessions")