import os
import uuid
import sqlite3
import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, send_file,
    redirect, url_for, flash, session, g
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from werkzeug.exceptions import RequestEntityTooLarge

import tabula
import pandas as pd

app = Flask(__name__)

# ----------------- CONFIG -----------------
app.secret_key = 'CHANGE_THIS_SECRET_KEY'   # production එකට strong secret එකක් දාන්න

UPLOAD_FOLDER = 'uploads'
OUTPUT_FOLDER = 'output'
ALLOWED_EXTENSIONS = {'pdf'}
MAX_FILE_SIZE_MB = 10        # <-- මෙතනින් file size limit (MB) වෙනස් කරන්න

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['OUTPUT_FOLDER'] = OUTPUT_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE_MB * 1024 * 1024  # bytes

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

DATABASE = 'database.db'


# ----------------- DB HELPERS -----------------
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS conversions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        original_name TEXT,
        stored_pdf TEXT,
        stored_xlsx TEXT,
        created_at TEXT,
        FOREIGN KEY (user_id) REFERENCES users (id)
    );
    """)
    db.commit()


with app.app_context():
    init_db()


# ----------------- AUTH HELPERS -----------------
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('මුලින් login වෙන්න.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def allowed_file(filename):
    return (
        '.' in filename and
        filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# ----------------- ERROR HANDLERS -----------------
@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(e):
    flash(f'File size {MAX_FILE_SIZE_MB} MB limit එකට වඩා විශාලයි.', 'danger')
    return redirect(request.url)


# ----------------- AUTH ROUTES -----------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']

        if not username or not password:
            flash('Username සහ password දෙකම ඇතුළත් කරන්න.', 'danger')
            return redirect(url_for('register'))

        db = get_db()
        try:
            db.execute(
                'INSERT INTO users (username, password_hash) VALUES (?, ?)',
                (username, generate_password_hash(password))
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash('මෙම username එක දැනටමත් තියෙනවා.', 'danger')
            return redirect(url_for('register'))

        flash('Account create වුණා. දැන් login වෙන්න.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']

        db = get_db()
        user = db.execute(
            'SELECT * FROM users WHERE username = ?', (username,)
        ).fetchone()

        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Login වුණා.', 'success')
            return redirect(url_for('upload_file'))
        else:
            flash('Username හෝ password වැරදියි.', 'danger')
            return redirect(url_for('login'))

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logout වුණා.', 'info')
    return redirect(url_for('login'))


# ----------------- MAIN UPLOAD / CONVERT -----------------
@app.route('/', methods=['GET', 'POST'])
@login_required
def upload_file():
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('File එක හමු නොවුණා.', 'danger')
            return redirect(request.url)

        file = request.files['file']

        if file.filename == '':
            flash('File එකක් select කරල නැහැ.', 'danger')
            return redirect(request.url)

        if file and allowed_file(file.filename):
            original_name = secure_filename(file.filename)

            unique_id = str(uuid.uuid4())
            pdf_path = os.path.join(UPLOAD_FOLDER, f"{unique_id}.pdf")
            xlsx_path = os.path.join(OUTPUT_FOLDER, f"{unique_id}.xlsx")

            file.save(pdf_path)

            try:
                tables = tabula.read_pdf(
    pdf_path,
    pages='all',
    multiple_tables=True,
    lattice=True,               # table borders use කරන PDFsට හොඳයි
    encoding='utf-8',           # Sinhala Unicode නම් මෙක පොඩ්ඩක් උදව් වෙන්න පුළුවන්
    pandas_options={'dtype': str}
)
            except Exception as e:
                flash(f'PDF read කරන්න error: {e}', 'danger')
                return redirect(request.url)

            if not tables:
                flash('PDF එක තුළ table හමුවුණේ නැහැ.', 'warning')
                return redirect(request.url)

            df = pd.concat(tables, ignore_index=True)
            df.to_excel(xlsx_path, index=False)

            # history ට save කරන්න
            db = get_db()
            db.execute(
                '''INSERT INTO conversions
                   (user_id, original_name, stored_pdf, stored_xlsx, created_at)
                   VALUES (?, ?, ?, ?, ?)''',
                (
                    session['user_id'],
                    original_name,
                    pdf_path,
                    xlsx_path,
                    datetime.datetime.now().isoformat(timespec='seconds')
                )
            )
            db.commit()

            return send_file(
                xlsx_path,
                as_attachment=True,
                download_name=f"{os.path.splitext(original_name)[0]}.xlsx"
            )

        flash('Only PDF files are allowed.', 'danger')
        return redirect(request.url)

    return render_template('upload.html', max_size_mb=MAX_FILE_SIZE_MB)


# ----------------- HISTORY / DOWNLOAD -----------------
@app.route('/history')
@login_required
def history():
    db = get_db()
    rows = db.execute(
        '''SELECT id, original_name, created_at
           FROM conversions
           WHERE user_id = ?
           ORDER BY created_at DESC''',
        (session['user_id'],)
    ).fetchall()
    return render_template('history.html', conversions=rows)


@app.route('/download/<int:conv_id>')
@login_required
def download(conv_id):
    db = get_db()
    row = db.execute(
        '''SELECT stored_xlsx, original_name
           FROM conversions
           WHERE id = ? AND user_id = ?''',
        (conv_id, session['user_id'])
    ).fetchone()

    if row is None:
        flash('එම file එක හමු නොවුණා.', 'danger')
        return redirect(url_for('history'))

    return send_file(
        row['stored_xlsx'],
        as_attachment=True,
        download_name=f"{os.path.splitext(row['original_name'])[0]}.xlsx"
    )


# ----------------- PREVIEW -----------------
@app.route('/preview/<int:conv_id>')
@login_required
def preview(conv_id):
    db = get_db()
    row = db.execute(
        '''SELECT stored_xlsx, original_name
           FROM conversions
           WHERE id = ? AND user_id = ?''',
        (conv_id, session['user_id'])
    ).fetchone()

    if row is None:
        flash('එම record එක හමු නොවුණා.', 'danger')
        return redirect(url_for('history'))

    try:
        df = pd.read_excel(row['stored_xlsx'])
    except Exception as e:
        flash(f'Excel preview කරන්න error: {e}', 'danger')
        return redirect(url_for('history'))

    table_html = df.head(20).to_html(
        classes='table table-sm table-bordered table-striped',
        index=False,
        border=0
    )

    return render_template(
        'preview.html',
        table_html=table_html,
        original_name=row['original_name']
    )


# ----------------- DELETE -----------------
@app.route('/delete/<int:conv_id>', methods=['POST'])
@login_required
def delete(conv_id):
    db = get_db()
    row = db.execute(
        '''SELECT stored_pdf, stored_xlsx
           FROM conversions
           WHERE id = ? AND user_id = ?''',
        (conv_id, session['user_id'])
    ).fetchone()

    if row is None:
        flash('Delete කරන්න file එක හමු නෑ.', 'danger')
        return redirect(url_for('history'))

    for path in [row['stored_pdf'], row['stored_xlsx']]:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    db.execute(
        'DELETE FROM conversions WHERE id = ? AND user_id = ?',
        (conv_id, session['user_id'])
    )
    db.commit()

    flash('Record එක delete වුණා.', 'success')
    return redirect(url_for('history'))


# ----------------- MAIN -----------------
if __name__ == '__main__':
    app.run(debug=True)