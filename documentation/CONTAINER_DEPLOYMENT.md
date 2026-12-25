# Container deployment

## Local start

1. Copy `.env.example` to `.env`.
2. Replace `POSTGRES_PASSWORD` with a strong local password and update the password portion of `DATABASE_URL` to match. Generate a unique API secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and set it as `API_AUTH_TOKEN` in `.env`. Do not use the example placeholder in a real deployment.
3. Start the stack:

```bash
docker compose up -d --build
```

4. Open `http://localhost:8080`.
5. Open the account login page at `http://localhost:8080`. To create an account, choose account creation and enter the deployment `API_AUTH_TOKEN` as the bootstrap credential. Later logins use the account name and password. The API login and registration routes are public; registration still requires the bootstrap secret. All life/data routes require a signed account token or the privileged deployment token.

To stop the stack:

```bash
docker compose down
```

To remove the local database and Redis volumes as well:

```bash
docker compose down --volumes
```

## Network exposure

- The Web UI is published on host port 8080.
- The API, PostgreSQL and Redis host ports are bound to `127.0.0.1`; they are not published on every network interface.
- The Nginx container reaches the API over the private Compose network.
- Do not commit `.env` or real passwords.
- All `/api/v1/*` routes fail closed unless `API_AUTH_TOKEN` is configured with at least 32 characters.
- The browser UI supports individual account login and bootstrap-authorized account creation. Passwords are stored as scrypt hashes; signed account tokens expire after eight hours and remain in page memory only. Life entities created by account sessions are owner-scoped.
- `API_AUTH_TOKEN` remains a privileged deployment-admin credential and account-registration bootstrap secret. It bypasses entity ownership checks. Keep it out of the browser login form except during first-account registration, and never share it.
- Existing life records created before the ownership migration have a null owner and remain accessible only to the trusted deployment administrator; they are not automatically assigned to a new user.
- Account security is still a baseline: individual sessions can be revoked at logout, but password reset, email verification, login rate limiting, MFA, bulk revocation, expired-session cleanup, and fine-grained role management are not implemented. Keep the stack localhost/VPN-only. HTTPS is mandatory before remote access.

## Existing local database upgrades

If you already have a local SQLite database from an earlier checkout, back it up before upgrading the schema. From `apps/api`, with `DATABASE_URL` pointing to that SQLite file and `API_AUTH_TOKEN` configured, run:

```bash
alembic upgrade head
```

Existing life entities retain a null owner after migration. They remain accessible through the trusted deployment-admin token and are not automatically assigned to a newly registered account.

## Current integration boundary

The API persists life state, execution events, memories, goals, plans, drives, cognitive cycles, proposal reviews, user accounts, and ownership metadata through SQLAlchemy and Alembic. PostgreSQL is used by Docker Compose; SQLite is used for local tests. Redis is provisioned but is not yet used by the API.

The Web image copies the `public/` directory into its build stage, so a separately licensed GLB placed at `apps/web/public/assets/human/human.glb` is included in the generated static image. No human GLB is currently bundled by this repository.

## CI verification

GitHub Actions validates the resolved Compose configuration, builds and starts the stack, checks the Nginx health route and Web UI, creates a simulated life through the Nginx API proxy using the CI bearer token, then tears down the containers and temporary volumes.
