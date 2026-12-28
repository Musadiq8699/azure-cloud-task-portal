import html
import os
from datetime import datetime
from flask import Flask, redirect, request, url_for
from azure.storage.blob import BlobServiceClient

try:
    import pyodbc
except ImportError:
    pyodbc = None

app = Flask(__name__)

SQL_SERVER = os.getenv("SQL_SERVER", "musadaq-sql-2026.database.windows.net")
SQL_DATABASE = os.getenv("SQL_DATABASE", "CloudProjectDB")
SQL_USER = os.getenv("SQL_USER", "sqladmin")
SQL_PASSWORD = os.getenv("SQL_PASSWORD", "")
BLOB_CONNECTION_STRING = os.getenv("BLOB_CONNECTION_STRING", "")
BLOB_CONTAINER = os.getenv("BLOB_CONTAINER", "uploads")


def get_sql_connection():
    if pyodbc is None:
        raise RuntimeError("pyodbc is not installed in this environment.")
    if not SQL_PASSWORD:
        raise RuntimeError("SQL_PASSWORD environment variable is not set.")

    drivers = [
        d for d in pyodbc.drivers()
        if "ODBC Driver 18 for SQL Server" in d or "ODBC Driver 17 for SQL Server" in d
    ]
    driver = drivers[0] if drivers else "ODBC Driver 18 for SQL Server"

    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={SQL_SERVER},1433;"
        f"DATABASE={SQL_DATABASE};"
        f"UID={SQL_USER};"
        f"PWD={SQL_PASSWORD};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
        "Connection Timeout=15;"
    )
    return pyodbc.connect(conn_str)


def fetch_tasks():
    conn = get_sql_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, title, course, status, created_at FROM Tasks ORDER BY id DESC"
        )
        rows = cursor.fetchall()
        return [
            {
                "id": r[0],
                "title": r[1],
                "course": r[2],
                "status": r[3],
                "created_at": str(r[4]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def insert_task(title: str, course: str, status: str):
    conn = get_sql_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO Tasks (title, course, status) VALUES (?, ?, ?)",
            (title, course, status),
        )
        conn.commit()
    finally:
        conn.close()


def upload_blob_file(file_storage) -> str:
    if not BLOB_CONNECTION_STRING:
        raise RuntimeError("BLOB_CONNECTION_STRING environment variable is not set.")
    service_client = BlobServiceClient.from_connection_string(BLOB_CONNECTION_STRING)
    container_client = service_client.get_container_client(BLOB_CONTAINER)

    safe_name = os.path.basename(file_storage.filename or "upload.bin")
    stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    blob_name = f"{stamp}_{safe_name}"

    blob_client = container_client.get_blob_client(blob_name)
    blob_client.upload_blob(file_storage.stream, overwrite=True)
    return blob_name


def list_blobs():
    if not BLOB_CONNECTION_STRING:
        return []
    service_client = BlobServiceClient.from_connection_string(BLOB_CONNECTION_STRING)
    container_client = service_client.get_container_client(BLOB_CONTAINER)
    return [b.name for b in container_client.list_blobs()]


@app.route("/", methods=["GET"])
def index():
    errors = []
    tasks = []
    blobs = []

    try:
        tasks = fetch_tasks()
    except Exception as exc:
        errors.append(f"SQL error: {exc}")

    try:
        blobs = list_blobs()
    except Exception as exc:
        errors.append(f"Blob error: {exc}")

    error_html = ""
    if errors:
        items = "".join(f"<li>{html.escape(e)}</li>" for e in errors)
        error_html = f"<div style='background:#fff3cd;border:1px solid #ffc107;padding:12px;margin-bottom:16px;'><strong>Diagnostics:</strong><ul>{items}</ul></div>"

    task_rows = "".join(
        f"<tr><td>{t['id']}</td><td>{html.escape(str(t['title']))}</td>"
        f"<td>{html.escape(str(t['course'] or ''))}</td>"
        f"<td>{html.escape(str(t['status'] or ''))}</td>"
        f"<td>{html.escape(t['created_at'])}</td></tr>"
        for t in tasks
    ) or "<tr><td colspan='5'>No tasks loaded yet.</td></tr>"

    blob_items = "".join(f"<li>{html.escape(name)}</li>" for name in blobs) or "<li>No blobs found in container.</li>"

    return f"""
    <!doctype html>
    <html>
      <head>
        <meta charset="utf-8">
        <title>SE-315 Cloud Task Portal</title>
        <style>
          body {{ font-family: Arial, sans-serif; max-width: 900px; margin: 32px auto; padding: 0 16px; }}
          table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
          th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
          form {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 20px; }}
          input, select, button {{ padding: 8px; }}
        </style>
      </head>
      <body>
        <h1>SE-315 Cloud Task &amp; Resource Portal</h1>
        <p>Student: Musadaq Shafique (486695) &bull; Region: Malaysia West</p>
        {error_html}

        <h2>Add Task &amp; Optional Attachment</h2>
        <form action="/tasks" method="post" enctype="multipart/form-data">
          <input type="text" name="title" placeholder="Task title" required>
          <input type="text" name="course" value="SE-315 Cloud Computing" required>
          <select name="status">
            <option value="Pending">Pending</option>
            <option value="In Progress">In Progress</option>
            <option value="Completed">Completed</option>
          </select>
          <input type="file" name="attachment">
          <button type="submit">Save</button>
        </form>

        <h2>Tasks (Azure SQL: {html.escape(SQL_DATABASE)})</h2>
        <table>
          <thead><tr><th>ID</th><th>Title</th><th>Course</th><th>Status</th><th>Created</th></tr></thead>
          <tbody>{task_rows}</tbody>
        </table>

        <h2>Uploaded Blobs (Container: {html.escape(BLOB_CONTAINER)})</h2>
        <ul>{blob_items}</ul>
      </body>
    </html>
    """


@app.route("/tasks", methods=["POST"])
def create_task():
    title = (request.form.get("title") or "").strip()
    course = (request.form.get("course") or "SE-315 Cloud Computing").strip()
    status = (request.form.get("status") or "Pending").strip()
    attachment = request.files.get("attachment")

    if title:
        insert_task(title, course, status)

    if attachment and attachment.filename:
        upload_blob_file(attachment)

    return redirect(url_for("index"))


@app.route("/health")
def health():
    return {"status": "ok", "region": "malaysiawest"}, 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
