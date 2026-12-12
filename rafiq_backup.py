#!/usr/bin/env python3
"""Rafiq rolling backup helper (container-side).

Modes:
  restore  if /data/harith.db is missing, fetch the newest encrypted backup
           generation and decrypt+gunzip it into place; fall back to the
           original plain-gzip asset at RESTORE_ASSET_URL. Also restores the
           /data/files archive when the files dir is empty.
  push     gzip+encrypt /data/harith.db and upload it as a NEW timestamped
           generation asset; old generations are pruned only AFTER the new
           upload succeeds. Refuses to run when the database has no users,
           so an empty database can never overwrite a good backup.
           Also archives /data/files into a separate encrypted generation,
           but only when the files manifest changed since the last push.

Safety rules (post-2026-12-12 incident):
  - never delete an existing asset before its replacement upload succeeds
  - keep several generations (DB: 8, files: 3), prune only extras
  - refuse to back up a database with no users
  - failed pushes raise a loud log alert and a best-effort email alert

Encryption: Fernet (cryptography, already an app dependency) with a key
derived from BACKUP_PASSPHRASE via PBKDF2-HMAC-SHA256 (static salt, 100k
iterations; v1 fallback 600k). Assets live on release tag "auto-backup" in
BACKUP_REPO. Auth: RESTORE_TOKEN (repo scope).
"""
import base64
import datetime
import gzip
import io
import json
import os
import re
import sys
import urllib.request
import urllib.error

DB = "/data/harith.db"
TAG = "auto-backup"
ASSET = "rafiq-latest.db.gz.fenc"
FILES_DIR = os.path.join(os.environ.get("HARITH_DATA_DIR", "/data"), "files")
ASSET_FILES = "rafiq-files-latest.tar.gz.fenc"
MANIFEST_NAME = ".manifest.json"
SALT = b"rafiq-rolling-backup-v2"
ITER = 100_000
SALT_V1 = b"rafiq-rolling-backup-v1"
ITER_V1 = 600_000

# Generations: timestamped asset names; the legacy fixed names above stay as
# fallbacks for older images and are never pruned.
DB_GEN = re.compile(r"^rafiq-\d{8}-\d{6}\.db\.gz\.fenc$")
FILES_GEN = re.compile(r"^rafiq-files-\d{8}-\d{6}\.tar\.gz\.fenc$")
KEEP_DB_GENERATIONS = 8
KEEP_FILES_GENERATIONS = 3


def repo():
    return os.environ.get("BACKUP_REPO", "ALHARITH1/rafiq-backup")


def token():
    return os.environ["RESTORE_TOKEN"]


def api(method, url, body=None, raw=None, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {token()}")
    req.add_header("Accept", accept)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    elif raw is not None:
        data = raw
        req.add_header("Content-Type", "application/octet-stream")
    try:
        with urllib.request.urlopen(req, data=data, timeout=300) as r:
            payload = r.read()
            if accept == "application/octet-stream":
                return payload
            return json.loads(payload or b"{}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def fernet(salt=SALT, iterations=ITER):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    pw = os.environ["BACKUP_PASSPHRASE"].encode()
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(pw)))


def decrypt_any(enc):
    from cryptography.fernet import InvalidToken
    try:
        return fernet().decrypt(enc)
    except InvalidToken:
        return fernet(SALT_V1, ITER_V1).decrypt(enc)


def alert(subject, msg):
    """Loud log line plus best-effort email via the SMTP_* env settings."""
    print(f"[backup][ALERT] {subject}: {msg}", file=sys.stderr, flush=True)
    try:
        host = os.environ.get("SMTP_HOST")
        user = os.environ.get("SMTP_USER")
        pw = os.environ.get("SMTP_PASSWORD")
        if not (host and user and pw):
            return
        import smtplib
        from email.message import EmailMessage
        m = EmailMessage()
        m["From"] = user
        m["To"] = user
        m["Subject"] = f"[rafiq backup] {subject}"
        m.set_content(str(msg))
        port = int(os.environ.get("SMTP_PORT", "465") or 465)
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                s.login(user, pw)
                s.send_message(m)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls()
                s.login(user, pw)
                s.send_message(m)
    except Exception as e:
        print(f"[backup][ALERT] email alert failed: {e}", file=sys.stderr, flush=True)


def db_has_users():
    """True only when the database opens and the users table has rows."""
    import sqlite3
    try:
        conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
        try:
            n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        return n > 0
    except Exception as e:
        print(f"[backup] user-count check failed ({e}); treating as no users", flush=True)
        return False


def get_release(create=False):
    rel = api("GET", f"https://api.github.com/repos/{repo()}/releases/tags/{TAG}")
    if rel is None and create:
        rel = api("POST", f"https://api.github.com/repos/{repo()}/releases",
                  body={"tag_name": TAG, "name": TAG, "prerelease": True,
                        "body": "Rolling latest backup written by the Rafiq container."})
    return rel


def find_asset(rel, name=ASSET):
    for a in rel.get("assets", []):
        if a.get("name") == name:
            return a
    return None


def gen_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")


def latest_asset(rel, pattern, legacy_name):
    """Newest matching asset: generations first by created_at, legacy name included."""
    cands = [a for a in rel.get("assets", [])
             if pattern.match(a.get("name", "")) or a.get("name") == legacy_name]
    if not cands:
        return None
    cands.sort(key=lambda a: (a.get("created_at") or "", a.get("id") or 0), reverse=True)
    return cands[0]


def prune_generations(rel_id, pattern, keep):
    """Delete older generations beyond `keep`; only called after a successful upload."""
    rel = api("GET", f"https://api.github.com/repos/{repo()}/releases/{rel_id}")
    gens = [a for a in (rel or {}).get("assets", []) if pattern.match(a.get("name", ""))]
    gens.sort(key=lambda a: (a.get("created_at") or "", a.get("id") or 0), reverse=True)
    for a in gens[keep:]:
        api("DELETE", f"https://api.github.com/repos/{repo()}/releases/assets/{a['id']}")
        print(f"[backup] pruned old generation {a['name']} (id {a['id']})", flush=True)


def checkpoint_db():
    """Flush WAL into the main db file so the plain copy below is complete.

    The app keeps SQLite in WAL mode; copying harith.db alone drops every
    write still sitting in harith.db-wal (lost row evidence: file id 202
    metadata vanished on the 2026-11-21 container replace).
    """
    import sqlite3
    try:
        conn = sqlite3.connect(DB, timeout=60)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
    except Exception as e:
        print(f"[backup] wal checkpoint failed ({e}); copying anyway", flush=True)


def push():
    try:
        os.nice(10)
    except Exception:
        pass
    if not os.path.exists(DB):
        print("[backup] no database file, skipping push", flush=True)
        return
    if not db_has_users():
        alert("backup refused", "database has no users; refusing to overwrite the backup history")
        return
    checkpoint_db()
    with open(DB, "rb") as f:
        plain = f.read()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as g:
        g.write(plain)
    enc = fernet().encrypt(buf.getvalue())
    rel = get_release(create=True)
    # Upload the new generation FIRST; nothing is deleted before this succeeds.
    name = f"rafiq-{gen_stamp()}.db.gz.fenc"
    up = api("POST",
             f"https://uploads.github.com/repos/{repo()}/releases/{rel['id']}/assets?name={name}",
             raw=enc)
    print(f"[backup] pushed {len(enc)} bytes as {up.get('name')} (id {up.get('id')})", flush=True)
    try:
        prune_generations(rel["id"], DB_GEN, KEEP_DB_GENERATIONS)
    except Exception as e:
        print(f"[backup] prune failed ({e}); new generation is safe", flush=True)
    files_push(rel)


def restore():
    if os.path.exists(DB) and os.path.getsize(DB) > 0:
        print("[backup] database present, no restore", flush=True)
        return
    rel = get_release()
    asset = latest_asset(rel, DB_GEN, ASSET) if rel else None
    if asset:
        print(f"[backup] restoring from rolling encrypted asset ({asset.get('name')})...", flush=True)
        enc = api("GET", f"https://api.github.com/repos/{repo()}/releases/assets/{asset['id']}",
                  accept="application/octet-stream")
        plain = decrypt_any(enc)
        data = gzip.decompress(plain)
    else:
        url = os.environ.get("RESTORE_ASSET_URL", "")
        if not url:
            print("[backup] no rolling asset and no RESTORE_ASSET_URL; starting empty", flush=True)
            return
        print("[backup] restoring from initial plain asset...", flush=True)
        data = gzip.decompress(api("GET", url, accept="application/octet-stream"))
    tmp = "/data/.harith.db.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, DB)
    print(f"[backup] restore done ({len(data)} bytes)", flush=True)


def files_manifest():
    """Map relpath -> [size, mtime_ns] for every file under FILES_DIR."""
    import os.path as p
    man = {}
    if not p.isdir(FILES_DIR):
        return man
    for root, dirs, names in os.walk(FILES_DIR):
        for n in names:
            if n == MANIFEST_NAME:
                continue
            full = p.join(root, n)
            rel = p.relpath(full, FILES_DIR)
            try:
                st = os.stat(full)
            except OSError:
                continue
            man[rel] = [st.st_size, st.st_mtime_ns]
    return man


def files_archive():
    """Build tar.gz of FILES_DIR (plus its manifest) and encrypt it."""
    import tarfile
    man = files_manifest()
    man_path = os.path.join(FILES_DIR, MANIFEST_NAME)
    with open(man_path, "w") as f:
        json.dump(man, f)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in sorted(man):
            tar.add(os.path.join(FILES_DIR, rel), arcname=os.path.join("files", rel))
        tar.add(man_path, arcname=os.path.join("files", MANIFEST_NAME))
    return fernet().encrypt(buf.getvalue()), len(man)


def files_push(rel=None):
    """Upload a new files generation only when the manifest changed."""
    if not os.path.isdir(FILES_DIR):
        return
    man = files_manifest()
    if not man:
        print("[backup] files dir empty, skipping files push", flush=True)
        return
    man_path = os.path.join(FILES_DIR, MANIFEST_NAME)
    old = None
    if os.path.exists(man_path):
        try:
            with open(man_path) as f:
                old = json.load(f)
        except Exception:
            old = None
    if old == man:
        print(f"[backup] files unchanged ({len(man)} files), skipping files push", flush=True)
        return
    enc, n = files_archive()
    if rel is None:
        rel = get_release(create=True)
    # Upload the new generation FIRST; the previous archive is pruned later.
    name = f"rafiq-files-{gen_stamp()}.tar.gz.fenc"
    up = api("POST",
             f"https://uploads.github.com/repos/{repo()}/releases/{rel['id']}/assets?name={name}",
             raw=enc)
    print(f"[backup] pushed files archive: {n} files, {len(enc)} bytes as {up.get('name')}", flush=True)
    try:
        prune_generations(rel["id"], FILES_GEN, KEEP_FILES_GENERATIONS)
    except Exception as e:
        print(f"[backup] files prune failed ({e}); new generation is safe", flush=True)


def files_restore():
    """Restore FILES_DIR from the newest encrypted archive when it is empty."""
    if os.path.isdir(FILES_DIR) and any(True for _ in os.scandir(FILES_DIR)):
        print("[backup] files dir present, no files restore", flush=True)
        return
    rel = get_release()
    asset = latest_asset(rel, FILES_GEN, ASSET_FILES) if rel else None
    if not asset:
        print("[backup] no files archive asset; nothing to restore", flush=True)
        return
    print(f"[backup] restoring files archive ({asset.get('name')})...", flush=True)
    enc = api("GET", f"https://api.github.com/repos/{repo()}/releases/assets/{asset['id']}",
              accept="application/octet-stream")
    plain = decrypt_any(enc)
    import tarfile
    base = os.path.dirname(FILES_DIR.rstrip("/")) or "/"
    os.makedirs(FILES_DIR, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        tar.extractall(base, filter="data")
    n = sum(len(names) for _, _, names in os.walk(FILES_DIR))
    print(f"[backup] files restore done ({n} files)", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "restore"
    if mode == "push":
        try:
            push()
        except Exception as e:
            alert("backup push FAILED", repr(e))
            sys.exit(1)
    elif mode == "files-push":
        try:
            files_push()
        except Exception as e:
            alert("files backup push FAILED", repr(e))
            sys.exit(1)
    elif mode == "restore":
        restore()
        try:
            files_restore()
        except Exception as e:
            print(f"[backup] files restore failed: {e}", flush=True)
    else:
        print(f"unknown mode {mode}", file=sys.stderr)
        sys.exit(2)
