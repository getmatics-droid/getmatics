#!/usr/bin/env bash
# One-time hardening for a fresh Ubuntu 24.04 server (Hostinger KVM, Hetzner, ...).
# Run as root, AFTER you can log in as root with an SSH key:
#
#   ssh root@SERVER 'bash -s' < deploy/prod/harden.sh
#
# What it does (safe to run again):
#   - Docker Engine + compose plugin from Docker's repository (first, so a later
#     problem never leaves the server without Docker)
#   - creates the "deploy" user (sudo, docker) and ADDS root's SSH keys to its own
#   - SSH: keys only, no passwords, no root login
#   - firewall (ufw): only 22, 80, 443 in
#   - fail2ban: bans IPs that keep failing SSH logins
#   - unattended-upgrades: security updates install themselves daily
#
# Keep your current SSH session open until you have checked, in a NEW terminal,
# that `ssh deploy@SERVER` works.
set -euo pipefail

DEPLOY_USER=${DEPLOY_USER:-deploy}
SSH_PORT=${SSH_PORT:-22}

if [[ $EUID -ne 0 ]]; then echo "Run as root." >&2; exit 1; fi
DEPLOY_KEYS="/home/$DEPLOY_USER/.ssh/authorized_keys"
if [[ ! -s /root/.ssh/authorized_keys && ! -s "$DEPLOY_KEYS" ]]; then
  echo "No SSH key in /root/.ssh/authorized_keys. Add your public key first" >&2
  echo "(Hostinger: VPS > Settings > SSH keys), or you would be locked out." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ufw fail2ban unattended-upgrades ca-certificates curl gnupg

# --- Docker ----------------------------------------------------------------------
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin \
    docker-compose-plugin
fi
# Rotate container logs by default too.
cat > /etc/docker/daemon.json <<'EOF'
{ "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
EOF
systemctl enable --now docker
systemctl restart docker

# --- deploy user ---------------------------------------------------------------
if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$DEPLOY_USER"
fi
usermod -aG sudo,docker "$DEPLOY_USER"
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
# Add root's keys to the deploy user's, keeping any key deploy already has (safe to
# run again: never removes a key, never duplicates one).
keys="/home/$DEPLOY_USER/.ssh/authorized_keys"
touch "$keys"
cat "$keys" /root/.ssh/authorized_keys 2>/dev/null | awk 'NF && !seen[$0]++' > "$keys.new"
mv "$keys.new" "$keys"
chown "$DEPLOY_USER:$DEPLOY_USER" "$keys"
chmod 600 "$keys"
# sudo without a password (the account has no password; SSH key is the only way in).
echo "$DEPLOY_USER ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$DEPLOY_USER"
chmod 440 "/etc/sudoers.d/90-$DEPLOY_USER"

# --- SSH -----------------------------------------------------------------------
cat > /etc/ssh/sshd_config.d/10-getmatics.conf <<EOF
Port $SSH_PORT
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
AllowUsers $DEPLOY_USER
EOF
# Cloud images sometimes re-enable passwords in 50-cloud-init.conf; ours sorts first
# and sshd keeps the first value it reads, but remove the conflict anyway.
sed -i 's/^PasswordAuthentication yes/PasswordAuthentication no/' \
  /etc/ssh/sshd_config.d/*.conf /etc/ssh/sshd_config 2>/dev/null || true
sshd -t
systemctl reload ssh

# --- firewall --------------------------------------------------------------------
ufw default deny incoming
ufw default allow outgoing
ufw limit "$SSH_PORT/tcp"
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

# --- fail2ban --------------------------------------------------------------------
cat > /etc/fail2ban/jail.d/sshd.local <<EOF
[sshd]
enabled = true
port = $SSH_PORT
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

# --- automatic security updates -----------------------------------------------------
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
cat > /etc/apt/apt.conf.d/52getmatics-upgrades <<'EOF'
// Reboot at 04:00 when an update (e.g. the kernel) needs it. Containers restart by themselves.
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:00";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF
systemctl enable --now unattended-upgrades

echo
echo "Done. In a NEW terminal check:  ssh -p $SSH_PORT $DEPLOY_USER@<server>"
echo "Root and password logins are now refused."
