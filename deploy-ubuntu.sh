#!/bin/bash
# deploy-ubuntu.sh — Install & Update AssetCore di Ubuntu
# Jalankan sebagai root: sudo bash deploy-ubuntu.sh

set -e

APP_DIR="/var/www/assetcore"
DATA_DIR="/var/lib/assetcore"
SERVICE_NAME="assetcore"
REPO_URL="https://github.com/barangbaru/solid-apps-assetcore.git"
REPO_SUBDIR="."

IS_UPDATE=false
[ -f "$APP_DIR/wsgi.py" ] && IS_UPDATE=true

if $IS_UPDATE; then
    echo "========================================"
    echo " MODE: UPDATE APLIKASI"
    echo "========================================"
else
    echo "========================================"
    echo " MODE: INSTALL BARU"
    echo "========================================"
fi

# [1] System dependencies
if ! $IS_UPDATE; then
    echo "=== [1/7] Install system dependencies ==="
    apt-get update -qq
    apt-get install -y python3 python3-pip python3-venv nginx git rsync
else
    echo "=== [1/7] Lewati install system (mode update) ==="
fi

# [2] Tarik kode terbaru
echo "=== [2/7] Tarik kode terbaru dari GitHub ==="
TMPDIR=$(mktemp -d)
git clone --depth=1 "$REPO_URL" "$TMPDIR/repo" -q
rsync -a --delete \
    --exclude='.env' \
    --exclude='venv/' \
    --exclude='__pycache__/' \
    --exclude='*.pyc' \
    "$TMPDIR/repo/$REPO_SUBDIR/" "$APP_DIR/"
rm -rf "$TMPDIR"
echo "  >> Kode berhasil diperbarui."

# [3] Virtual environment
echo "=== [3/7] Update virtual environment ==="
cd "$APP_DIR"
python3 -m venv venv
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r requirements.txt -q
echo "  >> Dependencies up to date."

# [4] File .env
echo "=== [4/7] Konfigurasi .env ==="
if [ ! -f "$APP_DIR/.env" ]; then
    cp "$APP_DIR/.env.example" "$APP_DIR/.env"
    SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    sed -i "s|GANTI_DENGAN_RANDOM_STRING_PANJANG|$SECRET|g" "$APP_DIR/.env"
    sed -i "s|DATABASE_PATH=.*|DATABASE_PATH=$DATA_DIR/assetcore.db|g" "$APP_DIR/.env"
    echo "  >> .env baru dibuat."
else
    echo "  >> .env sudah ada."
    CURRENT_DB=$(grep '^DATABASE_PATH=' "$APP_DIR/.env" | cut -d= -f2- || true)
    if [ -n "$CURRENT_DB" ] && [ "$CURRENT_DB" != "$DATA_DIR/assetcore.db" ]; then
        echo "  >> DATABASE_PATH lama: $CURRENT_DB — migrasi ke $DATA_DIR/assetcore.db"
        mkdir -p "$DATA_DIR"
        [ -f "$CURRENT_DB" ] && mv "$CURRENT_DB" "$DATA_DIR/assetcore.db" && echo "  >> Database dipindahkan."
        sed -i "s|DATABASE_PATH=.*|DATABASE_PATH=$DATA_DIR/assetcore.db|g" "$APP_DIR/.env"
    else
        echo "  >> DATABASE_PATH sudah benar."
    fi
fi

# [5] Direktori & permission
echo "=== [5/7] Setup direktori & permission ==="
mkdir -p "$DATA_DIR" /var/log/assetcore
chown -R www-data:www-data "$APP_DIR" "$DATA_DIR"
chmod 750 "$DATA_DIR"
find "$APP_DIR/venv/bin" -type f -exec chmod +x {} \;

# [6] Systemd
echo "=== [6/7] Install & restart service ==="
cp "$APP_DIR/assetcore.service" /etc/systemd/system/${SERVICE_NAME}.service
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"
sleep 2
systemctl status "$SERVICE_NAME" --no-pager -l

# [7] Nginx
echo "=== [7/7] Konfigurasi Nginx ==="
if [ ! -f /etc/nginx/sites-available/assetcore ]; then
    cat > /etc/nginx/sites-available/assetcore << 'NGINXCONF'
server {
    listen 80;
    server_name _;
    client_max_body_size 10M;
    location / {
        proxy_pass         http://unix:/run/assetcore/assetcore.sock;
        proxy_set_header   Host              $host;
        proxy_set_header   X-Real-IP         $remote_addr;
        proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
        proxy_read_timeout 120;
    }
    location /static/ {
        alias /var/www/assetcore/static/;
        expires 7d;
        add_header Cache-Control "public";
    }
}
NGINXCONF
    ln -sf /etc/nginx/sites-available/assetcore /etc/nginx/sites-enabled/assetcore
    echo "  >> Config Nginx baru dibuat."
else
    echo "  >> Config Nginx sudah ada, dilewati."
fi
nginx -t && systemctl reload nginx

echo ""
echo "========================================"
if $IS_UPDATE; then echo " UPDATE SELESAI"; else echo " INSTALL SELESAI"; fi
echo "========================================"
echo " URL      : http://$(hostname -I | awk '{print $1}')"
echo " Database : $DATA_DIR/assetcore.db"
echo " Log      : journalctl -u assetcore -f"
if ! $IS_UPDATE; then
    echo "========================================"
    echo " LOGIN AWAL: superadmin / Admin@123"
    echo " !! Segera ganti password setelah login !!"
fi
echo "========================================"
