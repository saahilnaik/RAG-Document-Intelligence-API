# Deploy: API on Oracle Cloud Always Free, UI on Vercel

Browser → Vercel (Next.js + proxy) → `https://<name>.duckdns.org` (Caddy) → the Docker Compose stack.

## 1. Create the Oracle account

1. Sign up at <https://www.oracle.com/cloud/free/>. A card is required for identity verification.
2. Pick a **home region** close to you. It cannot be changed later, and free machines can only be created there.

## 2. Create the machine

Console → **Compute → Instances → Create instance**.

| Setting | Value |
|---|---|
| Image | Canonical Ubuntu 24.04 |
| Shape | Ampere `VM.Standard.A1.Flex`, **2 OCPUs, 12 GB** |
| Network | Create a new VCN with a public subnet; assign a public IPv4 address |
| SSH keys | Generate a key pair and **download the private key** |
| Boot volume | 100 GB (the free allowance is 200 GB in total) |

Check that the shape and volume are marked "Always Free eligible". Note the public IP.

"Out of host capacity" is common. Try another availability domain, or try again later.

## 3. Open ports 80 and 443

Console → the instance → its subnet → **Security List** → **Add Ingress Rules**, one for each port:
source `0.0.0.0/0`, protocol TCP, destination port `80`, then `443`.

## 4. Get a free hostname

At <https://www.duckdns.org>, sign in, create a subdomain and set its IP to the machine's public IP.

## 5. Connect and install Docker

From PowerShell on your PC:

```powershell
ssh -i C:\path\to\private.key ubuntu@<public-ip>
```

If SSH rejects the key file's permissions:
`icacls C:\path\to\private.key /inheritance:r /grant:r "$($env:USERNAME):R"`

On the server:

```bash
sudo apt-get update && sudo apt-get -y upgrade
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit   # reconnect so the group applies
```

Oracle's Ubuntu images also have a local firewall:

```bash
sudo iptables -I INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT
sudo netfilter-persistent save
```

## 6. Configure and start

```bash
git clone https://github.com/saahilnaik/RAG-Document-Intelligence-API.git rag
cd rag

read -rsp "Groq API key: " GROQ; echo
read -rp "Hostname (name.duckdns.org): " HOST
API_KEY=$(openssl rand -hex 32)
umask 077
cat > .env <<EOF
GROQ_API_KEY=$GROQ
API_KEYS={"$API_KEY":"saahil"}
POSTGRES_PASSWORD=$(openssl rand -hex 24)
REDIS_PASSWORD=$(openssl rand -hex 24)
DOMAIN=$HOST
PUBLIC_URL=https://$HOST
EOF
unset GROQ

docker compose up -d --build --wait
docker compose ps
echo "BACKEND_API_KEY for Vercel: $API_KEY"
```

Check it from your PC: `https://<name>.duckdns.org/v1/documents` should answer **401**. Anything else, see Troubleshooting.

## 7. Deploy the UI on Vercel

1. At <https://vercel.com>, **Add New → Project**, import the repository and set **Root Directory** to `frontend`.
2. Add these environment variables before deploying:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | `/api/backend` |
| `BACKEND_URL` | `https://<name>.duckdns.org` |
| `BACKEND_API_KEY` | the value printed in step 6 |
| `SITE_PASSWORD` | a password of your choice |

3. Deploy, open the site, enter the password (any user name), upload a file and ask a question.

## Updating

```bash
cd ~/rag && git pull && docker compose up -d --build --wait
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Connection times out | Steps 3 and 5: both the security list and the local firewall |
| Certificate error | The DuckDNS IP, and `docker compose logs caddy` |
| A service is unhealthy | `docker compose logs <service>` |
| UI shows errors, API is fine | `BACKEND_URL` / `BACKEND_API_KEY` in Vercel, then redeploy |

## Limits to know

- Oracle may reclaim an Always Free machine whose CPU, network and memory all stay under 20% for 7 days.
- Uploads through Vercel are limited to 4.5 MB.
- Nothing is backed up. Documents live in Docker volumes on this one machine.
