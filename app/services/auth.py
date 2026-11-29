import os
from dataclasses import dataclass
from secrets import compare_digest
from typing import Annotated, Protocol

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials


@dataclass(frozen=True)
class Identity:
    username: str
    roles: frozenset[str]


class IdentityProvider(Protocol):
    def authenticate(self, username: str, password: str) -> Identity | None: ...

    def resolve(self, username: str) -> Identity | None: ...


class LocalIdentityProvider:
    def resolve(self, username: str) -> Identity | None:
        expected_user = os.getenv("AGENTORC_USERNAME", "admin")
        if os.getenv("AGENTORC_PASSWORD") and compare_digest(username.encode(), expected_user.encode()):
            return Identity(expected_user, frozenset({"chat", "admin"}))
        return None

    def authenticate(self, username: str, password: str) -> Identity | None:
        expected_password = os.getenv("AGENTORC_PASSWORD", "")
        if compare_digest(password.encode(), expected_password.encode()):
            return self.resolve(username)
        return None


identity_provider: IdentityProvider = LocalIdentityProvider()
basic = HTTPBasic()


def chat_identity(credentials: Annotated[HTTPBasicCredentials, Depends(basic)]) -> Identity:
    identity = identity_provider.authenticate(credentials.username, credentials.password)
    if identity is None:
        raise HTTPException(401, "Invalid local credentials", {"WWW-Authenticate": "Basic"})
    if "chat" not in identity.roles:
        raise HTTPException(403, "Chat access required")
    return identity


def admin_identity(identity: Annotated[Identity, Depends(chat_identity)]) -> Identity:
    if "admin" not in identity.roles:
        raise HTTPException(403, "Administrator access required")
    return identity
