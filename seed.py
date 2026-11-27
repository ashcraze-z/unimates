"""Demo data: python seed.py  (all demo passwords: password123). Safe to run more than once."""
import db, engine
from hub import DMs, Hub

def run(n, dms=None, hub=None):
    P = [("aarav", "Aarav Mehta", "CSAI", 2, "Building a campus cab-pool app", "Python, Flask"),
         ("diya", "Diya Rao", "CSAI", 3, "Into graph algorithms and ML", "Python, NumPy"),
         ("kabir", "Kabir Shah", "ECE", 2, "Embedded systems tinkerer", "C, Arduino")]
    for u in P:
        if u[0] not in n.users: n.signup(u[0], "password123", *u[1:])
    for a, b in [("aarav", "diya"), ("diya", "kabir")]:       # aarav -> diya -> kabir: kabir is a 2nd degree connection of aarav
        if n.rel(a, b) == "none": n.send(a, b); n.accept(b, a)
    if not any(n.posts.values()):
        for a, t, tag in [("diya", "Implemented BFS for shortest chains in our network project. Queue + parent map is all you need.", "Project"),
                          ("kabir", "Anyone has spare ESP32 boards for the weekend hackathon?", "Hackathon"),
                          ("aarav", "Looking for two teammates for a campus cab-pool app. Python or React.", "Question")]:
            n.post(a, t, (), tag, "public")
    if dms and not dms.th:
        dms.send("aarav", "diya", "Saw your BFS post. Want to pair on the degrees page?"); dms.send("diya", "aarav", "Sure, I'm free after 4 today.")
    if hub and not hub.g:
        a = hub.create("diya", dict(name="DSA Study Circle", about="Weekly problem sessions, mock interviews and doubt clearing.", icon="🌳", color="#2b4fe0",
                                    pattern="grid", privacy="public", category="Study", rules="Be kind. No spoilers for ongoing contests. Share your approach, not just code."))
        b = hub.create("kabir", dict(name="Hackathon Hub", about="Find teammates, share ideas, book hardware before the weekend rush.", icon="🛠️", color="#d2432a",
                                     pattern="stripes", privacy="public", category="Hackathon", rules="Post what you need and what you can offer."))
        hub.create("aarav", dict(name="Cab-pool Core Team", about="Private space for the cab-pool project.", icon="🚕", color="#1d7a4a",
                                 pattern="dots", privacy="private", category="Projects"))
        hub.join("aarav", a); hub.join("aarav", b); hub.join("diya", b)
        for gid, who, text in [(a, "diya", "Welcome! First session is Thursday: graphs and BFS."), (a, "aarav", "Can we cover Dijkstra too?"),
                               (b, "kabir", "Hardware table is open. DM me if you need ESP32 boards."), (b, "diya", "I'm looking for a frontend person for the weekend.")]:
            hub.send(who, gid, hub.ch[gid][0]["id"], text)
        hub.send("diya", a, hub.ch[a][1]["id"], "Pinned: sessions run 5 to 6pm in the library annex.")

if __name__ == "__main__":
    db.init(); n = engine.Network(); run(n, DMs(n), Hub(n))
    print("Seeded demo users, a chat and 3 groups. Log in as aarav / password123")
