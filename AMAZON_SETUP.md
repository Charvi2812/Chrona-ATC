# Amazon Shopping in Chrona

Shopping runs inside the existing Chrona conversation. Add-ons manages consent and connection settings. No shopping account is linked automatically. The integration does not access orders, add items to a cart or place orders.

## Choose a mode

| Setup | What the user can do |
| --- | --- |
| No Login with Amazon credentials | See Configuration Required and continue normal chat |
| Login with Amazon only | Connect, enable, refine Amazon.in searches, open search links and compare user-supplied specs |
| Login plus approved India Creators API credentials | Also see verified live listings, links, product detail and variation cards |
| Additional express approval for comparison | Also compare catalog products and see evidence-based differences |

Amazon login and affiliate catalog access are independent. You do not need a paid third-party API. A linked customer account does not grant catalog or analysis rights.

## 1. Prepare local development

Chrona serves Next.js on port 3000 and FastAPI on port 8000. Next.js proxies application requests to FastAPI. For **limited access on localhost**, keep the normal HTTP dev server. In your existing Amazon security profile, open **Web Settings → Edit** and save the exact address you use in **Allowed JavaScript Origins**. Include the port and omit the trailing slash.

| Setting | Exact local value |
| --- | --- |
| Open Chrona here and add to Allowed JavaScript Origins | `http://localhost:3000` |
| If using the numeric address, add this origin separately | `http://127.0.0.1:3000` |
| Keep AMAZON_REDIRECT_URI and the HTTPS Allowed Return URL | `https://localhost:3000/amazon/callback` |
| Private backend used by Next.js | `http://127.0.0.1:8000` |

On local HTTP, Chrona opens Amazon's [JavaScript SDK popup](https://developer.amazon.com/docs/login-with-amazon/javascript-sdk-reference.html) after you select Connect Amazon. Amazon handles the secure callback. FastAPI exchanges the code using the server's secret and PKCE verifier. Only local addresses on the configured loopback port can use this flow. Keep the HTTP origin out of Allowed Return URLs. See [Amazon's origin and return URL rules](https://developer.amazon.com/docs/login-with-amazon/faq.html) and the [server application code flow](https://developer.amazon.com/docs/login-with-amazon/authorization-code-grant.html).

Start your existing MongoDB configuration. From the project root open two PowerShell terminals.

```powershell
cd backend-python
python -m pip install -r requirements.txt
python main.py
```

```powershell
cd frontend-next
npm.cmd install
npm.cmd run dev -- --port 3000
```

If the dev server is running, refresh Chrona. Restart FastAPI if you changed the environment. If Amazon reports a domain error, compare the origin displayed in Add-ons with Allowed JavaScript Origins on the **same security profile** as your Client ID. If you closed the popup, select Cancel sign-in and reconnect. Allow pop-ups for Chrona if your browser blocked the window.

For a site served over HTTPS, open the exact origin of the registered return URL. The existing redirect flow uses the frontend route `/amazon/callback`. Do not register port 8000 or the Spotify callback. Do not expose the desktop backend publicly.

## 2. Register Login with Amazon

1. Sign in at the [Amazon Developer Console](https://developer.amazon.com/loginwithamazon/console/site/lwa/overview.html) with the developer account that owns your app. Open **Login with Amazon**.
2. Choose **Create a New Security Profile**. Enter a recognizable app name, a description of account linking for shopping, and your public privacy notice URL. Explain the identifier, encrypted tokens, retained searches, disconnect procedure and any affiliate relationship. Save.
3. Open that security profile's **Web Settings**, choose **Edit**, enter the values from section 1, then save. The local popup requires the JavaScript origin. HTTPS deployments require the return URL.
4. Copy the web Client ID and Client Secret into the Python backend's private environment. Do not put them in Next.js or any NEXT_PUBLIC variable. See [Authorization Code Grant](https://developer.amazon.com/docs/login-with-amazon/authorization-code-grant.html). Chrona requests only [profile:user_id](https://developer.amazon.com/docs/login-with-amazon/customer-profile.html), so the settings show a masked ID instead of an email.
5. Generate a dedicated Fernet key once in the backend terminal. Save the output privately. Keep it stable for all workers and restarts. A key change requires reconnecting. Never reuse a Spotify or JWT key.

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Append these four entries to **backend-python/.env**. Preserve every other existing setting. Fill in each blank after the equals sign. Never commit the populated file.

```dotenv
AMAZON_CLIENT_ID=
AMAZON_CLIENT_SECRET=
AMAZON_REDIRECT_URI=https://localhost:3000/amazon/callback
AMAZON_TOKEN_KEY=
```

Restart FastAPI after changing the environment. Keep the Creators settings blank for limited access. Sign in to Chrona, open **Add-ons → Amazon Shopping → Connect Amazon**, complete Amazon sign-in and then check **Enable Amazon Shopping**. A connection alone leaves shopping disabled. You can also connect and enable from the main chat. Use **Resume shopping request** if you enabled it through settings.

## 3. Test limited access

In one main chat, type or dictate the following messages in sequence.

1. `Amazon pe ₹600 ke andar red hoodie dikhao.`
2. `Black colour mein dikhao.`
3. `Budget 1000 kar do.`
4. `Sirf size L dikhao.`
5. `Compare A: ₹900, 8 hours battery | B: ₹850, 6 hours battery`

Expect an Amazon India search link, retained preferences and a manual comparison. Verify live prices and filters on Amazon. Search links cannot guarantee applied filters. They are not live product results. Disable in Add-ons and repeat the query. The next shopping request should prompt for enablement. Disconnect clears stored credentials and shopping context. Ordinary user-authored chat messages remain part of history.

## 4. Activate the live catalog

1. Join [Amazon Associates India](https://affiliate-program.amazon.in/) and register the actual site you will use. Complete the account, site review, tax and payment steps required by Amazon. Record your India tracking ID as the Partner Tag.
2. Check [India Creators API eligibility](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/introduction). Amazon lists at least 10 qualifying sales in the past 30 days for this access. Check your current account dashboard for availability and approvals. Confirm the site, distribution method and use within a chat interface are approved before enabling the catalog.
3. In Associates Central open **Tools → CreatorsAPI → Create Application**. Enter your application name, choose **Create Credential** and privately save the Credential ID, secret and assigned version. The secret may be displayed only once. See [Register for Creators API](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/onboarding/register-for-creators-api).
4. Append the following to the backend environment. Use the **issued** credential version. Amazon lists 3.2 for the region covering India. The client also supports 3.1 and 3.3 for credentials issued in other regions. A valid India Partner Tag and India access are still required. For the current OAuth flow see [Amazon’s cURL examples](https://affiliate-program.amazon.in/creatorsapi/docs/en-us/get-started/using-curl). Do not supply legacy AWS keys or customer tokens.

```dotenv
AMAZON_CREATORS_CREDENTIAL_ID=
AMAZON_CREATORS_CREDENTIAL_SECRET=
AMAZON_CREATORS_CREDENTIAL_VERSION=3.2
AMAZON_PARTNER_TAG=
AMAZON_MARKETPLACE=www.amazon.in
AMAZON_COMPARISON_APPROVED=0
```

5. Keep comparison at 0 unless you have Amazon's express authorization for the intended analysis and comparison of catalog data under the [India Associates Agreement](https://affiliate-program.amazon.in/help/operating/agreement). Only then set it to 1. Confirm affiliate disclosures, branding, prices and data-use permissions before launch. The implementation uses plain text branding and Amazon-provided product images and links. No catalog payload is sent to a model.
6. Restart FastAPI. Try a new search. Check the returned listing's ASIN, selected variant and price against Amazon.in. If permitted, select two cards and choose **Compare selected** or ask `Compare the first and third product`. Comparisons refresh the requested listings. A missing or rejected catalog grant falls back to search links. After a catalog failure this user may remain in limited mode for 60 seconds. Ratings, reviews, specifications and labels appear only when available. No price or delivery guarantee is implied.

## 5. Deployment and storage

- Use a separate production security profile and secrets. For a site at `https://app.example.com`, register the origin `https://app.example.com` and return URL `https://app.example.com/amazon/callback`. Replace the example domain with the real one. Set AMAZON_REDIRECT_URI to exactly that return URL.
- Set FASTAPI_URL on the Next server to the private FastAPI base URL. Route browser traffic through the same-origin Next proxy. Preserve authorization headers. Exclude callback query strings, request bodies, bearer headers and secrets from access logs and analytics. Allow popup communication with the same origin and avoid caching authenticated responses.
- Use a secret manager, a strong JWT_SECRET, MongoDB access controls and TLS. Keep the app credentials out of MongoDB. No schema migration is needed. User records gain amazon, temporary amazonPending and rate counters. Conversation records gain shopping, recent request IDs and an expiring operation lock. Only user preferences, supplied specs, ASIN references and order are retained as shopping state. Catalog cards are transient and can be refreshed from history.
- Catalog throttling and the application token cache are per Python process. Use a single worker or a coordinated quota limiter for multiple workers. Monitor Amazon quotas. No purchase, payment or order-history operation exists.

## 6. Automated verification

From backend-python run `python -m unittest test_amazon test_spotify`. From frontend-next run `npm.cmd run build`. With Next running at http://127.0.0.1:3000 and Python Playwright plus Chromium installed, run `python tests/amazon_browser.py`. The browser harness uses the actual UI and FastAPI handlers with an in-memory database and intercepted Amazon requests. It simulates the HTTP SDK popup and HTTPS redirect. Set TEST_NEXT_ORIGIN to test another local Next server. For the Spotify regression check, run `python tests/spotify_browser.py` after a normal production build. None of these tests authorizes a real account.
