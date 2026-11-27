"""UNIMATES core engine. All DSA lives here, independent of Flask.
SQLite only stores data; every computation runs on the in-memory structures below."""
import heapq, hmac, itertools, json, os, re, time
from collections import deque
import db

class Trie:
    """Prefix tree: name/username search-as-you-type in O(L + matches)."""
    def __init__(s): s.root = {}
    def insert(s, word, user):
        n = s.root
        for ch in word.lower(): n = n.setdefault(ch, {})
        n.setdefault("$", set()).add(user)
    def prefix(s, p):
        n = s.root
        for ch in p.lower():
            if ch not in n: return set()
            n = n[ch]
        out, stack = set(), [n]
        while stack:                      # iterative DFS to collect every word below the prefix
            for k, v in stack.pop().items():
                if k == "$": out |= v
                else: stack.append(v)
        return out

class Network:
    def __init__(s):
        s.users = {}    # HASH TABLE: username -> profile, O(1) lookup
        s.adj = {}      # ADJACENCY LIST (neighbour sets): accepted connections = undirected edges
        s.inbox = {}    # QUEUE (FIFO) of pending requests per receiver
        s.outbox = {}   # directed edges sender -> receiver while pending
        s.posts = {}    # per-user posts, oldest -> newest (already time-sorted)
        s.trie = Trie(); s.likes = {}   # likes: post id -> set of users, O(1) toggle
        for r in db.q("SELECT username,name,programme,year,bio,skills FROM users"): s._add(dict(r))
        for r in db.q("SELECT a,b FROM edges"): s.adj[r["a"]].add(r["b"]); s.adj[r["b"]].add(r["a"])
        for r in db.q("SELECT sender,receiver FROM requests ORDER BY ts"):
            s.inbox[r["receiver"]].append(r["sender"]); s.outbox[r["sender"]].add(r["receiver"])
        for r in db.q("SELECT id,author,body,ts,media,tag,vis,edited FROM posts ORDER BY ts"):
            p = dict(r); p["media"] = json.loads(p["media"] or "[]"); s.posts[p["author"]].append(p)
        for r in db.q("SELECT pid,u FROM likes"): s.likes.setdefault(r["pid"], set()).add(r["u"])

    def _add(s, u):
        k = u["username"]
        s.users[k] = u; s.adj[k] = set(); s.inbox[k] = deque(); s.outbox[k] = set(); s.posts[k] = []
        for w in [k] + u["name"].split(): s.trie.insert(w, k)

    # ---- accounts ----
    def signup(s, username, password, name, programme="", year=1, bio="", skills=""):
        k = username.strip().lower()
        if not re.fullmatch(r"[a-z0-9_]{3,20}", k): raise ValueError("Username must be 3-20 letters, numbers or _")
        if k in s.users: raise ValueError("That username is taken")
        if len(password) < 8: raise ValueError("Password needs at least 8 characters")
        if not name.strip(): raise ValueError("Please enter your name")
        salt = os.urandom(16)
        u = dict(username=k, name=name.strip()[:60], programme=programme.strip()[:60],
                 year=int(year or 1), bio=bio.strip()[:200], skills=skills.strip()[:120])
        db.run("INSERT INTO users VALUES(?,?,?,?,?,?,?,?)", k, u["name"], u["programme"], u["year"],
               u["bio"], u["skills"], salt, db.hash_pw(password, salt))
        s._add(u); return k

    def login(s, username, password):
        k = username.strip().lower(); r = db.q("SELECT salt,pwd FROM users WHERE username=?", k)
        if not r or not hmac.compare_digest(db.hash_pw(password, r[0]["salt"]), r[0]["pwd"]):
            raise ValueError("Wrong username or password")
        return k

    # ---- connections ----
    def rel(s, a, b):
        if a == b: return "self"
        if b in s.adj[a]: return "connected"
        if b in s.outbox[a]: return "sent"
        if a in s.outbox[b]: return "received"
        return "none"

    def send(s, a, b):
        if b not in s.users: raise ValueError("No such user")
        r = s.rel(a, b)
        if r == "received": return s.accept(a, b)   # they already asked us: connect instantly
        if r != "none": raise ValueError("Request not possible")
        s.inbox[b].append(a); s.outbox[a].add(b)
        db.run("INSERT INTO requests VALUES(?,?,?)", a, b, time.time())

    def _clear(s, sender, receiver):
        s.inbox[receiver].remove(sender); s.outbox[sender].discard(receiver)
        db.run("DELETE FROM requests WHERE sender=? AND receiver=?", sender, receiver)

    def accept(s, me, sender):
        if s.rel(me, sender) != "received": raise ValueError("No such request")
        s._clear(sender, me); s.adj[me].add(sender); s.adj[sender].add(me)
        db.run("INSERT INTO edges VALUES(?,?)", me, sender)

    def reject(s, me, sender):
        if s.rel(me, sender) != "received": raise ValueError("No such request")
        s._clear(sender, me)

    def cancel(s, me, to):
        if s.rel(me, to) != "sent": raise ValueError("No such request")
        s._clear(me, to)

    def remove(s, a, b):
        if b not in s.adj[a]: raise ValueError("Not connected")
        s.adj[a].discard(b); s.adj[b].discard(a)
        db.run("DELETE FROM edges WHERE (a=? AND b=?) OR (a=? AND b=?)", a, b, b, a)

    def mutual(s, a, b): return sorted(s.adj[a] & s.adj[b])    # set intersection

    def suggest(s, me, k=8):
        """People you may know: friends-of-friends ranked by Jaccard = |N(a)∩N(c)| / |N(a)∪N(c)|."""
        mine = s.adj[me]; skip = mine | s.outbox[me] | set(s.inbox[me]) | {me}
        cand = {c for f in mine for c in s.adj[f]} - skip
        score = lambda c: len(mine & s.adj[c]) / len(mine | s.adj[c])
        out = sorted(cand, key=lambda c: (-score(c), c))[:k]
        if len(out) < k: out += sorted(set(s.users) - skip - set(out))[:k - len(out)]   # new users: show campus
        return [dict(s.users[c], mutual=len(mine & s.adj[c])) for c in out]

    def path(s, a, b):
        """BFS: fewest hops = degree of connection; parent pointers rebuild one shortest chain."""
        prev, q = {a: None}, deque([a])
        while q:
            x = q.popleft()
            if x == b: break
            for y in s.adj[x]:
                if y not in prev: prev[y] = x; q.append(y)
        if b not in prev: return None
        p = []
        while b is not None: p.append(b); b = prev[b]
        return p[::-1]

    # ---- degrees of connection ----
    def levels(s, me):
        """One BFS from me labels every reachable person with their degree (hops) and the person they were reached through."""
        d, via, q = {me: 0}, {}, deque([me])
        while q:
            x = q.popleft()
            for y in sorted(s.adj[x]):
                if y not in d: d[y] = d[x] + 1; via[y] = x; q.append(y); 
        out = {}
        for u, k in d.items():
            if k: out.setdefault(k, []).append(dict(s.users[u], via=via[u], via_name=s.users[via[u]]["name"]))
        return dict(levels=[dict(degree=k, users=sorted(v, key=lambda x: x["name"])) for k, v in sorted(out.items())],
                    none=[s.users[u] for u in sorted(set(s.users) - set(d))])

    # ---- posts & feed ----
    TAGS = ("General", "Project", "Question", "Hackathon", "Event", "Resource")
    def view(s, p, me):
        L = s.likes.get(p["id"], ())
        return dict(p, name=s.users[p["author"]]["name"], likes=len(L), liked=me in L)

    def _opts(s, tag, vis): return (tag if tag in s.TAGS else "General", vis if vis in ("public", "connections") else "public")

    def post(s, me, body, media=(), tag="", vis=""):
        body = body.strip()[:500]
        if not body and not media: raise ValueError("Write something or add a photo or video first")
        tag, vis = s._opts(tag, vis); ts = time.time(); media = list(media)
        i = db.run("INSERT INTO posts(author,body,ts,media,tag,vis) VALUES(?,?,?,?,?,?)", me, body, ts, json.dumps(media), tag, vis)
        s.posts[me].append(dict(id=i, author=me, body=body, ts=ts, media=media, tag=tag, vis=vis, edited=None))

    def edit_post(s, me, pid, body, tag, vis, keep, new):
        p = next((p for p in s.posts[me] if p["id"] == pid), None)
        if not p: raise ValueError("You can only edit your own posts")
        body = body.strip()[:500]; gone = [m for m in p["media"] if m not in keep]
        media = [m for m in p["media"] if m in keep] + list(new)
        if not body and not media: raise ValueError("A post needs some text or media")
        tag, vis = s._opts(tag, vis); p.update(body=body, media=media, tag=tag, vis=vis, edited=time.time())
        db.run("UPDATE posts SET body=?,media=?,tag=?,vis=?,edited=? WHERE id=?", body, json.dumps(media), tag, vis, p["edited"], pid)
        return gone

    def delete_post(s, me, pid):
        for i, p in enumerate(s.posts[me]):
            if p["id"] == pid:
                del s.posts[me][i]; s.likes.pop(pid, None)
                db.run("DELETE FROM posts WHERE id=?", pid); db.run("DELETE FROM likes WHERE pid=?", pid); return p["media"]
        raise ValueError("You can only delete your own posts")

    def like(s, me, pid):
        if not db.q("SELECT 1 FROM posts WHERE id=?", pid): raise ValueError("No such post")
        L = s.likes.setdefault(pid, set())
        if me in L: L.discard(me); db.run("DELETE FROM likes WHERE pid=? AND u=?", pid, me)
        else: L.add(me); db.run("INSERT INTO likes VALUES(?,?)", pid, me)

    def feed(s, me, scope="connections", limit=50):
        """Heap-based k-way merge of sorted post lists, newest first: O(n log k). Campus scope merges everyone's public posts."""
        users = set(s.users) if scope == "campus" else s.adj[me] | {me}
        ok = lambda p: p["vis"] == "public" or p["author"] == me or p["author"] in s.adj[me]
        merged = heapq.merge(*[reversed(s.posts[u]) for u in users], key=lambda p: -p["ts"])
        return [s.view(p, me) for p in itertools.islice(filter(ok, merged), limit)]

    def wall(s, me, u):
        ok = u == me or u in s.adj[me]
        return [s.view(p, me) for p in reversed(s.posts[u]) if p["vis"] == "public" or ok]

    def search(s, text):
        text = text.strip()
        return [s.users[u] for u in sorted(s.trie.prefix(text)) if u in s.users][:8] if text else []

    # ---- account settings ----
    def update_profile(s, me, name, programme, year, bio, skills):
        if not name.strip(): raise ValueError("Name can't be empty")
        s.users[me].update(name=name.strip()[:60], programme=programme.strip()[:60], year=int(year or 1), bio=bio.strip()[:200], skills=skills.strip()[:120])
        u = s.users[me]; db.run("UPDATE users SET name=?,programme=?,year=?,bio=?,skills=? WHERE username=?", u["name"], u["programme"], u["year"], u["bio"], u["skills"], me)
        for w in u["name"].split(): s.trie.insert(w, me)

    def change_password(s, me, old, new):
        s.login(me, old)
        if len(new) < 8: raise ValueError("New password needs at least 8 characters")
        if new == old: raise ValueError("New password must be different")
        salt = os.urandom(16); db.run("UPDATE users SET salt=?,pwd=? WHERE username=?", salt, db.hash_pw(new, salt), me)

    def delete_account(s, me, pw):
        s.login(me, pw)
        for f in s.adj.pop(me): s.adj[f].discard(me)
        for o in s.outbox.pop(me): s.inbox[o].remove(me)
        for x in s.inbox.pop(me): s.outbox[x].discard(me)
        files = [m for p in s.posts.pop(me) for m in p["media"]]; s.users.pop(me)
        db.run("DELETE FROM likes WHERE u=? OR pid IN (SELECT id FROM posts WHERE author=?)", me, me)
        for t in ("edges WHERE a=? OR b=?", "requests WHERE sender=? OR receiver=?"): db.run("DELETE FROM " + t, me, me)
        db.run("DELETE FROM posts WHERE author=?", me); db.run("DELETE FROM users WHERE username=?", me); return files
