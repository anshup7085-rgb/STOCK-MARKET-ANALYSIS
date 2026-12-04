# The dashboard on your phone, behind a Gmail login

What you get: one address, for example `https://lab.yourdomain.com`. Open it on any phone or laptop and
enter your Gmail. A 6-digit code arrives in that Gmail, you type it, and the dashboard opens and stays
signed in (for a month, if you choose that in step 3). No Tailscale and no app to install.

How it works:

- **Cloudflare's free Zero Trust** service checks your Gmail. Nobody else gets past that step.
- **A Cloudflare tunnel** connects outwards from the server to Cloudflare, so no port is opened on
  the server and its firewall stays shut.
- **The server checks again by itself** (`dashboard/serve.py`). It answers only requests that carry
  Cloudflare's signed-in address *and* that address is on your list (`state/access/allowed_emails.txt`).
  No list, or no login, means it refuses.

Cloudflare's menu names below are from memory (December 2026). If one differs, look for the nearest match.

## What it costs

- **A domain name:** about $10–11 a year for a `.com` bought through Cloudflare, which sells at cost
  (about ₹900 a year; check the price shown). Your card must allow international payments.
- **Cloudflare Zero Trust:** free for up to 50 users. It may ask for a card even on the free plan
  (sources disagree); the free plan charges nothing.
- **The free alternative, if you don't want to buy a domain:** ngrok's free plan. It gives one fixed
  address and a Google login, but shows a warning page before the dashboard and caps the data each
  month. Ask Claude to set this up instead.

## Steps (about 30 minutes, once)

### 1. Buy a domain on Cloudflare

Sign up at dash.cloudflare.com with your Gmail. Then go to **Domain Registration → Register Domains** and
buy any short name you like. Because it's bought there, it is already set up on Cloudflare.

### 2. Turn on Zero Trust

In the Cloudflare dashboard, open **Zero Trust**. Choose a team name (anything) and pick the **Free** plan.

### 3. Create the login first

Do this before the tunnel exists, so the dashboard is never reachable without the login.

Go to **Zero Trust → Access → Applications → Add an application → Self-hosted**, and fill in:

- **Name:** `Market Lab`
- **Session duration:** `1 month` (or shorter, if you prefer)
- **Domain:** subdomain `lab`, plus your domain
- **Policy:** name `Only me`, action **Allow**, rule **Include → Emails →** your Gmail address
- **Login method:** "One-time PIN" (a code sent to your Gmail) is on by default. Keep it.

Save.

**Optional, a "Sign in with Google" button instead of a code.** Go to **Zero Trust → Settings →
Authentication → Login methods → Add new → Google** and follow Cloudflare's guide. It needs a Google
Cloud OAuth client (an ID and a secret) made in your own Google account. Type them only into
Cloudflare's page, never into the chat.

### 4. Create the tunnel

Go to **Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**, name it `nse-trader`, and
pick **Debian / 64-bit**. Cloudflare shows a command that installs `cloudflared` as a service. Run
that command **yourself, in the server's terminal**.

- **The command contains the tunnel's token,** which is a secret. Never paste it into the chat or
  into a file in the repository.

Next, under **Public hostname**, fill in:

- **Subdomain:** `lab`
- **Domain:** yours
- **Service:** type **HTTP**, URL `localhost:8080`

Save.

**One thing to know:** `cloudflared` keeps its token on the server, inside its system service, so the
tunnel can come back by itself after a reboot. That is the only way an always-on tunnel works.

- It is not a broker or trading credential, and it can't place an order or read your accounts.
- Our rule "tokens are never written to disk" was made for the Kite token, which stays as it is.
- If the server were ever broken into: delete the tunnel in Cloudflare and create a new one.

### 5. Tell the server who is allowed

Run these on the server, replacing `yourname@gmail.com` with your own Gmail:

```
cd ~/STOCK-MARKET-ANALYSIS && git pull
mkdir -p state/access && echo "yourname@gmail.com" > state/access/allowed_emails.txt
deploy/dashboard.sh --restart
```

The last command prints what it serves, and warns you if the list or the tunnel is missing.
`tools/status.py` reports both too.

### 6. Open it

On your phone, go to `https://lab.yourdomain.com`, enter your Gmail, and type the code that arrives.

To put it on your home screen:

- **Chrome:** menu → **Add to Home screen**
- **Safari:** Share → **Add to Home Screen**

## Once it works

- **Tailscale** keeps working beside it as a second way in. To drop it, run `sudo tailscale down` on
  the server and remove the app.
- **What updates when:**
  - **Live while the page is open:** crypto (every tick, straight from Binance), and the India
    indexes once a minute in market hours (Yahoo, may be delayed).
  - **Every 15 minutes:** the rest. The server rebuilds the page and the page reloads itself, unless
    you are typing your view.
- **Real-time Indian prices** need a paid feed, or the day's Kite login, which by SEBI's rules can't
  be automated.

## If something is wrong

| You see | Why | Do |
|---|---|---|
| Cloudflare's login page, but no code arrives | the address isn't in the step 3 policy | Access → Applications → Market Lab → Policies |
| `no Gmail address is allowed yet` | step 5 not done | step 5 |
| `this address is not on the dashboard's list` | you signed in with another Gmail | add it to `state/access/allowed_emails.txt`, or sign in with the listed one |
| Cloudflare error 1033 or 502 | the tunnel or the dashboard server is down | on the server: `sudo systemctl status cloudflared`, then `deploy/dashboard.sh` |
