"""用户认证与签名会话令牌（仅依赖 Python 标准库，零外部加密包依赖）。

- 密码哈希：``hashlib.scrypt`` + 随机 16 字节盐 + ``hmac.compare_digest`` 恒定时间比对。
- 会话令牌：HMAC-SHA256 签名 JSON Payload（含 ``uid`` / ``wid`` / ``role`` / ``exp``）。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Any

from sqlalchemy import select

from app.core.meta_db import AuditLog, MetaDatabase, User, Workspace

logger = logging.getLogger(__name__)
_WARNED_FALLBACK_SECRET = False

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_DKLEN = 64
_DEFAULT_TOKEN_TTL_SECONDS = 7 * 24 * 3600
_VALID_ROLES = {"admin", "member"}


class AuthError(ValueError):
    """认证失败（用户名重复、密码错误、令牌无效或过期）。"""


def hash_password(password: str) -> str:
    """使用 scrypt 生成带随机盐的密码哈希。"""
    if not isinstance(password, str) or len(password) < 6:
        raise AuthError("密码长度至少为 6 位")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dk_b64 = base64.urlsafe_b64encode(dk).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${dk_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """恒定时间校验明文密码与存储哈希。"""
    try:
        algo, n_s, r_s, p_s, salt_b64, dk_b64 = stored_hash.split("$")
        if algo != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _get_secret_key(secret_key: str | None = None) -> bytes:
    global _WARNED_FALLBACK_SECRET
    raw = secret_key or os.environ.get("AUTH_SECRET_KEY")
    if not raw:
        if not _WARNED_FALLBACK_SECRET:
            logger.warning(
                "未配置 AUTH_SECRET_KEY，当前使用进程级临时密钥；服务重启后已有会话令牌将失效。生产环境请通过环境变量注入固定密钥。"
            )
            _WARNED_FALLBACK_SECRET = True
        raw = _PROCESS_FALLBACK_SECRET
    return raw.encode("utf-8")


_PROCESS_FALLBACK_SECRET = secrets.token_urlsafe(32)


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def issue_token(
    *,
    user_id: str,
    username: str,
    workspace_id: str,
    role: str,
    token_version: int = 1,
    ttl_seconds: int = _DEFAULT_TOKEN_TTL_SECONDS,
    secret_key: str | None = None,
) -> str:
    """签发带过期时间与 token_version 的 HMAC-SHA256 会话令牌。"""
    payload = {
        "uid": user_id,
        "usr": username,
        "wid": workspace_id,
        "role": role,
        "tv": int(token_version),
        "exp": int(time.time()) + int(ttl_seconds),
    }
    body = _b64_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = hmac.new(_get_secret_key(secret_key), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64_encode(sig)}"


def verify_token(token: str, *, secret_key: str | None = None) -> dict[str, Any]:
    """校验签名与过期时间，返回 payload 字典。"""
    if not isinstance(token, str) or "." not in token:
        raise AuthError("令牌格式无效")
    body, sig_b64 = token.split(".", 1)
    expected_sig = hmac.new(_get_secret_key(secret_key), body.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_sig = _b64_decode(sig_b64)
    except Exception as exc:
        raise AuthError("令牌签名编码无效") from exc
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise AuthError("令牌签名校验失败")
    try:
        payload = json.loads(_b64_decode(body).decode("utf-8"))
    except Exception as exc:
        raise AuthError("令牌载荷损坏") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise AuthError("令牌已过期，请重新登录")
    return payload


class AuthService:
    """基于 MetaDatabase 的用户注册 / 登录 / 默认工作空间管理服务。"""

    def __init__(self, meta_db: MetaDatabase, secret_key: str | None = None) -> None:
        self.meta_db = meta_db
        self.secret_key = secret_key

    def register(
        self,
        username: str,
        password: str,
        *,
        role: str = "member",
        workspace_name: str | None = None,
    ) -> dict[str, Any]:
        uname = (username or "").strip()
        if len(uname) < 3 or len(uname) > 64:
            raise AuthError("用户名长度需在 3 到 64 个字符之间")
        if role not in _VALID_ROLES:
            raise AuthError(f"不支持的角色: {role}")
        pw_hash = hash_password(password)
        with self.meta_db.session() as db:
            exists = db.scalar(select(User).where(User.username == uname))
            if exists is not None:
                raise AuthError(f"用户名已存在: {uname}")
            user = User(username=uname, password_hash=pw_hash, role=role, is_active=True)
            db.add(user)
            db.flush()
            ws = Workspace(
                name=workspace_name or f"{uname} 的工作空间",
                owner_id=user.id,
            )
            db.add(ws)
            db.flush()
            db.add(
                AuditLog(
                    user_id=user.id,
                    workspace_id=ws.id,
                    action="auth.register",
                    payload_json=json.dumps({"username": uname, "role": role}, ensure_ascii=False),
                )
            )
            return {
                "user_id": user.id,
                "username": user.username,
                "role": user.role,
                "workspace_id": ws.id,
                "workspace_name": ws.name,
            }

    def login(self, username: str, password: str, *, ttl_seconds: int = _DEFAULT_TOKEN_TTL_SECONDS) -> dict[str, Any]:
        uname = (username or "").strip()
        with self.meta_db.session() as db:
            user = db.scalar(select(User).where(User.username == uname))
            if user is None or not user.is_active or not verify_password(password, user.password_hash):
                raise AuthError("用户名或密码错误")
            ws = db.scalar(select(Workspace).where(Workspace.owner_id == user.id).order_by(Workspace.created_at.asc()))
            if ws is None:
                ws = Workspace(name=f"{user.username} 的工作空间", owner_id=user.id)
                db.add(ws)
                db.flush()
            token = issue_token(
                user_id=user.id,
                username=user.username,
                workspace_id=ws.id,
                role=user.role,
                token_version=user.token_version or 1,
                ttl_seconds=ttl_seconds,
                secret_key=self.secret_key,
            )
            from datetime import datetime, timezone
            user.last_login_at = datetime.now(timezone.utc)
            db.add(
                AuditLog(
                    user_id=user.id,
                    workspace_id=ws.id,
                    action="auth.login",
                    payload_json=json.dumps({"username": user.username}, ensure_ascii=False),
                )
            )
            return {
                "token": token,
                "user_id": user.id,
                "username": user.username,
                "display_name": user.display_name or user.username,
                "email": user.email or "",
                "role": user.role,
                "workspace_id": ws.id,
                "workspace_name": ws.name,
            }

    def authenticate_token(self, token: str) -> dict[str, Any]:
        payload = verify_token(token, secret_key=self.secret_key)
        with self.meta_db.session() as db:
            user = db.get(User, payload["uid"])
            if user is None or not user.is_active:
                raise AuthError("账号不存在或已停用")
            if int(payload.get("tv", 1)) != int(user.token_version or 1):
                raise AuthError("登录状态已变更（如密码已修改或已强退），请重新登录")
            ws = db.get(Workspace, payload["wid"])
            if ws is None or ws.owner_id != user.id:
                raise AuthError("工作空间无访问权限")
            return {
                "user_id": user.id,
                "username": user.username,
                "display_name": user.display_name or user.username,
                "email": user.email or "",
                "role": user.role,
                "workspace_id": ws.id,
                "workspace_name": ws.name,
            }

    def get_profile(self, user_id: str) -> dict[str, Any]:
        with self.meta_db.session() as db:
            user = db.get(User, user_id)
            if user is None:
                raise AuthError("账号不存在")
            return {
                "user_id": user.id,
                "username": user.username,
                "display_name": user.display_name or user.username,
                "email": user.email or "",
                "role": user.role,
                "is_active": bool(user.is_active),
                "created_at": user.created_at.isoformat() if user.created_at else "",
                "last_login_at": user.last_login_at.isoformat() if user.last_login_at else "",
            }

    def update_profile(self, user_id: str, *, display_name: str, email: str = "") -> dict[str, Any]:
        clean_name = (display_name or "").strip()[:64]
        clean_email = (email or "").strip()[:128]
        if not clean_name:
            raise AuthError("显示名不能为空")
        with self.meta_db.session() as db:
            user = db.get(User, user_id)
            if user is None or not user.is_active:
                raise AuthError("账号不存在或已停用")
            user.display_name = clean_name
            user.email = clean_email or None
            ws = db.scalar(select(Workspace).where(Workspace.owner_id == user.id))
            db.add(
                AuditLog(
                    user_id=user.id,
                    workspace_id=ws.id if ws else None,
                    action="user.profile_updated",
                    payload_json=json.dumps({"display_name": clean_name}, ensure_ascii=False),
                )
            )
            return {
                "user_id": user.id,
                "username": user.username,
                "display_name": clean_name,
                "email": clean_email,
                "role": user.role,
            }

    def _validate_strong_password(self, password: str) -> None:
        if not isinstance(password, str) or len(password) < 8:
            raise AuthError("新密码长度至少为 8 位")
        has_alpha = any(c.isalpha() for c in password)
        has_digit = any(c.isdigit() for c in password)
        if not (has_alpha and has_digit):
            raise AuthError("新密码需同时包含字母和数字")

    def change_password(
        self,
        user_id: str,
        old_password: str,
        new_password: str,
        *,
        ttl_seconds: int = _DEFAULT_TOKEN_TTL_SECONDS,
    ) -> dict[str, Any]:
        self._validate_strong_password(new_password)
        with self.meta_db.session() as db:
            user = db.get(User, user_id)
            if user is None or not user.is_active:
                raise AuthError("账号不存在或已停用")
            if not verify_password(old_password, user.password_hash):
                raise AuthError("原密码错误")
            user.password_hash = hash_password(new_password)
            user.token_version = int(user.token_version or 1) + 1
            ws = db.scalar(select(Workspace).where(Workspace.owner_id == user.id).order_by(Workspace.created_at.asc()))
            db.add(
                AuditLog(
                    user_id=user.id,
                    workspace_id=ws.id if ws else None,
                    action="auth.password_changed",
                    payload_json=json.dumps({"token_version": user.token_version}, ensure_ascii=False),
                )
            )
            new_token = issue_token(
                user_id=user.id,
                username=user.username,
                workspace_id=ws.id if ws else "",
                role=user.role,
                token_version=user.token_version,
                ttl_seconds=ttl_seconds,
                secret_key=self.secret_key,
            )
            return {
                "token": new_token,
                "token_version": user.token_version,
                "user_id": user.id,
                "username": user.username,
            }

    def revoke_all_sessions(self, user_id: str) -> int:
        with self.meta_db.session() as db:
            user = db.get(User, user_id)
            if user is None:
                raise AuthError("账号不存在")
            user.token_version = int(user.token_version or 1) + 1
            ws = db.scalar(select(Workspace).where(Workspace.owner_id == user.id))
            db.add(
                AuditLog(
                    user_id=user.id,
                    workspace_id=ws.id if ws else None,
                    action="auth.revoke_all",
                    payload_json=json.dumps({"token_version": user.token_version}, ensure_ascii=False),
                )
            )
            return user.token_version

    def _require_admin(self, db, actor_user_id: str) -> User:
        actor = db.get(User, actor_user_id)
        if actor is None or not actor.is_active or actor.role != "admin":
            raise AuthError("需要管理员权限")
        return actor

    def admin_list_users(self, actor_user_id: str) -> list[dict[str, Any]]:
        with self.meta_db.session() as db:
            self._require_admin(db, actor_user_id)
            users = db.scalars(select(User).order_by(User.created_at.asc())).all()
            return [
                {
                    "user_id": u.id,
                    "username": u.username,
                    "display_name": u.display_name or u.username,
                    "email": u.email or "",
                    "role": u.role,
                    "is_active": bool(u.is_active),
                    "last_login_at": u.last_login_at.isoformat() if u.last_login_at else "",
                }
                for u in users
            ]

    def admin_set_active(self, actor_user_id: str, target_user_id: str, is_active: bool) -> None:
        with self.meta_db.session() as db:
            actor = self._require_admin(db, actor_user_id)
            if actor.id == target_user_id and not is_active:
                raise AuthError("不能停用当前登录的管理员账号")
            target = db.get(User, target_user_id)
            if target is None:
                raise AuthError("目标账号不存在")
            target.is_active = bool(is_active)
            target.token_version = int(target.token_version or 1) + 1
            db.add(
                AuditLog(
                    user_id=actor.id,
                    action="admin.set_active",
                    payload_json=json.dumps({"target_user_id": target_user_id, "is_active": bool(is_active)}),
                )
            )

    def admin_reset_password(self, actor_user_id: str, target_user_id: str, temp_password: str) -> None:
        self._validate_strong_password(temp_password)
        with self.meta_db.session() as db:
            actor = self._require_admin(db, actor_user_id)
            target = db.get(User, target_user_id)
            if target is None:
                raise AuthError("目标账号不存在")
            target.password_hash = hash_password(temp_password)
            target.token_version = int(target.token_version or 1) + 1
            db.add(
                AuditLog(
                    user_id=actor.id,
                    action="admin.reset_password",
                    payload_json=json.dumps({"target_user_id": target_user_id}),
                )
            )
