# Kia Connect Bridge

A small HTTP API around [hyundai_kia_connect_api](https://github.com/Hyundai-Kia-Connect/hyundai_kia_connect_api), the Python library behind the [Kia UVO / Hyundai Bluelink Home Assistant integration](https://github.com/Hyundai-Kia-Connect/kia_uvo). Run it as a container and talk to your Kia, Hyundai or Genesis over HTTP from any language: read battery level, location, climate and lock state, and start/stop charging, climate, locks and more.

It's deliberately a thin wrapper. Field names, units and command options are the library's own, so the library's docs and source are the reference for what each field means. The bridge adds:

- **Login handling.** It logs in once, keeps the (rotating) token in `/data`, and only falls back to a password login when Kia rejects the saved token.
- **Background refresh.** Kia's cached vehicle state is fetched every `REFRESH_INTERVAL_MINUTES`, so `GET` requests are served from memory and never hit Kia.
- **Commands that report what actually happened.** Each command waits for Kia to process it, then asks the car for fresh state, and returns that state.

Not affiliated with Kia, Hyundai or Genesis. The underlying API is unofficial and can change or break at any time.

## Running

```yaml
services:
  kia-connect-bridge:
    image: mattlunn/kia-connect-bridge:2
    restart: unless-stopped
    environment:
      ACCOUNT_USERNAME: you@example.com
      ACCOUNT_PASSWORD: your-password
      ACCOUNT_PIN: "1234"
      REGION: 1
      BRAND: 1
      API_TOKEN: a-long-random-string
    volumes:
      - kia-connect-bridge:/data
    ports:
      - 8000:8000

volumes:
  kia-connect-bridge:
```

The container runs as uid 1000; if you bind-mount `/data` instead of using a named volume, make sure that user can write to it.

Interactive API docs are served at `/docs`.

### Versions

Releases follow [semantic versioning](https://semver.org), and each is published to Docker Hub under several tags:

| Tag | Points to |
|---|---|
| `1.0.1` | That exact release. |
| `1` | The newest `1.x.x` release. Gets fixes and new features, but never breaking changes. |
| `latest` | The newest release of all, including major versions with breaking changes. |

Use the major version tag (`mattlunn/kia-connect-bridge:2`) so you get fixes, such as library upgrades for changes to Kia's and Hyundai's API, without breaking changes arriving unannounced. Each release's notes, including which version of the library it ships with, are on the [releases page](https://github.com/mattlunn/kia-connect-bridge/releases).

### Using a different library version

When Kia or Hyundai change their API, a fix usually lands in [hyundai_kia_connect_api](https://github.com/Hyundai-Kia-Connect/hyundai_kia_connect_api) first. To use it without waiting for a bridge release, set `HYUNDAI_KIA_CONNECT_API_VERSION`:

| Value | Installs |
|---|---|
| `4.50.0` | That version from PyPI. |
| `latest` | The newest version on PyPI each time the container starts. |
| A URL, e.g. `https://github.com/<fork>/hyundai_kia_connect_api/archive/<commit>.tar.gz` | That archive, such as a fork with an unreleased fix. |

The container installs it when it starts, which takes a few seconds and needs PyPI (or the URL) to be reachable. If the install fails, the container exits rather than running a version you didn't ask for. The version in use is logged at startup.

This is unsupported: each bridge release is only tested with the version it ships with, and the vehicle fields in responses come straight from the library, so a different version, especially a new major one, can break the bridge or change its responses. Remove the variable once a bridge release ships the version you need.

### Serving over HTTPS

The bridge itself speaks plain HTTP. To reach it from other machines, put a reverse proxy in front of it to handle TLS, and don't publish port 8000. Always set `API_TOKEN` when the API is reachable from outside the host.

With [Caddy](https://caddyserver.com), which gets and renews a Let's Encrypt certificate on its own:

```yaml
services:
  kia-connect-bridge:
    image: mattlunn/kia-connect-bridge:2
    restart: unless-stopped
    environment:
      ACCOUNT_USERNAME: you@example.com
      ACCOUNT_PASSWORD: your-password
      ACCOUNT_PIN: "1234"
      REGION: 1
      BRAND: 1
      API_TOKEN: a-long-random-string
    volumes:
      - kia-connect-bridge:/data

  caddy:
    image: caddy:2
    restart: unless-stopped
    command: caddy reverse-proxy --from kia.example.com --to kia-connect-bridge:8000
    ports:
      - 80:80
      - 443:443
    volumes:
      - caddy:/data

volumes:
  kia-connect-bridge:
  caddy:
```

`kia.example.com` must resolve to the host, and ports 80 and 443 must be reachable from the internet for Let's Encrypt's HTTP challenge. For a LAN-only hostname, use a DNS challenge instead. With Caddy, that needs a build that includes your DNS provider's plugin.

If you already run [Traefik](https://traefik.io), add labels to the bridge instead. The entrypoint and certificate resolver names below are examples; use your own Traefik setup's:

```yaml
  kia-connect-bridge:
    # ...as above, plus:
    labels:
      - traefik.enable=true
      - traefik.http.routers.kia-connect-bridge.rule=Host(`kia.example.com`)
      - traefik.http.routers.kia-connect-bridge.entrypoints=websecure
      - traefik.http.routers.kia-connect-bridge.tls.certresolver=letsencrypt
      - traefik.http.services.kia-connect-bridge.loadbalancer.server.port=8000
```

Commands can take up to about 90 seconds, so any proxy in the path needs to allow that. Caddy's and Traefik's defaults do. Cloudflare's proxy cuts requests off at 100 seconds, which is close enough to cause occasional failures.

### Configuration

| Variable | Required | Default | |
|---|---|---|---|
| `ACCOUNT_USERNAME` | ✔ | | The email you log in to the Kia / Hyundai / Genesis app with. |
| `ACCOUNT_PASSWORD` | ✔ | | |
| `ACCOUNT_PIN` | | | The app's 4-digit PIN. Needed for commands in most regions. |
| `REGION` | ✔ | | `1` Europe, `2` Canada, `3` USA, `4` China, `5` Australia, `6` India, `7` New Zealand, `8` Brazil, `9` Europe (CCI/GSPA) |
| `BRAND` | ✔ | | `1` Kia, `2` Hyundai, `3` Genesis |
| `LANGUAGE` | | `en` | |
| `API_TOKEN` | | | When set, every endpoint except `/health` requires `Authorization: Bearer <API_TOKEN>`. Leave unset only on a network you trust: the API exposes your car's location and can unlock it. The `401` returned without it still includes the background refresh's [`last_*` fields](#responses). |
| `REFRESH_INTERVAL_MINUTES` | | `10` | How often to fetch Kia's cached state. `0` fetches once at startup only. |
| `ACTION_TIMEOUT_SECONDS` | | `60` | How long a command waits for Kia to report its outcome before refreshing anyway. |
| `DATA_DIR` | | `/data` | Where the login token is kept. |
| `HYUNDAI_KIA_CONNECT_API_VERSION` | | | Use this version of the library instead of the one the release ships with. See [Using a different library version](#using-a-different-library-version). |

Regions other than Kia Europe haven't been tested with the bridge. They use the same library calls, so they should work wherever the library supports them.

### Rate limits

Kia and Hyundai limit how many requests an account can make per day, and don't publish the limit. Reads of cached state (`GET`, the background refresh, `update_vehicle_with_cached_state`) are cheap. `force_refresh_vehicle_state` and every command wake the car, which costs 12V battery as well as quota, so use them sparingly. When the limit is hit, the bridge returns `429`.

## API

`vehicle_id` is the library's `Vehicle.id`, listed by `GET /vehicles`.

### Responses

Every response except `/health` has the same five keys:

```json
{
  "data": [{ "VIN": "...", "ev_battery_percentage": 80, "...": "..." }],
  "error": null,
  "last_success_at": "2026-11-04T09:45:00+00:00",
  "last_error_at": "2026-11-04T15:15:52+00:00",
  "last_error": { "type": "AuthenticationError", "detail": "..." }
}
```

- `data` is what the endpoint returns, described below. It's `null` when the request fails.
- `error` is `null`, or `{"type": "<exception class>", "detail": "<message>"}` when the request fails.
- `last_success_at`, `last_error_at` and `last_error` report the background refresh, so you can tell fresh data from data the bridge can no longer update, for example because it can no longer log in. `last_error` describes the most recent failed refresh, in the same shape as `error`. Each is `null` until it first happens, and the failure is kept after the refresh recovers. The refresh is failing if `last_error_at` is later than `last_success_at`, or `last_success_at` is `null` and `last_error_at` isn't. Only the background refresh updates these; the other endpoints report their own failures in `error`.

Don't confuse these with two timestamps on each vehicle: `last_updated_at` is when the car last reported to Kia, and `last_scanned_at` is when the library last *tried* to fetch it, whether or not that worked.

### Reading state

| Endpoint | Library call | |
|---|---|---|
| `GET /vehicles` | `VehicleManager.vehicles` | Every vehicle on the account. |
| `GET /vehicles/{vehicle_id}` | `get_vehicle` | Served from memory. |
| `POST /vehicles/{vehicle_id}/update_vehicle_with_cached_state` | same | Fetch Kia's cached state now. Doesn't wake the car. |
| `POST /vehicles/{vehicle_id}/force_refresh_vehicle_state` | same | Wake the car for fresh state. |
| `POST /vehicles/{vehicle_id}/update_day_trip_info` `{"yyyymmdd_string": "20261008"}` | same | Populates `day_trip_info`. |
| `POST /vehicles/{vehicle_id}/update_month_trip_info` `{"yyyymm_string": "202610"}` | same | Populates `month_trip_info`. |
| `GET /vehicles/{vehicle_id}/actions/{action_id}?synchronous=false&timeout=120` | `check_action_status` | |

Each returns the vehicle as `data` (`GET /vehicles` a list of them, and the action status check `{"action_status": "SUCCESS"}`): every public field and property of the library's [`Vehicle`](https://github.com/Hyundai-Kia-Connect/hyundai_kia_connect_api/blob/master/hyundai_kia_connect_api/Vehicle.py), e.g. `ev_battery_percentage`, `ev_battery_is_charging`, `odometer` + `odometer_unit`, `air_control_is_on`, `is_locked`. Datetimes are ISO 8601 and enums are their values. Two library quirks to be aware of: `location` is `[longitude, latitude]` (use `location_latitude` / `location_longitude` to avoid the ambiguity), and some flags documented as booleans are integers (`air_control_is_on` can be e.g. `10` while running).

### Commands

`POST /vehicles/{vehicle_id}/<command>`, where `<command>` is the `VehicleManager` method:

| Command | Body |
|---|---|
| `start_charge`, `stop_charge` | |
| `set_charge_limits` | `{"ac": 80, "dc": 80}` |
| `set_charging_current` | `{"level": 1}` |
| `start_climate` | [`ClimateRequestOptions`](https://github.com/Hyundai-Kia-Connect/hyundai_kia_connect_api/blob/master/hyundai_kia_connect_api/ApiImpl.py), e.g. `{"set_temp": 21, "duration": 10, "climate": true, "defrost": false}` |
| `stop_climate` | |
| `lock`, `unlock` | |
| `open_charge_port`, `close_charge_port` | |
| `set_windows_state` | `WindowRequestOptions`, e.g. `{"front_left": 1, "front_right": 0, "back_left": 0, "back_right": 0}` (`0` closed, `1` open, `2` ventilation) |
| `start_hazard_lights`, `start_hazard_lights_and_horn` | |
| `start_valet_mode`, `stop_valet_mode` | |
| `set_vehicle_to_load_discharge_limit` | `{"limit": 20}` |
| `schedule_charging_and_climate` | `ScheduleChargingClimateRequestOptions`, times as `"HH:MM"` |
| `set_navigation` | a list of `POIInfo` |

Which commands a car accepts depends on the region and model. Commands the library doesn't implement for your region return `501`; ones Kia or the car reject return `502`.

A command takes as long as Kia and the car take to respond: typically 30–90 seconds. Set your HTTP client's timeout to at least two minutes. The response's `data` is:

```json
{
  "action_id": "6fd5a2d0-c35e-11f1-a33d-fcc3184deae2",
  "action_status": "UNKNOWN",
  "vehicle": { "ev_battery_is_charging": true, "...": "..." }
}
```

**Trust `vehicle`, not `action_status`.** `action_status` is Kia's own report of the command (`SUCCESS`, `FAILED`, `TIMEOUT` or `UNKNOWN`), but at least in Europe it's usually `UNKNOWN` even when the command worked: Kia keys its command history to a push-notification device registration, which it invalidates when the bridge (not being a phone) doesn't receive the push. `vehicle` is the car's state fetched after the command, so it shows what actually happened. A definite `FAILED` returns `502`, still with the refreshed `vehicle`.

### Errors

| Status | When |
|---|---|
| `401` | `API_TOKEN` is set and the request doesn't carry it. |
| `404` | Unknown `vehicle_id`. |
| `409` | Kia rejected the command as a duplicate of one still in progress. |
| `422` | The request body doesn't match the library's options. |
| `429` | Kia's rate limit. |
| `501` | The library doesn't implement that command for your region. |
| `502` | Kia or the library reported an error, or the command `FAILED`. |

Anything else is a `500`. Every error has the body described in [Responses](#responses), with `data` set to `null` and `error` to the exception's class and message, e.g. `{"type": "RateLimitingError", "detail": "..."}`. The exception is a `FAILED` command, which returns its `data` with `error` set to `null`, as it does when it succeeds.

### Migrating from 1.x

Version 2 wraps every response except `/health` in the envelope described in [Responses](#responses):

- Read what 1.x returned from `data`, e.g. `response["data"][0]` rather than `response[0]` for `GET /vehicles`.
- Errors that were `{"error": "<class>", "detail": "<message>"}` are now in `error` as `{"type": "<class>", "detail": "<message>"}`. `401`, `404`, `422` and `500` responses, which had other shapes, use the same envelope too.
- The new `last_*` fields report the background refresh.

## Development

```sh
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
ACCOUNT_USERNAME=... ACCOUNT_PASSWORD=... ACCOUNT_PIN=... REGION=1 BRAND=1 DATA_DIR=./data \
  uv run uvicorn kia_connect_bridge.app:main --factory --reload
```

### Dependencies

[Renovate](https://docs.renovatebot.com) runs daily from `.github/workflows/renovate.yml`, using `renovate.json`, and needs a `RENOVATE_TOKEN` secret: a fine-grained token with read and write access to this repository's contents, issues, pull requests and workflows. (PRs opened with `GITHUB_TOKEN` don't run CI.) It waits until an update is 2 days old, and puts major updates in pull requests of their own. It proposes:

- **Image dependencies**: the Python packages pinned in `pyproject.toml` (including the library, as it ships fixes for Kia's and Hyundai's API changes), the base images, and the Python version. All in one PR. The Python version lives in the `Dockerfile`, `requires-python` and `.python-version`, and Renovate bumps all three together.
- **Lock file maintenance**: weekly, refreshing `uv.lock` for the dev tools and the dependencies we don't pin.
- **GitHub Actions**: in a PR of their own that doesn't release. Merged automatically once the checks pass, except majors.

If an update can't be locked (say, the library needs a newer Python than the image has), Renovate still opens the PR, comments with uv's error, and CI fails. Its Dependency Dashboard issue lists everything pending.

### Releasing

The tests here use a fake Kia API, so image updates aren't merged automatically from this repository. A private weekly job tests them against a real car, then merges and releases them.

Merging to `main` doesn't release anything. Each pull request needs exactly one of these labels, which a check enforces:

| Label | Release |
|---|---|
| `release:major` | Breaking changes: `1.4.2` → `2.0.0` |
| `release:minor` | New features: `1.4.2` → `1.5.0` |
| `release:patch` | Fixes and dependency upgrades: `1.4.2` → `1.4.3` |
| `release:none` | Doesn't need a release (docs, CI). Picked up by the next one. |

To release, run the **Release** workflow (Actions → Release → Run workflow). It bumps the newest `vX.Y.Z` tag by the largest label among the pull requests merged since that release, runs the tests, pushes the Docker tags, and creates a GitHub release with notes generated from their titles, grouped by label (see `.github/release.yml`). The `version` in `pyproject.toml` isn't used. Renovate labels its own pull requests.

It fails, naming the culprit, if a commit on `main` has no merged pull request or a pull request doesn't have exactly one label. Labels are read at the time, so correct one on the merged pull request and run it again. For a commit that was pushed straight to `main`, run it with the version to publish. Merge commits and squash merges both work. Don't combine pull requests into another one, as only the outer one's label counts.
