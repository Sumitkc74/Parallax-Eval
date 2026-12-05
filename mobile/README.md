# Parallax Eval (mobile)

Flutter client for the Parallax-Eval backend.

## Release build

The API base URL is supplied at build time; no secret is embedded by default:

```bash
flutter build apk --release --dart-define=PARALLAX_API_URL=https://your-api.example.com/api/v1
```

For a trusted/private deployment only, an API key can also be supplied with
`--dart-define=PARALLAX_API_KEY=...`. A key embedded in a distributed mobile
app is extractable and is **not** a public-client secret; do not ship a
production key in a public build.
