# Installing

## What you need

- Linux on x86-64, with Docker Engine 25 or newer and the Compose plugin
- 4 processor cores, 16 GB of memory, 50 GB of free disk plus room for your images and videos
- Ports 80 and 443 free
- For an NVIDIA GPU: a current driver and the [Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- For an AMD GPU: a [GPU and driver supported by ROCm](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/). **AMD support is experimental.**

## Steps

```bash
git clone https://github.com/whittenator/VisionForge.git && cd VisionForge
./scripts/setup.sh
docker compose up -d --build
docker compose ps          # everything should become "healthy"
```

Open the address that `setup.sh` printed and sign in. Then:

1. Change your password: click your name at the top.
2. Invite your team: **Settings, People, Invite someone**. You get a link to send them. There is no public sign-up.
3. [Set up backups](operations.md#backups).

`setup.sh` can also run without questions:

```bash
./scripts/setup.sh --address vision.example.com --email you@example.com --gpu nvidia --certificate public
```

## The address and its certificate

VisionForge always uses HTTPS. Choose one of these for `TLS_MODE` in `.env`:

| Situation | `TLS_MODE` |
|---|---|
| Your server is reachable from the internet under a name | Your email address. A free certificate is fetched and renewed. |
| A local network, or no name | `internal`. VisionForge makes its own certificate. Browsers warn until you trust it. |
| Your organization gives you certificates | Put the files in `certificates/` and set `/certificates/cert.pem /certificates/key.pem` |

To remove the browser warning in `internal` mode, export the certificate and install it on your computers as a trusted root:

```bash
docker compose exec web cat /data/caddy/pki/authorities/local/root.crt > visionforge-ca.crt
```

If you change the address later, change both `SITE_ADDRESS` and `PUBLIC_URL`, then run `docker compose up -d`. Remote workers need a new install command.

## Settings

All settings are in `.env`, explained in [`.env.example`](../.env.example). Run `docker compose up -d` after a change. Keep the file private, because it holds your secrets.

To add a GPU later, set these two and run `docker compose up -d --build`:

```bash
WORKER_VARIANT=cuda                                # rocm for AMD
COMPOSE_FILE=compose.yml:deploy/gpu-nvidia.yml     # deploy/gpu-amd.yml for AMD
```

For an AMD GPU in Windows, inside WSL 2, use `deploy/gpu-amd-wsl.yml`. `setup.sh` chooses it by itself. Windows needs a current AMD driver, and the GPU must be on [AMD's list for WSL](https://github.com/ROCm/librocdxg#wsl-compatibility-matrix). ROCm does not have to be installed in WSL.

## Without internet access

Build the images on a connected machine and move them with `docker save` and `docker load`.

Workers download starting weights the first time each kind of model is trained. To fetch them all beforehand, run this where there is internet access:

```bash
docker compose exec worker python -m vf_worker.weights
docker compose cp worker:/var/lib/vf-worker/weights ./weights
```

Then copy the folder into the worker on the other machine:

```bash
docker compose cp ./weights worker:/var/lib/vf-worker/
```

Every file is checked against a known checksum before use.
