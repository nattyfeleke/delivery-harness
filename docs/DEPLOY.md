# Deploying the harness on a VPS with your own domain

One container runs the harness and every product version it builds (child processes on 127.0.0.1
inside the container). Caddy sits in front and gets a free HTTPS certificate for your domain.

```
Sim Hours ──https──▶ harness.example.com (Caddy :443) ──▶ harness container :8787 ──▶ product v1, v1.1 …
```

Files: `Dockerfile`, `.dockerignore`, `deploy/docker-compose.yml`, `deploy/Caddyfile`.
State and records go to `data/` on the server (SQLite, product workspaces, `ledger/`,
`conversations/`, `deliveries/`, `orders/`, `releases/`). Secrets stay in `.env` on the server only.

Tested on 15 Dec 2026: the image passed a full local rehearsal (build, gate, change order, 13/13
expected outcomes, approvals paid, no refused calls, no model key in the records).

## Needs
- A VPS running Ubuntu or Debian, at least 1 GB RAM, with ports 80 and 443 open.
- A domain where you can add a DNS record.

## 1. Point a name at the VPS
In your domain's DNS settings add an **A record**: name `harness`, value the VPS's IP address.
That gives `harness.example.com`. Check it from Git Bash on your PC (it should print the VPS IP):

    nslookup harness.example.com

## 2. Install Docker on the VPS
    ssh root@YOUR_VPS_IP
    curl -fsSL https://get.docker.com | sh
    docker --version
    exit

## 3. Copy the code from your PC (Git Bash, in the project folder)
    tar --exclude=.venv --exclude=var --exclude=logs --exclude=.env --exclude=data \
        --exclude=__pycache__ -czf ../delivery-harness.tgz .
    scp ../delivery-harness.tgz root@YOUR_VPS_IP:~/
    scp .env root@YOUR_VPS_IP:~/harness.env

## 4. Unpack and set the environment (on the VPS)
    ssh root@YOUR_VPS_IP
    mkdir -p ~/delivery-harness && tar -xzf ~/delivery-harness.tgz -C ~/delivery-harness
    mv ~/harness.env ~/delivery-harness/.env && chmod 600 ~/delivery-harness/.env
    cd ~/delivery-harness
    nano .env

In nano, change the address line to your domain, then save (Ctrl+O, Enter) and exit (Ctrl+X):

    PUBLIC_BASE_URL=https://harness.example.com

Tell Caddy the domain:

    echo "HARNESS_DOMAIN=harness.example.com" > deploy/.env

## 5. Start it
    cd ~/delivery-harness/deploy
    docker compose up -d --build
    docker compose ps
    curl https://harness.example.com/healthz

The last line should print `{"ok":true,"secret_configured":true}`. The first start can take a
minute while Caddy gets the certificate.

## 6. Point Sim Hours at it
My agents → your agent's endpoint → URL `https://harness.example.com/mcp` → Save →
**Check health** → run the **contract check**.

## Everyday commands (on the VPS, in `~/delivery-harness/deploy`)
| What | Command |
|---|---|
| Watch the log live | `docker compose logs -f harness` |
| Restart | `docker compose restart harness` |
| Stop everything | `docker compose down` |
| Ship new code | repeat step 3, unpack over the folder, then `docker compose up -d --build` |

## Bring the records back to the repo (Git Bash, on your PC)
    scp -r root@YOUR_VPS_IP:~/delivery-harness/data/ledger \
           root@YOUR_VPS_IP:~/delivery-harness/data/conversations \
           root@YOUR_VPS_IP:~/delivery-harness/data/deliveries \
           root@YOUR_VPS_IP:~/delivery-harness/data/orders .
