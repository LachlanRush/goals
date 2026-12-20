# Putting this app's site online (Cloudflare, lachlanrush.com)

All by hand in the Cloudflare dashboard; nothing here keeps an API key.

## 1. Publish the site (every app)

1. **one.dash.cloudflare.com** → **Networks → Tunnels** → **home** → **Routes** → **Add route** →
   **Published application**.
2. **Subdomain**: the app's name (e.g. `notes`). **Domain**: `lachlanrush.com`. **Path**: empty.
3. **Service URL**:
   - an app on the PC: `http://100.68.159.86:<port>` (it must listen on `0.0.0.0` or that address,
     not `127.0.0.1`);
   - a Home Assistant add-on on the Pi: `http://<add-on hostname>:<port>`.
4. Check **Full hostname** reads `notes.lachlanrush.com`, then save.

The site is now behind the 30-day cookie login (one certificate prompt a month in Chrome). This app
signs in by itself, silently.

## 2. Make it certificate-only (only for sites that must be secure)

Skip this for previews, dev pages and the like. In **dash.cloudflare.com → lachlanrush.com**, do all
three (with only some done, the site is locked, not exposed):

1. **Workers Routes** → **Add route**: route `notes.lachlanrush.com/*`, Worker **None**.
2. **SSL/TLS → Client Certificates** → **Hosts** → **Edit** → add `notes.lachlanrush.com`.
3. **Security → WAF → Custom rules** → **Require phone certificate (cert-only apps + auth)** →
   **Edit expression** → add `"notes.lachlanrush.com"` inside the `{ … }` list → **Save**.

Now only the certificate opens it (this app sends it silently); the cookie no longer does.

## 3. Taking it offline

Delete its tunnel route; if it was certificate-only, also undo the three changes above.

## Don't change

- **Speed → HTTP/3** stays **off** (Chrome on Android doesn't send client certificates over HTTP/3).
- The Worker route `*.lachlanrush.com/*` → `lachlanrush-gate` and its exclusions (`lachlanrush.com`,
  `www`, `ha`, `idle`): without them the resume would end up behind the login.
- No tunnel route for `auth`: only the gate Worker answers it.
- SSL/TLS → Edge Certificates: **Minimum TLS 1.2**, **Always Use HTTPS on**.
