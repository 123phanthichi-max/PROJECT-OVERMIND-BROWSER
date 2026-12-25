# InstaBox quick connection

This is the lowest-friction prototype path. It needs no InstaBox account API key or Machine ID in the Android app.

## 1. Start the endpoint

From the repository root in the machine terminal:

```sh
python3 -m src.overmind_browser.server
```

If the package is installed in editable mode, use `python3 -m overmind_browser.server`.

Keep the process running. It prints a pairing code. Enter that code only in your OVERMIND app.

## 2. Publish the port privately

Publish TCP port `8765` as a **private HTTPS port** in InstaBox. The documented CLI shape is:

```sh
instabox port publish <machine> 8765 --private
```

The InstaBox dashboard's Ports/Publish control is also suitable if it offers the private option. Use the private URL/token flow. Do not publish an unauthenticated browser-control API publicly.

## 3. Pair Android

Paste the private HTTPS URL into the server field and the pairing code printed by the server into the pairing-code field. The app opens `/pair`; the server exchanges the code for an HttpOnly session cookie and redirects to the dashboard.

## Security and limitations

- The pairing code is generated at process start and is not an InstaBox account API key.
- The app accepts remote HTTPS only.
- The private port token and pairing code grant access; never commit or publicly share them.
- Restarting the server generates a new pairing code and invalidates previous session cookies.
- The current endpoint provides health and dashboard only. It does not yet execute browser actions.
- The cookie is marked Secure when the gateway forwards `X-Forwarded-Proto: https`. Verify this behavior in the deployed environment before production use.

## Endpoints

- `GET /health`: health probe.
- `GET /pair?code=...`: one-time device pairing exchange.
- `GET /`: authenticated dashboard.
