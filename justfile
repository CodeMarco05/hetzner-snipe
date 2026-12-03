# Run `just` to list recipes.
default:
    @just --list

# Create .env from the example (won't overwrite)
init:
    @test -f .env && echo ".env already exists" || (cp .env.example .env && echo "created .env, fill it in")

# Build the image
build:
    docker compose build

# Start the sniper in the background
up:
    docker compose up -d --build

# Follow the logs
logs:
    docker compose logs -f

# Show container status
status:
    docker compose ps

# Stop the sniper
down:
    docker compose down

# Restart (e.g. after editing .env)
restart:
    docker compose up -d --force-recreate

# Run once in the foreground, locally with uv, without docker (needs HCLOUD_TOKEN etc. in .env)
local:
    set -a && . ./.env && set +a && STATE_FILE=./created.json uv run hetzner-snipe

# Forget a previous create so the sniper can create again (careful: check the Hetzner console first!)
reset:
    docker compose down -v

# Publish the image via GitHub Actions: just publish 1.0.0 [latest]
publish tag latest="false":
    gh workflow run docker-publish.yml -f tag={{tag}} -f latest={{latest}}

# Install/update the uv environment and lockfile
sync:
    uv sync
