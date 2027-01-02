# Workers

Workers train and run models. The server has one of its own, called **This server**. Add more to train faster, or to use a GPU in another machine.

## Add a worker

1. On the other machine, install Docker, and the driver for its GPU ([requirements](install.md#what-you-need)).
2. In VisionForge, open **Workers, Add worker**. Give it a name and choose the kind of GPU.
3. Run the command you are shown on that machine. The window says **Connected** when it works.

The worker only makes outgoing HTTPS connections to your VisionForge address. You do not need to open a port, and it gets no passwords for the database or storage. If your server uses its own certificate, the command includes it.

The command contains a secret for that one worker. If it leaks, use **New install command**: the old one stops working at once.

### The worker image

The command pulls `ghcr.io/whittenator/visionforge-worker`, which is published with each release. To use your own build, put it in a registry your workers can reach and set `WORKER_IMAGE` in `.env`, without the ending:

```bash
docker build -t registry.example.com/vf-worker:1.1.0-cuda --build-arg VARIANT=cuda worker
# .env: WORKER_IMAGE=registry.example.com/vf-worker:1.1.0
```

## How jobs are shared out

- Each worker does one training job at a time, and small jobs such as predictions next to it.
- Jobs go to the first free worker, unless you choose one under **More options** when training.
- A worker that handles a video keeps a copy of it for a while, so give it enough free disk for your largest one.
- **Switch off** lets a worker finish what it is doing and then gives it nothing new.

## When something goes wrong

If a worker disappears, its job goes back to the queue after about 90 seconds. If the same worker returns, training continues from the last finished pass. On another worker it starts again. After three failed attempts, the job is marked as failed.

| You see | Do this |
|---|---|
| **Offline** | On the machine: `docker logs --tail 50 visionforge-worker` |
| "Cannot reach the server" in the log | Check that the machine can open your VisionForge address, and that the address did not change |
| "The GPU was found but cannot be used" | Check the driver (`nvidia-smi`) and that you chose the right kind of GPU |
| Out of memory while training | Set a smaller batch size or image size under **More options**, or choose **Fast** |

To remove a worker, press **Remove** in VisionForge, then on the machine:

```bash
docker rm -f visionforge-worker && docker volume rm visionforge-worker
```

## What was tested

Training without a GPU is tested with every change. The NVIDIA and AMD images use the same code. The AMD image has been started on one real GPU, a Radeon RX 9070 XT in Windows with WSL 2. AMD support is still experimental, and the NVIDIA image has not yet been tested on a real GPU.
