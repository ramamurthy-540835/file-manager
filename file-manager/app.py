import datetime
import json
import os
import re
import time
import uuid
from functools import wraps

from flask import (Flask, request, redirect, url_for, flash, session,
                   render_template_string)
import google.auth
from google.auth.transport import requests as google_requests
from google.cloud import storage
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret")

BUCKET_NAME = os.environ["BUCKET_NAME"]
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "futuregenai-2027")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
NOTES_PREFIX = "_notes/"
CHATS_PREFIX = "_chats/"
USERS_BLOB = "_app/users.json"
TOPICS_BLOB = "_app/topics.json"
CATEGORIES = ["Prompt", "Code", "Instructions", "X Post", "Idea", "Other"]
VISIBILITIES = ("public", "private")

client = storage.Client()
bucket = client.bucket(BUCKET_NAME)

_ai_client = None


def ai_client():
    global _ai_client
    if _ai_client is None:
        from google import genai as ggenai
        _ai_client = ggenai.Client(vertexai=True, project=PROJECT_ID,
                                   location="global")
    return _ai_client

# ---------------------------------------------------------------- users

def load_users():
    blob = bucket.blob(USERS_BLOB)
    if not blob.exists():
        users = {}
        if ADMIN_PASSWORD:
            users[ADMIN_USER] = {
                "pw": generate_password_hash(ADMIN_PASSWORD),
                "display": "Admin", "role": "admin",
            }
            save_users(users)
        return users
    return json.loads(blob.download_as_bytes())


def save_users(users):
    bucket.blob(USERS_BLOB).upload_from_string(
        json.dumps(users), content_type="application/json")


def current_user():
    u = session.get("user")
    if not u:
        return None
    users = load_users()
    if u not in users:
        session.clear()
        return None
    return {"name": u, "display": users[u].get("display", u),
            "role": users[u].get("role", "user")}


def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not current_user():
            return redirect(url_for("login"))
        return f(*a, **k)
    return w


def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        u = current_user()
        if not u:
            return redirect(url_for("login"))
        if u["role"] != "admin":
            flash("Admin only.")
            return redirect(url_for("index"))
        return f(*a, **k)
    return w

# ---------------------------------------------------------------- topics

def load_topics():
    blob = bucket.blob(TOPICS_BLOB)
    if not blob.exists():
        return []
    return json.loads(blob.download_as_bytes())


def save_topics(topics):
    bucket.blob(TOPICS_BLOB).upload_from_string(
        json.dumps(topics), content_type="application/json")

# ---------------------------------------------------------------- chat store

def chat_blob(username):
    return bucket.blob(f"{CHATS_PREFIX}{username}.json")


def load_chat(username):
    blob = chat_blob(username)
    if not blob.exists():
        return []
    return json.loads(blob.download_as_bytes())


def save_chat(username, messages):
    chat_blob(username).upload_from_string(
        json.dumps(messages[-60:]), content_type="application/json")

# ---------------------------------------------------------------- templates

LOGIN_PAGE = """
<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in — FutureGen Studio</title>
<style>
  body { font-family:'Segoe UI',system-ui,sans-serif; background:#0d1b2a; display:flex;
         align-items:center; justify-content:center; min-height:100vh; margin:0; }
  .box { background:#fff; border-radius:12px; padding:2rem; width:320px; box-shadow:0 8px 30px #0006; }
  h1 { font-size:1.15rem; margin:0 0 1rem; } h1 span { color:#0969da; }
  input { width:100%; box-sizing:border-box; border:1px solid #d0d7de; border-radius:6px;
          padding:.55rem .7rem; font-size:.95rem; margin-bottom:.7rem; }
  button { width:100%; background:#1f883d; color:#fff; border:none; border-radius:6px;
           padding:.6rem; font-size:.95rem; cursor:pointer; }
  button:hover { background:#1a7f37; }
  .flash { background:#ffebe9; border:1px solid #ff8182; border-radius:6px;
           padding:.5rem .7rem; margin-bottom:.8rem; font-size:.85rem; }
</style></head><body>
<div class="box">
  <h1>🚀 FutureGen <span>Studio</span></h1>
  {% with messages = get_flashed_messages() %}
    {% for m in messages %}<div class="flash">{{ m }}</div>{% endfor %}
  {% endwith %}
  <form method="post">
    <input name="username" placeholder="Username" autofocus required>
    <input name="password" type="password" placeholder="Password" required>
    <button type="submit">Sign in</button>
  </form>
</div>
</body></html>
"""

PAGE = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FutureGen Studio</title>
<style>
  :root { font-family: 'Segoe UI', system-ui, sans-serif; }
  * { box-sizing: border-box; }
  body { margin:0; background:#f6f8fa; color:#1f2328; }
  a { color:#0969da; text-decoration:none; } a:hover { text-decoration:underline; }
  .layout { display:flex; min-height:100vh; }
  /* ---- sidebar ---- */
  .sidebar { width:230px; flex:none; background:#0d1b2a; color:#dbe4ee; padding:1rem .8rem;
             display:flex; flex-direction:column; gap:.2rem; }
  .brand { font-size:1.05rem; font-weight:700; color:#fff; padding:.3rem .6rem .9rem; }
  .brand span { color:#58a6ff; }
  .navlink { display:flex; align-items:center; gap:.5rem; padding:.5rem .7rem; border-radius:8px;
             color:#dbe4ee; font-size:.93rem; font-weight:600; cursor:pointer; border:none;
             background:none; width:100%; text-align:left; }
  .navlink:hover { background:#1b2f45; text-decoration:none; color:#fff; }
  .navlink.active { background:#1f6feb; color:#fff; }
  .navlink .count { margin-left:auto; background:#1b2f45; border-radius:999px; padding:0 .55rem;
                    font-size:.75rem; font-weight:600; }
  .navlink.active .count { background:#ffffff33; }
  .sect { margin:.9rem .6rem .3rem; font-size:.72rem; font-weight:700; letter-spacing:.08em;
          color:#7d8da1; text-transform:uppercase; }
  .topicrow { display:flex; align-items:center; }
  .topicrow .navlink { flex:1; }
  .tdel { background:none; border:none; color:#7d8da1; cursor:pointer; font-size:.8rem; padding:.2rem .4rem; }
  .tdel:hover { color:#ff7b72; }
  .addproj { display:flex; gap:.3rem; padding:.3rem .5rem; }
  .addproj input { flex:1; min-width:0; border:1px solid #2d4258; background:#13263a; color:#fff;
                   border-radius:6px; padding:.35rem .5rem; font-size:.82rem; }
  .addproj button { background:#238636; color:#fff; border:none; border-radius:6px;
                    padding:.3rem .55rem; cursor:pointer; font-size:.85rem; }
  .whoami { margin-top:auto; padding:.8rem .6rem .2rem; font-size:.82rem; color:#7d8da1; }
  .whoami a { color:#58a6ff; }
  /* ---- main ---- */
  .main { flex:1; min-width:0; padding:1.2rem 1.4rem; max-width:980px; }
  h2 { font-size:1.15rem; margin:.1rem 0 .9rem; }
  .card { background:#fff; border:1px solid #d0d7de; border-radius:10px; padding:1rem 1.25rem; margin-bottom:1rem; }
  table { width:100%; border-collapse: collapse; }
  th, td { text-align:left; padding:.5rem .4rem; border-bottom:1px solid #eaeef2; font-size:.92rem; }
  th { color:#57606a; font-weight:600; }
  .btn { background:#1f883d; color:#fff; border:none; border-radius:6px; padding:.45rem .9rem; cursor:pointer; font-size:.9rem; }
  .btn:hover { background:#1a7f37; }
  .btn-sm { padding:.3rem .65rem; font-size:.8rem; display:inline-block; }
  .btn-view { background:#0969da; } .btn-view:hover { background:#0a5bbd; }
  .btn-dl { background:#57606a; } .btn-dl:hover { background:#454c54; }
  .btn-del { background:#cf222e; } .btn-del:hover { background:#a40e26; }
  .btn-ghost { background:#fff; color:#57606a; border:1px solid #d0d7de; }
  .btn-ghost:hover { background:#f3f4f6; }
  .actions { display:flex; gap:.4rem; flex-wrap:wrap; align-items:center; }
  .actions form { margin:0; }
  .fname { word-break: break-all; }
  .flash { background:#ddf4ff; border:1px solid #54aeff; border-radius:6px; padding:.5rem .8rem; margin-bottom:1rem; font-size:.9rem; }
  .muted { color:#57606a; font-size:.85rem; }
  input[type=file] { font-size:.9rem; }
  input[type=text], input[type=password], select {
    border:1px solid #d0d7de; border-radius:6px; padding:.45rem .6rem; font-size:.9rem; }
  textarea { width:100%; border:1px solid #d0d7de; border-radius:6px; padding:.6rem;
             font-size:.95rem; font-family:inherit; resize:vertical; min-height:90px; }
  textarea.code, pre.note-text { font-family: Consolas, Menlo, monospace; }
  pre.note-text { white-space:pre-wrap; word-break:break-word; margin:.4rem 0 .6rem; font-size:.9rem;
                  background:#f6f8fa; border:1px solid #eaeef2; border-radius:6px; padding:.6rem; }
  .note { border-bottom:1px solid #eaeef2; padding:.8rem 0; }
  .note:last-child { border-bottom:none; }
  .nhead { display:flex; align-items:center; gap:.55rem; flex-wrap:wrap; }
  .avatar { width:34px; height:34px; border-radius:50%; background:#0969da; color:#fff; display:flex;
            align-items:center; justify-content:center; font-weight:700; font-size:1rem; flex:none; }
  .uname { font-weight:600; } .handle { color:#57606a; font-size:.85rem; }
  .badge { background:#ddf4ff; color:#0969da; border-radius:999px; padding:.1rem .6rem; font-size:.75rem; font-weight:600; }
  .badge.proj { background:#fbefff; color:#8250df; }
  a.badge.proj:hover { text-decoration:none; filter:brightness(.95); }
  .badge.priv { background:#fff1f0; color:#b1361e; }
  .badge.arch { background:#eef1f4; color:#57606a; }
  .note.masked { background:repeating-linear-gradient(135deg, #fff, #fff 10px, #fafbfc 10px, #fafbfc 20px); }
  .masked-body { padding:.5rem .8rem; margin:.4rem 0 .2rem; background:#fff1f0; border:1px dashed #ffb3ab;
                 border-radius:6px; color:#8b2f1e; font-size:.88rem; }
  .editbox { display:none; margin-top:.6rem; padding:.6rem; background:#f6f8fa; border:1px solid #d0d7de; border-radius:8px; }
  .editbox.open { display:block; }
  .editbox textarea { min-height:70px; }
  .editbox.reply-edit { margin:.4rem 0 .2rem 1rem; }
  pre.reply-text { white-space:pre-wrap; word-break:break-word; margin:.2rem 0 0; font-size:.88rem;
                   font-family:inherit; background:none; border:none; padding:0; }
  .attach { font-size:.85rem; background:#fff8c5; border:1px solid #d4a72c66; border-radius:6px;
            padding:.25rem .6rem; display:inline-block; margin-bottom:.4rem; }
  .reply { margin:.4rem 0 .2rem 2.4rem; padding:.45rem .6rem; background:#f6f8fa; border-left:3px solid #d0d7de;
           border-radius:0 6px 6px 0; font-size:.88rem; white-space:pre-wrap; word-break:break-word; }
  .replybox { display:none; margin-top:.5rem; }
  .replybox.open { display:block; }
  .replybox textarea { min-height:55px; }
  .likebtn { border:1px solid #d0d7de; background:#fff; border-radius:999px; padding:.25rem .7rem;
             cursor:pointer; font-size:.8rem; }
  .likebtn:hover, .likebtn.liked { background:#ffeef0; border-color:#cf222e; }
  .chips { display:flex; gap:.4rem; flex-wrap:wrap; margin-bottom:.8rem; }
  .chip { border:1px solid #d0d7de; background:#fff; border-radius:999px; padding:.25rem .8rem;
          font-size:.8rem; cursor:pointer; color:#57606a; }
  .chip.active { background:#0969da; border-color:#0969da; color:#fff; }
  .formrow { display:flex; gap:.6rem; flex-wrap:wrap; margin-top:.5rem; align-items:center; }
  .formrow > * { flex:1; min-width:140px; }
  .formrow .btn { flex:none; }
  /* ---- chat ---- */
  .chatlog { display:flex; flex-direction:column; gap:.6rem; margin-bottom:1rem;
             max-height:60vh; overflow-y:auto; padding:.2rem; }
  .msg { max-width:85%; padding:.6rem .8rem; border-radius:12px; font-size:.92rem;
         white-space:pre-wrap; word-break:break-word; }
  .msg.user { align-self:flex-end; background:#1f6feb; color:#fff; border-bottom-right-radius:4px; }
  .msg.ai { align-self:flex-start; background:#fff; border:1px solid #d0d7de; border-bottom-left-radius:4px; }
  .msg .who { font-size:.72rem; opacity:.75; margin-bottom:.2rem; font-weight:700; }
  @media (max-width: 760px) {
    .layout { flex-direction:column; }
    .sidebar { width:100%; flex-direction:row; flex-wrap:wrap; align-items:center; padding:.6rem; }
    .brand { padding:.2rem .4rem; width:100%; }
    .navlink { width:auto; padding:.4rem .7rem; }
    .sect { display:none; }
    .whoami { margin:0 0 0 auto; padding:.2rem .4rem; }
    .addproj { width:100%; }
    .main { padding:1rem; }
    table, tr, td, th { display:block; }
    tr { border-bottom:1px solid #d0d7de; padding:.5rem 0; }
    th { display:none; }
    td { border:none; padding:.2rem .2rem; }
    .reply { margin-left:1rem; }
  }
</style>
</head>
<body>
<div class="layout">

<nav class="sidebar">
  <div class="brand">🚀 FutureGen <span>Studio</span></div>
  <a class="navlink" id="nav-files" href="/#files" title="Shared files in the bucket">📁 Files <span class="count">{{ blobs|length }}</span></a>
  <a class="navlink" id="nav-notes" href="/#notes" title="All active notes (clears any project filter)">📝 Notes <span class="count">{{ notes|length if not view and not topic_filter else '•' }}</span></a>
  <a class="navlink" id="nav-chat" href="/#chat" title="Private Gemini chat">🤖 AI Chat</a>
  {% if me.role == 'admin' %}
  <a class="navlink" id="nav-admin" href="/#admin" title="Manage members">👥 Admin</a>
  {% endif %}
  <a class="navlink {% if view == 'archived' %}active{% endif %}" id="nav-archive"
     href="{{ url_for('index', view='archived') }}#notes" title="View archived notes">🗃 Archived <span class="count">{{ archived_count }}</span></a>

  <div class="sect">Projects</div>
  {% for t in topics %}
  <div class="topicrow">
    <a class="navlink topiclink {% if topic_filter == t.name %}active{% endif %}"
       data-topic="{{ t.name }}"
       href="{{ url_for('index', topic=t.name) }}#notes"
       title="Open the shareable link for project {{ t.name }}">📌 {{ t.name }}
       <span class="count">{{ topic_counts.get(t.name, 0) }}</span></a>
    {% if me.role == 'admin' %}
    <form method="post" action="{{ url_for('topic_delete', name=t.name) }}"
          onsubmit="return confirm('Remove project {{ t.name }}? Notes stay.')">
      <button class="tdel" type="submit" title="Remove project">✕</button>
    </form>
    {% endif %}
  </div>
  {% endfor %}
  <form class="addproj" method="post" action="{{ url_for('topic_create') }}">
    <input name="name" placeholder="New project…" maxlength="30" required>
    <button type="submit">＋</button>
  </form>

  <div class="whoami">
    👤 <strong style="color:#dbe4ee">{{ me.display }}</strong> @{{ me.name }}{% if me.role == 'admin' %} · admin{% endif %}<br>
    <a href="{{ url_for('logout') }}">Sign out</a>
  </div>
</nav>

<main class="main">

{% with messages = get_flashed_messages() %}
  {% for m in messages %}<div class="flash">{{ m }}</div>{% endfor %}
{% endwith %}

<div id="pane-files">
  <h2>📁 Files</h2>
  <div class="card">
    <form method="post" action="{{ url_for('upload') }}" enctype="multipart/form-data">
      <input type="file" name="files" multiple required>
      <button class="btn" type="submit">Upload</button>
    </form>
  </div>
  <div class="card">
    {% if blobs %}
    <table>
      <tr><th>Name</th><th>Size · Updated</th><th>Actions</th></tr>
      {% for b in blobs %}
      <tr>
        <td class="fname"><a href="{{ url_for('view', name=b.name) }}" target="_blank">{{ b.name }}</a></td>
        <td class="muted">{{ b.size_h }} · {{ b.updated_h }}</td>
        <td>
          <div class="actions">
            <a class="btn btn-sm btn-view" href="{{ url_for('view', name=b.name) }}" target="_blank">View</a>
            <a class="btn btn-sm btn-dl" href="{{ url_for('download', name=b.name) }}">Download</a>
            {% if me.role == 'admin' %}
            <form method="post" action="{{ url_for('delete', name=b.name) }}"
                  onsubmit="return confirm('Delete {{ b.name }}?')">
              <button class="btn btn-sm btn-del" type="submit">Delete</button>
            </form>
            {% endif %}
          </div>
        </td>
      </tr>
      {% endfor %}
    </table>
    {% else %}
    <p class="muted">Bucket is empty — upload your first file above.</p>
    {% endif %}
  </div>
</div>

<div id="pane-notes">
  <h2 id="notes-title">
    {% if view == 'archived' %}🗃 Archived
    {% elif topic_filter %}📌 {{ topic_filter }}
    {% else %}📝 Notes{% endif %}
    {% if topic_filter or view == 'archived' %}
      <a href="/#notes" class="muted" style="font-size:.8rem; margin-left:.5rem;" title="Clear filter and go back to all notes">← all notes</a>
    {% endif %}
  </h2>
  <div class="card">
    <form method="post" action="{{ url_for('note_create') }}">
      <textarea class="code" name="text" placeholder="Paste a prompt, instructions, code, or an X post draft…" required></textarea>
      <div class="formrow">
        <input type="text" name="title" placeholder="Optional title" maxlength="80">
        <select name="category" title="Note category">
          {% for c in categories %}<option>{{ c }}</option>{% endfor %}
        </select>
        <select name="topic" id="topic-select" title="Attach to a project (optional)">
          <option value="">📌 Project (optional)</option>
          {% for t in topics %}
          <option value="{{ t.name }}" {% if topic_filter == t.name %}selected{% endif %}>{{ t.name }}</option>
          {% endfor %}
        </select>
        <select name="visibility" title="Public: anyone signed in. Private: only you and admins.">
          <option value="public">🌐 Public</option>
          <option value="private">🔒 Private (you + admin)</option>
        </select>
        <select name="file" title="Attach a shared file (optional)">
          <option value="">📎 Attach a file (optional)</option>
          {% for b in blobs %}<option value="{{ b.name }}">{{ b.name }}</option>{% endfor %}
        </select>
        <button class="btn" type="submit">Post</button>
      </div>
    </form>
  </div>
  <div class="card">
    <div class="chips">
      <span class="chip active" onclick="filterCat('All', this)">All</span>
      {% for c in categories %}
      <span class="chip" onclick="filterCat('{{ c }}', this)">{{ c }}</span>
      {% endfor %}
    </div>
    {% if notes %}
      {% for n in notes %}
      <div class="note{% if n.hidden %} masked{% endif %}" data-cat="{{ n.category }}" data-topic="{{ n.topic }}">
        <div class="nhead">
          <div class="avatar" title="@{{ n.author }}">{{ n.author_display[0]|upper }}</div>
          <div>
            <span class="uname" title="Posted by @{{ n.author }}">{{ n.author_display }}</span>
            <span class="handle" title="Posted {{ n.created_h }}">@{{ n.author }} · {{ n.created_h }}</span>
            {% if n.edited %}<span class="handle" title="Last edited {{ n.edited_h }}"> · edited</span>{% endif %}
          </div>
          <span class="badge" title="Category">{{ n.category }}</span>
          {% if n.topic %}
          <a class="badge proj" href="{{ url_for('index', topic=n.topic) }}#notes"
             title="Open shareable link for project {{ n.topic }}">📌 {{ n.topic }}</a>
          {% endif %}
          {% if n.visibility == 'private' %}
          <span class="badge priv" title="Private — only the author ({{ n.author_display }}) and admins can read this">🔒 Private</span>
          {% endif %}
          {% if n.archived %}<span class="badge arch" title="Archived — hidden from the main feed">🗃 Archived</span>{% endif %}
        </div>

        {% if n.hidden %}
        <div class="masked-body" title="Private note — only the author and admins can view the content">
          🔒 This note is private. Only <strong>{{ n.author_display }}</strong> and admins can read it.
        </div>
        {% else %}
          {% if n.title %}<div style="margin-top:.3rem;"><strong>{{ n.title }}</strong></div>{% endif %}
          <pre class="note-text" id="txt-{{ n.id }}">{{ n.text }}</pre>
          {% if n.file %}
          <div class="attach">📎 <a href="{{ url_for('view', name=n.file) }}" target="_blank" title="View {{ n.file }} in a new tab">{{ n.file }}</a>
            · <a href="{{ url_for('download', name=n.file) }}" title="Download {{ n.file }}">download</a></div>
          {% endif %}
          <div class="actions">
            <form method="post" action="{{ url_for('note_like', note_id=n.id) }}">
              <button class="likebtn {% if me.name in n.liked_by %}liked{% endif %}" type="submit"
                      title="{% if n.liked_by %}Liked by: {{ n.liked_by|join(', ') }}{% else %}Be the first to like this{% endif %}">❤️ {{ n.liked_by|length }}</button>
            </form>
            <button class="btn btn-sm btn-ghost" type="button"
                    title="Reply to this note"
                    onclick="toggleReply('{{ n.id }}')">💬 {{ n.replies|length }}</button>
            <button class="btn btn-sm btn-ghost" type="button"
                    title="Copy the note text to your clipboard"
                    onclick="copyNote('{{ n.id }}', this)">📋 Copy</button>
            {% if n.can_edit %}
            <button class="btn btn-sm btn-ghost" type="button"
                    title="Edit this note (author or admin only)"
                    onclick="toggleEdit('{{ n.id }}')">✏️ Edit</button>
            {% if n.archived %}
            <form method="post" action="{{ url_for('note_unarchive', note_id=n.id) }}">
              <button class="btn btn-sm btn-ghost" type="submit" title="Restore this note to the main feed">📤 Unarchive</button>
            </form>
            {% else %}
            <form method="post" action="{{ url_for('note_archive', note_id=n.id) }}"
                  onsubmit="return confirm('Archive this note? It will be hidden from the main feed.')">
              <button class="btn btn-sm btn-ghost" type="submit" title="Hide this note from the main feed (keeps it viewable in the archive)">🗃 Archive</button>
            </form>
            {% endif %}
            <form method="post" action="{{ url_for('note_delete', note_id=n.id) }}"
                  onsubmit="return confirm('Delete this note?')">
              <button class="btn btn-sm btn-del" type="submit" title="Permanently delete this note">Delete</button>
            </form>
            {% endif %}
          </div>

          {% if n.can_edit %}
          <div class="editbox" id="ed-{{ n.id }}">
            <form method="post" action="{{ url_for('note_edit', note_id=n.id) }}">
              <input type="text" name="title" value="{{ n.title or '' }}" placeholder="Title" maxlength="80" style="width:100%; margin-bottom:.4rem;">
              <textarea class="code" name="text" required>{{ n.text }}</textarea>
              <div class="formrow">
                <select name="category" title="Category">
                  {% for c in categories %}<option {% if c == n.category %}selected{% endif %}>{{ c }}</option>{% endfor %}
                </select>
                <select name="topic" title="Project">
                  <option value="">📌 Project (optional)</option>
                  {% for t in topics %}<option value="{{ t.name }}" {% if t.name == n.topic %}selected{% endif %}>{{ t.name }}</option>{% endfor %}
                </select>
                <select name="visibility" title="Public or private">
                  <option value="public" {% if n.visibility == 'public' %}selected{% endif %}>🌐 Public</option>
                  <option value="private" {% if n.visibility == 'private' %}selected{% endif %}>🔒 Private</option>
                </select>
                <select name="file" title="Attach a file">
                  <option value="">📎 No attachment</option>
                  {% for b in blobs %}<option value="{{ b.name }}" {% if b.name == n.file %}selected{% endif %}>{{ b.name }}</option>{% endfor %}
                </select>
                <button class="btn btn-sm" type="submit">Save</button>
                <button class="btn btn-sm btn-ghost" type="button" onclick="toggleEdit('{{ n.id }}')">Cancel</button>
              </div>
            </form>
          </div>
          {% endif %}

          {% for r in n.replies %}
          <div class="reply">
            <strong title="@{{ r.author }}">{{ r.author_display }}</strong>
            <span class="muted" title="Replied {{ r.created_h }}">@{{ r.author }} · {{ r.created_h }}</span>
            {% if r.edited %}<span class="muted" title="Edited {{ r.edited_h }}"> · edited</span>{% endif %}
            {% if r.can_edit %}
            <button class="btn btn-sm btn-ghost" type="button"
                    style="float:right; padding:0 .4rem; font-size:.72rem;"
                    title="Edit this reply (author or admin only)"
                    onclick="toggleReplyEdit('{{ n.id }}', {{ r.idx }})">✏️</button>
            {% endif %}
<pre class="reply-text" id="rtxt-{{ n.id }}-{{ r.idx }}">{{ r.text }}</pre>{% if r.file %}
            <span class="attach">📎 <a href="{{ url_for('view', name=r.file) }}" target="_blank" title="View {{ r.file }}">{{ r.file }}</a> · <a href="{{ url_for('download', name=r.file) }}" title="Download {{ r.file }}">download</a></span>
            {% endif %}
            {% if r.can_edit %}
            <div class="editbox reply-edit" id="red-{{ n.id }}-{{ r.idx }}">
              <form method="post" action="{{ url_for('reply_edit', note_id=n.id, reply_idx=r.idx) }}">
                <textarea name="text" required>{{ r.text }}</textarea>
                <div class="formrow">
                  <select name="file" title="Attach a file">
                    <option value="">📎 No attachment</option>
                    {% for b in blobs %}<option value="{{ b.name }}" {% if b.name == r.file %}selected{% endif %}>{{ b.name }}</option>{% endfor %}
                  </select>
                  <button class="btn btn-sm" type="submit">Save reply</button>
                  <button class="btn btn-sm btn-ghost" type="button" onclick="toggleReplyEdit('{{ n.id }}', {{ r.idx }})">Cancel</button>
                </div>
              </form>
            </div>
            {% endif %}
          </div>
          {% endfor %}
          <div class="replybox" id="rb-{{ n.id }}">
            <form method="post" action="{{ url_for('note_reply', note_id=n.id) }}">
              <textarea name="text" placeholder="Write a reply…" required></textarea>
              <div class="formrow">
                <select name="file" title="Attach a shared file (optional)">
                  <option value="">📎 Attach a file (optional)</option>
                  {% for b in blobs %}<option value="{{ b.name }}">{{ b.name }}</option>{% endfor %}
                </select>
                <button class="btn btn-sm" type="submit">Reply</button>
              </div>
            </form>
          </div>
        {% endif %}
      </div>
      {% endfor %}
    {% else %}
    <p class="muted">
      {% if view == 'archived' %}🗃 No archived notes.
      {% elif topic_filter %}No notes in project 📌 {{ topic_filter }} yet.
      {% else %}No notes yet — save your first prompt or snippet above.
      {% endif %}
    </p>
    {% endif %}
  </div>
</div>

<div id="pane-chat">
  <h2>🤖 AI Chat <span class="muted">(Gemini)</span></h2>
  <div class="card">
    <div class="chatlog" id="chatlog">
      {% if not chat %}
      <p class="muted">Ask anything — brainstorm X posts, debug code, draft instructions. Your chat is private to your account.</p>
      {% endif %}
      {% for m in chat %}
      <div class="msg {{ 'user' if m.role == 'user' else 'ai' }}">
        <div class="who">{{ me.display if m.role == 'user' else '🤖 Gemini' }}</div>{{ m.text }}</div>
      {% endfor %}
    </div>
    <form method="post" action="{{ url_for('chat_send') }}">
      <textarea name="text" placeholder="Message Gemini…" required></textarea>
      <div class="formrow">
        <button class="btn" type="submit">Send</button>
        {% if chat %}
        <button class="btn btn-sm btn-ghost" formaction="{{ url_for('chat_clear') }}"
                onclick="return confirm('Clear your chat history?')">🗑 Clear chat</button>
        {% endif %}
      </div>
    </form>
  </div>
</div>

{% if me.role == 'admin' %}
<div id="pane-admin">
  <h2>👥 Admin</h2>
  <div class="card">
    <strong>Enroll a new member</strong>
    <form method="post" action="{{ url_for('admin_add_user') }}">
      <div class="formrow">
        <input type="text" name="username" placeholder="username (a-z, 0-9)" pattern="[a-z0-9_-]{2,20}" required>
        <input type="text" name="display" placeholder="Display name" maxlength="40" required>
        <input type="password" name="password" placeholder="Password" minlength="6" required>
        <select name="role"><option value="user">user</option><option value="admin">admin</option></select>
        <button class="btn" type="submit">Enroll</button>
      </div>
    </form>
  </div>
  <div class="card">
    <strong>Members</strong>
    <table>
      <tr><th>User</th><th>Role</th><th></th></tr>
      {% for uname, u in users.items() %}
      <tr>
        <td>{{ u.display }} <span class="muted">@{{ uname }}</span></td>
        <td>{{ u.role }}</td>
        <td>
          {% if uname != me.name %}
          <form method="post" action="{{ url_for('admin_del_user', username=uname) }}"
                onsubmit="return confirm('Remove @{{ uname }}?')">
            <button class="btn btn-sm btn-del" type="submit">Remove</button>
          </form>
          {% endif %}
        </td>
      </tr>
      {% endfor %}
    </table>
  </div>
</div>
{% endif %}

</main>
</div>

<script>
const panes = ['files', 'notes', 'chat'{% if me.role == 'admin' %}, 'admin'{% endif %}];
let curCat = 'All', curTopic = '';
function showPane(name) {
  for (const t of panes) {
    document.getElementById('pane-' + t).style.display = (t === name) ? '' : 'none';
    const nav = document.getElementById('nav-' + t);
    if (nav) nav.classList.toggle('active', t === name && !(name === 'notes' && curTopic));
  }
  if (name === 'chat') {
    const log = document.getElementById('chatlog');
    log.scrollTop = log.scrollHeight;
  }
}
function applyFilters() {
  document.querySelectorAll('.note').forEach(n => {
    const okCat = (curCat === 'All' || n.dataset.cat === curCat);
    const okTopic = (!curTopic || n.dataset.topic === curTopic);
    n.style.display = (okCat && okTopic) ? '' : 'none';
  });
  document.querySelectorAll('.topiclink').forEach(l =>
    l.classList.toggle('active', l.dataset.topic === curTopic));
  document.getElementById('nav-notes').classList.toggle('active',
    document.getElementById('pane-notes').style.display !== 'none' && !curTopic);
  document.getElementById('notes-title').textContent =
    curTopic ? '📌 ' + curTopic : '📝 Notes';
  const sel = document.getElementById('topic-select');
  if (curTopic) sel.value = curTopic;
}
function filterTopic(t) { curTopic = t; applyFilters(); }
function filterCat(cat, chip) {
  curCat = cat;
  document.querySelectorAll('.chip').forEach(c => c.classList.remove('active'));
  chip.classList.add('active');
  applyFilters();
}
function toggleReply(id) { document.getElementById('rb-' + id).classList.toggle('open'); }
function toggleEdit(id) {
  const box = document.getElementById('ed-' + id);
  if (box) box.classList.toggle('open');
}
function toggleReplyEdit(nid, ridx) {
  const box = document.getElementById('red-' + nid + '-' + ridx);
  if (box) box.classList.toggle('open');
}
function copyNote(id, btn) {
  navigator.clipboard.writeText(document.getElementById('txt-' + id).textContent).then(() => {
    btn.textContent = '✅ Copied'; setTimeout(() => btn.textContent = '📋 Copy', 1500);
  });
}
const h = location.hash.slice(1);
const qs = new URLSearchParams(location.search);
if (qs.get('topic') || qs.get('view') === 'archived') {
  showPane('notes');
} else {
  showPane(panes.includes(h) ? h : 'files');
}
</script>
</body>
</html>
"""

# ---------------------------------------------------------------- helpers

def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024


def fmt_ts(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def display_of(users, username):
    return users.get(username, {}).get("display", username)


def load_notes(users):
    notes = []
    for b in client.list_blobs(BUCKET_NAME, prefix=NOTES_PREFIX):
        try:
            n = json.loads(b.download_as_bytes())
            n["id"] = b.name[len(NOTES_PREFIX):-len(".json")]
            n["created_h"] = fmt_ts(n.get("created", 0))
            n["author"] = n.get("author", "admin")
            n["author_display"] = display_of(users, n["author"])
            n["category"] = n.get("category", "Other")
            n["topic"] = n.get("topic", "")
            n["liked_by"] = n.get("liked_by", [])
            n["file"] = n.get("file", "")
            n["visibility"] = n.get("visibility", "public")
            if n["visibility"] not in VISIBILITIES:
                n["visibility"] = "public"
            n["archived"] = bool(n.get("archived", False))
            n["edited"] = n.get("edited") or 0
            n["edited_h"] = fmt_ts(n["edited"]) if n["edited"] else ""
            for idx, r in enumerate(n.get("replies", [])):
                r["idx"] = idx
                r["created_h"] = fmt_ts(r.get("created", 0))
                r["author"] = r.get("author", "admin")
                r["author_display"] = display_of(users, r["author"])
                r["file"] = r.get("file", "")
                r["edited"] = r.get("edited") or 0
                r["edited_h"] = fmt_ts(r["edited"]) if r["edited"] else ""
            notes.append(n)
        except Exception:
            continue
    notes.sort(key=lambda x: x.get("created", 0), reverse=True)
    return notes


def note_blob(note_id):
    if not re.fullmatch(r"[0-9a-f-]{1,60}", note_id):
        return None
    return bucket.blob(f"{NOTES_PREFIX}{note_id}.json")


def save_json(blob, data):
    blob.upload_from_string(json.dumps(data), content_type="application/json")


def list_files():
    blobs = []
    for b in client.list_blobs(BUCKET_NAME):
        if b.name.startswith((NOTES_PREFIX, CHATS_PREFIX, "_app/")):
            continue
        blobs.append({
            "name": b.name,
            "size_h": human_size(b.size or 0),
            "updated_h": b.updated.strftime("%Y-%m-%d %H:%M") if b.updated else "",
        })
    blobs.sort(key=lambda x: x["name"].lower())
    return blobs


def signed_url(blob, disposition):
    credentials, _ = google.auth.default()
    credentials.refresh(google_requests.Request())
    return blob.generate_signed_url(
        version="v4",
        expiration=datetime.timedelta(hours=1),
        method="GET",
        response_disposition=disposition,
        service_account_email=credentials.service_account_email,
        access_token=credentials.token,
    )

# ---------------------------------------------------------------- auth routes

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        users = load_users()
        u = users.get(username)
        if u and check_password_hash(u["pw"], password):
            session["user"] = username
            return redirect(url_for("index"))
        flash("Wrong username or password.")
    return render_template_string(LOGIN_PAGE)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ---------------------------------------------------------------- admin routes

@app.route("/admin/users", methods=["POST"])
@admin_required
def admin_add_user():
    username = (request.form.get("username") or "").strip().lower()
    display = (request.form.get("display") or "").strip()[:40]
    password = request.form.get("password") or ""
    role = "admin" if request.form.get("role") == "admin" else "user"
    if not re.fullmatch(r"[a-z0-9_-]{2,20}", username) or len(password) < 6 or not display:
        flash("Invalid username, display name, or password (min 6 chars).")
        return redirect(url_for("index") + "#admin")
    users = load_users()
    if username in users:
        flash(f"@{username} already exists.")
    else:
        users[username] = {"pw": generate_password_hash(password),
                           "display": display, "role": role}
        save_users(users)
        flash(f"Enrolled @{username} ({role}).")
    return redirect(url_for("index") + "#admin")


@app.route("/admin/users/<username>/delete", methods=["POST"])
@admin_required
def admin_del_user(username):
    me = current_user()
    users = load_users()
    if username == me["name"]:
        flash("You can't remove yourself.")
    elif username in users:
        del users[username]
        save_users(users)
        flash(f"Removed @{username}.")
    return redirect(url_for("index") + "#admin")

# ---------------------------------------------------------------- topic routes

@app.route("/topics", methods=["POST"])
@login_required
def topic_create():
    me = current_user()
    name = (request.form.get("name") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{1,29}", name):
        flash("Project name: 2-30 letters, numbers, spaces.")
        return redirect(url_for("index"))
    topics = load_topics()
    if any(t["name"].lower() == name.lower() for t in topics):
        flash(f"Project '{name}' already exists.")
    else:
        topics.append({"name": name, "created_by": me["name"], "created": time.time()})
        save_topics(topics)
        flash(f"Project '{name}' added.")
    return redirect(url_for("index") + "#notes")


@app.route("/topics/<name>/delete", methods=["POST"])
@admin_required
def topic_delete(name):
    topics = [t for t in load_topics() if t["name"] != name]
    save_topics(topics)
    flash(f"Project '{name}' removed (its notes are kept).")
    return redirect(url_for("index") + "#notes")

# ---------------------------------------------------------------- chat routes

SYSTEM_PROMPT = ("You are the friendly AI assistant inside FutureGen Studio, a small "
                 "team workspace used by the FutureGen AI Winter Camp. Help with "
                 "prompts, code, X posts, teaching ideas and anything else. "
                 "Be concise and practical.")


@app.route("/chat", methods=["POST"])
@login_required
def chat_send():
    me = current_user()
    text = (request.form.get("text") or "").strip()
    if not text:
        return redirect(url_for("index") + "#chat")
    history = load_chat(me["name"])
    history.append({"role": "user", "text": text[:8000], "ts": time.time()})
    try:
        contents = [{"role": "user" if m["role"] == "user" else "model",
                     "parts": [{"text": m["text"]}]} for m in history[-20:]]
        resp = ai_client().models.generate_content(
            model=GEMINI_MODEL, contents=contents,
            config={"system_instruction": SYSTEM_PROMPT},
        )
        answer = (resp.text or "").strip() or "(empty response)"
    except Exception as e:
        answer = f"⚠️ AI error: {e}"
    history.append({"role": "model", "text": answer, "ts": time.time()})
    save_chat(me["name"], history)
    return redirect(url_for("index") + "#chat")


@app.route("/chat/clear", methods=["POST"])
@login_required
def chat_clear():
    me = current_user()
    blob = chat_blob(me["name"])
    if blob.exists():
        blob.delete()
    return redirect(url_for("index") + "#chat")

# ---------------------------------------------------------------- main routes

@app.route("/")
@login_required
def index():
    me = current_user()
    users = load_users()
    all_notes = load_notes(users)
    topic_counts = {}
    archived_count = 0
    for n in all_notes:
        if n["archived"]:
            archived_count += 1
            continue
        if n["topic"]:
            topic_counts[n["topic"]] = topic_counts.get(n["topic"], 0) + 1

    view = request.args.get("view", "")
    topic_filter = (request.args.get("topic") or "").strip()

    if view == "archived":
        notes = [n for n in all_notes if n["archived"]]
    else:
        notes = [n for n in all_notes if not n["archived"]]
    if topic_filter:
        notes = [n for n in notes if n["topic"] == topic_filter]

    for n in notes:
        owner_or_admin = (me["name"] == n["author"] or me["role"] == "admin")
        n["can_edit"] = owner_or_admin
        n["hidden"] = (n["visibility"] == "private" and not owner_or_admin)
        for r in n.get("replies", []):
            r["can_edit"] = (me["role"] == "admin" or r["author"] == me["name"])

    return render_template_string(
        PAGE, me=me, blobs=list_files(), notes=notes,
        categories=CATEGORIES, visibilities=VISIBILITIES,
        topics=load_topics(), topic_counts=topic_counts,
        archived_count=archived_count,
        view=view, topic_filter=topic_filter,
        chat=load_chat(me["name"]),
        users=users if me["role"] == "admin" else {})


@app.route("/notes", methods=["POST"])
@login_required
def note_create():
    me = current_user()
    text = (request.form.get("text") or "").strip()
    title = (request.form.get("title") or "").strip()[:80]
    category = request.form.get("category") or "Other"
    if category not in CATEGORIES:
        category = "Other"
    topic = (request.form.get("topic") or "").strip()
    if topic and not any(t["name"] == topic for t in load_topics()):
        topic = ""
    attached = (request.form.get("file") or "").strip()
    if attached and not bucket.blob(attached).exists():
        attached = ""
    visibility = request.form.get("visibility") or "public"
    if visibility not in VISIBILITIES:
        visibility = "public"
    if text:
        note_id = f"{int(time.time() * 1000):x}-{uuid.uuid4().hex[:8]}"
        save_json(bucket.blob(f"{NOTES_PREFIX}{note_id}.json"), {
            "title": title, "text": text[:20000], "created": time.time(),
            "author": me["name"], "category": category, "topic": topic,
            "file": attached, "liked_by": [], "replies": [],
            "visibility": visibility, "archived": False, "edited": 0,
        })
        flash("Note posted.")
    return redirect(url_for("index") + "#notes")


@app.route("/notes/<note_id>/edit", methods=["POST"])
@login_required
def note_edit(note_id):
    me = current_user()
    blob = note_blob(note_id)
    if not blob or not blob.exists():
        flash("Note not found.")
        return redirect(url_for("index") + "#notes")
    data = json.loads(blob.download_as_bytes())
    if me["role"] != "admin" and data.get("author") != me["name"]:
        flash("You can only edit your own notes.")
        return redirect(url_for("index") + "#notes")
    text = (request.form.get("text") or "").strip()
    if not text:
        flash("Note text can't be empty.")
        return redirect(url_for("index") + "#notes")
    title = (request.form.get("title") or "").strip()[:80]
    category = request.form.get("category") or data.get("category", "Other")
    if category not in CATEGORIES:
        category = "Other"
    topic = (request.form.get("topic") or "").strip()
    if topic and not any(t["name"] == topic for t in load_topics()):
        topic = ""
    attached = (request.form.get("file") or "").strip()
    if attached and not bucket.blob(attached).exists():
        attached = ""
    visibility = request.form.get("visibility") or data.get("visibility", "public")
    if visibility not in VISIBILITIES:
        visibility = "public"
    data.update({
        "title": title, "text": text[:20000], "category": category,
        "topic": topic, "file": attached, "visibility": visibility,
        "edited": time.time(),
    })
    save_json(blob, data)
    flash("Note updated.")
    return redirect(url_for("index") + "#notes")


@app.route("/notes/<note_id>/reply/<int:reply_idx>/edit", methods=["POST"])
@login_required
def reply_edit(note_id, reply_idx):
    me = current_user()
    blob = note_blob(note_id)
    if not blob or not blob.exists():
        flash("Note not found.")
        return redirect(url_for("index") + "#notes")
    data = json.loads(blob.download_as_bytes())
    replies = data.get("replies", [])
    if reply_idx < 0 or reply_idx >= len(replies):
        flash("Reply not found.")
        return redirect(url_for("index") + "#notes")
    r = replies[reply_idx]
    if me["role"] != "admin" and r.get("author") != me["name"]:
        flash("You can only edit your own replies.")
        return redirect(url_for("index") + "#notes")
    text = (request.form.get("text") or "").strip()
    if not text:
        flash("Reply text can't be empty.")
        return redirect(url_for("index") + "#notes")
    attached = (request.form.get("file") or "").strip()
    if attached and not bucket.blob(attached).exists():
        attached = ""
    r["text"] = text[:5000]
    r["file"] = attached
    r["edited"] = time.time()
    save_json(blob, data)
    flash("Reply updated.")
    return redirect(url_for("index") + "#notes")


@app.route("/notes/<note_id>/archive", methods=["POST"])
@login_required
def note_archive(note_id):
    return _set_archived(note_id, True, "Note archived.")


@app.route("/notes/<note_id>/unarchive", methods=["POST"])
@login_required
def note_unarchive(note_id):
    return _set_archived(note_id, False, "Note restored.")


def _set_archived(note_id, archived, msg):
    me = current_user()
    blob = note_blob(note_id)
    if not blob or not blob.exists():
        flash("Note not found.")
        return redirect(url_for("index") + "#notes")
    data = json.loads(blob.download_as_bytes())
    if me["role"] != "admin" and data.get("author") != me["name"]:
        flash("You can only archive your own notes.")
        return redirect(url_for("index") + "#notes")
    data["archived"] = archived
    save_json(blob, data)
    flash(msg)
    dest = "#notes" if not archived else "?view=archived"
    return redirect(url_for("index") + dest)


@app.route("/notes/<note_id>/like", methods=["POST"])
@login_required
def note_like(note_id):
    me = current_user()
    blob = note_blob(note_id)
    if blob and blob.exists():
        data = json.loads(blob.download_as_bytes())
        liked = set(data.get("liked_by", []))
        if me["name"] in liked:
            liked.discard(me["name"])
        else:
            liked.add(me["name"])
        data["liked_by"] = sorted(liked)
        save_json(blob, data)
    return redirect(url_for("index") + "#notes")


@app.route("/notes/<note_id>/reply", methods=["POST"])
@login_required
def note_reply(note_id):
    me = current_user()
    text = (request.form.get("text") or "").strip()
    attached = (request.form.get("file") or "").strip()
    if attached and not bucket.blob(attached).exists():
        attached = ""
    blob = note_blob(note_id)
    if text and blob and blob.exists():
        data = json.loads(blob.download_as_bytes())
        data.setdefault("replies", []).append(
            {"text": text[:5000], "created": time.time(),
             "author": me["name"], "file": attached})
        save_json(blob, data)
        flash("Reply added.")
    return redirect(url_for("index") + "#notes")


@app.route("/notes/<note_id>/delete", methods=["POST"])
@login_required
def note_delete(note_id):
    me = current_user()
    blob = note_blob(note_id)
    if blob and blob.exists():
        data = json.loads(blob.download_as_bytes())
        if me["role"] == "admin" or data.get("author") == me["name"]:
            blob.delete()
            flash("Note deleted.")
        else:
            flash("You can only delete your own notes.")
    return redirect(url_for("index") + "#notes")


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    files = request.files.getlist("files")
    count = 0
    for f in files:
        if f and f.filename and not f.filename.startswith("_"):
            bucket.blob(f.filename).upload_from_file(f.stream, content_type=f.content_type)
            count += 1
    flash(f"Uploaded {count} file(s).")
    return redirect(url_for("index"))


@app.route("/download/<path:name>")
@login_required
def download(name):
    blob = bucket.blob(name)
    if not blob.exists():
        flash(f"File not found: {name}")
        return redirect(url_for("index"))
    return redirect(signed_url(blob, f'attachment; filename="{os.path.basename(name)}"'))


@app.route("/view/<path:name>")
@login_required
def view(name):
    blob = bucket.blob(name)
    if not blob.exists():
        flash(f"File not found: {name}")
        return redirect(url_for("index"))
    return redirect(signed_url(blob, "inline"))


@app.route("/delete/<path:name>", methods=["POST"])
@admin_required
def delete(name):
    blob = bucket.blob(name)
    if blob.exists():
        blob.delete()
        flash(f"Deleted {name}.")
    else:
        flash(f"File not found: {name}")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
