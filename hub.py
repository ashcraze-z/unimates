"""Direct messages + the Hub (groups). Same rule as engine.py: SQLite stores, memory computes."""
import heapq, re, secrets, time
import db
from engine import Trie

HEX = re.compile(r"#[0-9a-fA-F]{6}")
RANK = {"owner": 0, "admin": 1, "member": 2}          # lower = more power
CATS = ("Study", "Projects", "Hackathon", "Clubs", "Sports", "Arts", "Social", "Other")
PATTERNS = ("solid", "dots", "stripes", "grid", "rings")


class DMs:
    """One thread per pair of people, stored in a hash table keyed by the sorted pair."""
    def __init__(s, net):
        s.net = net; s.th = {}; s.peers = {}          # th: (a,b) -> [messages in time order]; peers: user -> set of chat partners
        for r in db.q("SELECT id,a,b,body,ts,seen FROM dms ORDER BY id"): s._put(dict(r))

    @staticmethod
    def key(a, b): return (a, b) if a < b else (b, a)

    def _put(s, m):
        s.th.setdefault(s.key(m["a"], m["b"]), []).append(m)
        s.peers.setdefault(m["a"], set()).add(m["b"]); s.peers.setdefault(m["b"], set()).add(m["a"])

    def send(s, me, to, body):
        body = body.strip()[:1000]
        if not body: raise ValueError("Type a message first")
        if to not in s.net.users: raise ValueError("No such user")
        if to not in s.net.adj[me]: raise ValueError("You can only message people you're connected with")
        ts = time.time(); i = db.run("INSERT INTO dms(a,b,body,ts,seen) VALUES(?,?,?,?,0)", me, to, body, ts)
        s._put(dict(id=i, a=me, b=to, body=body, ts=ts, seen=0))

    def _unseen(s, me, other):
        n = 0
        for m in reversed(s.th.get(s.key(me, other), [])):     # unseen messages are always the newest ones, so stop early
            if m["a"] == other:
                if m["seen"]: break
                n += 1
        return n

    def thread(s, me, other, after=0):
        if other not in s.net.users: raise ValueError("No such user")
        L = s.th.get(s.key(me, other), [])
        if s._unseen(me, other):
            for m in reversed(L):
                if m["a"] == other:
                    if m["seen"]: break
                    m["seen"] = 1
            db.run("UPDATE dms SET seen=1 WHERE a=? AND b=? AND seen=0", other, me)
        return dict(messages=[dict(id=m["id"], mine=m["a"] == me, body=m["body"], ts=m["ts"]) for m in L[-200:] if m["id"] > after],
                    can_send=other in s.net.adj[me], user=s.net.users[other])

    def inbox(s, me):
        U = s.net.users; chats = []
        for p in s.peers.get(me, ()):
            if p not in U: continue
            m = s.th[s.key(me, p)][-1]
            chats.append(dict(user=U[p], last=m["body"][:90], ts=m["ts"], mine=m["a"] == me, unread=s._unseen(me, p)))
        chats.sort(key=lambda c: -c["ts"])
        return dict(chats=chats, fresh=[U[x] for x in sorted(s.net.adj[me] - s.peers.get(me, set()))])

    def unread(s, me): return sum(s._unseen(me, p) for p in s.peers.get(me, ()) if p in s.net.users)

    def forget(s, me):
        for p in s.peers.pop(me, set()):
            s.th.pop(s.key(me, p), None); s.peers.get(p, set()).discard(me)
        db.run("DELETE FROM dms WHERE a=? OR b=?", me, me)


class Hub:
    """Groups. Membership is a bipartite graph (people <-> groups) kept as two hash tables:
    mem[group] = {person: role} and of[person] = {groups}. Both directions are O(1)."""
    def __init__(s, net):
        s.net = net; s.g = {}; s.mem = {}; s.of = {}; s.ch = {}; s.msgs = {}; s.codes = {}; s.trie = Trie()
        for r in db.q("SELECT * FROM grps ORDER BY id"): s._add(dict(r))
        for r in db.q("SELECT gid,u,role FROM gmembers ORDER BY ts"):
            if r["gid"] in s.g and r["u"] in net.users: s.mem[r["gid"]][r["u"]] = r["role"]; s.of.setdefault(r["u"], set()).add(r["gid"])
        for r in db.q("SELECT id,gid,name,kind,topic FROM gchannels ORDER BY id"):
            if r["gid"] in s.g: s.ch[r["gid"]].append(dict(r)); s.msgs[r["id"]] = []
        for r in db.q("SELECT id,cid,author,body,ts FROM gmsgs ORDER BY id"):
            if r["cid"] in s.msgs: s.msgs[r["cid"]].append(dict(r)); s.g[s._gid(r["cid"])]["last"] = r["ts"]

    def _gid(s, cid): return next(g for g, L in s.ch.items() if any(c["id"] == cid for c in L))

    def _add(s, g):
        g.setdefault("last", g["ts"]); i = g["id"]
        s.g[i] = g; s.mem[i] = {}; s.ch[i] = []; s.codes[g["code"]] = i
        for w in g["name"].split(): s.trie.insert(w, i)

    def _g(s, gid):
        if gid not in s.g: raise ValueError("No such group")
        return s.g[gid]

    def _admin(s, gid, me):
        s._g(gid)
        if s.mem[gid].get(me) not in ("owner", "admin"): raise ValueError("Only admins can do that")

    def _member(s, gid, u, role):
        s.mem[gid][u] = role; s.of.setdefault(u, set()).add(gid)
        db.run("INSERT OR REPLACE INTO gmembers VALUES(?,?,?,?)", gid, u, role, time.time())

    def _unmember(s, gid, u):
        s.mem[gid].pop(u, None); s.of.get(u, set()).discard(gid)
        db.run("DELETE FROM gmembers WHERE gid=? AND u=?", gid, u)

    def _clean(s, f):
        name = " ".join(f.get("name", "").split())[:40]
        if len(name) < 2: raise ValueError("Group name needs at least 2 characters")
        col = f.get("color", "")
        return dict(name=name, about=f.get("about", "").strip()[:300], icon=(f.get("icon", "").strip() or name[0].upper())[:8],
                    color=col if HEX.fullmatch(col) else "#2b4fe0", pattern=f.get("pattern") if f.get("pattern") in PATTERNS else "dots",
                    privacy="private" if f.get("privacy") == "private" else "public",
                    category=f.get("category") if f.get("category") in CATS else "Other", rules=f.get("rules", "").strip()[:600])

    # ---- groups ----
    def create(s, me, f, banner=""):
        if len(s.of.get(me, ())) >= 40: raise ValueError("You've reached the limit of 40 groups")
        c = s._clean(f); ts = time.time(); code = secrets.token_hex(3).upper()
        gid = db.run("INSERT INTO grps(name,about,icon,color,banner,pattern,privacy,category,rules,owner,code,ts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     c["name"], c["about"], c["icon"], c["color"], banner, c["pattern"], c["privacy"], c["category"], c["rules"], me, code, ts)
        s._add(dict(c, id=gid, banner=banner, owner=me, code=code, ts=ts)); s._member(gid, me, "owner")
        s.add_channel(me, gid, "general", "text", "Say hi and talk about anything")
        s.add_channel(me, gid, "announcements", "announce", "Updates from the admins")
        return gid

    def view(s, gid, me, full=False):
        g = s.g[gid]; M = s.mem[gid]; U = s.net.users; mine = s.net.adj[me]
        small, big = (M, mine) if len(M) < len(mine) else (mine, M)
        fr = [u for u in small if u in big and u != me]                       # your connections who are in this group
        v = {k: g[k] for k in ("id", "name", "about", "icon", "color", "banner", "pattern", "privacy", "category", "rules", "owner", "ts")}
        v.update(role=M.get(me), members=len(M), friends=len(fr), friend_names=[U[u]["name"].split()[0] for u in fr[:3]], owner_name=U[g["owner"]]["name"])
        if M.get(me) in ("owner", "admin"): v["code"] = g["code"]
        if full:
            v["people"] = sorted([dict(username=u, name=U[u]["name"], role=r) for u, r in M.items()], key=lambda x: (RANK[x["role"]], x["name"].lower()))
            if me in M: v["channels"] = s.ch[gid]
        return v

    def get(s, me, gid):
        g = s._g(gid)
        if g["privacy"] == "private" and me not in s.mem[gid]: raise ValueError("No such group")
        return s.view(gid, me, True)

    def mine(s, me): return [s.view(g, me) for g in sorted(s.of.get(me, ()), key=lambda x: -s.g[x]["last"])]

    def discover(s, me, q="", cat="", k=40):
        """Public groups you're not in, best first: most of your connections inside, then most members (heap, O(n log k))."""
        q = q.strip().lower(); t = q.split()[0] if q else ""
        pool = s.trie.prefix(t) if t else set(s.g)
        ok = lambda i: (i in s.g and s.g[i]["privacy"] == "public" and me not in s.mem[i] and (not cat or s.g[i]["category"] == cat)
                        and (not q or q in s.g[i]["name"].lower()))
        return heapq.nlargest(k, [s.view(i, me) for i in pool if ok(i)], key=lambda v: (v["friends"], v["members"], v["ts"]))

    def join(s, me, gid):
        g = s._g(gid)
        if me in s.mem[gid]: raise ValueError("You're already in this group")
        if g["privacy"] == "private": raise ValueError("This group is invite-only. Ask an admin for the invite code")
        s._member(gid, me, "member")

    def join_code(s, me, code):
        gid = s.codes.get(code.strip().upper())
        if gid is None: raise ValueError("That invite code doesn't match any group")
        if me in s.mem[gid]: raise ValueError("You're already in this group")
        s._member(gid, me, "member"); return gid

    def leave(s, me, gid):
        s._g(gid)
        if s.mem[gid].get(me) is None: raise ValueError("You're not in this group")
        if s.mem[gid][me] == "owner": raise ValueError("Owners can't leave. Delete the group instead, or make someone else the owner first")
        s._unmember(gid, me)

    def edit(s, me, gid, f, banner="", drop=False):
        s._admin(gid, me); g = s.g[gid]; c = s._clean(f); old = g["banner"]
        new = banner or ("" if drop else old)
        g.update(c, banner=new)
        for w in c["name"].split(): s.trie.insert(w, gid)
        db.run("UPDATE grps SET name=?,about=?,icon=?,color=?,banner=?,pattern=?,privacy=?,category=?,rules=? WHERE id=?",
               c["name"], c["about"], c["icon"], c["color"], new, c["pattern"], c["privacy"], c["category"], c["rules"], gid)
        return old if old and old != new else ""

    def new_code(s, me, gid):
        s._admin(gid, me); g = s.g[gid]; s.codes.pop(g["code"], None)
        g["code"] = secrets.token_hex(3).upper(); s.codes[g["code"]] = gid
        db.run("UPDATE grps SET code=? WHERE id=?", g["code"], gid)

    def _drop(s, gid):
        for c in s.ch.pop(gid, []): s.msgs.pop(c["id"], None)
        for u in s.mem.pop(gid, {}): s.of.get(u, set()).discard(gid)
        s.codes.pop(s.g.pop(gid)["code"], None)
        for t in ("gmsgs WHERE gid=?", "gchannels WHERE gid=?", "gmembers WHERE gid=?"): db.run("DELETE FROM " + t, gid)
        db.run("DELETE FROM grps WHERE id=?", gid)

    def delete(s, me, gid):
        g = s._g(gid)
        if s.mem[gid].get(me) != "owner": raise ValueError("Only the owner can delete a group")
        b = g["banner"]; s._drop(gid); return b

    # ---- people ----
    def kick(s, me, gid, u):
        s._admin(gid, me); M = s.mem[gid]
        if u not in M or u == me: raise ValueError("Pick another member")
        if RANK[M[me]] >= RANK[M[u]]: raise ValueError("You can't remove someone with the same or a higher role")
        s._unmember(gid, u)

    def set_role(s, me, gid, u, role):
        s._g(gid); M = s.mem[gid]
        if M.get(me) != "owner": raise ValueError("Only the owner can change roles")
        if u not in M or u == me or role not in ("admin", "member", "owner"): raise ValueError("Pick another member")
        if role == "owner": M[me] = "admin"; s.g[gid]["owner"] = u; db.run("UPDATE gmembers SET role='admin' WHERE gid=? AND u=?", gid, me); db.run("UPDATE grps SET owner=? WHERE id=?", u, gid)
        M[u] = role; db.run("UPDATE gmembers SET role=? WHERE gid=? AND u=?", role, gid, u)

    # ---- channels & messages ----
    def add_channel(s, me, gid, name, kind="text", topic=""):
        s._admin(gid, me); n = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24]
        if len(n) < 2: raise ValueError("Channel names need at least 2 letters or numbers")
        if len(s.ch[gid]) >= 12: raise ValueError("A group can have up to 12 channels")
        if any(c["name"] == n for c in s.ch[gid]): raise ValueError("That channel already exists")
        kind = "announce" if kind == "announce" else "text"; topic = topic.strip()[:80]
        i = db.run("INSERT INTO gchannels(gid,name,kind,topic) VALUES(?,?,?,?)", gid, n, kind, topic)
        s.ch[gid].append(dict(id=i, name=n, kind=kind, topic=topic)); s.msgs[i] = []

    def del_channel(s, me, gid, cid):
        s._admin(gid, me)
        if len(s.ch[gid]) <= 1: raise ValueError("A group needs at least one channel")
        if not any(c["id"] == cid for c in s.ch[gid]): raise ValueError("No such channel")
        s.ch[gid] = [c for c in s.ch[gid] if c["id"] != cid]; s.msgs.pop(cid, None)
        db.run("DELETE FROM gmsgs WHERE cid=?", cid); db.run("DELETE FROM gchannels WHERE id=?", cid)

    def _chan(s, me, gid, cid):
        s._g(gid)
        if me not in s.mem[gid]: raise ValueError("Join this group to see its channels")
        c = next((c for c in s.ch[gid] if c["id"] == cid), None)
        if not c: raise ValueError("No such channel")
        return c

    def messages(s, me, gid, cid, after=0):
        s._chan(me, gid, cid); U = s.net.users; M = s.mem[gid]
        return [dict(m, name=U[m["author"]]["name"] if m["author"] in U else "Someone", role=M.get(m["author"], "member"))
                for m in s.msgs[cid][-100:] if m["id"] > after]

    def send(s, me, gid, cid, body):
        c = s._chan(me, gid, cid); body = body.strip()[:1000]
        if not body: raise ValueError("Type a message first")
        if c["kind"] == "announce" and s.mem[gid][me] == "member": raise ValueError("Only admins can post in this channel")
        ts = time.time(); i = db.run("INSERT INTO gmsgs(cid,gid,author,body,ts) VALUES(?,?,?,?,?)", cid, gid, me, body, ts)
        s.msgs[cid].append(dict(id=i, cid=cid, author=me, body=body, ts=ts)); s.g[gid]["last"] = ts

    def forget(s, me):
        """Account deletion: hand owned groups to the next person (or delete if empty), drop memberships and messages."""
        files = []
        for gid in list(s.of.get(me, ())):
            M = s.mem[gid]
            if M.get(me) == "owner":
                rest = [u for u in M if u != me]
                if not rest: files.append(s.g[gid]["banner"]); s._drop(gid); continue
                heir = next((u for u in rest if M[u] == "admin"), rest[0])
                M[heir] = "owner"; s.g[gid]["owner"] = heir
                db.run("UPDATE gmembers SET role='owner' WHERE gid=? AND u=?", gid, heir); db.run("UPDATE grps SET owner=? WHERE id=?", heir, gid)
            s._unmember(gid, me)
        for cid in list(s.msgs): s.msgs[cid] = [m for m in s.msgs[cid] if m["author"] != me]
        db.run("DELETE FROM gmsgs WHERE author=?", me); s.of.pop(me, None)
        return [f for f in files if f]
