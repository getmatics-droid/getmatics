# Sign-in

People sign up and sign in on our own pages (`frontend/src/components/Auth.tsx`). WorkOS
stores and checks the passwords, sends the emails and runs Google sign-in, through its API
(`backend/src/getmatics/auth/`). Users, passwords and WorkOS ids are the same as before our
own pages existed.

| Page | Calls | What happens |
| --- | --- | --- |
| `/login/` | `POST /auth/password/login` | Session cookie, or a code by email if the address is unverified |
| `/signup/` | `POST /auth/password/signup` | Creates the user, then WorkOS emails a code |
| `/verify-email/` | `POST /auth/password/verify`, `/resend` | The code finishes the sign-in |
| `/forgot-password/` | `POST /auth/password/forgot` | WorkOS emails a link; the answer never says whether the account exists |
| `/reset-password/?token=` | `POST /auth/password/reset` | Saves the password and signs in |
| "Continue with Google" | `GET /auth/google` | Google, passing briefly through `api.workos.com`, then `/auth/callback` |

`/auth/login?next=...` stays the one address the rest of the app sends signed-out people to
(ChatGPT and Claude connections, invitations, Shopify). It opens `/login/` and `next` is kept
through every page. Only same-site paths are accepted.

`/auth/hosted` opens WorkOS's own page. It is used only for steps our pages do not have
(two-factor codes, company single sign-on) and for someone who comes back from that page,
for example from an invitation email.

## WorkOS dashboard

Per environment (Staging and Production each have their own):

- **Authentication**: Email + Password on, Google on. Two-factor sign-in not required.
- **Emails**: verification and password reset emails on (the default).
- **Applications > your application > Redirects**
  - Redirect URI: `https://app.getmatics.com/auth/callback`
  - Password reset URL: `https://app.getmatics.com/reset-password/`
  - Invitation URL: `https://app.getmatics.com/signup/`

Until the last two are set, those emails still open WorkOS's page, which also works.

## Abuse limits

WorkOS protects only its hosted page automatically, so we limit here, in memory per instance
(`ratelimit.py`, `auth/password.py`): 20 posts a minute per IP address; 10 wrong passwords in
15 minutes per account and IP address, 50 per account; 4 emails in 15 minutes per account and
kind. The posts also refuse calls from other websites.

## Testing without WorkOS

WorkOS publishes an emulator that answers like the real API (it sends no emails):

```
npx @workos/emulate --port 4100
WORKOS_API_BASE_URL=http://localhost:4100 WORKOS_API_KEY=sk_test_default WORKOS_CLIENT_ID=client_test ...
```
