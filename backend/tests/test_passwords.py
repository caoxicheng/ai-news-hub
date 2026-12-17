import asyncio

from app.core.passwords import hash_password, verify_password
from app.models import User


def test_salted_hashes_fit_database_column():
    async def check():
        password = "  夏夜的海风和星空 2026  "
        first, second = await asyncio.gather(
            hash_password(password), hash_password(password)
        )
        assert first.split("$")[4] != second.split("$")[4]
        for encoded in (first, second):
            assert encoded.startswith("$argon2id$")
            assert password not in encoded
            assert len(encoded) <= User.__table__.c.password_hash.type.length
            assert await verify_password(password, encoded)
        assert not await verify_password(password.strip(), first)
        assert not await verify_password("错误密码", first)

    asyncio.run(check())


def test_existing_password_not_subject_to_new_length_rules():
    async def check():
        encoded = await hash_password("旧密码")
        assert await verify_password("旧密码", encoded)

    asyncio.run(check())


def test_invalid_hash_never_authenticates():
    async def check():
        for invalid in ("", "plain-text", "$argon2id$invalid"):
            assert not await verify_password("plain-text", invalid)

    asyncio.run(check())
