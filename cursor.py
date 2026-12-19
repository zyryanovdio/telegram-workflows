import base64
import hashlib
import json
import re


class InvalidInput(ValueError):
    pass


def bounded(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise InvalidInput


def chat_reference(value):
    # Numeric strings are IDs, never phone numbers or arbitrary usernames/URLs.
    if type(value) is int and 0 < abs(value) < 2**63:
        return value
    if isinstance(value, str):
        if re.fullmatch(r"-?[0-9]{1,20}", value):
            return chat_reference(int(value))
        if value == "me" or (
            value.startswith("@")
            and 1 < len(value) <= 64
            and all(c.isascii() and (c.isalnum() or c == "_") for c in value[1:])
        ):
            return value
    raise InvalidInput

def pack_cursor(data):
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()


def unpack_cursor(cursor, query):
    try:
        if not isinstance(cursor, str) or len(cursor) > 1024:
            raise InvalidInput
        data = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        if type(data["v"]) is not int or data["v"] != 1 or data["q"] != hashlib.sha256(query.encode()).hexdigest():
            raise InvalidInput
        bounded(data["id"], 1, 2**31 - 1)
        bounded(data["rate"], 0, 2**31 - 1)
        chat_reference(data["peer"])
        if type(data["peer"]) is not int:
            raise InvalidInput
        return data
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        raise InvalidInput from None
