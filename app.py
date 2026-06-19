from flask import (Flask, render_template, request, redirect, url_for,
                   flash, g, session, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3, os, json, secrets, requests as req_lib
from datetime import datetime, date, timedelta

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'assetcore-secret-2024!')

_default_db = os.path.join(os.path.dirname(__file__), 'assetcore.db')
DB_PATH = os.environ.get('DATABASE_PATH', _default_db)
EVALUASI_DB_PATH = os.environ.get('EVALUASI_DB_PATH', '')

# ─── DB ───────────────────────────────────────────────────────────────────────

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop('db', None)
    if db: db.close()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT DEFAULT '',
    role TEXT DEFAULT 'admin',
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    divisi TEXT DEFAULT '',
    jabatan TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    email TEXT DEFAULT '',
    evaluasi_id INTEGER DEFAULT NULL,
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    device_type TEXT DEFAULT 'Laptop',
    brand TEXT DEFAULT '',
    os TEXT DEFAULT '',
    os_license_type TEXT DEFAULT '',
    processor TEXT DEFAULT '',
    ram TEXT DEFAULT '',
    disk TEXT DEFAULT '',
    office_version TEXT DEFAULT '',
    asset_tag TEXT DEFAULT '',
    serial_number TEXT DEFAULT '',
    purchase_date TEXT DEFAULT '',
    condition TEXT DEFAULT 'Baik',
    notes TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS asset_software (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER REFERENCES assets(id) ON DELETE CASCADE,
    software_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS infrastructure (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_type TEXT NOT NULL,
    brand TEXT DEFAULT '',
    model TEXT DEFAULT '',
    description TEXT DEFAULT '',
    serial_number TEXT DEFAULT '',
    nickname TEXT DEFAULT '',
    ups_group TEXT DEFAULT '',
    location TEXT DEFAULT '',
    status TEXT DEFAULT 'Aktif',
    condition_notes TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS licenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    software_name TEXT NOT NULL,
    license_key TEXT DEFAULT '',
    license_type TEXT DEFAULT 'Perpetual',
    version TEXT DEFAULT '',
    year INTEGER DEFAULT NULL,
    max_seats INTEGER DEFAULT 1,
    is_active INTEGER DEFAULT 1,
    notes TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS license_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    license_id INTEGER REFERENCES licenses(id) ON DELETE CASCADE,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    seat_number INTEGER DEFAULT 1,
    assigned_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    category TEXT DEFAULT 'SaaS',
    billing_cycle TEXT DEFAULT 'Monthly',
    start_date TEXT DEFAULT '',
    end_date TEXT DEFAULT '',
    username TEXT DEFAULT '',
    password TEXT DEFAULT '',
    access_url TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS software_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    software_name TEXT NOT NULL,
    version TEXT DEFAULT '',
    reason TEXT DEFAULT '',
    status TEXT DEFAULT 'Pending',
    requested_at TEXT DEFAULT (datetime('now','localtime')),
    resolved_at TEXT DEFAULT '',
    resolved_by TEXT DEFAULT '',
    notes TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);
"""

DEFAULT_SETTINGS = {
    'app_name': 'AssetCore',
    'evaluasi_db_path': '',
    'openwa_url': '',
    'openwa_api_key': '',
    'openwa_session_id': 'default',
    'openwa_enabled': '0',
    'subscription_reminder_days': '7',
}

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        db.execute('INSERT OR IGNORE INTO app_settings(key,value) VALUES(?,?)', (k, v))
    # superadmin default
    pw = generate_password_hash('Admin@123')
    db.execute('INSERT OR IGNORE INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)',
               ('superadmin', pw, 'Super Admin', 'superadmin'))
    db.commit()
    db.close()

def get_settings(db):
    rows = db.execute('SELECT key, value FROM app_settings').fetchall()
    cfg = dict(DEFAULT_SETTINGS)
    cfg.update({r['key']: r['value'] for r in rows})
    return cfg

def save_setting(db, key, value):
    db.execute('INSERT OR REPLACE INTO app_settings(key,value) VALUES(?,?)', (key, value))

# ─── Auth ─────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def superadmin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        if session.get('role') != 'superadmin':
            flash('Akses ditolak.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated

@app.context_processor
def inject_globals():
    db = get_db()
    cfg = get_settings(db)
    return dict(current_user=session.get('username'), current_role=session.get('role'),
                app_name=cfg.get('app_name', 'AssetCore'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        db = get_db()
        u = db.execute('SELECT * FROM users WHERE username=? AND is_active=1',
                       (request.form['username'].strip(),)).fetchone()
        if u and check_password_hash(u['password_hash'], request.form['password']):
            session['user_id'] = u['id']
            session['username'] = u['username']
            session['role'] = u['role']
            session['full_name'] = u['full_name']
            return redirect(url_for('dashboard'))
        flash('Username atau password salah.', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ─── Dashboard ────────────────────────────────────────────────────────────────

@app.route('/')
@login_required
def dashboard():
    db = get_db()
    stats = {
        'assets':    db.execute('SELECT COUNT(*) FROM assets').fetchone()[0],
        'infra':     db.execute('SELECT COUNT(*) FROM infrastructure').fetchone()[0],
        'licenses':  db.execute('SELECT COUNT(*) FROM licenses WHERE is_active=1').fetchone()[0],
        'subs':      db.execute('SELECT COUNT(*) FROM subscriptions WHERE is_active=1').fetchone()[0],
        'requests':  db.execute("SELECT COUNT(*) FROM software_requests WHERE status='Pending'").fetchone()[0],
        'employees': db.execute('SELECT COUNT(*) FROM employees WHERE is_active=1').fetchone()[0],
    }
    # Subscription yang hampir berakhir (≤30 hari)
    today = date.today().isoformat()
    limit = (date.today() + timedelta(days=30)).isoformat()
    expiring = db.execute(
        "SELECT * FROM subscriptions WHERE is_active=1 AND end_date!='' AND end_date BETWEEN ? AND ? ORDER BY end_date",
        (today, limit)).fetchall()
    # Request terbaru
    recent_requests = db.execute(
        "SELECT r.*, e.name as emp_name FROM software_requests r LEFT JOIN employees e ON r.employee_id=e.id ORDER BY r.requested_at DESC LIMIT 5"
    ).fetchall()
    return render_template('dashboard.html', stats=stats, expiring=expiring, recent_requests=recent_requests)

# ─── Employees ────────────────────────────────────────────────────────────────

@app.route('/employees')
@login_required
def employees_list():
    db = get_db()
    q = request.args.get('q', '')
    if q:
        emps = db.execute(
            "SELECT e.*, COUNT(a.id) as asset_count FROM employees e LEFT JOIN assets a ON a.employee_id=e.id WHERE e.is_active=1 AND (e.name LIKE ? OR e.divisi LIKE ?) GROUP BY e.id ORDER BY e.name",
            (f'%{q}%', f'%{q}%')).fetchall()
    else:
        emps = db.execute(
            "SELECT e.*, COUNT(a.id) as asset_count FROM employees e LEFT JOIN assets a ON a.employee_id=e.id WHERE e.is_active=1 GROUP BY e.id ORDER BY e.divisi, e.name"
        ).fetchall()
    cfg = get_settings(db)
    return render_template('employees/list.html', employees=emps, q=q, cfg=cfg)

@app.route('/employees/sync', methods=['POST'])
@superadmin_required
def employees_sync():
    db = get_db()
    cfg = get_settings(db)
    eval_path = request.form.get('evaluasi_db_path', '').strip() or cfg.get('evaluasi_db_path', '').strip()
    if not eval_path or not os.path.isfile(eval_path):
        return jsonify({'ok': False, 'msg': f'File DB evaluasi tidak ditemukan: {eval_path}'})
    try:
        edb = sqlite3.connect(eval_path)
        edb.row_factory = sqlite3.Row
        rows = edb.execute("SELECT id, name, divisi, jabatan, phone, email FROM employees WHERE is_active=1").fetchall()
        edb.close()
        added = updated = 0
        for r in rows:
            existing = db.execute('SELECT id FROM employees WHERE evaluasi_id=?', (r['id'],)).fetchone()
            if existing:
                db.execute('UPDATE employees SET name=?,divisi=?,jabatan=?,phone=?,email=? WHERE evaluasi_id=?',
                           (r['name'], r['divisi'] or '', r['jabatan'] or '', r['phone'] or '', r['email'] or '', r['id']))
                updated += 1
            else:
                db.execute('INSERT INTO employees(name,divisi,jabatan,phone,email,evaluasi_id) VALUES(?,?,?,?,?,?)',
                           (r['name'], r['divisi'] or '', r['jabatan'] or '', r['phone'] or '', r['email'] or '', r['id']))
                added += 1
        save_setting(db, 'evaluasi_db_path', eval_path)
        db.commit()
        return jsonify({'ok': True, 'msg': f'Sync selesai: {added} baru, {updated} diperbarui.'})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})

@app.route('/employees/add', methods=['GET', 'POST'])
@login_required
def employee_add():
    db = get_db()
    if request.method == 'POST':
        db.execute('INSERT INTO employees(name,divisi,jabatan,phone,email) VALUES(?,?,?,?,?)',
                   (request.form['name'].strip(), request.form.get('divisi','').strip(),
                    request.form.get('jabatan','').strip(), request.form.get('phone','').strip(),
                    request.form.get('email','').strip()))
        db.commit()
        flash('Karyawan ditambahkan.', 'success')
        return redirect(url_for('employees_list'))
    return render_template('employees/form.html', emp=None)

@app.route('/employees/<int:eid>/edit', methods=['GET', 'POST'])
@login_required
def employee_edit(eid):
    db = get_db()
    emp = db.execute('SELECT * FROM employees WHERE id=?', (eid,)).fetchone()
    if not emp: flash('Karyawan tidak ditemukan.', 'danger'); return redirect(url_for('employees_list'))
    if request.method == 'POST':
        db.execute('UPDATE employees SET name=?,divisi=?,jabatan=?,phone=?,email=? WHERE id=?',
                   (request.form['name'].strip(), request.form.get('divisi','').strip(),
                    request.form.get('jabatan','').strip(), request.form.get('phone','').strip(),
                    request.form.get('email','').strip(), eid))
        db.commit()
        flash('Data karyawan diperbarui.', 'success')
        return redirect(url_for('employees_list'))
    return render_template('employees/form.html', emp=emp)

# ─── Assets (Laptop/PC) ───────────────────────────────────────────────────────

@app.route('/assets')
@login_required
def assets_list():
    db = get_db()
    q = request.args.get('q', '')
    divisi = request.args.get('divisi', '')
    sql = """SELECT a.*, e.name as emp_name, e.divisi
             FROM assets a LEFT JOIN employees e ON a.employee_id=e.id WHERE 1=1"""
    params = []
    if q:
        sql += ' AND (e.name LIKE ? OR a.device_type LIKE ? OR a.asset_tag LIKE ?)'
        params += [f'%{q}%']*3
    if divisi:
        sql += ' AND e.divisi=?'; params.append(divisi)
    sql += ' ORDER BY e.divisi, e.name'
    assets = db.execute(sql, params).fetchall()
    divisis = [r[0] for r in db.execute("SELECT DISTINCT divisi FROM employees WHERE divisi!='' ORDER BY divisi").fetchall()]
    return render_template('assets/list.html', assets=assets, q=q, divisi=divisi, divisis=divisis)

@app.route('/assets/new', methods=['GET', 'POST'])
@login_required
def asset_new():
    db = get_db()
    employees = db.execute('SELECT id,name,divisi FROM employees WHERE is_active=1 ORDER BY divisi,name').fetchall()
    if request.method == 'POST':
        cur = db.execute(
            'INSERT INTO assets(employee_id,device_type,brand,os,os_license_type,processor,ram,disk,office_version,asset_tag,serial_number,purchase_date,condition,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (request.form.get('employee_id') or None, request.form.get('device_type','Laptop'),
             request.form.get('brand',''), request.form.get('os',''), request.form.get('os_license_type',''),
             request.form.get('processor',''), request.form.get('ram',''), request.form.get('disk',''),
             request.form.get('office_version',''), request.form.get('asset_tag',''),
             request.form.get('serial_number',''), request.form.get('purchase_date',''),
             request.form.get('condition','Baik'), request.form.get('notes','')))
        aid = cur.lastrowid
        softwares = [s.strip() for s in request.form.get('softwares','').split('\n') if s.strip()]
        for s in softwares:
            db.execute('INSERT INTO asset_software(asset_id,software_name) VALUES(?,?)', (aid, s))
        db.commit()
        flash('Asset berhasil ditambahkan.', 'success')
        return redirect(url_for('asset_detail', aid=aid))
    return render_template('assets/form.html', asset=None, employees=employees)

@app.route('/assets/<int:aid>')
@login_required
def asset_detail(aid):
    db = get_db()
    asset = db.execute('SELECT a.*, e.name as emp_name, e.divisi, e.jabatan, e.phone, e.email FROM assets a LEFT JOIN employees e ON a.employee_id=e.id WHERE a.id=?', (aid,)).fetchone()
    if not asset: flash('Asset tidak ditemukan.', 'danger'); return redirect(url_for('assets_list'))
    softwares = db.execute('SELECT * FROM asset_software WHERE asset_id=? ORDER BY software_name', (aid,)).fetchall()
    return render_template('assets/detail.html', asset=asset, softwares=softwares)

@app.route('/assets/<int:aid>/edit', methods=['GET', 'POST'])
@login_required
def asset_edit(aid):
    db = get_db()
    asset = db.execute('SELECT * FROM assets WHERE id=?', (aid,)).fetchone()
    if not asset: flash('Asset tidak ditemukan.', 'danger'); return redirect(url_for('assets_list'))
    employees = db.execute('SELECT id,name,divisi FROM employees WHERE is_active=1 ORDER BY divisi,name').fetchall()
    if request.method == 'POST':
        db.execute(
            'UPDATE assets SET employee_id=?,device_type=?,brand=?,os=?,os_license_type=?,processor=?,ram=?,disk=?,office_version=?,asset_tag=?,serial_number=?,purchase_date=?,condition=?,notes=?,updated_at=datetime("now","localtime") WHERE id=?',
            (request.form.get('employee_id') or None, request.form.get('device_type','Laptop'),
             request.form.get('brand',''), request.form.get('os',''), request.form.get('os_license_type',''),
             request.form.get('processor',''), request.form.get('ram',''), request.form.get('disk',''),
             request.form.get('office_version',''), request.form.get('asset_tag',''),
             request.form.get('serial_number',''), request.form.get('purchase_date',''),
             request.form.get('condition','Baik'), request.form.get('notes',''), aid))
        db.execute('DELETE FROM asset_software WHERE asset_id=?', (aid,))
        softwares = [s.strip() for s in request.form.get('softwares','').split('\n') if s.strip()]
        for s in softwares:
            db.execute('INSERT INTO asset_software(asset_id,software_name) VALUES(?,?)', (aid, s))
        db.commit()
        flash('Asset diperbarui.', 'success')
        return redirect(url_for('asset_detail', aid=aid))
    softwares = db.execute('SELECT software_name FROM asset_software WHERE asset_id=? ORDER BY software_name', (aid,)).fetchall()
    sw_text = '\n'.join(r['software_name'] for r in softwares)
    return render_template('assets/form.html', asset=asset, employees=employees, sw_text=sw_text)

@app.route('/assets/<int:aid>/delete', methods=['POST'])
@superadmin_required
def asset_delete(aid):
    db = get_db()
    db.execute('DELETE FROM assets WHERE id=?', (aid,))
    db.commit()
    flash('Asset dihapus.', 'success')
    return redirect(url_for('assets_list'))

# ─── Infrastructure ───────────────────────────────────────────────────────────

@app.route('/infrastructure')
@login_required
def infra_list():
    db = get_db()
    q = request.args.get('q', '')
    dtype = request.args.get('dtype', '')
    sql = 'SELECT * FROM infrastructure WHERE 1=1'
    params = []
    if q:
        sql += ' AND (device_type LIKE ? OR model LIKE ? OR nickname LIKE ? OR serial_number LIKE ?)'
        params += [f'%{q}%']*4
    if dtype:
        sql += ' AND device_type=?'; params.append(dtype)
    sql += ' ORDER BY device_type, nickname'
    items = db.execute(sql, params).fetchall()
    dtypes = [r[0] for r in db.execute("SELECT DISTINCT device_type FROM infrastructure ORDER BY device_type").fetchall()]
    return render_template('infrastructure/list.html', items=items, q=q, dtype=dtype, dtypes=dtypes)

@app.route('/infrastructure/new', methods=['GET', 'POST'])
@login_required
def infra_new():
    db = get_db()
    if request.method == 'POST':
        db.execute('INSERT INTO infrastructure(device_type,brand,model,description,serial_number,nickname,ups_group,location,status,condition_notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (request.form.get('device_type',''), request.form.get('brand',''),
                    request.form.get('model',''), request.form.get('description',''),
                    request.form.get('serial_number',''), request.form.get('nickname',''),
                    request.form.get('ups_group',''), request.form.get('location',''),
                    request.form.get('status','Aktif'), request.form.get('condition_notes','')))
        db.commit()
        flash('Perangkat ditambahkan.', 'success')
        return redirect(url_for('infra_list'))
    return render_template('infrastructure/form.html', item=None)

@app.route('/infrastructure/<int:iid>/edit', methods=['GET', 'POST'])
@login_required
def infra_edit(iid):
    db = get_db()
    item = db.execute('SELECT * FROM infrastructure WHERE id=?', (iid,)).fetchone()
    if not item: flash('Perangkat tidak ditemukan.', 'danger'); return redirect(url_for('infra_list'))
    if request.method == 'POST':
        db.execute('UPDATE infrastructure SET device_type=?,brand=?,model=?,description=?,serial_number=?,nickname=?,ups_group=?,location=?,status=?,condition_notes=? WHERE id=?',
                   (request.form.get('device_type',''), request.form.get('brand',''),
                    request.form.get('model',''), request.form.get('description',''),
                    request.form.get('serial_number',''), request.form.get('nickname',''),
                    request.form.get('ups_group',''), request.form.get('location',''),
                    request.form.get('status','Aktif'), request.form.get('condition_notes',''), iid))
        db.commit()
        flash('Perangkat diperbarui.', 'success')
        return redirect(url_for('infra_list'))
    return render_template('infrastructure/form.html', item=item)

@app.route('/infrastructure/<int:iid>/delete', methods=['POST'])
@superadmin_required
def infra_delete(iid):
    db = get_db()
    db.execute('DELETE FROM infrastructure WHERE id=?', (iid,))
    db.commit()
    flash('Perangkat dihapus.', 'success')
    return redirect(url_for('infra_list'))

# ─── Licenses ─────────────────────────────────────────────────────────────────

@app.route('/licenses')
@login_required
def licenses_list():
    db = get_db()
    q = request.args.get('q', '')
    if q:
        lics = db.execute("SELECT l.*, COUNT(la.id) as assigned FROM licenses l LEFT JOIN license_assignments la ON la.license_id=l.id WHERE l.software_name LIKE ? GROUP BY l.id ORDER BY l.software_name", (f'%{q}%',)).fetchall()
    else:
        lics = db.execute("SELECT l.*, COUNT(la.id) as assigned FROM licenses l LEFT JOIN license_assignments la ON la.license_id=l.id GROUP BY l.id ORDER BY l.software_name").fetchall()
    return render_template('licenses/list.html', licenses=lics, q=q)

@app.route('/licenses/new', methods=['GET', 'POST'])
@login_required
def license_new():
    db = get_db()
    employees = db.execute('SELECT id,name,divisi FROM employees WHERE is_active=1 ORDER BY name').fetchall()
    if request.method == 'POST':
        cur = db.execute('INSERT INTO licenses(software_name,license_key,license_type,version,year,max_seats,notes) VALUES(?,?,?,?,?,?,?)',
                   (request.form['software_name'].strip(), request.form.get('license_key','').strip(),
                    request.form.get('license_type','Perpetual'), request.form.get('version','').strip(),
                    request.form.get('year') or None, request.form.get('max_seats',1),
                    request.form.get('notes','').strip()))
        lid = cur.lastrowid
        # assignments
        for emp_id in request.form.getlist('assigned_employees'):
            if emp_id:
                db.execute('INSERT INTO license_assignments(license_id,employee_id) VALUES(?,?)', (lid, emp_id))
        db.commit()
        flash('Lisensi ditambahkan.', 'success')
        return redirect(url_for('licenses_list'))
    return render_template('licenses/form.html', lic=None, employees=employees, assignments=[])

@app.route('/licenses/<int:lid>/edit', methods=['GET', 'POST'])
@login_required
def license_edit(lid):
    db = get_db()
    lic = db.execute('SELECT * FROM licenses WHERE id=?', (lid,)).fetchone()
    if not lic: flash('Lisensi tidak ditemukan.', 'danger'); return redirect(url_for('licenses_list'))
    employees = db.execute('SELECT id,name,divisi FROM employees WHERE is_active=1 ORDER BY name').fetchall()
    if request.method == 'POST':
        db.execute('UPDATE licenses SET software_name=?,license_key=?,license_type=?,version=?,year=?,max_seats=?,notes=?,is_active=? WHERE id=?',
                   (request.form['software_name'].strip(), request.form.get('license_key','').strip(),
                    request.form.get('license_type','Perpetual'), request.form.get('version','').strip(),
                    request.form.get('year') or None, request.form.get('max_seats',1),
                    request.form.get('notes','').strip(), 1 if request.form.get('is_active') else 0, lid))
        db.execute('DELETE FROM license_assignments WHERE license_id=?', (lid,))
        for emp_id in request.form.getlist('assigned_employees'):
            if emp_id:
                db.execute('INSERT INTO license_assignments(license_id,employee_id) VALUES(?,?)', (lid, emp_id))
        db.commit()
        flash('Lisensi diperbarui.', 'success')
        return redirect(url_for('licenses_list'))
    assignments = [r['employee_id'] for r in db.execute('SELECT employee_id FROM license_assignments WHERE license_id=?', (lid,)).fetchall()]
    return render_template('licenses/form.html', lic=lic, employees=employees, assignments=assignments)

@app.route('/licenses/<int:lid>/delete', methods=['POST'])
@superadmin_required
def license_delete(lid):
    db = get_db()
    db.execute('DELETE FROM licenses WHERE id=?', (lid,))
    db.commit()
    flash('Lisensi dihapus.', 'success')
    return redirect(url_for('licenses_list'))

# ─── Subscriptions ────────────────────────────────────────────────────────────

@app.route('/subscriptions')
@login_required
def subscriptions_list():
    db = get_db()
    today = date.today().isoformat()
    subs = db.execute('SELECT * FROM subscriptions ORDER BY is_active DESC, end_date').fetchall()
    return render_template('subscriptions/list.html', subscriptions=subs, today=today)

@app.route('/subscriptions/new', methods=['GET', 'POST'])
@login_required
def subscription_new():
    db = get_db()
    if request.method == 'POST':
        db.execute('INSERT INTO subscriptions(provider,category,billing_cycle,start_date,end_date,username,password,access_url,notes) VALUES(?,?,?,?,?,?,?,?,?)',
                   (request.form['provider'].strip(), request.form.get('category','SaaS'),
                    request.form.get('billing_cycle','Monthly'), request.form.get('start_date',''),
                    request.form.get('end_date',''), request.form.get('username','').strip(),
                    request.form.get('password','').strip(), request.form.get('access_url','').strip(),
                    request.form.get('notes','').strip()))
        db.commit()
        flash('Subscription ditambahkan.', 'success')
        return redirect(url_for('subscriptions_list'))
    return render_template('subscriptions/form.html', sub=None)

@app.route('/subscriptions/<int:sid>/edit', methods=['GET', 'POST'])
@login_required
def subscription_edit(sid):
    db = get_db()
    sub = db.execute('SELECT * FROM subscriptions WHERE id=?', (sid,)).fetchone()
    if not sub: flash('Tidak ditemukan.', 'danger'); return redirect(url_for('subscriptions_list'))
    if request.method == 'POST':
        db.execute('UPDATE subscriptions SET provider=?,category=?,billing_cycle=?,start_date=?,end_date=?,username=?,password=?,access_url=?,notes=?,is_active=? WHERE id=?',
                   (request.form['provider'].strip(), request.form.get('category','SaaS'),
                    request.form.get('billing_cycle','Monthly'), request.form.get('start_date',''),
                    request.form.get('end_date',''), request.form.get('username','').strip(),
                    request.form.get('password','').strip(), request.form.get('access_url','').strip(),
                    request.form.get('notes','').strip(), 1 if request.form.get('is_active') else 0, sid))
        db.commit()
        flash('Subscription diperbarui.', 'success')
        return redirect(url_for('subscriptions_list'))
    return render_template('subscriptions/form.html', sub=sub)

@app.route('/subscriptions/<int:sid>/delete', methods=['POST'])
@superadmin_required
def subscription_delete(sid):
    db = get_db()
    db.execute('DELETE FROM subscriptions WHERE id=?', (sid,))
    db.commit()
    flash('Subscription dihapus.', 'success')
    return redirect(url_for('subscriptions_list'))

# ─── Software Requests ────────────────────────────────────────────────────────

@app.route('/requests')
@login_required
def requests_list():
    db = get_db()
    status_filter = request.args.get('status', '')
    sql = "SELECT r.*, e.name as emp_name, e.divisi FROM software_requests r LEFT JOIN employees e ON r.employee_id=e.id WHERE 1=1"
    params = []
    if status_filter:
        sql += ' AND r.status=?'; params.append(status_filter)
    sql += ' ORDER BY r.requested_at DESC'
    reqs = db.execute(sql, params).fetchall()
    return render_template('requests/list.html', requests=reqs, status_filter=status_filter)

@app.route('/requests/new', methods=['GET', 'POST'])
@login_required
def request_new():
    db = get_db()
    employees = db.execute('SELECT id,name,divisi FROM employees WHERE is_active=1 ORDER BY name').fetchall()
    if request.method == 'POST':
        db.execute('INSERT INTO software_requests(employee_id,software_name,version,reason) VALUES(?,?,?,?)',
                   (request.form.get('employee_id') or None, request.form['software_name'].strip(),
                    request.form.get('version','').strip(), request.form.get('reason','').strip()))
        db.commit()
        flash('Request ditambahkan.', 'success')
        return redirect(url_for('requests_list'))
    return render_template('requests/form.html', req=None, employees=employees)

@app.route('/requests/<int:rid>/status', methods=['POST'])
@login_required
def request_update_status(rid):
    db = get_db()
    new_status = request.form.get('status')
    notes = request.form.get('notes', '').strip()
    resolved_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S') if new_status in ('Approved','Rejected','Installed') else ''
    db.execute('UPDATE software_requests SET status=?,notes=?,resolved_at=?,resolved_by=? WHERE id=?',
               (new_status, notes, resolved_at, session.get('full_name',''), rid))
    db.commit()
    flash(f'Status diubah ke {new_status}.', 'success')
    return redirect(url_for('requests_list'))

@app.route('/requests/<int:rid>/delete', methods=['POST'])
@superadmin_required
def request_delete(rid):
    db = get_db()
    db.execute('DELETE FROM software_requests WHERE id=?', (rid,))
    db.commit()
    flash('Request dihapus.', 'success')
    return redirect(url_for('requests_list'))

# ─── Settings ─────────────────────────────────────────────────────────────────

@app.route('/settings', methods=['GET', 'POST'])
@superadmin_required
def settings():
    db = get_db()
    if request.method == 'POST':
        for k in ['app_name','evaluasi_db_path','openwa_url','openwa_api_key','openwa_session_id','subscription_reminder_days']:
            save_setting(db, k, request.form.get(k,'').strip())
        save_setting(db, 'openwa_enabled', '1' if request.form.get('openwa_enabled') else '0')
        db.commit()
        flash('Pengaturan disimpan.', 'success')
        return redirect(url_for('settings'))
    cfg = get_settings(db)
    return render_template('settings.html', cfg=cfg)

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5001)
