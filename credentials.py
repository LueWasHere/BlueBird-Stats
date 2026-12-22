"""Local administration only. Raw keys are printed once and never stored."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

DB = Path(__file__).resolve().parent/'cache'/'auth'/'keys.sqlite3'

@contextlib.contextmanager
def connection():
    DB.parent.mkdir(mode=0o700, exist_ok=True)
    with contextlib.closing(sqlite3.connect(DB,timeout=3)) as db, db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('''CREATE TABLE IF NOT EXISTS keys (
            id TEXT PRIMARY KEY, digest BLOB UNIQUE, label TEXT, scope TEXT,
            rpm INTEGER, expires INTEGER, last_used INTEGER, revoked INTEGER)''')
        db.execute('''CREATE TABLE IF NOT EXISTS audit (
            stamp INTEGER, action TEXT, key_id TEXT)''')
        yield db

def issue(label,scope,rpm,days,replace=None):
    if (not re.fullmatch(r'[\w.-]{1,48}',label) or scope not in ('read','refresh')
        or not 1<=rpm<=600 or not 1<=days<=365):
        raise ValueError('invalid label, scope, rate or validity')
    token='bbs_'+secrets.token_urlsafe(32)
    kid=secrets.token_hex(8)
    now=int(time.time())
    with connection() as db:
        if replace:
            revoke(db,replace)
        db.execute('INSERT INTO keys VALUES (?,?,?,?,?,?,NULL,NULL)',
                   (kid,hashlib.sha256(token.encode()).digest(),label,scope,rpm,now+days*86400))
        db.execute("INSERT INTO audit VALUES (?,'issue',?)",(now,kid))
    return kid,token

def revoke(db,kid):
    now=int(time.time())
    if db.execute('UPDATE keys SET revoked=? WHERE id=? AND revoked IS NULL',(now,kid)).rowcount!=1:
        raise ValueError('unknown or already revoked key')
    db.execute("INSERT INTO audit VALUES (?,'revoke',?)",(now,kid))

def authenticate(header):
    if not re.fullmatch(r'Bearer bbs_[A-Za-z0-9_-]{43}',header):
        return None
    digest=hashlib.sha256(header[7:].encode()).digest()
    now=int(time.time())
    with connection() as db:
        row=db.execute('SELECT id,scope,rpm,last_used FROM keys WHERE digest=? AND revoked IS NULL AND expires>?',
                       (digest,now)).fetchone()
        if row and (row[3] or 0)<now-59:
            db.execute('UPDATE keys SET last_used=? WHERE id=?',(now,row[0]))
        return row[:3] if row else None

def cli():
    if not Path('/mnt/storage').is_mount() or Path('/mnt/storage') not in DB.resolve().parents:
        sys.exit('Check the project mount')
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['issue','list','audit','revoke','rotate'])
    p.add_argument('name',nargs='?',help='label for issue or key ID for revoke/rotate')
    p.add_argument('--scope',choices=['read','refresh'],default='read')
    p.add_argument('--rpm',type=int,default=300)
    p.add_argument('--days',type=int,default=90)
    a=p.parse_args()
    with connection() as db:
        if a.action=='list':
            for row in db.execute('SELECT id,label,scope,rpm,expires,last_used,revoked FROM keys'):
                print(json.dumps(row))
            return
        if a.action=='audit':
            for row in db.execute('SELECT * FROM audit ORDER BY rowid DESC LIMIT 100'):
                print(json.dumps(row))
            return
        if not a.name:
            p.error('missing label or id')
        if a.action=='revoke':
            return revoke(db,a.name)
        if a.action=='rotate':
            old=db.execute('SELECT label,scope,rpm FROM keys WHERE id=? AND revoked IS NULL',(a.name,)).fetchone()
            if not old:
                p.error('no active key with this ID')
    if not sys.stdout.isatty():
        p.error('use an interactive terminal to receive a new key')
    result=issue(*old,a.days,replace=a.name) if a.action=='rotate' else issue(a.name,a.scope,a.rpm,a.days)
    print('ID',result[0],'\nOne-time token',result[1])

if __name__=='__main__':
    cli()
