/// Compile-time public-demo mode.
///
/// Build the public web demo with, for example:
///
///   flutter build web --release \
///     --dart-define=PARALLAX_PUBLIC_DEMO=true \
///     --dart-define=PARALLAX_API_URL=/api/v1
///
/// Do not pass PARALLAX_API_KEY for a public demo: a key compiled into a
/// distributed web bundle is readable by every visitor. The API service
/// also ignores that define in demo mode as a second line of defence.
class PublicDemoConfig {
  PublicDemoConfig._();

  /// The value baked in by `--dart-define=PARALLAX_PUBLIC_DEMO=true`.
  static const bool compileTimeEnabled = bool.fromEnvironment(
    'PARALLAX_PUBLIC_DEMO',
    defaultValue: false,
  );

  /// Test-only override so widget/unit tests can exercise both modes in
  /// one process. Production code never sets this; tests must reset it
  /// to null (see test/public_demo_test.dart).
  static bool? debugOverride;

  static bool get enabled => debugOverride ?? compileTimeEnabled;

  static const String bannerText =
      'MOCK DEMO — Not a benchmark: mock models only, no real AI results.';

  static const String mockTargetModel = 'mock-target';
  static const String mockJudgeModel = 'mock-judge';
}
