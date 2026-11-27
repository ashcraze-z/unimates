"""Flask interface. Thin layer: every route just calls the engine."""
import functools, json, os, uuid
from flask import Flask, request, session, jsonify, send_from_directory
import db
from engine import Network
from hub import DMs, Hub

db.init(); net = Network(); dms = DMs(net); hub = Hub(net)
if os.environ.get("VERCEL") or os.environ.get("UNIMATES_SEED"):   # public demo: make sure there is something to look at
    import seed; seed.run(net, dms, hub)
app = Flask(__name__, static_folder="static")
app.secret_key = db.secret()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=80 * 1024 * 1024)
UP = os.path.join(db.DATA if os.environ.get("VERCEL") else os.path.dirname(os.path.abspath(__file__)), "uploads"); os.makedirs(UP, exist_ok=True)
EXT = {"jpg", "jpeg", "png", "gif", "webp", "mp4", "webm", "mov"}

def guard(login=True):
    def deco(f):
        @functools.wraps(f)
        def w(*a, **k):
            if login and "u" not in session: return jsonify(error="Please log in"), 401
            try: return f(*a, **k)
            except ValueError as e: return jsonify(error=str(e)), 400
        return w
    return deco

def save_files():
    out = []
    for f in request.files.getlist("media")[:4]:
        e = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if e not in EXT: raise ValueError("Only photos (jpg, png, gif, webp) and videos (mp4, webm, mov) are allowed")
        n = uuid.uuid4().hex + "." + e; f.save(os.path.join(UP, n)); out.append(n)
    return out

def save_banner():
    f = request.files.get("banner")
    if not f or not f.filename: return ""
    e = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if e not in {"jpg", "jpeg", "png", "webp", "gif"}: raise ValueError("Banner must be a jpg, png, webp or gif image")
    n = uuid.uuid4().hex + "." + e; f.save(os.path.join(UP, n)); return n

def rm(files):
    for n in files:
        try: os.remove(os.path.join(UP, n))
        except OSError: pass

@app.errorhandler(413)
def too_big(_): return jsonify(error="That upload is too large (80 MB max)"), 413

@app.get("/")
def index(): return send_from_directory("static", "index.html")

@app.get("/media/<path:n>")
@guard()
def media(n): return send_from_directory(UP, n)

@app.post("/api/signup")
@guard(False)
def signup():
    d = request.get_json(force=True)
    session["u"] = net.signup(**{k: d.get(k, "") for k in ("username", "password", "name", "programme", "year", "bio", "skills")})
    return jsonify(ok=1)

@app.post("/api/login")
@guard(False)
def login():
    d = request.get_json(force=True); session["u"] = net.login(d.get("username", ""), d.get("password", "")); return jsonify(ok=1)

@app.post("/api/logout")
def logout(): session.clear(); return jsonify(ok=1)

@app.get("/api/me")
@guard()
def me(): return jsonify(net.users[session["u"]])

@app.get("/api/feed")
@guard()
def feed(): return jsonify(posts=net.feed(session["u"], request.args.get("scope", "connections")))

@app.post("/api/post")
@guard()
def post():
    f = request.form; net.post(session["u"], f.get("body", ""), save_files(), f.get("tag", ""), f.get("vis", "")); return jsonify(ok=1)

@app.post("/api/post/<int:pid>/edit")
@guard()
def edit_post(pid):
    f = request.form; new = save_files()
    try: gone = net.edit_post(session["u"], pid, f.get("body", ""), f.get("tag", ""), f.get("vis", ""), json.loads(f.get("keep", "[]")), new)
    except ValueError: rm(new); raise
    rm(gone); return jsonify(ok=1)

@app.delete("/api/post/<int:pid>")
@guard()
def delete_post(pid): rm(net.delete_post(session["u"], pid)); return jsonify(ok=1)

@app.post("/api/post/<int:pid>/like")
@guard()
def like(pid): net.like(session["u"], pid); return jsonify(ok=1)

@app.get("/api/search")
@guard()
def search(): return jsonify(net.search(request.args.get("q", "")))

@app.get("/api/network")
@guard()
def network():
    m = session["u"]; U = net.users
    return jsonify(connections=[U[x] for x in sorted(net.adj[m])], incoming=[U[x] for x in net.inbox[m]],
                   outgoing=[U[x] for x in sorted(net.outbox[m])], suggestions=net.suggest(m))

@app.get("/api/degrees")
@guard()
def degrees(): return jsonify(net.levels(session["u"]))

@app.get("/api/user/<u>")
@guard()
def user(u):
    m = session["u"]
    if u not in net.users: raise ValueError("No such user")
    p = net.path(m, u)
    return jsonify(user=net.users[u], rel=net.rel(m, u), mutual=[net.users[x] for x in net.mutual(m, u)],
                   degree=None if p is None else len(p) - 1, path=[net.users[x] for x in p or []], posts=net.wall(m, u))

@app.post("/api/req/<action>/<u>")
@guard()
def req(action, u):
    fn = {"send": net.send, "accept": net.accept, "reject": net.reject, "cancel": net.cancel, "remove": net.remove}.get(action)
    if not fn: raise ValueError("Unknown action")
    fn(session["u"], u); return jsonify(ok=1)

@app.post("/api/profile")
@guard()
def profile():
    d = request.get_json(force=True)
    net.update_profile(session["u"], *(d.get(k, "") for k in ("name", "programme", "year", "bio", "skills"))); return jsonify(ok=1)

@app.post("/api/password")
@guard()
def password():
    d = request.get_json(force=True); net.change_password(session["u"], d.get("old", ""), d.get("new", "")); return jsonify(ok=1)

@app.post("/api/account/delete")
@guard()
def delete_account():
    me = session["u"]; net.login(me, request.get_json(force=True).get("password", ""))   # check password before touching anything
    dms.forget(me); rm(hub.forget(me)); rm(net.delete_account(me, request.get_json(force=True).get("password", ""))); session.clear(); return jsonify(ok=1)

# ---- direct messages ----
@app.get("/api/unread")
@guard()
def unread(): return jsonify(dm=dms.unread(session["u"]))

@app.get("/api/dm")
@guard()
def dm_inbox(): return jsonify(dms.inbox(session["u"]))

@app.get("/api/dm/<u>")
@guard()
def dm_thread(u): return jsonify(dms.thread(session["u"], u, request.args.get("after", 0, type=int)))

@app.post("/api/dm/<u>")
@guard()
def dm_send(u): dms.send(session["u"], u, request.get_json(force=True).get("body", "")); return jsonify(ok=1)

# ---- hub: groups ----
FIELDS = ("name", "about", "icon", "color", "pattern", "privacy", "category", "rules")

@app.get("/api/groups")
@guard()
def groups():
    m = session["u"]
    return jsonify(mine=hub.mine(m), discover=hub.discover(m, request.args.get("q", ""), request.args.get("cat", "")))

@app.post("/api/groups")
@guard()
def group_new():
    b = save_banner()
    try: gid = hub.create(session["u"], {k: request.form.get(k, "") for k in FIELDS}, b)
    except ValueError: rm([b]); raise
    return jsonify(id=gid)

@app.post("/api/groups/code")
@guard()
def group_code(): return jsonify(id=hub.join_code(session["u"], request.get_json(force=True).get("code", "")))

@app.get("/api/group/<int:gid>")
@guard()
def group_get(gid): return jsonify(group=hub.get(session["u"], gid))

@app.post("/api/group/<int:gid>/edit")
@guard()
def group_edit(gid):
    b = save_banner()
    try: old = hub.edit(session["u"], gid, {k: request.form.get(k, "") for k in FIELDS}, b, bool(request.form.get("drop")))
    except ValueError: rm([b]); raise
    rm([old] if old else []); return jsonify(ok=1)

@app.delete("/api/group/<int:gid>")
@guard()
def group_delete(gid): rm([hub.delete(session["u"], gid)]); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/join")
@guard()
def group_join(gid): hub.join(session["u"], gid); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/leave")
@guard()
def group_leave(gid): hub.leave(session["u"], gid); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/newcode")
@guard()
def group_newcode(gid): hub.new_code(session["u"], gid); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/kick/<u>")
@guard()
def group_kick(gid, u): hub.kick(session["u"], gid, u); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/role/<u>")
@guard()
def group_role(gid, u): hub.set_role(session["u"], gid, u, request.get_json(force=True).get("role", "")); return jsonify(ok=1)

@app.post("/api/group/<int:gid>/channel")
@guard()
def chan_new(gid):
    d = request.get_json(force=True); hub.add_channel(session["u"], gid, d.get("name", ""), d.get("kind", "text"), d.get("topic", "")); return jsonify(ok=1)

@app.delete("/api/group/<int:gid>/channel/<int:cid>")
@guard()
def chan_del(gid, cid): hub.del_channel(session["u"], gid, cid); return jsonify(ok=1)

@app.get("/api/group/<int:gid>/channel/<int:cid>/messages")
@guard()
def chan_msgs(gid, cid): return jsonify(messages=hub.messages(session["u"], gid, cid, request.args.get("after", 0, type=int)))

@app.post("/api/group/<int:gid>/channel/<int:cid>/messages")
@guard()
def chan_send(gid, cid): hub.send(session["u"], gid, cid, request.get_json(force=True).get("body", "")); return jsonify(ok=1)

if __name__ == "__main__":
    app.run(debug=False, threaded=False)   # single thread keeps in-memory structures consistent
