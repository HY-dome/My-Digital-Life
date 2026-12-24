# Container deployment

## Local start

1. Copy `.env.example` to `.env`.
2. Replace `POSTGRES_PASSWORD` with a strong local password and update the password portion of `DATABASE_URL` to match.
3. Start the stack:

```bash
docker compose up -d --build
```

4. Open `http://localhost:8080`.
5. Check the API through the reverse proxy at `http://localhost:8080/health`.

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

## Current integration boundary

The PostgreSQL and Redis containers are provisioned for the next persistence and job-runtime milestones. The current FastAPI prototype still stores life instances in process memory; it does not yet persist life state to PostgreSQL or use Redis. Do not treat the presence of these containers as completed database integration.

The Web image copies the `public/` directory into its build stage, so a separately licensed GLB placed at `apps/web/public/assets/human/human.glb` is included in the generated static image. No human GLB is currently bundled by this repository.

## CI verification

GitHub Actions validates the resolved Compose configuration, builds and starts the stack, checks the Nginx health route and Web UI, creates a simulated life through the Nginx API proxy, then tears down the containers and temporary volumes.
