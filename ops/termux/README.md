# Running Quicksilver as services on Termux

hg_ui and hg_agent run as **runit services** on the Termux host
(termux-services, the `sv` command), each started in the foreground inside the
proot. The supervisor owns the process, so:

- closing the terminal does not stop them;
- if one crashes, runit restarts it within seconds;
- after a phone restart, the Termux:Boot app starts runit, which starts them;
- `sv up/down/restart/status` act on the app itself (the run script `exec`s
  all the way down: runit → proot → `bin/<app> run` → python).

## One-time setup

In **Termux** (the host):

```sh
pkg install termux-services proot-distro git
# close Termux completely and open it again, so runit starts
```

Install **Termux:Boot** from the same place you got Termux (F-Droid or
GitHub; it must match Termux's signature) and open it once.

Inside the **proot**, put the code where the services expect it:

```sh
proot-distro login fedora
cd ~/sandbox
./hg_ui/bin/hg_ui stop; ./hg_agent/bin/hg_agent stop      # the old copies, if running
git clone --branch update/2026-11-22 https://github.com/adabalap/quicksilver
mv hg_ui hg_ui.old; mv hg_agent hg_agent.old
ln -s quicksilver/hg_ui hg_ui; ln -s quicksilver/hg_agent hg_agent
cd quicksilver && ./deploy.sh --no-restart                 # installs Python packages
exit
```

Back in **Termux**:

```sh
sv down hg_ui hg_agent 2>/dev/null    # only if you had your own services with these names
cp $PREFIX/var/lib/proot-distro/installed-rootfs/fedora/home/<you>/sandbox/quicksilver/ops/termux/install-services.sh ~/   # or …/fedora/root/sandbox/… as root
~/install-services.sh --help          # the options
~/install-services.sh --user adabalap # if you log into the proot as a user, not root
```

It writes the two services, the boot hook and `qs-deploy`, starts both, and
prints their status. A service directory of the same name that it did not
create is kept as `<name>.bak.<time>`.

## Day to day (Termux)

| You want to | Run |
|---|---|
| update to the latest code and restart | `qs-deploy` |
| see what an update would bring | `qs-deploy --check` |
| check they are up | `sv status hg_ui hg_agent` |
| restart one | `sv restart hg_agent` |
| stop one (stays stopped) / start it | `sv down hg_ui` / `sv up hg_ui` |
| the app's log | `proot-distro login fedora -- /root/sandbox/hg_agent/bin/hg_agent logs` |
| why it won't start (proot, python) | `tail -f $PREFIX/var/log/sv/hg_agent/current` |

Inside the proot, `hg_ui start/stop/restart` notice the supervisor and tell
you the `sv` command instead of fighting it; `status` and `logs` work as
before.

## Choices you can change

- `--ui-on-host`: hg_ui in Termux itself (checkout at
  `~/sandbox/quicksilver`), only hg_agent in the proot.
- `--no-wake-lock`: the boot hook normally calls `termux-wake-lock`, which
  stops Android from freezing Termux in the background. Without it the
  services pause while the phone sleeps and carry on when it wakes: better
  battery, but due-time notifications can arrive late.
- `--distro`, `--repo`: another proot or checkout path.
- `--remove`: takes away the services, boot hook and `qs-deploy`.
