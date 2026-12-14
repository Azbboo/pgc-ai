"""Private member routes cannot fall back to the shared workspace."""

from typing import Annotated

from fastapi import Depends, HTTPException, Response

from app.auth.security import AuthUser, get_current_user


def private_owner(response: Response, user: AuthUser = Depends(get_current_user)) -> str:
    response.headers["Cache-Control"] = "private, no-store"
    if not user.user_id or user.user_id == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    return user.user_id


Owner = Annotated[str, Depends(private_owner)]
