"""Identity, device credentials and recording access policy. Standard library only.

Users, groups and devices live in versioned JSON files under a state directory.
Browser sessions live only in memory: restarting the server signs everyone out.
Device bearer tokens are kept at rest only as SHA-256 digests; the plaintext
token is shown (or written to a token file) exactly once at enrollment.
"""

import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from prototype.transfer import atomic_json, event, now

USERNAME_PATTERN = r"[a-z0-9_-]{1,32}"
DEVICE_ID_PATTERN = r"[a-zA-Z0-9_-]{1,64}"
WEB_PREFIX = "web-"
SCRYPT_PARAMS = {"n": 32768, "r": 8, "p": 1, "dklen": 32}
# n=32768 needs 32 MiB of working memory, one byte over OpenSSL's default
# cap; the explicit maxmem is what makes hashlib.scrypt succeed.
SCRYPT_MAXMEM = 64 * 1024 * 1024

_state_lock = threading.RLock()


def _validate_name(value, pattern, label):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {label}")
    return value


def validate_username(name):
    # The username is also the user id and a file path segment; this regex is
    # the path-traversal guard, mirroring validate_identifier for 32-hex ids.
    return _validate_name(name, USERNAME_PATTERN, "username")


def validate_group_name(name):
    return _validate_name(name, USERNAME_PATTERN, "group name")


def validate_device_id(device_id):
    return _validate_name(device_id, DEVICE_ID_PATTERN, "device ID")


def validate_recording_id(identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError("Invalid recording ID")
    return identifier


def hash_password(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise ValueError("Password must be 8-128 characters")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_PARAMS["n"],
        r=SCRYPT_PARAMS["r"],
        p=SCRYPT_PARAMS["p"],
        dklen=SCRYPT_PARAMS["dklen"],
        maxmem=SCRYPT_MAXMEM,
    )
    return {
        "algorithm": "scrypt",
        **SCRYPT_PARAMS,
        "salt": salt.hex(),
        "hash": derived.hex(),
    }


def verify_password(password, record):
    try:
        if not isinstance(password, str) or record.get("algorithm") != "scrypt":
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(record["salt"]),
            n=int(record["n"]),
            r=int(record["r"]),
            p=int(record["p"]),
            dklen=int(record["dklen"]),
            maxmem=SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(derived, bytes.fromhex(record["hash"]))
    except (KeyError, TypeError, ValueError):
        return False


# --------------------------------------------------------------------------
# Versioned JSON stores
# --------------------------------------------------------------------------


def users_path(state):
    return Path(state) / "users.json"


def groups_path(state):
    return Path(state) / "groups.json"


def devices_path(state):
    return Path(state) / "devices.json"


def acl_path(state, identifier):
    return Path(state) / "acl" / (validate_recording_id(identifier) + ".json")


def web_token_path(state, username):
    return Path(state) / "web-devices" / (validate_username(username) + ".token")


def audit_path(state):
    return Path(state) / "acl.jsonl"


def audit(state, action, **fields):
    """Append an audit event. IDs and names only: never notes, questions,
    tokens or password material."""
    path = audit_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    event(path, "acl", action, **fields)


def read_json(path, key):
    """Read a versioned store; a missing file is an empty store."""
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError:
        return {"version": 0, key: {}}
    except (OSError, ValueError):
        raise RuntimeError(f"Unreadable state file: {Path(path).name}")
    if not isinstance(value, dict) or not isinstance(value.get("version"), int):
        raise RuntimeError(f"Corrupt state file: {Path(path).name}")
    value.setdefault(key, {})
    return value


def update_json(path, key, mutate):
    """Read-modify-write one versioned store atomically. The re-read version
    check makes a concurrent writer from another process fail loudly instead
    of silently clobbering its changes."""
    with _state_lock:
        current = read_json(path, key)
        updated = mutate(copy.deepcopy(current))
        if not isinstance(updated, dict):
            raise RuntimeError("State mutation must return a dict")
        if read_json(path, key).get("version") != current["version"]:
            raise RuntimeError("Concurrent state change; retry the operation")
        updated["version"] = current["version"] + 1
        atomic_json(path, updated)
        return updated


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------


def has_any_user(state):
    return bool(read_json(users_path(state), "users")["users"])


def get_user(state, username):
    validate_username(username)
    user = read_json(users_path(state), "users")["users"].get(username)
    return user if isinstance(user, dict) else None


def list_users(state):
    return read_json(users_path(state), "users")["users"]


def create_user(state, username, password, role="member"):
    validate_username(username)
    if role not in ("admin", "member"):
        raise ValueError("Role must be admin or member")

    def add(store):
        users = store["users"]
        if username in users:
            raise ValueError("Username already exists")
        users[username] = {
            "username": username,
            "created_at": now(),
            "password": hash_password(password),
            "role": role,
            "disabled": False,
        }
        return store

    update_json(users_path(state), "users", add)
    ensure_web_device(state, username)
    audit(state, "user_created", username=username, role=role)


def set_user_password(state, username, password):
    def change(store):
        user = store["users"].get(username)
        if user is None:
            raise ValueError("Unknown user")
        user["password"] = hash_password(password)
        return store

    update_json(users_path(state), "users", change)
    audit(state, "password_reset", username=username)


def set_user_disabled(state, username, disabled):
    validate_username(username)

    def change(store):
        user = store["users"].get(username)
        if user is None:
            raise ValueError("Unknown user")
        user["disabled"] = bool(disabled)
        return store

    update_json(users_path(state), "users", change)
    if (WEB_PREFIX + username) in list_devices(state):
        set_device_revoked(state, WEB_PREFIX + username, bool(disabled))
    audit(state, "user_disabled" if disabled else "user_enabled", username=username)


def authenticate_user(state, username, password):
    try:
        user = get_user(state, username)
    except ValueError:
        user = None
    if user is None or user.get("disabled"):
        # Equalize latency so probing for existing usernames gains nothing.
        hash_password("dummy-password-for-timing")
        return None
    if not verify_password(password, user.get("password", {})):
        return None
    return dict(user)


# --------------------------------------------------------------------------
# Groups
# --------------------------------------------------------------------------


def create_group(state, name, created_by):
    validate_group_name(name)
    if get_user(state, created_by) is None:
        raise ValueError("Unknown creator")

    def add(store):
        groups = store["groups"]
        if name in groups:
            raise ValueError("Group already exists")
        groups[name] = {
            "name": name,
            "created_at": now(),
            "created_by": created_by,
            "members": [created_by],
        }
        return store

    update_json(groups_path(state), "groups", add)
    audit(state, "group_created", group=name, creator=created_by)


def list_groups(state):
    return read_json(groups_path(state), "groups")["groups"]


def add_group_member(state, name, username):
    validate_group_name(name)
    validate_username(username)
    if get_user(state, username) is None:
        raise ValueError("Unknown user")

    def add(store):
        group = store["groups"].get(name)
        if group is None:
            raise ValueError("Unknown group")
        if username not in group.setdefault("members", []):
            group["members"].append(username)
        return store

    update_json(groups_path(state), "groups", add)
    audit(state, "group_member_added", group=name, username=username)


def remove_group_member(state, name, username):
    validate_group_name(name)
    validate_username(username)

    def remove(store):
        group = store["groups"].get(name)
        if group is None:
            raise ValueError("Unknown group")
        group["members"] = [m for m in group.get("members", []) if m != username]
        return store

    update_json(groups_path(state), "groups", remove)
    audit(state, "group_member_removed", group=name, username=username)


def groups_for_user(state, username):
    validate_username(username)
    groups = read_json(groups_path(state), "groups")["groups"]
    return {
        name
        for name, group in groups.items()
        if isinstance(group, dict) and username in group.get("members", [])
    }


# --------------------------------------------------------------------------
# Devices (recorder credentials)
# --------------------------------------------------------------------------


def _token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def list_devices(state):
    return read_json(devices_path(state), "devices")["devices"]


def enroll_device(state, device_id, owner_type, owner_id, kind="hardware"):
    """Create a device credential; the plaintext token is returned once and
    only its SHA-256 digest is stored."""
    validate_device_id(device_id)
    if kind == "web":
        if device_id != WEB_PREFIX + validate_username(owner_id):
            raise ValueError("Web device ID must be web-<username>")
    elif device_id.startswith(WEB_PREFIX):
        raise ValueError("The web- device prefix is reserved")
    if owner_type not in ("user", "group"):
        raise ValueError("Device owner must be a user or a group")
    if kind != "web":
        if owner_type == "user" and get_user(state, owner_id) is None:
            raise ValueError("Unknown owner user")
        if owner_type == "group" and owner_id not in list_groups(state):
            raise ValueError("Unknown owner group")
    token = secrets.token_hex(32)

    def add(store):
        devices = store["devices"]
        if device_id in devices:
            raise ValueError("Device already enrolled")
        devices[device_id] = {
            "device_id": device_id,
            "owner_type": owner_type,
            "owner_id": owner_id,
            "kind": kind,
            "token_sha256": _token_digest(token),
            "created_at": now(),
            "revoked": False,
        }
        return store

    update_json(devices_path(state), "devices", add)
    audit(state, "device_enrolled", device_id=device_id, owner=owner_id)
    return token


def write_token_file(path, token):
    """0600, O_EXCL: never overwrite an existing credential implicitly."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")


def ensure_web_device(state, username):
    """Each user gets a hidden web-<username> device so browser imports travel
    the same authenticated transfer path as any recorder."""
    device_id = WEB_PREFIX + validate_username(username)
    path = web_token_path(state, username)
    if device_id not in list_devices(state):
        token = enroll_device(state, device_id, "user", username, kind="web")
        write_token_file(path, token)
        return path
    if not path.is_file():
        token = secrets.token_hex(32)

        def rotate(store):
            store["devices"][device_id]["token_sha256"] = _token_digest(token)
            return store

        update_json(devices_path(state), "devices", rotate)
        write_token_file(path, token)
    return path


def revoke_device(state, device_id):
    validate_device_id(device_id)

    def revoke(store):
        device = store["devices"].get(device_id)
        if device is None:
            raise ValueError("Unknown device")
        device["revoked"] = True
        return store

    update_json(devices_path(state), "devices", revoke)
    audit(state, "device_revoked", device_id=device_id)


def authenticate_device(state, bearer):
    if not isinstance(bearer, str) or not re.fullmatch(r"[a-f0-9]{64}", bearer):
        return None
    digest = _token_digest(bearer)
    for device in list_devices(state).values():
        if (
            isinstance(device, dict)
            and not device.get("revoked")
            and hmac.compare_digest(str(device.get("token_sha256", "")), digest)
        ):
            return dict(device)
    return None


def job_visible_to_device(job, device):
    """Status polling follows upload ownership only; unstamped legacy jobs
    stay invisible to enrolled devices (browser admins still see them)."""
    if not job.get("owner_id"):
        return False
    return (
        job.get("owner_type") == device.get("owner_type")
        and job.get("owner_id") == device.get("owner_id")
    )


# --------------------------------------------------------------------------
# Sessions (memory only: a server restart signs everyone out)
# --------------------------------------------------------------------------


class SessionStore:
    idle_seconds = 4 * 3600
    absolute_seconds = 24 * 3600

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions = {}

    def create(self, username, role):
        token = secrets.token_hex(16)
        csrf = secrets.token_hex(16)
        with self._lock:
            self._sessions[token] = {
                "username": username,
                "role": role,
                "csrf": csrf,
                "created": time.monotonic(),
                "last_seen": time.monotonic(),
            }
        return token, csrf

    def get(self, token):
        if not isinstance(token, str):
            return None
        instant = time.monotonic()
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            if (
                instant - session["last_seen"] > self.idle_seconds
                or instant - session["created"] > self.absolute_seconds
            ):
                self._sessions.pop(token, None)
                return None
            session["last_seen"] = instant
            return dict(session)

    def drop(self, token):
        with self._lock:
            self._sessions.pop(token, None)

    def drop_user(self, username):
        with self._lock:
            for token, session in list(self._sessions.items()):
                if session["username"] == username:
                    self._sessions.pop(token, None)


class LoginThrottle:
    max_failures = 5
    minimum_spacing = 0.3
    max_lockout = 900

    def __init__(self):
        self._lock = threading.Lock()
        self._failures = {}
        self._lockout_until = {}
        self._last_failure = 0.0

    def locked(self, username):
        with self._lock:
            return time.monotonic() < self._lockout_until.get(username, 0.0)

    def failure(self, username):
        wait = 0.0
        with self._lock:
            wait = self.minimum_spacing - (time.monotonic() - self._last_failure)
            self._last_failure = time.monotonic()
            count = self._failures[username] = self._failures.get(username, 0) + 1
            if count >= self.max_failures:
                duration = min(
                    60 * 2 ** (count - self.max_failures), self.max_lockout
                )
                self._lockout_until[username] = time.monotonic() + duration
        if wait > 0:
            time.sleep(wait)

    def success(self, username):
        with self._lock:
            self._failures.pop(username, None)
            self._lockout_until.pop(username, None)


# --------------------------------------------------------------------------
# Recording ACLs and policy
# --------------------------------------------------------------------------


def _read_acl(path):
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            acl = json.load(handle)
    except FileNotFoundError:
        raise
    except (OSError, ValueError):
        raise RuntimeError(f"Corrupt ACL file: {Path(path).name}")
    if not isinstance(acl, dict) or not isinstance(acl.get("version"), int):
        raise RuntimeError(f"Corrupt ACL file: {Path(path).name}")
    return acl


def load_acl(state, identifier):
    """None means unowned: visible to server admins only, until claimed."""
    try:
        return _read_acl(acl_path(state, identifier))
    except FileNotFoundError:
        return None


def create_acl(state, identifier, owner_type, owner_id):
    """Idempotent: an existing ACL (from an earlier re-receive) is kept."""
    path = acl_path(state, identifier)
    with _state_lock:
        try:
            return _read_acl(path)
        except FileNotFoundError:
            pass
        acl = {
            "version": 0,
            "owner_type": owner_type,
            "owner_id": owner_id,
            "entries": [],
            "trashed": False,
            "trashed_by": "",
        }
        atomic_json(path, acl)
        return acl


def update_acl(state, identifier, mutate):
    path = acl_path(state, identifier)
    with _state_lock:
        current = _read_acl(path)
        updated = mutate(copy.deepcopy(current))
        if not isinstance(updated, dict):
            raise RuntimeError("ACL mutation must return a dict")
        if _read_acl(path)["version"] != current["version"]:
            raise RuntimeError("Concurrent ACL change; retry the operation")
        updated["version"] = current["version"] + 1
        atomic_json(path, updated)
        return updated


def _validate_share(kind, share_id):
    if kind == "user":
        validate_username(share_id)
    elif kind == "group":
        validate_group_name(share_id)
    else:
        raise ValueError("Share kind must be user or group")
    return kind, share_id


def add_share(state, identifier, kind, share_id, added_by):
    _validate_share(kind, share_id)

    def add(acl):
        entries = acl.setdefault("entries", [])
        if not any(
            entry.get("kind") == kind and entry.get("id") == share_id
            for entry in entries
        ):
            entries.append(
                {"kind": kind, "id": share_id, "added_by": added_by, "at": now()}
            )
        return acl

    acl = update_acl(state, identifier, add)
    audit(
        state,
        "share_added",
        recording_id=identifier,
        kind=kind,
        shared_with=share_id,
        added_by=added_by,
    )
    return acl


def remove_share(state, identifier, kind, share_id):
    _validate_share(kind, share_id)
    removed = False

    def remove(acl):
        nonlocal removed
        entries = acl.get("entries", [])
        kept = [
            entry
            for entry in entries
            if not (entry.get("kind") == kind and entry.get("id") == share_id)
        ]
        removed = len(kept) != len(entries)
        acl["entries"] = kept
        return acl

    acl = update_acl(state, identifier, remove)
    if removed:
        audit(
            state,
            "share_removed",
            recording_id=identifier,
            kind=kind,
            shared_with=share_id,
        )
    return acl


def set_trashed(state, identifier, trashed, username):
    def change(acl):
        acl["trashed"] = bool(trashed)
        acl["trashed_by"] = username if trashed else ""
        return acl

    return update_acl(state, identifier, change)


def claim_acl(state, identifier, username):
    """Admin takes ownership of an unowned recording."""
    existing = load_acl(state, identifier)
    if existing is not None and existing.get("owner_id"):
        raise ValueError("Recording already has an owner")
    acl = create_acl(state, identifier, "user", username)
    audit(state, "claim", recording_id=identifier, username=username)
    return acl


def user_context(state, username):
    """Everything the policy helpers need about one user, resolved fresh per
    request (these files hold tens of entries, not thousands)."""
    validate_username(username)
    user = get_user(state, username)
    groups = list_groups(state)
    return {
        "username": username,
        "role": (user or {}).get("role", "member"),
        "admin": bool(user) and user.get("role") == "admin" and not user.get("disabled"),
        "groups": {
            name
            for name, group in groups.items()
            if isinstance(group, dict) and username in group.get("members", [])
        },
        "creators": {
            name: group.get("created_by", "")
            for name, group in groups.items()
            if isinstance(group, dict)
        },
    }


def can_view(acl, user):
    if user["admin"]:
        return True
    if acl is None:
        return False
    if acl.get("owner_type") == "user" and acl.get("owner_id") == user["username"]:
        return True
    if acl.get("owner_type") == "group" and acl.get("owner_id") in user["groups"]:
        return True
    for entry in acl.get("entries", []):
        if entry.get("kind") == "user" and entry.get("id") == user["username"]:
            return True
        if entry.get("kind") == "group" and entry.get("id") in user["groups"]:
            return True
    return False


def can_share(acl, user):
    """Owner-side sharing; admins additionally may force-revoke."""
    if user["admin"]:
        return True
    if acl is None:
        return False
    if acl.get("owner_type") == "user":
        return acl.get("owner_id") == user["username"]
    if acl.get("owner_type") == "group":
        return acl.get("owner_id") in user["groups"]
    return False


def can_delete(acl, user):
    """Trash/restore/purge: owner; for room recordings only the room's
    creator, plus server admins."""
    if user["admin"]:
        return True
    if acl is None:
        return False
    if acl.get("owner_type") == "user":
        return acl.get("owner_id") == user["username"]
    if acl.get("owner_type") == "group":
        return user["creators"].get(acl.get("owner_id"), "") == user["username"]
    return False
