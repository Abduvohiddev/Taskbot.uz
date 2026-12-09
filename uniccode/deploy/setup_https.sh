#!/usr/bin/env bash
# Mini App va admin panel uchun HTTPS (Telegram Mini App faqat https manzilni ochadi).
# Avval domen (masalan kod.taskbot.uz) DNS A-yozuvi shu server IP siga yo'naltirilgan bo'lishi kerak. Root sifatida:
#   curl -fsSL https://raw.githubusercontent.com/Abduvohiddev/Taskbot.uz/claude/gifted-knuth-095ih4/uniccode/deploy/setup_https.sh | bash -s kod.taskbot.uz
# Nima qiladi: nginx (bo'lmasa o'rnatadi) -> https://DOMEN -> admin panel porti; Let's Encrypt sertifikati (certbot);
# .env ga PANEL_URL=https://DOMEN va MINIAPP_URL=https://DOMEN/app yozadi va botni qayta ko'taradi.
set -euo pipefail

DOMAIN="${1:-${DOMAIN:-}}"
EMAIL="${2:-${EMAIL:-}}"
BASE=/opt/uniccode
ENVF=$BASE/.env

[ "$(id -u)" = 0 ] || { echo "root sifatida ishga tushiring"; exit 1; }
[ -n "$DOMAIN" ] || { echo "Domen berilmagan. Masalan: ... | bash -s kod.taskbot.uz"; exit 1; }
[ -f $ENVF ] || { echo "$ENVF yo'q - avval install.sh ni ishga tushiring"; exit 1; }
PORT=$(grep '^PANEL_HOST_PORT=' $ENVF | tail -1 | cut -d= -f2)
[ -n "$PORT" ] || { echo "PANEL_HOST_PORT .env da yo'q - avval install.sh ni ishga tushiring"; exit 1; }

# 1. DNS shu serverga qarayaptimi (aks holda sertifikat olinmaydi)
DNS_IP=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)
if [ -z "$DNS_IP" ]; then
  echo "XATO: $DOMAIN DNS da topilmadi. A-yozuvini shu server IP siga qo'shing va 5-10 daqiqadan keyin qayta urining."
  exit 1
fi
if ! hostname -I | tr ' ' '\n' | grep -qx "$DNS_IP"; then
  MYIP=$(curl -fsS -m 5 https://api.ipify.org 2>/dev/null || true)
  if [ "$DNS_IP" != "$MYIP" ]; then
    echo "XATO: $DOMAIN -> $DNS_IP, bu server esa $(hostname -I | awk '{print $1}') ${MYIP:+/ $MYIP}. DNS ni tekshiring."
    exit 1
  fi
fi

# 2. 80/443 portlarni kim egallagan: hostdagi nginx bo'lsa - unga qo'shamiz, Docker konteyner bo'lsa - to'xtaymiz
BUSY=$(ss -ltnpH '( sport = :80 or sport = :443 )' 2>/dev/null || true)
if echo "$BUSY" | grep -q 'docker-proxy'; then
  echo "80/443 portlarni Docker konteyner egallagan (masalan boshqa saytning nginx/traefik/caddy si):"
  docker ps --format '  {{.Names}}  {{.Ports}}' | grep -E ':(80|443)->' || true
  echo "Hostga ikkinchi nginx qo'yib bo'lmaydi. O'sha proksiga $DOMAIN uchun qoida qo'shish kerak:"
  echo "  $DOMAIN  ->  http://<host IP>:$PORT   (sertifikat o'sha proksida olinadi)"
  echo "Shu chiqishni Claude'ga yuboring - aynan o'sha proksi uchun sozlamani yozib beradi."
  exit 2
fi
if [ -n "$BUSY" ] && ! echo "$BUSY" | grep -q 'nginx'; then
  echo "XATO: 80/443 ni nginx emas, boshqa dastur egallagan:"; echo "$BUSY"; exit 2
fi

# 3. nginx + certbot
if ! command -v nginx >/dev/null 2>&1; then
  echo ">> nginx o'rnatilmoqda..."
  apt-get update -y && apt-get install -y nginx
fi
if ! command -v certbot >/dev/null 2>&1 || ! dpkg -s python3-certbot-nginx >/dev/null 2>&1; then
  echo ">> certbot o'rnatilmoqda..."
  apt-get install -y certbot python3-certbot-nginx
fi
systemctl enable --now nginx >/dev/null 2>&1 || true

# 4. Sayt bloki (bor bo'lsa ustidan yoziladi; boshqa saytlarga tegilmaydi)
if [ -d /etc/nginx/sites-available ]; then
  CONF=/etc/nginx/sites-available/uniccode-$DOMAIN
  LINK=/etc/nginx/sites-enabled/uniccode-$DOMAIN
else
  CONF=/etc/nginx/conf.d/uniccode-$DOMAIN.conf
  LINK=""
fi
cat > "$CONF" <<EON
# @uniccodebot: admin panel va skanerlash Mini App (setup_https.sh yozgan)
server {
    listen 80;
    server_name $DOMAIN;
    client_max_body_size 5m;
    location / {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
EON
[ -n "$LINK" ] && ln -sf "$CONF" "$LINK"
nginx -t
systemctl reload nginx

# 5. Sertifikat (certbot nginx blokiga 443 va http->https yo'naltirishni o'zi qo'shadi, avtomatik yangilanadi)
if [ -n "$EMAIL" ]; then
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --redirect -m "$EMAIL"
else
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --redirect --register-unsafely-without-email
fi

# 6. .env va botni qayta ko'tarish
sed -i '/^PANEL_URL=/d; /^MINIAPP_URL=/d' $ENVF
echo "PANEL_URL=https://$DOMAIN" >> $ENVF
echo "MINIAPP_URL=https://$DOMAIN/app" >> $ENVF
cd $BASE/src/uniccode/deploy
docker compose -p uniccode --env-file $ENVF up -d
sleep 8
if curl -fsS -m 10 "https://$DOMAIN/health" | grep -q ok; then
  echo ">> Tayyor: https://$DOMAIN/app (Mini App), https://$DOMAIN (panel). Botda /skaner ni sinab ko'ring."
else
  echo ">> Sertifikat qo'yildi, lekin https://$DOMAIN/health javob bermadi. Tekshiring: docker logs --tail 50 uniccode-bot-1"
  exit 1
fi
