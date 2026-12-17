"""密码哈希与验证。新密码强度由注册、改密入口校验。"""

from anyio import CapacityLimiter, to_thread
from pwdlib.exceptions import HashVerificationError
from pwdlib.hashers.argon2 import Argon2Hasher

# 每次计算使用 64 MiB，每个应用进程最多同时执行两次。
_hasher = Argon2Hasher(memory_cost=65536, time_cost=3, parallelism=1)
_limiter = CapacityLimiter(2)


async def hash_password(password: str) -> str:
    """为每个密码生成随机盐，返回可直接保存到 password_hash 的完整编码。"""
    return await to_thread.run_sync(_hasher.hash, password, limiter=_limiter)


async def verify_password(password: str, password_hash: str) -> bool:
    """按原样验证登录密码，保留空格，不重新应用新密码强度规则。"""
    if not password_hash.startswith("$argon2id$"):
        return False
    try:
        return await to_thread.run_sync(
            _hasher.verify, password, password_hash, limiter=_limiter
        )
    except HashVerificationError:
        return False
