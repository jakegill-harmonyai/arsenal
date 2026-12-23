'''Stable paging through binding revisions and run history.'''

import json
from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel


class Page[T](BaseModel):
    '''A slice of a list, and where to pick the next one up from.'''

    items: list[T]
    next_cursor: str | None = None
    has_more: bool = False


def encode_cursor(position: dict[str, Any], fingerprint: str) -> str:
    '''Record the page position and the filters it belongs to.'''
    return urlsafe_b64encode(json.dumps({"p": position, "f": fingerprint}).encode()).decode().rstrip("=")


def decode_cursor(cursor: str, fingerprint: str) -> dict[str, Any]:
    '''Reject unreadable cursors and cursors from a different query before accessing the database.'''
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        opened = json.loads(urlsafe_b64decode(padded.encode()).decode())
        position = opened["p"]
        sealed = opened["f"]
    except (Base64Error, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as unreadable:
        raise HTTPException(status_code=400, detail="This page cursor cannot be read") from unreadable

    if sealed != fingerprint:
        raise HTTPException(status_code=400, detail="This page cursor belongs to a different filter")

    if not isinstance(position, dict):
        raise HTTPException(status_code=400, detail="This page cursor cannot be read")

    return position


def get_before_id(cursor: str | None, fingerprint: str) -> int | None:
    '''A page boundary must be a valid positive row ID.'''
    if cursor is None:
        return None
    before = decode_cursor(cursor, fingerprint).get("id")
    if type(before) is not int or not 0 < before < 2**31:
        raise HTTPException(400, "Invalid page position")
    return before


def to_page[T: BaseModel](items: list[T], limit: int, fingerprint: str) -> Page[T]:
    '''Only offer a next page when another row exists.'''
    if len(items) <= limit:
        return Page(items=items)
    return Page(items=items[:limit], next_cursor=encode_cursor({"id": items[limit - 1].id}, fingerprint), has_more=True)
