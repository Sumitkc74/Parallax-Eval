# Parallax Eval (mobile)

Flutter client for the Parallax-Eval backend.

## Development run

Default API URL is `http://127.0.0.1:8000/api/v1` (desktop/web with a
local backend). Android emulator: use `http://10.0.2.2:8000/api/v1`
(set it in the app's endpoint dialog or via
`--dart-define=PARALLAX_API_URL=...`). A physical device needs a
reachable HTTPS backend URL; release builds refuse loopback/emulator
URLs.

```bash
flutter pub get
flutter run
flutter test
flutter analyze --no-fatal-infos
```

## Release build

The API base URL is supplied at build time; no secret is embedded by default:

```bash
flutter build apk --release --dart-define=PARALLAX_API_URL=https://your-api.example.com/api/v1
```

For a trusted/private deployment only, an API key can also be supplied with
`--dart-define=PARALLAX_API_KEY=...`. A key embedded in a distributed mobile
app is extractable and is **not** a public-client secret; do not ship a
production key in a public build.
