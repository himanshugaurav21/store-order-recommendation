"""Peer collaboration / discussion routes (warehouse-backed serving tables)."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import store

router = APIRouter(prefix="/api/discussions", tags=["discussions"])


@router.get("/threads")
def list_threads(scope_type: str | None = None, scope_id: str | None = None,
                 rec_id: str | None = None, limit: int = 50):
    return store.list_threads(scope_type, scope_id, rec_id, limit)


@router.get("/threads/{thread_id}")
def get_thread(thread_id: str):
    t = store.get_thread(thread_id)
    if not t:
        raise HTTPException(404, "Thread not found")
    return t


class ThreadBody(BaseModel):
    scope_type: str
    scope_id: str
    rec_id: str | None = None
    department: str | None = None
    store_segment: str | None = None
    title: str | None = None
    created_by: str = "store.manager@albertsons.com"
    first_message: str | None = None
    author_role: str = "store_manager"


@router.post("/threads")
def create_thread(body: ThreadBody):
    return store.create_thread(body.scope_type, body.scope_id, body.rec_id, body.department,
                               body.store_segment, body.title, body.created_by,
                               body.first_message, body.author_role)


class MessageBody(BaseModel):
    body: str
    rec_id: str | None = None
    author: str = "store.manager@albertsons.com"
    author_role: str = "store_manager"


@router.post("/threads/{thread_id}/messages")
def add_message(thread_id: str, msg: MessageBody):
    if not store.get_thread(thread_id):
        raise HTTPException(404, "Thread not found")
    return store.add_message(thread_id, msg.body, msg.rec_id, msg.author, msg.author_role)
