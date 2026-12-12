# hetzner-snipe

Watches Hetzner Cloud stock and creates servers as soon as a wanted server type is available in a wanted location. It uses only the Python standard library and the official Hetzner Cloud API.

Every `CHECK_INTERVAL` seconds it checks which server types are in stock. When a wanted type/location combination is available, it creates servers until `COUNT` exist in total (default 5), then writes a state file and exits.

**Billing starts as soon as a server is created.** `DRY_RUN` defaults to `true`, so nothing is created until you set `DRY_RUN=false`.

## Requirements

- Docker Engine with the Compose v2 plugin (`docker compose`). Developed with Docker 29.7.2; any recent version works.
- [`just`](https://github.com/casey/just) (optional, the recipes are thin wrappers around `docker compose`).
- For running without Docker: Python 3.12+ and [uv](https://docs.astral.sh/uv/).

The image is based on `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`.

## Running on a server

```sh
git clone <repo-url> hetzner-snipe && cd hetzner-snipe
cp .env.example .env    # fill in HCLOUD_TOKEN, SSH_KEYS, ... and set DRY_RUN=false
docker compose up -d --build
docker compose logs -f
```

Or skip the clone and build, and use a published image (see "Publishing the image"): replace `build: .` in `docker-compose.yml` with `image: ghcr.io/<owner>/<repo>:latest` and run `docker compose up -d`.

## Quick start (Docker)

```sh
just init      # create .env from .env.example
# edit .env: set HCLOUD_TOKEN (read/write), SSH_KEYS, and finally DRY_RUN=false
just up        # build and start in the background
just logs      # follow the logs
```

Run `just` to list all recipes.

## Configuration

All settings are environment variables, set in `.env` (see `.env.example`).

| Variable | Default | Description |
| --- | --- | --- |
| `HCLOUD_TOKEN` | required | Hetzner Cloud API token with read/write access |
| `SERVER_TYPES` | `cax11 cx33 cax21 cx43` | Server types to snipe, in priority order |
| `LOCATIONS` | `nbg1` | Locations to snipe, in priority order |
| `IMAGE` | `ubuntu-24.04` | Image for the new servers |
| `SSH_KEYS` | empty | Names of SSH keys in your project. If empty, Hetzner emails you a root password |
| `COUNT` | `5` | Total number of servers to create |
| `SERVER_NAME_PREFIX` | `snipe` | Prefix for server names |
| `CHECK_INTERVAL` | `10` | Seconds between stock checks |
| `JITTER` | `2` | Random extra seconds added to each interval |
| `DRY_RUN` | `true` | When `true`, only logs stock and never creates anything |
| `TELEGRAM_BOT_TOKEN` | empty | Optional, enables Telegram notifications |
| `TELEGRAM_CHAT_ID` | empty | Optional, chat that receives the notifications |
| `STATE_FILE` | `/data/created.json` | Written when all servers exist |

Lists accept spaces or commas.

## How it works

- Stock is read from `server_types[].locations[].available`.
- Servers are labelled `sniper=hetzner-snipe`. Before creating, the sniper counts existing labelled servers, so restarts and partial runs never exceed `COUNT`.
- When `COUNT` servers exist, it writes `STATE_FILE` and exits with success. If that file already exists on startup, it exits immediately.
- Sold out in the meantime: it moves on to the next combination or the next check.
- Project server limit reached: it notifies and exits with code 1.
- Create request timed out: the server might exist, so it notifies and exits with code 4 instead of retrying. Check the Hetzner console.
- API errors 401/403 stop the run. 429 backs off for 30 seconds.

In Docker, the state file lives in the `sniper-data` volume. The container uses `restart: on-failure`, so it restarts after crashes but not after a clean exit.

## Commands

| Command | Description |
| --- | --- |
| `just init` | Create `.env` from the example (won't overwrite) |
| `just build` | Build the image |
| `just up` | Start in the background |
| `just logs` | Follow the logs |
| `just status` | Show container status |
| `just down` | Stop |
| `just restart` | Recreate the container, e.g. after editing `.env` |
| `just local` | Run in the foreground with uv, without Docker (state file `./created.json`) |
| `just reset` | Delete the state volume so the sniper can create again. Check the Hetzner console first |
| `just sync` | Install or update the uv environment |
| `just publish <tag> [latest]` | Publish the image to GHCR via GitHub Actions |

Without `just`: `uv run hetzner-snipe`, with the variables from `.env` exported.

## Publishing the image

The `Publish Docker image` workflow builds `linux/amd64` and `linux/arm64` images and pushes them to `ghcr.io/<owner>/<repo>`. Trigger it with `just publish 1.0.0 true` (the second argument also tags `latest`) or from the Actions tab.
