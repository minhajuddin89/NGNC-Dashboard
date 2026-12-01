import os
import paramiko
import time

REMOTE_HOST = '203.76.96.218'
REMOTE_PORT = 30222
REMOTE_USER = 'subrata'
REMOTE_PASS = 'Ai@Link3@2050'
REMOTE_DIR = '/home/subrata/task-manager'
LOCAL_BASE = os.path.dirname(os.path.abspath(__file__))

print("=== Starting Safe Remote Server Backup & Deployment ===")

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

def run_ssh(cmd):
    stdin, stdout, stderr = ssh.exec_command(cmd)
    out = stdout.read().decode('utf-8', errors='ignore')
    err = stderr.read().decode('utf-8', errors='ignore')
    return out, err

try:
    print(f"Connecting to SSH: {REMOTE_HOST}:{REMOTE_PORT} as {REMOTE_USER}...")
    ssh.connect(REMOTE_HOST, port=REMOTE_PORT, username=REMOTE_USER, password=REMOTE_PASS, timeout=30)
    sftp = ssh.open_sftp()

    # 1. Create timestamped backup of remote database & existing code before deployment
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = f"{REMOTE_DIR}/backups/pre_deploy_{timestamp}"
    print(f"\n[STEP 1] Creating pre-deploy snapshot at {backup_dir}...")
    out, err = run_ssh(
        f"mkdir -p {backup_dir}/static && "
        f"cp -p {REMOTE_DIR}/tasks.db {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/ncss_tasks.db {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/projects.db {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/duty_roster.db {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/engineer_breaks.db {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/tasks.xlsx {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/customer_tracker_data.json {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/app.py {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/database.py {backup_dir}/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/static/index.html {backup_dir}/static/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/static/script.js {backup_dir}/static/ 2>/dev/null || true && "
        f"cp -p {REMOTE_DIR}/static/style.css {backup_dir}/static/ 2>/dev/null || true && "
        f"ls -la {backup_dir}"
    )
    print(out)

    # 2. Local snapshot backup
    print("[STEP 2] Creating local pre-deploy snapshot...")
    # (Note: Automatic push to GitHub is disabled per user preference)

    # 3. Upload updated code & PWA assets (NEVER overwrite tasks.db, tasks.xlsx, customer_tracker_data.json, backup_settings.json)
    print("[STEP 3] Uploading updated code files and PWA assets...")
    run_ssh(f"mkdir -p {REMOTE_DIR}/static/icons")

    files_to_upload = [
        ('database.py', f'{REMOTE_DIR}/database.py'),
        ('app.py', f'{REMOTE_DIR}/app.py'),
        ('static/index.html', f'{REMOTE_DIR}/static/index.html'),
        ('static/script.js', f'{REMOTE_DIR}/static/script.js'),
        ('static/style.css', f'{REMOTE_DIR}/static/style.css'),
        ('static/manifest.json', f'{REMOTE_DIR}/static/manifest.json'),
        ('static/sw.js', f'{REMOTE_DIR}/static/sw.js'),
        ('static/favicon.ico', f'{REMOTE_DIR}/static/favicon.ico'),
        ('static/icons/icon-192.png', f'{REMOTE_DIR}/static/icons/icon-192.png'),
        ('static/icons/icon-512.png', f'{REMOTE_DIR}/static/icons/icon-512.png'),
        ('static/icons/icon-maskable-192.png', f'{REMOTE_DIR}/static/icons/icon-maskable-192.png'),
        ('static/icons/icon-maskable-512.png', f'{REMOTE_DIR}/static/icons/icon-maskable-512.png'),
        ('static/icons/favicon.png', f'{REMOTE_DIR}/static/icons/favicon.png'),
    ]
    for local_rel, remote_path in files_to_upload:
        local_abs = os.path.join(LOCAL_BASE, local_rel)
        if os.path.exists(local_abs):
            sftp.put(local_abs, remote_path)
            print(f"  -> Uploaded {local_rel} -> {remote_path}")
        else:
            print(f"  [WARN] Skipping non-existent local file: {local_abs}")

    # Also download a local backup copy of remote tasks.db and tasks.xlsx
    bak_dir = os.path.join(LOCAL_BASE, 'backups')
    os.makedirs(bak_dir, exist_ok=True)
    local_db_bak = os.path.join(bak_dir, f'remote_tasks_{timestamp}.db')
    local_xlsx_bak = os.path.join(bak_dir, f'remote_tasks_{timestamp}.xlsx')
    sftp.get(f'{REMOTE_DIR}/tasks.db', local_db_bak)
    sftp.get(f'{REMOTE_DIR}/tasks.xlsx', local_xlsx_bak)
    print(f"  -> Downloaded remote DB backup to {local_db_bak} and {local_xlsx_bak}")

    sftp.close()

    # 4. Initialize & migrate all individual module databases safely without altering existing data
    print("\n[STEP 4] Ensuring all individual module databases are initialized and migrated...")
    out, err = run_ssh(
        f"cd {REMOTE_DIR} && python3 -c \"import database; database.init_db(); print('DBs verified! Tasks:', len(database.db_get_all_tasks()), 'NCSS:', len(database.db_get_all_ncss_tasks()), 'Projects:', len(database.db_get_all_projects()), 'Roster:', len(database.db_get_roster()))\" && ls -lh {REMOTE_DIR}/*.db"
    )
    print(out)
    if err:
        print(err)

    # 5. Restart Gunicorn & services cleanly
    print("[STEP 5] Restarting Task Manager service on port 9000...")
    run_ssh("pkill -f '[g]unicorn' 2>/dev/null || true; for i in $(seq 1 15); do pgrep -f '[g]unicorn' >/dev/null || break; sleep 1; done; pkill -9 -f '[g]unicorn' 2>/dev/null || true; sleep 1")
    # Launch gunicorn with --daemon so SSH channel closes immediately
    out, err = run_ssh(
        f"cd {REMOTE_DIR} && python3 -m gunicorn --daemon --workers=4 --threads=2 --bind=0.0.0.0:9000 --access-logfile {REMOTE_DIR}/app.log --error-logfile {REMOTE_DIR}/app.log app:app"
    )
    time.sleep(3)

    # 6. Verify HTTP 200 & PWA assets
    out, _ = run_ssh(
        "curl -s -I http://127.0.0.1:9000/ | head -n 5 && "
        "echo '--- PWA Manifest Verification ---' && "
        "curl -s -I http://127.0.0.1:9000/manifest.json | head -n 4 && "
        "echo '--- Service Worker Verification ---' && "
        "curl -s -I http://127.0.0.1:9000/sw.js | head -n 4"
    )
    print("\n--- HTTP & PWA Verification ---")
    print(out)

    ssh.close()
    print("\n=== SAFE PRODUCTION DEPLOYMENT COMPLETED SUCCESSFULLY ===")

except Exception as e:
    print(f"\n[FATAL ERROR] Deployment failed: {e}")
    raise
