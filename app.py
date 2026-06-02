"""
Мессенджер СТАС — Flask + SQLite
Полноценный мессенджер с регистрацией, чатами, сообщениями, профилями
"""

import os
import sqlite3
import hashlib
import secrets
import json
import time
from datetime import datetime, timezone
from functools import wraps
from flask import (
    Flask, request, jsonify, render_template,
    session, redirect, url_for, g
)

# ─────────────────────────────────────────────────────────────────────────────
# Конфигурация
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "stas.db")

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.config["JSON_ENSURE_ASCII"] = False


# ─────────────────────────────────────────────────────────────────────────────
# СУБД — Инициализация и схема
# ─────────────────────────────────────────────────────────────────────────────
SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    display_name  TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,
    salt          TEXT    NOT NULL,
    avatar_color  TEXT    NOT NULL DEFAULT '#4f8ef7',
    bio           TEXT    DEFAULT '',
    online        INTEGER NOT NULL DEFAULT 0,
    last_seen     TEXT    NOT NULL DEFAULT (datetime('now')),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chats (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    type        TEXT    NOT NULL CHECK(type IN ('private','group')),
    name        TEXT,
    avatar_color TEXT   NOT NULL DEFAULT '#4f8ef7',
    created_by  INTEGER NOT NULL REFERENCES users(id),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_members (
    chat_id   INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role      TEXT    NOT NULL DEFAULT 'member' CHECK(role IN ('admin','member')),
    joined_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (chat_id, user_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    sender_id   INTEGER NOT NULL REFERENCES users(id),
    content     TEXT    NOT NULL,
    msg_type    TEXT    NOT NULL DEFAULT 'text' CHECK(msg_type IN ('text','image','file','system')),
    reply_to    INTEGER REFERENCES messages(id),
    edited      INTEGER NOT NULL DEFAULT 0,
    deleted     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS message_reads (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
    read_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (message_id, user_id)
);

CREATE TABLE IF NOT EXISTS contacts (
    owner_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (owner_id, target_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_chat  ON messages(chat_id, created_at);
CREATE INDEX IF NOT EXISTS idx_members_user   ON chat_members(user_id);
CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(sender_id);
"""


def get_db() -> sqlite3.Connection:
    """Получить соединение с БД для текущего запроса."""
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Создать все таблицы и вставить демо-данные."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    # Демо-пользователи
    demo_users = [
        ("stas",    "Стас",        "stas123",   "#4f8ef7", "Создатель этого мессенджера 👑"),
        ("anna",    "Анна",        "anna123",   "#f74f8e", "Люблю кофе и котиков ☕🐱"),
        ("maxim",   "Максим",      "maxim123",  "#4ff78e", "Backend разработчик 💻"),
        ("olga",    "Ольга",       "olga123",   "#f7c44f", "Дизайнер интерфейсов 🎨"),
        ("dmitry",  "Дмитрий",     "dmitry123", "#8e4ff7", "Геймер и стример 🎮"),
    ]

    colors = ["#4f8ef7","#f74f8e","#4ff78e","#f7c44f","#8e4ff7"]
    for i, (uname, dname, pwd, color, bio) in enumerate(demo_users):
        salt = secrets.token_hex(16)
        ph   = hashlib.sha256((pwd + salt).encode()).hexdigest()
        try:
            conn.execute(
                "INSERT INTO users (username,display_name,password_hash,salt,avatar_color,bio) VALUES (?,?,?,?,?,?)",
                (uname, dname, ph, salt, color, bio)
            )
        except sqlite3.IntegrityError:
            pass

    conn.commit()

    # Проверим чаты
    rows = conn.execute("SELECT COUNT(*) as c FROM chats").fetchone()
    if rows["c"] == 0:
        # Личный чат: Стас <-> Анна
        cur = conn.execute(
            "INSERT INTO chats(type,name,avatar_color,created_by) VALUES('private',NULL,'#4f8ef7',1)"
        )
        chat1 = cur.lastrowid
        conn.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,1,'admin')", (chat1,))
        conn.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,2,'member')", (chat1,))

        # Личный чат: Стас <-> Максим
        cur = conn.execute(
            "INSERT INTO chats(type,name,avatar_color,created_by) VALUES('private',NULL,'#4ff78e',1)"
        )
        chat2 = cur.lastrowid
        conn.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,1,'admin')", (chat2,))
        conn.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,3,'member')", (chat2,))

        # Групповой чат
        cur = conn.execute(
            "INSERT INTO chats(type,name,avatar_color,created_by) VALUES('group','Команда разработки','#8e4ff7',1)"
        )
        chat3 = cur.lastrowid
        for uid in [1,2,3,4,5]:
            role = 'admin' if uid == 1 else 'member'
            conn.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,?,?)", (chat3,uid,role))

        # Демо-сообщения
        msgs = [
            (chat1, 2, "Привет, Стас! 👋"),
            (chat1, 1, "Привет, Аня! Как дела?"),
            (chat1, 2, "Всё отлично! Тестирую новый мессенджер 😄"),
            (chat1, 1, "Круто! Напиши если что-то не работает"),
            (chat1, 2, "Обязательно! Выглядит очень красиво ❤️"),

            (chat2, 3, "Стас, посмотрел твой бэкенд — огонь 🔥"),
            (chat2, 1, "Спасибо! Старался сделать всё чисто"),
            (chat2, 3, "SQLite + Flask — классика. Уважаю"),
            (chat2, 1, "Да, просто и надёжно 👌"),

            (chat3, 1, "Всем привет! Это наш рабочий чат 🚀"),
            (chat3, 4, "Отлично, наконец-то свой мессенджер!"),
            (chat3, 5, "Буду здесь стримить прогресс 😄"),
            (chat3, 3, "Когда первый релиз, Стас?"),
            (chat3, 1, "Скоро! Работаем 💪"),
            (chat3, 2, "Ждём с нетерпением 🎉"),
        ]
        for (cid, sid, txt) in msgs:
            conn.execute(
                "INSERT INTO messages(chat_id,sender_id,content) VALUES(?,?,?)",
                (cid, sid, txt)
            )

        conn.commit()

    conn.close()
    print("✅ База данных инициализирована")


# ─────────────────────────────────────────────────────────────────────────────
# Вспомогательные функции
# ─────────────────────────────────────────────────────────────────────────────
def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256((password + salt).encode()).hexdigest()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Unauthorized"}), 401
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated


def current_user():
    db = get_db()
    return db.execute(
        "SELECT * FROM users WHERE id=?", (session["user_id"],)
    ).fetchone()


def ts():
    return datetime.now(timezone.utc).strftime("%H:%M")


def chat_display_name(chat, user_id, db):
    """Имя чата: для личных — имя собеседника."""
    if chat["type"] == "group":
        return chat["name"]
    row = db.execute("""
        SELECT u.display_name, u.avatar_color FROM users u
        JOIN chat_members cm ON cm.user_id = u.id
        WHERE cm.chat_id = ? AND u.id != ?
    """, (chat["id"], user_id)).fetchone()
    if row:
        return row["display_name"], row["avatar_color"]
    return "Неизвестный", "#888"


def get_last_message(chat_id, db):
    row = db.execute("""
        SELECT m.content, m.created_at, u.display_name
        FROM messages m JOIN users u ON u.id=m.sender_id
        WHERE m.chat_id=? AND m.deleted=0
        ORDER BY m.created_at DESC LIMIT 1
    """, (chat_id,)).fetchone()
    if not row:
        return "", ""
    t = row["created_at"][11:16]
    return row["content"], t


def unread_count(chat_id, user_id, db):
    row = db.execute("""
        SELECT COUNT(*) as c FROM messages m
        WHERE m.chat_id=? AND m.sender_id!=? AND m.deleted=0
          AND m.id NOT IN (
              SELECT message_id FROM message_reads WHERE user_id=?
          )
    """, (chat_id, user_id, user_id)).fetchone()
    return row["c"] if row else 0


# ─────────────────────────────────────────────────────────────────────────────
# Маршруты — Страницы
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("messenger"))
    return render_template("login.html")


@app.route("/messenger")
@login_required
def messenger():
    return render_template("messenger.html")


# ─────────────────────────────────────────────────────────────────────────────
# API — Аутентификация
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json()
    username     = (data.get("username") or "").strip().lower()
    display_name = (data.get("display_name") or "").strip()
    password     = data.get("password") or ""

    if not username or not display_name or not password:
        return jsonify({"error": "Заполните все поля"}), 400
    if len(username) < 3:
        return jsonify({"error": "Имя пользователя минимум 3 символа"}), 400
    if len(password) < 6:
        return jsonify({"error": "Пароль минимум 6 символов"}), 400

    colors = ["#4f8ef7","#f74f8e","#4ff78e","#f7c44f","#8e4ff7","#f74f4f","#4ff7f7"]
    color = colors[hash(username) % len(colors)]

    db = get_db()
    salt = secrets.token_hex(16)
    ph   = hash_password(password, salt)
    try:
        cur = db.execute(
            "INSERT INTO users(username,display_name,password_hash,salt,avatar_color) VALUES(?,?,?,?,?)",
            (username, display_name, ph, salt, color)
        )
        db.commit()
        session["user_id"]   = cur.lastrowid
        session["username"]  = username
        return jsonify({"ok": True, "display_name": display_name})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Имя пользователя уже занято"}), 409


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json()
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""

    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE username=?", (username,)
    ).fetchone()

    if not user:
        return jsonify({"error": "Пользователь не найден"}), 404
    if hash_password(password, user["salt"]) != user["password_hash"]:
        return jsonify({"error": "Неверный пароль"}), 401

    db.execute("UPDATE users SET online=1, last_seen=datetime('now') WHERE id=?", (user["id"],))
    db.commit()

    session["user_id"]  = user["id"]
    session["username"] = user["username"]
    return jsonify({"ok": True, "display_name": user["display_name"]})


@app.route("/api/logout", methods=["POST"])
@login_required
def api_logout():
    db = get_db()
    db.execute("UPDATE users SET online=0, last_seen=datetime('now') WHERE id=?", (session["user_id"],))
    db.commit()
    session.clear()
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
# API — Текущий пользователь
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/me")
@login_required
def api_me():
    u = current_user()
    return jsonify({
        "id":           u["id"],
        "username":     u["username"],
        "display_name": u["display_name"],
        "avatar_color": u["avatar_color"],
        "bio":          u["bio"],
        "online":       True
    })


@app.route("/api/me/update", methods=["POST"])
@login_required
def api_me_update():
    data = request.get_json()
    display_name = (data.get("display_name") or "").strip()
    bio          = (data.get("bio") or "").strip()
    if not display_name:
        return jsonify({"error": "Имя не может быть пустым"}), 400
    db = get_db()
    db.execute(
        "UPDATE users SET display_name=?, bio=? WHERE id=?",
        (display_name, bio, session["user_id"])
    )
    db.commit()
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
# API — Чаты
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/chats")
@login_required
def api_chats():
    uid = session["user_id"]
    db  = get_db()
    rows = db.execute("""
        SELECT c.* FROM chats c
        JOIN chat_members cm ON cm.chat_id = c.id
        WHERE cm.user_id = ?
        ORDER BY (
            SELECT created_at FROM messages
            WHERE chat_id=c.id AND deleted=0
            ORDER BY created_at DESC LIMIT 1
        ) DESC NULLS LAST
    """, (uid,)).fetchall()

    result = []
    for ch in rows:
        last_msg, last_time = get_last_message(ch["id"], db)
        unread = unread_count(ch["id"], uid, db)

        if ch["type"] == "private":
            partner = db.execute("""
                SELECT u.display_name, u.avatar_color, u.online FROM users u
                JOIN chat_members cm ON cm.user_id=u.id
                WHERE cm.chat_id=? AND u.id!=?
            """, (ch["id"], uid)).fetchone()
            name   = partner["display_name"] if partner else "Чат"
            color  = partner["avatar_color"]  if partner else "#888"
            online = bool(partner["online"])   if partner else False
        else:
            name   = ch["name"] or "Группа"
            color  = ch["avatar_color"]
            online = False

        result.append({
            "id":        ch["id"],
            "type":      ch["type"],
            "name":      name,
            "color":     color,
            "online":    online,
            "last_msg":  last_msg[:60] if last_msg else "",
            "last_time": last_time,
            "unread":    unread
        })

    return jsonify(result)


@app.route("/api/chats/create_private", methods=["POST"])
@login_required
def api_create_private():
    data       = request.get_json()
    target_id  = data.get("user_id")
    uid        = session["user_id"]
    db         = get_db()

    if target_id == uid:
        return jsonify({"error": "Нельзя создать чат с собой"}), 400

    # Проверяем, существует ли уже чат
    existing = db.execute("""
        SELECT c.id FROM chats c
        JOIN chat_members cm1 ON cm1.chat_id=c.id AND cm1.user_id=?
        JOIN chat_members cm2 ON cm2.chat_id=c.id AND cm2.user_id=?
        WHERE c.type='private'
    """, (uid, target_id)).fetchone()

    if existing:
        return jsonify({"chat_id": existing["id"]})

    target = db.execute("SELECT * FROM users WHERE id=?", (target_id,)).fetchone()
    if not target:
        return jsonify({"error": "Пользователь не найден"}), 404

    cur = db.execute(
        "INSERT INTO chats(type,avatar_color,created_by) VALUES('private',?,?)",
        (target["avatar_color"], uid)
    )
    chat_id = cur.lastrowid
    db.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,?,'admin')", (chat_id, uid))
    db.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,?,'member')", (chat_id, target_id))
    db.commit()
    return jsonify({"chat_id": chat_id})


@app.route("/api/chats/create_group", methods=["POST"])
@login_required
def api_create_group():
    data     = request.get_json()
    name     = (data.get("name") or "").strip()
    user_ids = data.get("user_ids", [])
    uid      = session["user_id"]
    db       = get_db()

    if not name:
        return jsonify({"error": "Введите название группы"}), 400

    colors = ["#4f8ef7","#f74f8e","#4ff78e","#f7c44f","#8e4ff7"]
    color  = colors[hash(name) % len(colors)]

    cur = db.execute(
        "INSERT INTO chats(type,name,avatar_color,created_by) VALUES('group',?,?,?)",
        (name, color, uid)
    )
    chat_id = cur.lastrowid
    db.execute("INSERT INTO chat_members(chat_id,user_id,role) VALUES(?,?,'admin')", (chat_id, uid))
    for tid in user_ids:
        if tid != uid:
            db.execute("INSERT OR IGNORE INTO chat_members(chat_id,user_id) VALUES(?,?)", (chat_id, tid))
    # Системное сообщение
    db.execute(
        "INSERT INTO messages(chat_id,sender_id,content,msg_type) VALUES(?,?,?,?)",
        (chat_id, uid, f"Группа «{name}» создана", "system")
    )
    db.commit()
    return jsonify({"chat_id": chat_id})


@app.route("/api/chats/<int:chat_id>")
@login_required
def api_chat_info(chat_id):
    uid = session["user_id"]
    db  = get_db()
    mem = db.execute(
        "SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid)
    ).fetchone()
    if not mem:
        return jsonify({"error": "Доступ запрещён"}), 403

    ch = db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
    members = db.execute("""
        SELECT u.id, u.display_name, u.avatar_color, u.online, u.bio, cm.role
        FROM users u JOIN chat_members cm ON cm.user_id=u.id
        WHERE cm.chat_id=?
    """, (chat_id,)).fetchall()

    if ch["type"] == "private":
        partner = next((m for m in members if m["id"] != uid), None)
        name  = partner["display_name"] if partner else "Чат"
        color = partner["avatar_color"]  if partner else "#888"
        online = bool(partner["online"]) if partner else False
    else:
        name   = ch["name"] or "Группа"
        color  = ch["avatar_color"]
        online = False

    return jsonify({
        "id":      ch["id"],
        "type":    ch["type"],
        "name":    name,
        "color":   color,
        "online":  online,
        "members": [
            {
                "id":           m["id"],
                "display_name": m["display_name"],
                "avatar_color": m["avatar_color"],
                "online":       bool(m["online"]),
                "bio":          m["bio"],
                "role":         m["role"]
            } for m in members
        ]
    })


# ─────────────────────────────────────────────────────────────────────────────
# API — Сообщения
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/chats/<int:chat_id>/messages")
@login_required
def api_messages(chat_id):
    uid    = session["user_id"]
    db     = get_db()
    offset = int(request.args.get("offset", 0))
    limit  = int(request.args.get("limit", 50))

    mem = db.execute(
        "SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid)
    ).fetchone()
    if not mem:
        return jsonify({"error": "Доступ запрещён"}), 403

    rows = db.execute("""
        SELECT m.*, u.display_name, u.avatar_color,
               r.content as reply_content, ru.display_name as reply_sender
        FROM messages m
        JOIN users u ON u.id = m.sender_id
        LEFT JOIN messages r ON r.id = m.reply_to
        LEFT JOIN users ru ON ru.id = r.sender_id
        WHERE m.chat_id=? AND m.deleted=0
        ORDER BY m.created_at DESC
        LIMIT ? OFFSET ?
    """, (chat_id, limit, offset)).fetchall()

    # Отмечаем прочитанными
    for row in rows:
        if row["sender_id"] != uid:
            db.execute(
                "INSERT OR IGNORE INTO message_reads(message_id,user_id) VALUES(?,?)",
                (row["id"], uid)
            )
    db.commit()

    msgs = []
    for r in reversed(rows):
        msgs.append({
            "id":           r["id"],
            "chat_id":      r["chat_id"],
            "sender_id":    r["sender_id"],
            "sender_name":  r["display_name"],
            "sender_color": r["avatar_color"],
            "content":      r["content"],
            "msg_type":     r["msg_type"],
            "edited":       bool(r["edited"]),
            "time":         r["created_at"][11:16],
            "is_mine":      r["sender_id"] == uid,
            "reply": {
                "content": r["reply_content"],
                "sender":  r["reply_sender"]
            } if r["reply_to"] else None
        })

    return jsonify(msgs)


@app.route("/api/chats/<int:chat_id>/messages", methods=["POST"])
@login_required
def api_send_message(chat_id):
    uid  = session["user_id"]
    db   = get_db()
    data = request.get_json()

    mem = db.execute(
        "SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid)
    ).fetchone()
    if not mem:
        return jsonify({"error": "Доступ запрещён"}), 403

    content  = (data.get("content") or "").strip()
    reply_to = data.get("reply_to")
    if not content:
        return jsonify({"error": "Пустое сообщение"}), 400

    cur = db.execute(
        "INSERT INTO messages(chat_id,sender_id,content,reply_to) VALUES(?,?,?,?)",
        (chat_id, uid, content, reply_to)
    )
    msg_id = cur.lastrowid
    db.execute(
        "INSERT OR IGNORE INTO message_reads(message_id,user_id) VALUES(?,?)",
        (msg_id, uid)
    )
    db.commit()

    u = current_user()
    return jsonify({
        "id":           msg_id,
        "sender_id":    uid,
        "sender_name":  u["display_name"],
        "sender_color": u["avatar_color"],
        "content":      content,
        "msg_type":     "text",
        "edited":       False,
        "time":         datetime.now().strftime("%H:%M"),
        "is_mine":      True
    })


@app.route("/api/messages/<int:msg_id>", methods=["PUT"])
@login_required
def api_edit_message(msg_id):
    uid  = session["user_id"]
    db   = get_db()
    data = request.get_json()
    content = (data.get("content") or "").strip()

    row = db.execute("SELECT * FROM messages WHERE id=?", (msg_id,)).fetchone()
    if not row or row["sender_id"] != uid:
        return jsonify({"error": "Нет доступа"}), 403
    if not content:
        return jsonify({"error": "Пустое сообщение"}), 400

    db.execute(
        "UPDATE messages SET content=?, edited=1, updated_at=datetime('now') WHERE id=?",
        (content, msg_id)
    )
    db.commit()
    return jsonify({"ok": True, "content": content})


@app.route("/api/messages/<int:msg_id>", methods=["DELETE"])
@login_required
def api_delete_message(msg_id):
    uid = session["user_id"]
    db  = get_db()

    row = db.execute("SELECT * FROM messages WHERE id=?", (msg_id,)).fetchone()
    if not row or row["sender_id"] != uid:
        return jsonify({"error": "Нет доступа"}), 403

    db.execute("UPDATE messages SET deleted=1 WHERE id=?", (msg_id,))
    db.commit()
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
# API — Поиск пользователей
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/users/search")
@login_required
def api_search_users():
    q   = (request.args.get("q") or "").strip().lower()
    uid = session["user_id"]
    db  = get_db()

    if not q:
        rows = db.execute(
            "SELECT id,username,display_name,avatar_color,online,bio FROM users WHERE id!=? LIMIT 20",
            (uid,)
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT id,username,display_name,avatar_color,online,bio FROM users
               WHERE id!=? AND (lower(username) LIKE ? OR lower(display_name) LIKE ?)
               LIMIT 20""",
            (uid, f"%{q}%", f"%{q}%")
        ).fetchall()

    return jsonify([{
        "id":           r["id"],
        "username":     r["username"],
        "display_name": r["display_name"],
        "avatar_color": r["avatar_color"],
        "online":       bool(r["online"]),
        "bio":          r["bio"]
    } for r in rows])


# ─────────────────────────────────────────────────────────────────────────────
# Polling — проверка новых сообщений (вместо WebSocket)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/chats/<int:chat_id>/poll")
@login_required
def api_poll(chat_id):
    """Вернуть сообщения новее указанного id."""
    uid      = session["user_id"]
    db       = get_db()
    since_id = int(request.args.get("since", 0))

    mem = db.execute(
        "SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid)
    ).fetchone()
    if not mem:
        return jsonify([])

    rows = db.execute("""
        SELECT m.*, u.display_name, u.avatar_color
        FROM messages m JOIN users u ON u.id=m.sender_id
        WHERE m.chat_id=? AND m.id>? AND m.deleted=0
        ORDER BY m.id ASC LIMIT 50
    """, (chat_id, since_id)).fetchall()

    for row in rows:
        if row["sender_id"] != uid:
            db.execute(
                "INSERT OR IGNORE INTO message_reads(message_id,user_id) VALUES(?,?)",
                (row["id"], uid)
            )
    db.commit()

    return jsonify([{
        "id":           r["id"],
        "sender_id":    r["sender_id"],
        "sender_name":  r["display_name"],
        "sender_color": r["avatar_color"],
        "content":      r["content"],
        "msg_type":     r["msg_type"],
        "edited":       bool(r["edited"]),
        "time":         r["created_at"][11:16],
        "is_mine":      r["sender_id"] == uid
    } for r in rows])


# ─────────────────────────────────────────────────────────────────────────────
# Запуск
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    print("🚀 Стас мессенджер запущен на http://localhost:5000")
    app.run(debug=True, host="0.0.0.0", port=5000, use_reloader=False)
