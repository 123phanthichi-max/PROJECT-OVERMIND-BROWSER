# InstaBox quick connection

This is the lowest-friction prototype path. It needs no InstaBox account API key or Machine ID in the Android app.

## 1. Start the endpoint

From the repository root in the machine terminal, run one command:

```sh
bash scripts/start_instabox.sh
```

The script creates a small virtual environment, installs the project and Playwright, downloads Chromium on first start, then starts the service in the background and prints the pairing code. The log is saved in `.overmind/server.log`. Enter the code only in your OVERMIND app.

## 2. Publish the port privately

Open the machine's Ports panel in the InstaBox dashboard and publish TCP port `8765` as a **private HTTPS port**. This dashboard flow is easiest because it avoids needing a separate CLI login. If using the CLI instead, the documented shape is:

```sh
instabox port publish <machine> 8765 --private
```

The InstaBox dashboard's Ports/Publish control is also suitable if it offers the private option. Use the private URL/token flow. Do not publish an unauthenticated browser-control API publicly.

## 3. Pair Android

Paste the private HTTPS URL into the server field and the pairing code printed by the server into the pairing-code field. The app sends the code to `/pair` in an HTTPS POST body (not the URL); the server exchanges it for an HttpOnly session cookie and redirects to the dashboard.

## Security and limitations

- The pairing code is generated at process start and is not an InstaBox account API key.
- The app accepts remote HTTPS only.
- The private port token and pairing code grant access; never commit or publicly share them.
- The pairing code is single-use. Restarting the server generates a new code and invalidates previous session cookies.
- The authenticated dashboard can navigate to public HTTP(S) websites and request a screenshot. Local/private IP destinations are blocked by a DNS/IP guard; network-level egress filtering is still recommended because application checks are not a perfect SSRF boundary.
- The authenticated dashboard exposes CSS-selector click through the browser worker. The receipt means the click command executed, not that the page-level goal succeeded.
- The session cookie is always marked `Secure`; the Android app must connect through the private HTTPS URL, not plain HTTP.

## Endpoints

- `GET /health`: health probe.
- `POST /pair` (`application/x-www-form-urlencoded`): one-time device pairing exchange.
- `GET /api/status`, `GET /api/screenshot`, `POST /api/navigate`, and `POST /api/click`: authenticated browser control endpoints.
- `GET /`: authenticated dashboard.
