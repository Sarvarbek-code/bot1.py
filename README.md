"""
Community Helper - Single-file Flask web application

Purpose:
A community-focused web app to help people: create and join events, post resources (food, shelter,
skills), register as volunteers, track donations, and contact organizers. Designed to be
run locally or deployed to a small server. Uses SQLite for storage and simple session-based
authentication. All templates are embedded as strings so the app is a single file.

Run: python community_helper.py
Requirements: Flask
    pip install Flask

Note: This is a starting point — for production, use secure password hashing, CSRF protection,
email verification, and a real web server.

License: MIT
"""

from datetime import datetime
import sqlite3
import os
import re
from functools import wraps
from flask import (
    Flask,
    g,
    render_template_string,
    request,
    redirect,
    url_for,
    session,
    flash,
    send_file,
    abort,
)

# ---------------------- Configuration ----------------------
DATABASE = os.path.join(os.path.dirname(__file__), "community_helper.db")
SECRET_KEY = os.environ.get("CH_SECRET", "dev-secret-key-change-this")
DEBUG = True

app = Flask(__name__)
app.config.from_object(__name__)
app.secret_key = SECRET_KEY

# ---------------------- Database helpers ----------------------

def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    cursor = db.cursor()
    cursor.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        display_name TEXT,
        email TEXT,
        is_admin INTEGER DEFAULT 0,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT,
        location TEXT,
        start_time TEXT,
        end_time TEXT,
        created_by INTEGER,
        created_at TEXT,
        FOREIGN KEY(created_by) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS volunteers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER,
        user_id INTEGER,
        message TEXT,
        signed_at TEXT,
        FOREIGN KEY(event_id) REFERENCES events(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS resources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        type TEXT,
        description TEXT,
        contact TEXT,
        location TEXT,
        created_by INTEGER,
        created_at TEXT,
        FOREIGN KEY(created_by) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS donations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        donor_name TEXT,
        amount REAL,
        method TEXT,
        message TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        email TEXT,
        subject TEXT,
        message TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS news (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        content TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS settings (
        k TEXT PRIMARY KEY,
        v TEXT
    );
    """)
    db.commit()

    # Create a default admin user if not present
    try:
        cursor.execute("SELECT id FROM users WHERE username = ?", ("admin",))
        if cursor.fetchone() is None:
            cursor.execute(
                "INSERT INTO users (username,password,display_name,is_admin,created_at) VALUES (?,?,?,?,?)",
                ("admin", "admin", "Administrator", 1, datetime.utcnow().isoformat()),
            )
            db.commit()
    except sqlite3.DatabaseError:
        pass


# ---------------------- Utility functions ----------------------

def query_db(query, args=(), one=False):
    cur = get_db().execute(query, args)
    rv = cur.fetchall()
    cur.close()
    return (rv[0] if rv else None) if one else rv


def execute_db(query, args=()):
    db = get_db()
    cur = db.cursor()
    cur.execute(query, args)
    db.commit()
    return cur.lastrowid


def sanitize_html(text: str) -> str:
    """Very simple sanitizer to remove <script> tags and javascript: urls.
    For production use a proper sanitizer like Bleach.
    """
    if not text:
        return text
    text = re.sub(r"<\s*script.*?>.*?<\s*/\s*script\s*>", "", text, flags=re.I | re.S)
    text = re.sub(r"javascript:", "", text, flags=re.I)
    return text


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Iltimos, tizimga kiring.")
            return redirect(url_for("login", next=request.url))
        return f(*args, **kwargs)

    return decorated_function


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Iltimos, avval tizimga kiring.")
            return redirect(url_for("login"))
        user = get_current_user()
        if not user or not user["is_admin"]:
            abort(403)
        return f(*args, **kwargs)

    return decorated_function


def get_current_user():
    if "user_id" not in session:
        return None
    return query_db("SELECT * FROM users WHERE id = ?", (session["user_id"],), one=True)


# ---------------------- Templates ----------------------
# For simplicity templates are embedded as strings. In a real app use template files.

BASE_HTML = """
<!doctype html>
<html lang="uz">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{{ title or 'Community Helper' }}</title>
    <style>
        body{font-family: Arial, sans-serif; max-width: 900px; margin: 0 auto;padding:20px}
        header{display:flex;justify-content:space-between;align-items:center}
        nav a{margin-right:10px}
        .flash{background:#fffbdd;padding:10px;border:1px solid #ffd36b;margin:10px 0}
        .card{border:1px solid #ddd;padding:12px;margin:10px 0;border-radius:6px}
        form div{margin-bottom:8px}
        input[type=text],input[type=password],textarea,select{width:100%;padding:8px}
        .small{font-size:0.9em;color:#666}
        footer{margin-top:30px;color:#444; border-top:1px solid #eee;padding-top:12px}
    </style>
</head>
<body>
<header>
    <h1><a href="{{ url_for('index') }}">Community Helper</a></h1>
    <nav>
        <a href="{{ url_for('index') }}">Bosh sahifa</a>
        <a href="{{ url_for('events') }}">Tadbirlar</a>
        <a href="{{ url_for('resources') }}">Resurslar</a>
        <a href="{{ url_for('donate') }}">Xayriya</a>
        <a href="{{ url_for('news_list') }}">Yangiliklar</a>
        <a href="{{ url_for('contact') }}">Kontakt</a>
        {% if current_user %}
            <span class="small">Salom, {{ current_user['display_name'] or current_user['username'] }}</span>
            <a href="{{ url_for('logout') }}">Chiqish</a>
        {% else %}
            <a href="{{ url_for('login') }}">Kirish</a>
            <a href="{{ url_for('register') }}">Ro'yxatdan o'tish</a>
        {% endif %}
    </nav>
</header>
{% with messages = get_flashed_messages() %}
  {% if messages %}
    <div class="flash">{% for m in messages %}<div>{{ m }}</div>{% endfor %}</div>
  {% endif %}
{% endwith %}
<main>
    {% block content %}{% endblock %}
</main>
<footer>
    <p>Community Helper — foyda keltiradigan ochiq manba dastur. &copy; {{ year }}</p>
</footer>
</body>
</html>
"""

INDEX_HTML = """
{% extends 'base' %}
{% block content %}
<div class="card">
    <h2>Community Helper ga xush kelibsiz</h2>
    <p>Bu platforma mahalliy jamoalarga yordam berish, tadbirlar tashkil qilish, resurslarni ulashish
    va xayriya yig'ish uchun mo'ljallangan.</p>
    <p class="small">Tez kanal: <a href="{{ url_for('events') }}">Tadbirlar</a> — <a href="{{ url_for('resources') }}">Resurslar</a> — <a href="{{ url_for('donate') }}">Xayriya</a></p>
</div>

<div class="card">
    <h3>Yaqin tadbirlar</h3>
    {% if events %}
        <ul>
        {% for e in events %}
            <li><a href="{{ url_for('view_event', event_id=e['id']) }}">{{ e['title'] }}</a> — {{ e['start_time'] }}</li>
        {% endfor %}
        </ul>
    {% else %}
        <p>Hozircha tadbirlar yo'q. <a href="{{ url_for('create_event') }}">Yangi tadbir qo'shish</a>.</p>
    {% endif %}
</div>

<div class="card">
    <h3>So'nggi resurslar</h3>
    {% if resources %}
        <ul>
        {% for r in resources %}
            <li><a href="{{ url_for('view_resource', resource_id=r['id']) }}">{{ r['title'] }}</a> — {{ r['type'] }}</li>
        {% endfor %}
        </ul>
    {% else %}
        <p>Hozircha resurslar yo'q.</p>
    {% endif %}
</div>
{% endblock %}
"""

# We'll use a small template loader by mapping names to strings
TEMPLATES = {
    "base": BASE_HTML,
    "index": INDEX_HTML,
}


def render(name, **context):
    # Always inject current user and year
    context.setdefault("current_user", get_current_user())
    context.setdefault("year", datetime.utcnow().year)
    # Flask's render_template_string can use multiple templates if we supply a dict
    env = dict(TEMPLATES)
    # Build a template that declares the base templates
    template = env.get(name)
    if template is None:
        return "Template not found"
    return render_template_string(template, **context)


# ---------------------- Routes ----------------------

@app.route("/")
def index():
    events = query_db("SELECT id,title,start_time FROM events ORDER BY start_time LIMIT 5")
    resources = query_db("SELECT id,title,type FROM resources ORDER BY created_at DESC LIMIT 5")
    return render("index", events=events, resources=resources)


# ---------------------- Authentication ----------------------

@app.route("/register", methods=["GET", "POST"]) 
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        display_name = request.form.get("display_name", "").strip()
        email = request.form.get("email", "").strip()
        if not username or not password:
            flash("Foydalanuvchi nomi va parol kerak")
            return redirect(url_for("register"))
        try:
            execute_db(
                "INSERT INTO users (username,password,display_name,email,created_at) VALUES (?,?,?,?,?)",
                (username, password, display_name, email, datetime.utcnow().isoformat()),
            )
            flash("Ro'yxatdan muvaffaqiyatli o'tdingiz. Endi tizimga kiring.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Bunday foydalanuvchi nomi allaqachon mavjud")
            return redirect(url_for("register"))
    return render_template_string(
        '''{% extends 'base' %}{% block content %}
        <h2>Ro'yxatdan o'tish</h2>
        <form method="post">
            <div><label>Foydalanuvchi nomi</label><input name="username" required></div>
            <div><label>Parol</label><input name="password" type="password" required></div>
            <div><label>Ism (ko'rsatish uchun)</label><input name="display_name"></div>
            <div><label>Email</label><input name="email"></div>
            <div><button type="submit">Ro'yxatdan o'tish</button></div>
        </form>
        {% endblock %}'''
    )


@app.route("/login", methods=["GET", "POST"]) 
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        user = query_db("SELECT * FROM users WHERE username = ? AND password = ?", (username, password), one=True)
        if user:
            session["user_id"] = user["id"]
            flash("Tizimga muvaffaqiyatli kirdingiz")
            nxt = request.args.get("next") or url_for("index")
            return redirect(nxt)
        flash("Noto'g'ri foydalanuvchi nomi yoki parol")
    return render_template_string(
        '''{% extends 'base' %}{% block content %}
        <h2>Kirish</h2>
        <form method="post">
            <div><label>Foydalanuvchi nomi</label><input name="username" required></div>
            <div><label>Parol</label><input name="password" type="password" required></div>
            <div><button type="submit">Kirish</button></div>
        </form>
        {% endblock %}'''
    )


@app.route("/logout")
def logout():
    session.pop("user_id", None)
    flash("Siz muvaffaqiyatli chiqdingiz")
    return redirect(url_for("index"))


# ---------------------- Events ----------------------

@app.route("/events")
def events():
    all_events = query_db("SELECT e.*, u.display_name AS author FROM events e LEFT JOIN users u ON e.created_by=u.id ORDER BY start_time ASC")
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Tadbirlar</h2>
        <a href='{{ url_for("create_event") }}'>Yangi tadbir qo'shish</a>
        {% for e in events %}
            <div class='card'>
                <h3><a href='{{ url_for("view_event", event_id=e['id']) }}'>{{ e['title'] }}</a></h3>
                <p class='small'>{{ e['start_time'] }} — {{ e['location'] }} | Tashkilotchi: {{ e['author'] }}</p>
                <p>{{ e['description'][:250] }}</p>
            </div>
        {% else %}
            <p>Hozircha tadbirlar mavjud emas.</p>
        {% endfor %}
        {% endblock %}
        """,
        events=all_events,
    )


@app.route("/events/create", methods=["GET", "POST"])
@login_required
def create_event():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = sanitize_html(request.form.get("description", "").strip())
        location = request.form.get("location", "").strip()
        start_time = request.form.get("start_time", "").strip()
        end_time = request.form.get("end_time", "").strip()
        if not title:
            flash("Tadbir uchun nom kiriting")
            return redirect(url_for("create_event"))
        execute_db(
            "INSERT INTO events (title,description,location,start_time,end_time,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
            (title, description, location, start_time, end_time, session["user_id"], datetime.utcnow().isoformat()),
        )
        flash("Tadbir yaratildi")
        return redirect(url_for("events"))
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Yangi tadbir</h2>
        <form method='post'>
            <div><label>Sarlavha</label><input name='title' required></div>
            <div><label>Tavsif</label><textarea name='description'></textarea></div>
            <div><label>Joylashuv</label><input name='location'></div>
            <div><label>Boshlanish (masalan: 2025-12-31 10:00)</label><input name='start_time'></div>
            <div><label>Tugash</label><input name='end_time'></div>
            <div><button type='submit'>Yaratish</button></div>
        </form>
        {% endblock %}
        """
    )


@app.route("/events/<int:event_id>")
def view_event(event_id):
    e = query_db("SELECT e.*, u.display_name AS author FROM events e LEFT JOIN users u ON e.created_by=u.id WHERE e.id = ?", (event_id,), one=True)
    if not e:
        abort(404)
    volunteers = query_db("SELECT v.*, u.display_name FROM volunteers v LEFT JOIN users u ON v.user_id=u.id WHERE v.event_id=?", (event_id,))
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>{{ e['title'] }}</h2>
        <p class='small'>{{ e['start_time'] }} — {{ e['location'] }} | Tashkilotchi: {{ e['author'] }}</p>
        <div>{{ e['description'] }}</div>
        <h3>Ko'ngillilar ({{ volunteers|length }})</h3>
        <ul>
            {% for v in volunteers %}
                <li>{{ v['display_name'] }} — {{ v['message'] }} ({{ v['signed_at'] }})</li>
            {% endfor %}
        </ul>
        {% if current_user %}
        <h3>Ko'ngilli bo'ling</h3>
        <form method='post' action='{{ url_for("join_event", event_id=e["id"]) }}'>
            <div><label>Xabar (ixtiyoriy)</label><input name='message'></div>
            <div><button type='submit'>Qo'shilaman</button></div>
        </form>
        {% else %}
            <p>Qo'shilish uchun <a href='{{ url_for("login") }}'>kiring</a>.</p>
        {% endif %}
        {% endblock %}
        """,
        e=e,
        volunteers=volunteers,
    )


@app.route("/events/<int:event_id>/join", methods=["POST"]) 
@login_required
def join_event(event_id):
    message = sanitize_html(request.form.get("message", "").strip())
    execute_db(
        "INSERT INTO volunteers (event_id,user_id,message,signed_at) VALUES (?,?,?,?)",
        (event_id, session["user_id"], message, datetime.utcnow().isoformat()),
    )
    flash("Siz tadbirga muvaffaqiyatli qo'shildingiz")
    return redirect(url_for("view_event", event_id=event_id))


# ---------------------- Resources ----------------------

@app.route("/resources")
def resources():
    resources = query_db("SELECT r.*, u.display_name FROM resources r LEFT JOIN users u ON r.created_by=u.id ORDER BY created_at DESC")
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Resurslar</h2>
        <a href='{{ url_for("create_resource") }}'>Resurs qo'shish</a>
        {% for r in resources %}
            <div class='card'>
                <h3><a href='{{ url_for("view_resource", resource_id=r['id']) }}'>{{ r['title'] }}</a></h3>
                <p class='small'>{{ r['type'] }} — {{ r['location'] }} | Qo'shgan: {{ r['display_name'] }}</p>
                <p>{{ r['description'][:200] }}</p>
            </div>
        {% else %}
            <p>Hozircha resurslar mavjud emas.</p>
        {% endfor %}
        {% endblock %}
        """,
        resources=resources,
    )


@app.route("/resources/create", methods=["GET", "POST"]) 
@login_required
def create_resource():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        rtype = request.form.get("type", "").strip()
        description = sanitize_html(request.form.get("description", "").strip())
        contact = request.form.get("contact", "").strip()
        location = request.form.get("location", "").strip()
        if not title:
            flash("Resurs uchun sarlavha kiriting")
            return redirect(url_for("create_resource"))
        execute_db(
            "INSERT INTO resources (title,type,description,contact,location,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
            (title, rtype, description, contact, location, session["user_id"], datetime.utcnow().isoformat()),
        )
        flash("Resurs qo'shildi")
        return redirect(url_for("resources"))
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Yangi resurs</h2>
        <form method='post'>
            <div><label>Sarlavha</label><input name='title' required></div>
            <div><label>Turi (masalan: oziq-ovqat, boshpana, xizmatlar)</label><input name='type'></div>
            <div><label>Tavsif</label><textarea name='description'></textarea></div>
            <div><label>Kontakt ma'lumot</label><input name='contact'></div>
            <div><label>Joylashuv</label><input name='location'></div>
            <div><button type='submit'>Qo'shish</button></div>
        </form>
        {% endblock %}
        """
    )


@app.route("/resources/<int:resource_id>")
def view_resource(resource_id):
    r = query_db("SELECT r.*, u.display_name FROM resources r LEFT JOIN users u ON r.created_by=u.id WHERE r.id = ?", (resource_id,), one=True)
    if not r:
        abort(404)
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>{{ r['title'] }}</h2>
        <p class='small'>{{ r['type'] }} — {{ r['location'] }} | Qo'shgan: {{ r['display_name'] }}</p>
        <div>{{ r['description'] }}</div>
        <p><strong>Kontakt:</strong> {{ r['contact'] }}</p>
        {% endblock %}
        """,
        r=r,
    )


# ---------------------- Donations ----------------------

@app.route("/donate", methods=["GET", "POST"]) 
def donate():
    if request.method == "POST":
        donor_name = request.form.get("donor_name", "").strip()
        amount = request.form.get("amount", "").strip()
        method = request.form.get("method", "").strip()
        message = sanitize_html(request.form.get("message", "").strip())
        try:
            amount_val = float(amount)
        except ValueError:
            flash("Iltimos, to'g'ri summani kiriting")
            return redirect(url_for("donate"))
        execute_db(
            "INSERT INTO donations (donor_name,amount,method,message,created_at) VALUES (?,?,?,?,?)",
            (donor_name, amount_val, method, message, datetime.utcnow().isoformat()),
        )
        flash("Xayriyangiz uchun rahmat")
        return redirect(url_for("donate"))
    donations = query_db("SELECT * FROM donations ORDER BY created_at DESC LIMIT 20")
    total = query_db("SELECT SUM(amount) as total FROM donations", (), one=True)
    total_amount = total["total"] if total and total["total"] else 0
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Xayriya</h2>
        <form method='post'>
            <div><label>Ism (ixtiyoriy)</label><input name='donor_name'></div>
            <div><label>Summasi (son)</label><input name='amount' required></div>
            <div><label>To'lov usuli (naqd, bank, elektron)</label><input name='method'></div>
            <div><label>Izoh</label><input name='message'></div>
            <div><button type='submit'>Xayriya qilish</button></div>
        </form>
        <h3>So'nggi xayriyalar (so'nggi 20)</h3>
        <p>Umumiy yig'gan summa: {{ total_amount }}</p>
        <ul>
        {% for d in donations %}
            <li>{{ d['donor_name'] or 'Anonim' }} — {{ d['amount'] }} — {{ d['created_at'] }}</li>
        {% endfor %}
        </ul>
        {% endblock %}
        """,
        donations=donations,
        total_amount=total_amount,
    )


# ---------------------- News & Messages ----------------------

@app.route("/news")
def news_list():
    news = query_db("SELECT * FROM news ORDER BY created_at DESC LIMIT 20")
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Yangiliklar</h2>
        {% if current_user and current_user['is_admin'] %}
            <a href='{{ url_for('create_news') }}'>Yangilik qo'shish</a>
        {% endif %}
        {% for n in news %}
            <div class='card'>
                <h3>{{ n['title'] }}</h3>
                <p class='small'>{{ n['created_at'] }}</p>
                <div>{{ n['content'][:400] }}</div>
            </div>
        {% endfor %}
        {% endblock %}
        """,
        news=news,
    )


@app.route("/news/create", methods=["GET", "POST"]) 
@admin_required
def create_news():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = sanitize_html(request.form.get("content", "").strip())
        if not title:
            flash("Sarlavha kerak")
            return redirect(url_for("create_news"))
        execute_db(
            "INSERT INTO news (title,content,created_at) VALUES (?,?,?)",
            (title, content, datetime.utcnow().isoformat()),
        )
        flash("Yangilik qo'shildi")
        return redirect(url_for("news_list"))
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Yangilik qo'shish</h2>
        <form method='post'>
            <div><label>Sarlavha</label><input name='title' required></div>
            <div><label>Matn</label><textarea name='content'></textarea></div>
            <div><button type='submit'>Qo'shish</button></div>
        </form>
        {% endblock %}
        """
    )


@app.route("/contact", methods=["GET", "POST"]) 
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        subject = request.form.get("subject", "").strip()
        message = sanitize_html(request.form.get("message", "").strip())
        execute_db(
            "INSERT INTO messages (name,email,subject,message,created_at) VALUES (?,?,?,?,?)",
            (name, email, subject, message, datetime.utcnow().isoformat()),
        )
        flash("Xabaringiz jo'natildi. Tez orada javob beramiz.")
        return redirect(url_for("contact"))
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Kontakt</h2>
        <form method='post'>
            <div><label>Ismingiz</label><input name='name'></div>
            <div><label>Email</label><input name='email'></div>
            <div><label>Mavzu</label><input name='subject'></div>
            <div><label>Xabar</label><textarea name='message'></textarea></div>
            <div><button type='submit'>Jo'natish</button></div>
        </form>
        {% endblock %}
        """
    )


# ---------------------- Admin: manage users/messages ----------------------

@app.route("/admin")
@admin_required
def admin_index():
    users = query_db("SELECT * FROM users ORDER BY created_at DESC")
    messages = query_db("SELECT * FROM messages ORDER BY created_at DESC LIMIT 50")
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Admin panel</h2>
        <h3>Foydalanuvchilar</h3>
        <ul>{% for u in users %}<li>{{ u['id'] }}: {{ u['username'] }} ({{ u['display_name'] }})</li>{% endfor %}</ul>
        <h3>So'rovlar (messages)</h3>
        <ul>{% for m in messages %}<li>{{ m['created_at'] }} - {{ m['name'] }} - {{ m['subject'] }} - {{ m['email'] }}</li>{% endfor %}</ul>
        {% endblock %}
        """,
        users=users,
        messages=messages,
    )


# ---------------------- Search ----------------------

@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        qlike = f"%{q}%"
        results = query_db(
            "SELECT 'event' as type, id, title as title, start_time as meta FROM events WHERE title LIKE ? OR description LIKE ? UNION SELECT 'resource' as type, id, title, type FROM resources WHERE title LIKE ? OR description LIKE ? UNION SELECT 'news' as type, id, title, created_at FROM news WHERE title LIKE ? OR content LIKE ? ORDER BY title LIMIT 50",
            (qlike, qlike, qlike, qlike, qlike, qlike),
        )
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Qidiruv</h2>
        <form method='get'>
            <input name='q' value='{{ request.args.get("q","") }}' placeholder='Kalit so'z...'>
            <button type='submit'>Qidirish</button>
        </form>
        {% if results %}
            <h3>Topilmalar</h3>
            <ul>
            {% for r in results %}
                <li>{{ r['type'] }} - <a href='#'>{{ r['title'] }}</a> - {{ r['meta'] }}</li>
            {% endfor %}
            </ul>
        {% endif %}
        {% endblock %}
        """,
        results=results,
    )


# ---------------------- Export/Utilities ----------------------

@app.route("/export/events.csv")
@admin_required
def export_events_csv():
    rows = query_db("SELECT * FROM events ORDER BY start_time")
    import io
    si = io.StringIO()
    si.write("id,title,description,location,start_time,end_time,created_by,created_at\n")
    for r in rows:
        line = ','.join('"' + (str(r[c]).replace('"', '""') if r[c] is not None else '') + '"' for c in ["id","title","description","location","start_time","end_time","created_by","created_at"])
        si.write(line + "\n")
    si.seek(0)
    return send_file(
        io.BytesIO(si.getvalue().encode('utf-8')),
        as_attachment=True,
        download_name="events.csv",
        mimetype='text/csv',
    )


@app.route("/stats")
def stats():
    total_events = query_db("SELECT COUNT(*) as c FROM events", (), one=True)["c"]
    total_resources = query_db("SELECT COUNT(*) as c FROM resources", (), one=True)["c"]
    total_users = query_db("SELECT COUNT(*) as c FROM users", (), one=True)["c"]
    total_donations = query_db("SELECT SUM(amount) as s FROM donations", (), one=True)["s"] or 0
    # Small chart approximation using ASCII bars
    bars = {
        'events': int(min(total_events, 50)),
        'resources': int(min(total_resources, 50)),
        'users': int(min(total_users, 50)),
    }
    return render_template_string(
        """{% extends 'base' %}{% block content %}
        <h2>Statistika</h2>
        <ul>
            <li>Tadbirlar: {{ total_events }}</li>
            <li>Resurslar: {{ total_resources }}</li>
            <li>Foydalanuvchilar: {{ total_users }}</li>
            <li>Umumiy xayriya: {{ total_donations }}</li>
        </ul>
        <h3>Vizual (oddiy)</h3>
        <pre>
Events:    {{ '#' * bars['events'] }}
Resources: {{ '#' * bars['resources'] }}
Users:     {{ '#' * bars['users'] }}
        </pre>
        {% endblock %}
        """,
        total_events=total_events,
        total_resources=total_resources,
        total_users=total_users,
        total_donations=total_donations,
        bars=bars,
    )


# ---------------------- Initialization endpoint ----------------------
@app.route('/init')
def initialize():
    # Danger: in production protect this
    init_db()
    return "Database initialized"


# ---------------------- Error handlers ----------------------

@app.errorhandler(403)
def forbidden(e):
    return render_template_string("{% extends 'base' %}{% block content %}<h2>403 - Ruxsat yo'q</h2>{% endblock %}"), 403


@app.errorhandler(404)
def not_found(e):
    return render_template_string("{% extends 'base' %}{% block content %}<h2>404 - Topilmadi</h2>{% endblock %}"), 404


# ---------------------- Helper: CLI create sample data ----------------------

def create_sample_data():
    # Creates sample users, events, resources, donations for testing
    try:
        execute_db("INSERT INTO users (username,password,display_name,email,created_at) VALUES (?,?,?,?,?)", ("alice", "alice", "Alice", "alice@example.com", datetime.utcnow().isoformat()))
    except sqlite3.IntegrityError:
        pass
    try:
        execute_db("INSERT INTO users (username,password,display_name,email,created_at) VALUES (?,?,?,?,?)", ("bob", "bob", "Bob", "bob@example.com", datetime.utcnow().isoformat()))
    except sqlite3.IntegrityError:
        pass
    u_alice = query_db("SELECT id FROM users WHERE username = ?", ("alice",), one=True)
    u_bob = query_db("SELECT id FROM users WHERE username = ?", ("bob",), one=True)
    if u_alice and u_bob:
        # events
        execute_db("INSERT INTO events (title,description,location,start_time,end_time,created_by,created_at) VALUES (?,?,?,?,?,?,?)", (
            "Mahalla tozalash aksiyasi",
            "Hamjamiyat bo'lib mahallani tozalaymiz.",
            "Markaziy maydon",
            (datetime.utcnow()).isoformat(),
            (datetime.utcnow()).isoformat(),
            u_alice['id'],
            datetime.utcnow().isoformat(),
        ))
        execute_db("INSERT INTO resources (title,type,description,contact,location,created_by,created_at) VALUES (?,?,?,?,?,?,?)", (
            "Bepul non tarqatish",
            "Oziq-ovqat",
            "Kam ta'minlangan oilalarga bepul non tarqatish.",
            "+998901234567",
            "Mahalla markazi",
            u_bob['id'],
            datetime.utcnow().isoformat(),
        ))
        execute_db("INSERT INTO donations (donor_name,amount,method,message,created_at) VALUES (?,?,?,?,?)", (
            "Anonim",
            50.0,
            "naqd",
            "Jamoaga yordam",
            datetime.utcnow().isoformat(),
        ))


# ---------------------- Main ----------------------

if __name__ == '__main__':
    if not os.path.exists(DATABASE):
        print("Initializing database...")
        init_db()
        create_sample_data()
    app.run(host='0.0.0.0', port=5000, debug=DEBUG)
