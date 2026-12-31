# Running VisionForge

## Backups

```bash
./scripts/backup.sh /mnt/backup-disk/visionforge
```

This saves the database and all files while people keep working. Every backup is complete, and unchanged files take up space only once. The last 7 are kept; set `KEEP` to change that.

Run it every night, for example with `crontab -e`:

```
0 2 * * * cd /opt/VisionForge && ./scripts/backup.sh /mnt/backup-disk/visionforge >> backup.log 2>&1
```

Keep a copy on another machine. VisionForge warns administrators when the last backup is more than a week old.

### Restore

```bash
./scripts/restore.sh /mnt/backup-disk/visionforge/2026-01-31T020000Z
```

**This replaces everything in the installation.** On a new machine, install VisionForge first (`setup.sh`, then `docker compose build`). Its new secrets are fine. If the address changed, remote workers need a new install command.

Practice this once before you need it.

## Upgrades

```bash
git fetch --tags && git checkout v1.1.0
./scripts/upgrade.sh
```

This builds the new version, makes a backup, and restarts. The database is upgraded on its own. Then give each remote worker a new install command.

To go back, check out the old version, run `docker compose build`, and restore the backup that the upgrade made. An older version cannot read a newer database.

## Is it healthy?

**Settings, System** shows problems, recent jobs and errors. The number of problems also appears at the top of every page for administrators.

For Prometheus, `docker compose --profile monitoring up -d` starts one on `127.0.0.1:9090` with alert rules in `deploy/alerts.yml`. You can also point your own at `api:8000/metrics` inside the Docker network. The public address does not serve it.

## Problems

```bash
docker compose ps
docker compose logs --tail 100 api      # or web, worker, postgres, storage
```

| Problem | Solution |
|---|---|
| "Refusing to start with missing or weak secrets" | Run `./scripts/setup.sh`, or put longer secrets in `.env` |
| The browser warns about the certificate | Expected in `internal` mode. See [certificates](install.md#the-address-and-its-certificate) |
| An administrator is locked out | `echo 'a new long password' \| docker compose exec -T api python -m app.cli reset-password you@example.com` |
| "Too many attempts" when signing in | Wait 15 minutes |
| Training waits forever | Check that a worker is online and switched on |
| The disk is full | Delete old videos, models, versions or projects. Freed space returns after a while |
| You changed `POSTGRES_PASSWORD` and nothing works | Postgres keeps its first password. Put the old one back |

Each API answer has an `x-request-id` header. Search for it in the API log to find the matching entry.

## Security

- Only ports 80 and 443 are open. The database and storage are reachable only inside Docker.
- Accounts exist only by invitation. Signing out, disabling an account or changing a password ends its sessions at once.
- Project, people, model and worker changes are listed under **Settings, Activity**.
- Everyone with an account can see every project. Use separate installations to keep teams apart.
- Keep `.env` and your backups private.
