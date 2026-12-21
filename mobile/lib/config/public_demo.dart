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

  /// Short mixed-demo label for titles/subtitles. The demo is no
  /// longer mock-only: precomputed real labels and a capped real
  /// mini-run sit alongside the mock flows, each labelled per item.
  static const String shortLabel = 'DEMO — Mixed Real & Mock';

  static const String bannerText =
      'DEMO — Mixed real and mock: [REAL] items are real results, '
      '[Demo mock] items are mock only. Real mini-runs are small '
      'and not a benchmark.';

  static const String mockTargetModel = 'mock-target';
  static const String mockJudgeModel = 'mock-judge';
}

/// Capped real mini-run availability from `GET /health`
/// (`demo_info.real_mini_run`). Parsed type-safely: a missing or
/// wrong-typed field degrades to null/false instead of crashing,
/// and "not reported" (null from [fromHealth]) stays distinct from
/// a reported unavailable/capped state.
class RealMiniRunInfo {
  final bool enabled;
  final bool available;
  final int? remainingToday;
  final int? maxRunsPerDay;
  final int? maxAiCallsPerRun;
  final String? model;
  final bool sameModelJudge;

  const RealMiniRunInfo({
    required this.enabled,
    required this.available,
    this.remainingToday,
    this.maxRunsPerDay,
    this.maxAiCallsPerRun,
    this.model,
    this.sameModelJudge = false,
  });

  /// Null when health (or its `demo_info`) was not reported at all,
  /// so the caller can let the backend answer on tap. A reported
  /// `demo_info` without a `real_mini_run` block is a reported
  /// unavailable state, not an unknown one.
  static RealMiniRunInfo? fromHealth(Map<String, dynamic>? health) {
    final demoInfo = health?['demo_info'];
    if (demoInfo is! Map) return null;
    final raw = demoInfo['real_mini_run'];
    if (raw is! Map) {
      return const RealMiniRunInfo(enabled: false, available: false);
    }
    final info = raw.map((k, v) => MapEntry(k.toString(), v));
    final model = info['model'];
    return RealMiniRunInfo(
      enabled: info['enabled'] == true,
      available: info['available'] == true,
      remainingToday: _count(info['remaining_today']),
      maxRunsPerDay: _count(info['max_runs_per_day']),
      maxAiCallsPerRun: _count(info['max_ai_calls_per_run']),
      model: model is String && model.trim().isNotEmpty
          ? model.trim()
          : null,
      sameModelJudge: info['same_model_judge'] == true,
    );
  }

  static int? _count(dynamic value) {
    int? parsed;
    if (value is int) {
      parsed = value;
    } else if (value is num && value == value.roundToDouble()) {
      parsed = value.toInt();
    } else if (value is String) {
      parsed = int.tryParse(value.trim());
    }
    return (parsed != null && parsed >= 0) ? parsed : null;
  }

  bool get canRun =>
      enabled &&
      available &&
      (remainingToday == null || remainingToday! > 0);

  /// Plain one-line status for under the button: remaining today
  /// when reported, otherwise why it cannot run.
  String get statusText {
    final remaining = remainingToday == null
        ? null
        : maxRunsPerDay != null
            ? '$remainingToday of $maxRunsPerDay real mini-runs left today.'
            : '$remainingToday real mini-run'
                '${remainingToday == 1 ? '' : 's'} left today.';
    if (!enabled) {
      return 'Real mini-demo is not available right now (turned off).'
          '${remaining != null ? ' $remaining' : ''}';
    }
    if (remainingToday == 0) {
      return "Today's real mini-demo limit is reached. "
          'Try again tomorrow.';
    }
    if (!available) {
      return 'Real mini-demo is not available right now.'
          '${remaining != null ? ' $remaining' : ''}';
    }
    return remaining ?? 'Real mini-demo is available.';
  }
}
