from __future__ import annotations

import json
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status

from .settings import IAM_STUB_JSON, REQUIRED_SCOPE

# S2-IAM 对接点：真实部署把 resolve_token 换成向 S2-IAM 校验 access token 的调用，
# 返回同样的 AuthContext 即可，本模块以下的接口层代码不需要改动。


@dataclass(frozen=True)
class AuthContext:
    subject: str
    display_name: str
    org_ids: tuple[str, ...]
    scopes: tuple[str, ...]

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes

    def can_access_org(self, org_id: str) -> bool:
        return org_id in self.org_ids


def _load_tokens() -> dict[str, AuthContext]:
    payload = json.loads(IAM_STUB_JSON)
    tokens: dict[str, AuthContext] = {}
    for token, info in payload.items():
        tokens[token] = AuthContext(
            subject=str(info["subject"]),
            display_name=str(info.get("display_name", info["subject"])),
            org_ids=tuple(str(x) for x in info.get("org_ids", [])),
            scopes=tuple(str(x) for x in info.get("scopes", [])),
        )
    return tokens


TOKENS = _load_tokens()


def resolve_token(token: str) -> AuthContext | None:
    return TOKENS.get(token)


def _unauthorized(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": code, "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def current_actor(authorization: str | None = Header(default=None)) -> AuthContext:
    if not authorization:
        raise _unauthorized("missing_token", "缺少 Authorization: Bearer 令牌")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized("bad_scheme", "鉴权头必须是 Bearer 方案")
    context = resolve_token(token.strip())
    if context is None:
        raise _unauthorized("invalid_token", "令牌无效或已过期")
    return context


async def require_scope(
    actor: AuthContext = Depends(current_actor),
) -> AuthContext:
    if not actor.has_scope(REQUIRED_SCOPE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "missing_scope",
                "message": f"缺少权限 {REQUIRED_SCOPE}",
                "required_scope": REQUIRED_SCOPE,
            },
        )
    return actor


__all__ = ["AuthContext", "current_actor", "require_scope", "resolve_token"]
