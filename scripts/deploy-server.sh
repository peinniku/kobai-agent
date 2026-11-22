#!/usr/bin/env bash
# 公開用サーバ（Ubuntu・Docker なし可）へ、手元のリポジトリを送って全体を起動する。
#
#   scripts/deploy-server.sh <サーバの IP> [ssh の鍵]
#
# - 初回は Docker を入れ、OS のファイアウォールで 80/443 を開ける
# - 公開アドレスは <IP をハイフンでつないだもの>.sslip.io（無料・固定）。Caddy が HTTPS の証明書を自動で取る
# - パスワード類はサーバの .env に作り、2 回目以降はそれを使う（手元には残さない）
# - 毎朝 4 時にデモデータを作り直す（cron）
set -euo pipefail

IP="${1:?サーバの IP を渡してください}"
KEY="${2:-$HOME/.ssh/kobai_oracle}"
USER_AT="ubuntu@$IP"
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "$USER_AT")
DIR=/opt/kobai
SITE="${SITE_ADDRESS:-${IP//./-}.sslip.io}"

echo "== 送る：$USER_AT:$DIR"
"${SSH[@]}" "sudo mkdir -p $DIR && sudo chown \$USER $DIR"
rsync -az --delete -e "ssh -i $KEY" \
  --exclude .git --exclude node_modules --exclude .venv --exclude '__pycache__' \
  --exclude 'frontend/dist' --exclude 'backend/var' --exclude '.env' --exclude 'backend/.env' \
  ./ "$USER_AT:$DIR/"

echo "== 起動：https://$SITE"
"${SSH[@]}" SITE="$SITE" DIR="$DIR" bash -s <<'REMOTE'
set -euo pipefail
cd "$DIR"

# Docker（初回だけ）
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

# Oracle の Ubuntu は iptables で 80/443 を閉じている。開ける（Lightsail などでは何もしない）
if sudo iptables -S INPUT 2>/dev/null | grep -q -- "-j REJECT" && ! sudo iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null; then
  sudo iptables -I INPUT 1 -p tcp --dport 80 -j ACCEPT
  sudo iptables -I INPUT 1 -p tcp --dport 443 -j ACCEPT
  sudo iptables -I INPUT 1 -p udp --dport 443 -j ACCEPT
  sudo sh -c 'command -v netfilter-persistent >/dev/null && netfilter-persistent save' || true
fi

# メモリが 4 GB 未満なら 2 GB のスワップを足す（画像を作るときに足りなくならないように）
if [ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -lt 4000000 ] && ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

# 秘密の値は初回にサーバで作る
if [ ! -f .env ]; then
  umask 077
  cat > .env <<EOF
SITE_ADDRESS=$SITE
POSTGRES_PASSWORD=$(openssl rand -hex 16)
KOBAI_MAIL_WEBHOOK_TOKEN=$(openssl rand -hex 16)
KOBAI_DEMO_PASSWORD=kobai-demo
# 空なら記録済みの応答だけで動く（新しい原本は人の入力）。入れるなら 1 日の上限額の中でだけ呼ぶ
GEMINI_API_KEY=
KOBAI_LLM_DAILY_BUDGET_JPY=100
EOF
fi
sed -i "s|^SITE_ADDRESS=.*|SITE_ADDRESS=$SITE|" .env

C="sudo docker compose -f compose.yaml -f compose.prod.yaml"
$C up -d --build
# 毎朝 4 時（日本時間）にデモデータを作り直す
CRON="0 19 * * * cd $DIR && $C exec -T api uv run --no-sync python -m app.seed.run --reset >> /var/tmp/kobai-reset.log 2>&1"
( crontab -l 2>/dev/null | grep -v 'app.seed.run --reset' || true ; echo "$CRON" ) | crontab -
$C ps
REMOTE

echo "== 確かめる"
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 5 "https://$SITE/api/health" || true)
  [ "$code" = "200" ] && break
  sleep 5
done
echo "https://$SITE/api/health → $code"
