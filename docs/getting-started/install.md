# Install on the Pi

The provisioning script builds everything **around** ankerctl. It does not install ankerctl
itself, so that comes first.

## 1. Base system

Flash Raspberry Pi OS Lite (64-bit is not required; the reference Pi runs the 32-bit
`armv7l` image), enable SSH, set the user to `pi`, and boot. Then:

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv
```

Install Tailscale and join the tailnet (the provisioning script can also do this with
`--install-tailscale`):

```sh
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

## 2. ankerctl

```sh
cd ~
git clone https://github.com/doublegate/ankermake-m5-protocol.git ankerctl
cd ankerctl
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Fetch the printer configuration once, either in the web UI after step 3 (Setup → log in) or from
the command line:

```sh
.venv/bin/python ankerctl.py config login
```

## 3. Provision the host

Copy [`deploy/provision_ankerctl_host.py`](https://github.com/doublegate/OctoPrint-RPi/blob/main/deploy/provision_ankerctl_host.py)
to the Pi, then preview and run it:

```sh
python3 provision_ankerctl_host.py --list          # the tasks, in order
python3 provision_ankerctl_host.py --dry-run --yes --skip ankerctl-env \
    --hostname <pi-host>.<tailnet>.ts.net           # preview, no root needed
sudo python3 provision_ankerctl_host.py \
    --hostname <pi-host>.<tailnet>.ts.net            # interactive, one confirmation per task
```

The script never prints a secret. Read the two you need in your own terminal, not in a shared
or recorded session, and store them in your password manager:

```sh
sudo grep '^ANKERCTL_API_KEY=' /etc/ankerctl.env   # for your slicer and the first browser sign-in
sudo cat /root/caddy-basic-auth-password.txt       # only after a new password was generated
```

Once the password is in your password manager, delete the file:
`sudo rm /root/caddy-basic-auth-password.txt`.

Re-running the script keeps both (it reuses the existing key and the existing password hash).

Enable the kernel memory controller so the service's memory limits are enforced (Raspberry Pi
firmware boots with it off), then reboot:

```sh
grep -q "cgroup_enable=memory" /boot/firmware/cmdline.txt || \
  sudo sed -i "1 s/\$/ cgroup_enable=memory cgroup_memory=1/" /boot/firmware/cmdline.txt
sudo reboot
```

See [Provisioning script](../infrastructure/provisioning.md) for every task and option.

## 4. Verify

```sh
systemctl is-active ankerctl caddy tailscaled          # active ×3
grep memory /sys/fs/cgroup/cgroup.controllers          # memory present
curl -s -o /dev/null -w '%{http_code}\n' https://<pi-host>.<tailnet>.ts.net/            # 401
curl -s https://<pi-host>.<tailnet>.ts.net/api/version   # OctoPrint-style version banner
```

Open `https://<pi-host>.<tailnet>.ts.net/?apikey=<KEY>` once in each browser you use: Caddy asks
for its password, and ankerctl sets a login cookie that lasts a year. Then
[connect your slicer](connect-slicer.md).
