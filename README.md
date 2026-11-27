# UNIMATES
Student networking app for Chanakya University (DSA mini project).

## Run
```
pip install -r requirements.txt
python seed.py     # optional: 3 demo users (aarav, diya, kabir), password: password123
python app.py      # http://127.0.0.1:5000
```
Structure: `engine.py` (all DSA, no Flask) | `db.py` (SQLite storage + password hashing) | `app.py` (REST API) | `static/index.html` (UI).

## DSA used
| Feature | Structure / algorithm | Why | Cost |
|---|---|---|---|
| User lookup | Hash table (dict) | Direct access by username | O(1) |
| Network | Graph, adjacency lists (neighbour sets) | Sparse graph, O(1) edge test | O(V+E) space |
| Degree + shortest chain | BFS with parent map | Unweighted graph, first hit = fewest hops | O(V+E) |
| Mutual connections | Set intersection | Compare two adjacency lists | O(min(deg a, deg b)) |
| People you may know | Friends-of-friends + Jaccard | Rank by neighbourhood overlap | O(sum of neighbour degrees) |
| Pending requests | Queue (deque) | Oldest request first | O(1) enqueue/dequeue |
| Home feed | Min-heap k-way merge (heapq.merge) | Merge k sorted lists lazily | O(n log k) |
| Name search | Trie | Prefix search as you type | O(L + matches) |
| Passwords | PBKDF2-SHA256, random salt per user | Never store plain text | 200k rounds |

SQLite only stores data. On start, everything is loaded into these structures and all computation runs in memory.

## New in this version
- Full-width 3-column home, edit posts, photo/video uploads (saved in `uploads/`), tags, visibility, likes, Campus feed
- Degrees page: BFS level map of 1st/2nd/3rd degree connections
- Profile: edit details, change password, delete account

## Messages, Hub and Settings
- **Messages**: one-to-one chat between connected users (`hub.py` → `DMs`). One thread per pair in a hash table keyed by the sorted pair; unread counts walk back from the newest message and stop early.
- **Hub**: create or join groups with channels, announcement channels, roles (owner / admin / member), banner (image or pattern + colour), icon, category, public or invite-code access (`hub.py` → `Hub`). Membership is a bipartite graph held as two hash tables; Discover ranks by how many of your connections are inside (set intersection) using `heapq.nlargest`.
- **Settings**: theme, accent colour, font, corner style, density, reduced motion, default post visibility (saved per device), plus profile, password and account.

## Deploy
**Vercel** (demo): `npm i -g vercel && vercel --prod` from this folder. Set env var `SECRET_KEY` to any long random string. Vercel is serverless, so SQLite and uploads live in `/tmp` and reset on cold starts; the demo accounts (password `password123`) are re-created automatically.
**Persistent hosting** (Render, Railway, Fly): the `Procfile` runs `gunicorn app:app --workers 1 --threads 1` (one worker keeps the in-memory structures consistent). Set `UNIMATES_SEED=1` to load demo data.
