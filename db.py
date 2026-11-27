"""Persistence only. SQLite stores data; no graph logic is done here."""
import sqlite3, hashlib, os
# On Vercel only /tmp is writable (and it is wiped between cold starts), so data goes there.
DATA = "/tmp" if os.environ.get("VERCEL") else "."
DB = os.path.join(DATA, "unimates.db")

def _c():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def init():
    with _c() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY,name TEXT,programme TEXT,year INT,bio TEXT,skills TEXT,salt BLOB,pwd BLOB);
        CREATE TABLE IF NOT EXISTS edges(a TEXT,b TEXT,PRIMARY KEY(a,b));
        CREATE TABLE IF NOT EXISTS requests(sender TEXT,receiver TEXT,ts REAL,PRIMARY KEY(sender,receiver));
        CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY AUTOINCREMENT,author TEXT,body TEXT,ts REAL);
        CREATE TABLE IF NOT EXISTS likes(pid INT,u TEXT,PRIMARY KEY(pid,u));
        CREATE TABLE IF NOT EXISTS dms(id INTEGER PRIMARY KEY AUTOINCREMENT,a TEXT,b TEXT,body TEXT,ts REAL,seen INT DEFAULT 0);
        CREATE TABLE IF NOT EXISTS grps(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,about TEXT,icon TEXT,color TEXT,banner TEXT,pattern TEXT,privacy TEXT,category TEXT,rules TEXT,owner TEXT,code TEXT,ts REAL);
        CREATE TABLE IF NOT EXISTS gmembers(gid INT,u TEXT,role TEXT,ts REAL,PRIMARY KEY(gid,u));
        CREATE TABLE IF NOT EXISTS gchannels(id INTEGER PRIMARY KEY AUTOINCREMENT,gid INT,name TEXT,kind TEXT,topic TEXT);
        CREATE TABLE IF NOT EXISTS gmsgs(id INTEGER PRIMARY KEY AUTOINCREMENT,cid INT,gid INT,author TEXT,body TEXT,ts REAL);""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(posts)")}   # upgrade old databases in place
        for n, d in (("media", "TEXT DEFAULT '[]'"), ("tag", "TEXT DEFAULT 'General'"), ("vis", "TEXT DEFAULT 'public'"), ("edited", "REAL")):
            if n not in cols: c.execute(f"ALTER TABLE posts ADD COLUMN {n} {d}")

def q(sql, *a):
    with _c() as c: return c.execute(sql, a).fetchall()

def run(sql, *a):
    with _c() as c: return c.execute(sql, a).lastrowid

def hash_pw(pw, salt):
    # PBKDF2-HMAC-SHA256, 200k rounds, unique random salt per user. Plain passwords are never stored.
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)

def secret():
    if os.environ.get("SECRET_KEY"): return os.environ["SECRET_KEY"].encode()   # set this on Vercel so sessions survive cold starts
    p = os.path.join(DATA, ".secret")
    if not os.path.exists(p): open(p, "wb").write(os.urandom(32))
    return open(p, "rb").read()
