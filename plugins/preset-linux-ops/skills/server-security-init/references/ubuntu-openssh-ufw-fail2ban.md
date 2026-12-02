# Ubuntu/Debian OpenSSH + UFW + Fail2ban Flow

Use these command patterns after collecting the parameters in `SKILL.md`. Adjust variable values explicitly; do not silently use placeholder values.

## Optional Local Keypair

Use this when the user has no existing SSH key for the server or wants a dedicated per-server key. Recommended naming is the server alias, for example:

```text
~/.ssh/ALIAS
C:\Users\USER\.ssh\ALIAS
```

Do not overwrite existing key files. Check first:

```powershell
Test-Path "IDENTITY_FILE"
Test-Path "IDENTITY_FILE.pub"
```

or on POSIX shells:

```bash
test -e "$IDENTITY_FILE" || test -e "$IDENTITY_FILE.pub"
```

If either file exists, ask the user whether to reuse that key or choose another `local_key_name`.

Generate an ed25519 keypair after the path and passphrase policy are clear:

```powershell
ssh-keygen -t ed25519 -f "IDENTITY_FILE" -C "LOCAL_KEY_COMMENT"
```

For an intentionally empty passphrase, use:

```powershell
ssh-keygen -t ed25519 -f "IDENTITY_FILE" -C "LOCAL_KEY_COMMENT" -N ""
```

Then verify and use the generated public key:

```powershell
ssh-keygen -lf "IDENTITY_FILE.pub"
Get-Content "IDENTITY_FILE.pub"
```

Set:

```text
identity_file = IDENTITY_FILE
public_key_source = IDENTITY_FILE.pub
```

Never print or transmit the private key. Only upload the `.pub` content to the server.

## Root Public-Key Bootstrap

Use this as the default path when the user only has an IP and root password. Do not automate the password login by default. Instead, provide the public key and ask the user to install it once using the provider console, Tabby, VNC, or manual SSH password login.

Show the user this remote command with the actual public key substituted:

```bash
install -d -m 700 -o root -g root /root/.ssh
touch /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
chown root:root /root/.ssh/authorized_keys
grep -qxF 'PUBLIC_KEY_HERE' /root/.ssh/authorized_keys || printf '%s\n' 'PUBLIC_KEY_HERE' >> /root/.ssh/authorized_keys
```

Then verify root public-key login before making any remote changes:

```powershell
ssh -o BatchMode=yes -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -o ConnectTimeout=10 -i "IDENTITY_FILE" -p INITIAL_PORT INITIAL_USER@TARGET_HOST "hostname; id"
```

Expected: the command succeeds and `id` shows the initial user, usually `uid=0(root)`.

If this verification fails, stop. Do not install packages, change SSH configuration, or modify firewall rules.

Password-based bootstrap is an advanced exception. Use it only if the user explicitly asks for it and the available method does not expose the password in command-line arguments, logs, or saved config.

## Input Validation

Validate operator-provided values before substituting them into commands or config files:

```bash
printf '%s\n' "$ADMIN_USER" | grep -Eq '^[a-z_][a-z0-9_-]{0,31}$' || { echo "Invalid ADMIN_USER"; exit 1; }
[ "$ADMIN_USER" != root ] || { echo "ADMIN_USER must not be root"; exit 1; }

case "$INITIAL_PORT" in ''|*[!0-9]*) echo "Invalid INITIAL_PORT"; exit 1;; esac
case "$NEW_SSH_PORT" in ''|*[!0-9]*) echo "Invalid NEW_SSH_PORT"; exit 1;; esac
[ "$INITIAL_PORT" -ge 1 ] && [ "$INITIAL_PORT" -le 65535 ] || { echo "INITIAL_PORT out of range"; exit 1; }
[ "$NEW_SSH_PORT" -ge 1 ] && [ "$NEW_SSH_PORT" -le 65535 ] || { echo "NEW_SSH_PORT out of range"; exit 1; }

for port in $ALLOWED_TCP_PORTS; do
  case "$port" in ''|*[!0-9]*) echo "Invalid ALLOWED_TCP_PORTS entry"; exit 1;; esac
  [ "$port" -ge 1 ] && [ "$port" -le 65535 ] || { echo "ALLOWED_TCP_PORTS entry out of range"; exit 1; }
done

case "$TARGET_HOST" in ''|*[!A-Za-z0-9._:-]*) echo "Suspicious TARGET_HOST"; exit 1;; esac

if [ "$TARGET_TIMEZONE" != "keep-current" ]; then
  timedatectl list-timezones | grep -Fx -- "$TARGET_TIMEZONE" >/dev/null || {
    echo "TARGET_TIMEZONE is not an installed IANA timezone"
    exit 1
  }
fi

tmp_pub=$(mktemp)
printf '%s\n' "$PUBLIC_KEY" > "$tmp_pub"
[ "$(grep -cve '^[[:space:]]*$' "$tmp_pub")" -eq 1 ] || { rm -f "$tmp_pub"; echo "PUBLIC_KEY must contain exactly one non-empty line"; exit 1; }
key_type=$(awk 'NF { print $1; exit }' "$tmp_pub")
case "$key_type" in
  ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh.com|sk-ecdsa-sha2-nistp256@openssh.com) ;;
  ssh-rsa) echo "WARNING: ssh-rsa keys are legacy. Prefer an ed25519 key for new servers." ;;
  *) rm -f "$tmp_pub"; echo "Unsupported PUBLIC_KEY type"; exit 1 ;;
esac
ssh-keygen -lf "$tmp_pub" >/dev/null || { rm -f "$tmp_pub"; echo "Invalid PUBLIC_KEY"; exit 1; }
rm -f "$tmp_pub"
```

If the public key contains unusual quoting characters in its comment, avoid embedding it directly in a shell one-liner. Put it in a temporary file or paste it through the provider console.

## Preflight

Run read-only checks first:

```bash
hostname
date
id
uname -a
cat /etc/os-release
timedatectl status
timedatectl show -p Timezone --value
command -v sudo || true
command -v ufw || true
command -v fail2ban-client || true
sshd -T | egrep '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
ss -ltnp | egrep 'ssh|sshd|systemd|:22\b' || true
systemctl is-enabled ssh.socket ssh.service 2>/dev/null || true
systemctl is-active ssh.socket ssh.service 2>/dev/null || true
systemctl cat ssh.socket ssh.service 2>/dev/null || true
ufw status || true
fail2ban-client status 2>/dev/null || true
grep -RIn '^[[:space:]]*Match[[:space:]]' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null || true
```

Also confirm the provider firewall or security group permits both `INITIAL_PORT` and `NEW_SSH_PORT` during migration. This cannot be proven from UFW or `ss -ltnp`; if the agent cannot inspect the provider control plane, ask the user to confirm it.

Check current keys:

```bash
ls -ld /root/.ssh /home/*/.ssh 2>/dev/null || true
ls -l /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys 2>/dev/null || true
```

## Stage 1: Create Verified Admin Path

Install basics. Install UFW only when `ENABLE_UFW=true`:

```bash
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y sudo
if [ "$ENABLE_UFW" = "true" ]; then
  apt-get install -y ufw
fi
```

Apply the confirmed timezone independently of SSH/firewall changes:

```bash
original_timezone=$(timedatectl show -p Timezone --value)
if [ "$TARGET_TIMEZONE" != "keep-current" ]; then
  timedatectl set-timezone "$TARGET_TIMEZONE"
fi
actual_timezone=$(timedatectl show -p Timezone --value)
printf 'Original server timezone: %s\n' "$original_timezone"
printf 'Server timezone: %s\n' "$actual_timezone"
if [ "$TARGET_TIMEZONE" != "keep-current" ] && [ "$actual_timezone" != "$TARGET_TIMEZONE" ]; then
  echo "ERROR: timezone verification failed"
  exit 1
fi
```

Create the admin user and install a public key:

```bash
if id "$ADMIN_USER" >/dev/null 2>&1; then
  uid=$(id -u "$ADMIN_USER")
  entry=$(getent passwd "$ADMIN_USER")
  home=$(printf '%s\n' "$entry" | cut -d: -f6)
  shell=$(printf '%s\n' "$entry" | cut -d: -f7)
  [ "$uid" -ge 1000 ] || { echo "ERROR: existing ADMIN_USER has system UID"; exit 1; }
  [ -n "$home" ] && [ "$home" != "/" ] && [ -d "$home" ] || { echo "ERROR: existing ADMIN_USER has no usable home directory"; exit 1; }
  case "$shell" in */nologin|*/false|'') echo "ERROR: existing ADMIN_USER has non-interactive shell"; exit 1 ;; esac
  [ ! -f /etc/shells ] || grep -qxF "$shell" /etc/shells || { echo "ERROR: existing ADMIN_USER shell is not listed in /etc/shells"; exit 1; }
  admin_home="$home"
else
  useradd -m -s /bin/bash "$ADMIN_USER"
  admin_home=$(getent passwd "$ADMIN_USER" | cut -d: -f6)
fi
[ -n "$admin_home" ] && [ "$admin_home" != "/" ] || { echo "ERROR: ADMIN_USER has no usable home directory"; exit 1; }
mkdir -p "$admin_home/.ssh"
chmod 700 "$admin_home/.ssh"
touch "$admin_home/.ssh/authorized_keys"
chmod 600 "$admin_home/.ssh/authorized_keys"
chown -R "$ADMIN_USER:" "$admin_home/.ssh"
grep -qxF "$PUBLIC_KEY" "$admin_home/.ssh/authorized_keys" || printf '%s\n' "$PUBLIC_KEY" >> "$admin_home/.ssh/authorized_keys"
```

Configure passwordless sudo:

```bash
printf '%s ALL=(ALL) NOPASSWD: ALL\n' "$ADMIN_USER" > "/etc/sudoers.d/$ADMIN_USER-nopasswd"
chmod 0440 "/etc/sudoers.d/$ADMIN_USER-nopasswd"
visudo -c -f "/etc/sudoers.d/$ADMIN_USER-nopasswd"
```

Back up and add a temporary SSH drop-in that keeps both old and new ports:

```bash
stamp=$(date +%Y%m%d-%H%M%S)
cp -a /etc/ssh/sshd_config "/etc/ssh/sshd_config.bak.$stamp"
mkdir -p /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/99-bootstrap-ports.conf <<EOF
Port $INITIAL_PORT
Port $NEW_SSH_PORT
PubkeyAuthentication yes
EOF
sshd -t
```

If UFW is enabled, create a restorable checkpoint and allow both SSH ports plus the explicitly approved application ports. Preserve existing rules unless `REBUILD_UFW=true`:

```bash
if [ "$ENABLE_UFW" = "true" ]; then
  ufw_backup="/root/ufw-backup-$stamp"
  mkdir -p "$ufw_backup"
  cp -a /etc/ufw "$ufw_backup/etc-ufw"
  ufw status verbose > "$ufw_backup/status-verbose.txt" 2>&1 || true
  ufw show raw > "$ufw_backup/show-raw.txt" 2>&1 || true

  if [ "$REBUILD_UFW" = "true" ]; then
    ufw --force reset
  fi

  ufw default deny incoming
  ufw default allow outgoing
  ufw allow "$INITIAL_PORT/tcp"
  ufw allow "$NEW_SSH_PORT/tcp"
  for port in $ALLOWED_TCP_PORTS; do
    ufw allow "$port/tcp"
  done
  ufw --force enable
  ufw status verbose
  printf 'UFW checkpoint: %s\n' "$ufw_backup"
fi
```

Restoration requires the still-working SSH session or provider console. Restore the saved `/etc/ufw` directory, then reload UFW. Do not attempt blind restoration after connectivity is lost.

Handle socket activation as one checkpointed transition. If unknown socket/service overrides appear in `systemctl cat`, stop for targeted review instead of deleting them:

```bash
socket_was_active=false
socket_was_enabled=false
if systemctl list-unit-files --type=socket 2>/dev/null | awk '{print $1}' | grep -qx 'ssh.socket'; then
  systemctl is-active --quiet ssh.socket && socket_was_active=true
  systemctl is-enabled --quiet ssh.socket && socket_was_enabled=true
  mkdir -p "/root/ssh-systemd-backup-$stamp"
  systemctl cat ssh.socket ssh.service > "/root/ssh-systemd-backup-$stamp/systemctl-cat-before.txt" 2>/dev/null || true
  systemctl disable --now ssh.socket || true
  if [ -f /etc/systemd/system/ssh.service.d/00-socket.conf ]; then
    cp -a /etc/systemd/system/ssh.service.d/00-socket.conf "/root/ssh-systemd-backup-$stamp/00-socket.conf"
    mv /etc/systemd/system/ssh.service.d/00-socket.conf "/etc/systemd/system/ssh.service.d/00-socket.conf.disabled-by-server-security-init.$stamp"
  fi
  systemctl daemon-reload
fi
if ! systemctl enable --now ssh.service; then
  disabled_socket_dropin="/etc/systemd/system/ssh.service.d/00-socket.conf.disabled-by-server-security-init.$stamp"
  if [ -f "$disabled_socket_dropin" ]; then
    mv "$disabled_socket_dropin" /etc/systemd/system/ssh.service.d/00-socket.conf
    systemctl daemon-reload
  fi
  if [ "$socket_was_active" = "true" ] || [ "$socket_was_enabled" = "true" ]; then
    systemctl enable --now ssh.socket || true
  fi
  echo "ERROR: traditional ssh.service could not be enabled; the known socket configuration was restored"
  exit 1
fi
systemctl restart ssh.service
ss -ltnp | egrep "ssh|sshd|systemd|:$INITIAL_PORT\\b|:$NEW_SSH_PORT\\b" || true
ss -H -ltnp | awk -v port=":$NEW_SSH_PORT" '$4 ~ port "$" && ($0 ~ /sshd/ || $0 ~ /systemd/) { found=1 } END { exit found ? 0 : 1 }' || { echo "ERROR: SSH is not listening on NEW_SSH_PORT via sshd or systemd"; exit 1; }
```

Before continuing, verify from a separate command:

```bash
ssh -o BatchMode=yes -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -o ConnectTimeout=10 -i "$IDENTITY_FILE" -p "$NEW_SSH_PORT" "$ADMIN_USER@$TARGET_HOST" "id; sudo -n whoami"
```

Expected: user is `ADMIN_USER`, sudo output is `root`.

## Stage 2: Final SSH and UFW State

Do not run this stage until the new admin path is verified.

Create a checkpoint, inspect conflicting policy, and write an owned final drop-in. Do not bulk-comment arbitrary files. The `00-` prefix is intentional on stock Ubuntu/Debian, where the main file includes `sshd_config.d` near the top and OpenSSH generally uses the first obtained scalar value. Assertions below must still prove the effective result before restart.

```bash
stamp=$(date +%Y%m%d-%H%M%S)
cp -a /etc/ssh/sshd_config "/etc/ssh/sshd_config.bak.final.$stamp"
ssh_checkpoint="/root/ssh-config-backup-final-$stamp"
mkdir -p "$ssh_checkpoint"
cp -a /etc/ssh/sshd_config "$ssh_checkpoint/sshd_config"
if find /etc/ssh/sshd_config.d -maxdepth 1 -name '*.conf' -print -quit 2>/dev/null | grep -q .; then
  mkdir -p "$ssh_checkpoint/sshd_config.d"
  cp -a /etc/ssh/sshd_config.d/*.conf "$ssh_checkpoint/sshd_config.d/"
fi

if grep -RIn '^[[:space:]]*Match[[:space:]]' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null; then
  echo "ERROR: SSH Match blocks found. Review conditional policy and use sshd -T -C before continuing."
  exit 1
fi

grep -RInE '^[[:space:]]*(Port|PermitRootLogin|PasswordAuthentication|PubkeyAuthentication|KbdInteractiveAuthentication|ChallengeResponseAuthentication)[[:space:]]' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null || true
rm -f /etc/ssh/sshd_config.d/99-bootstrap-ports.conf

permit_root_login=no
if [ "$DISABLE_ROOT_LOGIN" != "true" ]; then
  permit_root_login=prohibit-password
fi
password_authentication=no
kbd_interactive_authentication=no
if [ "$DISABLE_PASSWORD_LOGIN" != "true" ]; then
  password_authentication=yes
  kbd_interactive_authentication=yes
fi

cat > /etc/ssh/sshd_config.d/00-security-init.conf <<EOF
Port $NEW_SSH_PORT
PubkeyAuthentication yes
PermitRootLogin $permit_root_login
PasswordAuthentication $password_authentication
KbdInteractiveAuthentication $kbd_interactive_authentication
EOF

restore_owned_ssh_files() {
  rm -f /etc/ssh/sshd_config.d/00-security-init.conf
  if [ -f "$ssh_checkpoint/sshd_config.d/99-bootstrap-ports.conf" ]; then
    cp -a "$ssh_checkpoint/sshd_config.d/99-bootstrap-ports.conf" /etc/ssh/sshd_config.d/99-bootstrap-ports.conf
  fi
}
rollback_final_ssh() {
  restore_owned_ssh_files
  sshd -t && systemctl restart ssh.service
}
if ! sshd -t; then
  restore_owned_ssh_files
  echo "ERROR: SSH syntax validation failed; the owned files were restored"
  exit 1
fi
effective=$(sshd -T)
printf '%s\n' "$effective" | egrep '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
[ "$(printf '%s\n' "$effective" | awk '$1 == "port" { count++; value=$2 } END { print count ":" value }')" = "1:$NEW_SSH_PORT" ] || {
  restore_owned_ssh_files
  echo "ERROR: effective SSH port is not exactly NEW_SSH_PORT; the owned files were restored"
  exit 1
}
printf '%s\n' "$effective" | grep -qx "permitrootlogin $permit_root_login" || { restore_owned_ssh_files; echo "ERROR: unexpected effective PermitRootLogin"; exit 1; }
printf '%s\n' "$effective" | grep -qx 'pubkeyauthentication yes' || { restore_owned_ssh_files; echo "ERROR: effective PubkeyAuthentication is not yes"; exit 1; }
printf '%s\n' "$effective" | grep -qx "passwordauthentication $password_authentication" || { restore_owned_ssh_files; echo "ERROR: unexpected effective PasswordAuthentication"; exit 1; }
printf '%s\n' "$effective" | grep -qx "kbdinteractiveauthentication $kbd_interactive_authentication" || { restore_owned_ssh_files; echo "ERROR: unexpected effective KbdInteractiveAuthentication"; exit 1; }
printf 'SSH checkpoint: %s\n' "$ssh_checkpoint"
if systemctl list-unit-files --type=socket 2>/dev/null | awk '{print $1}' | grep -qx 'ssh.socket'; then
  mkdir -p "/root/ssh-systemd-backup-final-$stamp"
  systemctl cat ssh.socket ssh.service > "/root/ssh-systemd-backup-final-$stamp/systemctl-cat-before.txt" 2>/dev/null || true
  systemctl disable --now ssh.socket || true
  if [ -f /etc/systemd/system/ssh.service.d/00-socket.conf ]; then
    cp -a /etc/systemd/system/ssh.service.d/00-socket.conf "/root/ssh-systemd-backup-final-$stamp/00-socket.conf"
    mv /etc/systemd/system/ssh.service.d/00-socket.conf "/etc/systemd/system/ssh.service.d/00-socket.conf.disabled-by-server-security-init.$stamp"
  fi
  systemctl daemon-reload
fi
if ! systemctl enable --now ssh.service || ! systemctl restart ssh.service; then
  rollback_final_ssh || true
  echo "ERROR: final SSH service restart failed; the temporary two-port policy was restored when possible"
  exit 1
fi
systemctl is-enabled ssh.socket ssh.service 2>/dev/null || true
systemctl is-active ssh.socket ssh.service 2>/dev/null || true
sshd -T | egrep '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
ss -ltnp | egrep "ssh|sshd|systemd|:$INITIAL_PORT\\b|:$NEW_SSH_PORT\\b" || true
ss -H -ltnp | awk -v port=":$NEW_SSH_PORT" '$4 ~ port "$" && ($0 ~ /sshd/ || $0 ~ /systemd/) { found=1 } END { exit found ? 0 : 1 }' || { rollback_final_ssh || true; echo "ERROR: SSH is not listening on NEW_SSH_PORT; the temporary two-port policy was restored when possible"; exit 1; }
if [ "$INITIAL_PORT" != "$NEW_SSH_PORT" ] && ss -H -ltnp | awk -v port=":$INITIAL_PORT" '$4 ~ port "$" && ($0 ~ /sshd/ || $0 ~ /systemd/) { found=1 } END { exit found ? 0 : 1 }'; then
  rollback_final_ssh || true
  echo "ERROR: old SSH port is still listening; the temporary two-port policy was restored when possible"
  exit 1
fi
```

On Debian 12 and similar systemd hosts, `ssh.socket` can keep listening on port 22 even when `sshd_config` says a different `Port`. Treat `ss -ltnp` as the truth. If socket activation is intentionally used instead of `ssh.service`, update the socket unit `ListenStream` values explicitly and verify them with `systemctl cat ssh.socket`.

Before replacing final firewall rules, verify the final admin SSH path again from a separate local command:

```bash
ssh -o BatchMode=yes -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -o ConnectTimeout=10 -i "$IDENTITY_FILE" -p "$NEW_SSH_PORT" "$ADMIN_USER@$TARGET_HOST" "id; sudo -n whoami"
```

Expected: user is `ADMIN_USER`, sudo output is `root`.

Set the final firewall rules only when UFW is enabled. Preserve unrelated rules. Remove the old SSH allow rule only when the old port is not also an approved application port:

```bash
if [ "$ENABLE_UFW" = "true" ]; then
  ufw allow "$NEW_SSH_PORT/tcp"
  keep_initial_port=false
  keep_openssh_profile=false
  if [ "$NEW_SSH_PORT" = "22" ]; then
    keep_openssh_profile=true
  fi
  for port in $ALLOWED_TCP_PORTS; do
    ufw allow "$port/tcp"
    if [ "$port" = "$INITIAL_PORT" ]; then
      keep_initial_port=true
    fi
    if [ "$port" = "22" ]; then
      keep_openssh_profile=true
    fi
  done
  if [ "$INITIAL_PORT" != "$NEW_SSH_PORT" ] && [ "$keep_initial_port" != "true" ]; then
    ufw --force delete allow "$INITIAL_PORT/tcp" || true
  fi
  if [ "$keep_openssh_profile" != "true" ]; then
    ufw --force delete allow OpenSSH || true
  fi
  ufw status verbose
fi
```

## Stage 3: Fail2ban

Run this stage only when `ENABLE_FAIL2BAN=true`. Before enabling fail2ban, build `IGNORE_IPS` from:

- loopback: `127.0.0.1/8 ::1`
- current admin egress IP
- usual jump hosts or proxy/VPS exits used for management

Install and configure. On this systemd-targeted flow, use the journal backend only after confirming SSH events are present in the journal. Use the UFW ban action only when UFW is enabled; otherwise retain the distribution's detected default action.

```bash
if [ "$ENABLE_FAIL2BAN" = "true" ]; then
  [ -n "$MANAGEMENT_IPS" ] || { echo "ERROR: confirmed MANAGEMENT_IPS are required before enabling fail2ban"; exit 1; }
  IGNORE_IPS="127.0.0.1/8 ::1 $MANAGEMENT_IPS"
  apt-get install -y fail2ban
  mkdir -p /etc/fail2ban/jail.d
  fail2ban_stamp=$(date +%Y%m%d-%H%M%S)
  fail2ban_checkpoint="no previous sshd.local file"
  if [ -f /etc/fail2ban/jail.d/sshd.local ]; then
    fail2ban_checkpoint="/etc/fail2ban/jail.d/sshd.local.bak.$fail2ban_stamp"
    cp -a /etc/fail2ban/jail.d/sshd.local "$fail2ban_checkpoint"
  fi

  fail2ban_backend=auto
  if command -v journalctl >/dev/null 2>&1 && journalctl -u ssh.service -n 1 --no-pager -o cat 2>/dev/null | grep -q .; then
    fail2ban_backend=systemd
  fi
  fail2ban_banaction_line=""
  if [ "$ENABLE_UFW" = "true" ]; then
    fail2ban_banaction_line="banaction = ufw"
  fi

  cat > /etc/fail2ban/jail.d/sshd.local <<EOF
[DEFAULT]
ignoreip = $IGNORE_IPS
$fail2ban_banaction_line

[sshd]
enabled = true
backend = $fail2ban_backend
port = $NEW_SSH_PORT
maxretry = $FAIL2BAN_MAXRETRY
findtime = $FAIL2BAN_FINDTIME
bantime = $FAIL2BAN_BANTIME
EOF

  fail2ban-client -d >/dev/null || { echo "ERROR: fail2ban configuration validation failed"; exit 1; }
  systemctl enable --now fail2ban
  systemctl restart fail2ban
  fail2ban-client status sshd
  fail2ban-client get sshd ignoreip
  printf 'Fail2ban checkpoint: %s\n' "$fail2ban_checkpoint"

  banned_ips=$(fail2ban-client get sshd banip 2>/dev/null || true)
  for management_ip in $MANAGEMENT_IPS; do
    for banned_ip in $banned_ips; do
      if [ "$banned_ip" = "$management_ip" ]; then
        fail2ban-client set sshd unbanip "$management_ip"
        echo "ERROR: a management IP was banned and has been unbanned; fix ignoreip before continuing"
        exit 1
      fi
    done
  done
fi
```

If a management IP is banned:

```bash
fail2ban-client set sshd unbanip "$MANAGEMENT_IP"
```

Then fix `ignoreip` and restart fail2ban.

## Local SSH Config Update

Before editing `~/.ssh/config`, copy it to a timestamped backup. Replace only the matching host block or append a new block if none exists:

```sshconfig
Host ALIAS
  HostName TARGET_HOST
  User ADMIN_USER
  Port NEW_SSH_PORT
  IdentityFile IDENTITY_FILE
  IdentitiesOnly yes
```

Verify:

```powershell
ssh -G ALIAS | Select-String -Pattern '^(hostname|user|port|identityfile|identitiesonly) '
```

Avoid broad regular expressions that can consume following `Host` blocks.

## Checkpoint Recovery

Use recovery commands only through the still-working original session or out-of-band console. Substitute the exact checkpoint paths printed during execution and inspect them before restoring.

To restore the skill-owned SSH files after a failed final-policy attempt:

```bash
SSH_CHECKPOINT=/root/ssh-config-backup-final-TIMESTAMP
rm -f /etc/ssh/sshd_config.d/00-security-init.conf
if [ -f "$SSH_CHECKPOINT/sshd_config.d/99-bootstrap-ports.conf" ]; then
  cp -a "$SSH_CHECKPOINT/sshd_config.d/99-bootstrap-ports.conf" /etc/ssh/sshd_config.d/99-bootstrap-ports.conf
fi
sshd -t && systemctl restart ssh.service
```

To restore a UFW checkpoint, first preserve the failed state, then copy the checkpoint back and reload:

```bash
UFW_CHECKPOINT=/root/ufw-backup-TIMESTAMP
cp -a /etc/ufw "/root/ufw-failed-$(date +%Y%m%d-%H%M%S)"
cp -a "$UFW_CHECKPOINT/etc-ufw/." /etc/ufw/
ufw reload
ufw status verbose
```

Restore the original timezone when explicitly requested:

```bash
timedatectl set-timezone ORIGINAL_TIMEZONE
timedatectl show -p Timezone --value
```

For systemd or fail2ban, restore the timestamped file recorded by the relevant stage, run `systemctl daemon-reload` when a unit/drop-in changed, validate the restored configuration, and only then restart the service. If connectivity is already lost, do not issue further blind remote mutations.

## TUN/Fake-IP Note

When Clash/Mihomo TUN or fake-IP DNS is enabled, local `ping` and `Test-NetConnection` can report misleading success through the virtual interface. Prefer server-side checks:

```bash
ss -ltnp | egrep 'ssh|sshd|systemd'
sshd -T | egrep '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
ufw status
```
