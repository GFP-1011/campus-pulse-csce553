"""Explicit one-, two-, and three-table business queries for M4.

Authentication runs separately and is included in HTTP timings.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Like, Post, User

router = APIRouter(prefix="/api/scaling", tags=["Database scaling"])


def user_query(user_id=None, after=0, limit=20):
    stmt = select(User.id, User.display_name, User.created_at)
    if user_id is not None:
        return stmt.where(User.id == user_id)
    return stmt.where(User.id > after).order_by(User.id).limit(limit)


def post_query(post_id=None, author_id=None, before=None, limit=20, stats=False):
    columns = [Post.id, Post.body, Post.created_at, Post.author_id, User.display_name.label("author_name")]
    stmt = select(*columns).join(User, User.id == Post.author_id)
    if stats:
        stmt = stmt.add_columns(func.count(Like.id).label("like_count"))
        stmt = stmt.outerjoin(Like, Like.post_id == Post.id).group_by(*columns)
    if post_id is not None:
        return stmt.where(Post.id == post_id)
    if author_id is not None:
        stmt = stmt.where(Post.author_id == author_id)
    if before is not None:
        stmt = stmt.where(Post.id < before)
    return stmt.order_by(Post.id.desc()).limit(limit)


def execute_query(db, stmt, single=False):
    rows = db.execute(stmt).mappings()
    if single:
        row = rows.first()
        if row is None:
            raise HTTPException(404, "Result not found")
        return dict(row)
    return [dict(row) for row in rows]


@router.get("/users")
def users(after: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
          current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return execute_query(db, user_query(after=after, limit=limit))


@router.get("/users/{user_id}")
def user(user_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return execute_query(db, user_query(user_id=user_id), single=True)


@router.get("/posts")
def posts(author_id: int | None = Query(None, ge=1), before: int | None = Query(None, ge=1),
          limit: int = Query(20, ge=1, le=100), current_user: User = Depends(get_current_user),
          db: Session = Depends(get_db)):
    return execute_query(db, post_query(author_id=author_id, before=before, limit=limit))


@router.get("/posts/{post_id}")
def post(post_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return execute_query(db, post_query(post_id=post_id), single=True)


@router.get("/post-stats")
def post_stats(author_id: int | None = Query(None, ge=1), before: int | None = Query(None, ge=1),
               limit: int = Query(20, ge=1, le=100), current_user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    return execute_query(db, post_query(author_id=author_id, before=before, limit=limit, stats=True))


@router.get("/post-stats/{post_id}")
def post_stat(post_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return execute_query(db, post_query(post_id=post_id, stats=True), single=True)


def popular_query(limit=20):
    # Ranking by a computed aggregate requires considering all posts/likes,
    # unlike an indexed fixed-size page ordered by post ID.
    return (post_query(stats=True).order_by(None).limit(None)
            .order_by(func.count(Like.id).desc(), Post.id.desc()).limit(limit))


@router.get("/popular-posts")
def popular_posts(limit: int = Query(20, ge=1, le=100),
                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return execute_query(db, popular_query(limit))
