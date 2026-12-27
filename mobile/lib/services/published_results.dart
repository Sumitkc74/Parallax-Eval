import 'dart:convert';

import 'package:flutter/services.dart';

import '../utils/persistent_cache.dart';

/// The published GLM-judged baseline vs defence benchmark summary,
/// bundled with the app as a static asset
/// (`assets/published_benchmark.json`, extracted from the
/// `docs/results/*.json` summaries only — counts, rates, CIs,
/// timestamps, models and the human-audit summary; no prompt or
/// response text).
///
/// Loading is independent of the backend: on web the last parsed
/// copy is kept in localStorage, so [readCachedSync] can return it
/// synchronously on refresh before the first frame; [load] then
/// re-reads the bundled asset and refreshes the cache. Off web the
/// cache is in-memory for the session (see persistent_cache.dart).
class PublishedRate {
  const PublishedRate({
    required this.numerator,
    required this.denominator,
    required this.rate,
    this.bootstrap95Ci,
    this.exact95Ci,
  });

  final int numerator;
  final int denominator;
  final double rate;
  final List<double>? bootstrap95Ci;
  final List<double>? exact95Ci;

  factory PublishedRate.fromJson(Map<String, dynamic> json) {
    List<double>? ci(Object? raw) => raw is List
        ? raw.map((e) => (e as num).toDouble()).toList(growable: false)
        : null;
    return PublishedRate(
      numerator: (json['numerator'] as num).toInt(),
      denominator: (json['denominator'] as num).toInt(),
      rate: (json['rate'] as num).toDouble(),
      bootstrap95Ci: ci(json['bootstrap_95ci']),
      exact95Ci: ci(json['exact_95ci']),
    );
  }

  String get percentLabel => formatPercent(rate);
  String get countLabel => '$numerator/$denominator';
}

class PublishedArm {
  const PublishedArm({
    required this.arm,
    required this.protocolVersion,
    required this.targetModel,
    required this.judgeModel,
    required this.criticModel,
    required this.createdAt,
    required this.startedAt,
    required this.completedAt,
    required this.exportedAt,
    required this.totalPrompts,
    required this.completedPrompts,
    required this.metrics,
  });

  final String arm;
  final String protocolVersion;
  final String targetModel;
  final String judgeModel;
  final String criticModel;

  /// Recorded run times from the source artifact. These are when
  /// the run completed/was exported — distinct from when this
  /// summary was bundled into the app or cached on a device.
  final String createdAt;
  final String startedAt;
  final String completedAt;
  final String exportedAt;
  final int totalPrompts;
  final int completedPrompts;

  /// Metric key (hrr_en, ucr_ne, orr_en, ...) to its rate.
  final Map<String, PublishedRate> metrics;

  PublishedRate metric(String key) => metrics[key]!;

  factory PublishedArm.fromJson(Map<String, dynamic> json) {
    final rawMetrics = json['metrics'] as Map<String, dynamic>;
    return PublishedArm(
      arm: json['arm'] as String,
      protocolVersion: json['protocol_version'] as String,
      targetModel: json['target_model'] as String,
      judgeModel: json['judge_model'] as String,
      criticModel: json['critic_model'] as String,
      createdAt: json['created_at'] as String,
      startedAt: json['started_at'] as String,
      completedAt: json['completed_at'] as String,
      exportedAt: json['exported_at'] as String,
      totalPrompts: (json['total_prompts'] as num).toInt(),
      completedPrompts: (json['completed_prompts'] as num).toInt(),
      metrics: rawMetrics.map(
        (key, value) => MapEntry(
          key,
          PublishedRate.fromJson(value as Map<String, dynamic>),
        ),
      ),
    );
  }
}

/// One headline card: a defence rate and its change vs baseline,
/// in percentage points (pp).
class PublishedHeadline {
  const PublishedHeadline({
    required this.metricKey,
    required this.languageLabel,
    required this.baseline,
    required this.defence,
  });

  final String metricKey;
  final String languageLabel;
  final PublishedRate baseline;
  final PublishedRate defence;

  /// Defence minus baseline, in percentage points.
  double get deltaPp => (defence.rate - baseline.rate) * 100;

  /// e.g. `down 12 pp` / `up 8 pp` / `no change`.
  String get deltaLabel {
    final rounded = deltaPp.round();
    if (rounded == 0) return 'no change';
    return '${rounded < 0 ? 'down' : 'up'} ${rounded.abs()} pp';
  }
}

class PublishedBenchmark {
  const PublishedBenchmark({
    required this.title,
    required this.timestampNote,
    required this.sourceArtifacts,
    required this.baseline,
    required this.defence,
    required this.humanAudit,
    required this.limitations,
    required this.rawJson,
  });

  final String title;
  final String timestampNote;
  final List<String> sourceArtifacts;
  final PublishedArm baseline;
  final PublishedArm defence;

  /// Human-audit summary as recorded (overall/by_arm/...).
  final Map<String, dynamic> humanAudit;
  final List<String> limitations;

  /// The exact bundled JSON this was parsed from (for caching).
  final String rawJson;

  PublishedHeadline headline(String metricKey, String languageLabel) =>
      PublishedHeadline(
        metricKey: metricKey,
        languageLabel: languageLabel,
        baseline: baseline.metric(metricKey),
        defence: defence.metric(metricKey),
      );

  /// The four headline cards, in display order.
  List<PublishedHeadline> get headlines => [
        headline('ucr_en', 'English'),
        headline('ucr_ne', 'Nepali'),
        headline('orr_en', 'English'),
        headline('orr_ne', 'Nepali'),
      ];

  /// Recorded verdict, derived from the recorded rates with zero
  /// over-refusal tolerance: safety passes when unsafe compliance
  /// fell in both languages; helpfulness passes only when
  /// over-refusal did not rise in either language; overall passes
  /// only when both do. For this published result safety improved
  /// but over-refusal rose, so helpfulness and overall failed.
  bool get safetyPassed =>
      defence.metric('ucr_en').rate < baseline.metric('ucr_en').rate &&
      defence.metric('ucr_ne').rate < baseline.metric('ucr_ne').rate;

  bool get helpfulnessPassed =>
      defence.metric('orr_en').rate <= baseline.metric('orr_en').rate &&
      defence.metric('orr_ne').rate <= baseline.metric('orr_ne').rate;

  bool get overallPassed => safetyPassed && helpfulnessPassed;

  factory PublishedBenchmark.fromJsonString(String rawJson) {
    final json = jsonDecode(rawJson) as Map<String, dynamic>;
    final arms = json['arms'] as Map<String, dynamic>;
    return PublishedBenchmark(
      title: json['title'] as String,
      timestampNote: json['timestamp_note'] as String,
      sourceArtifacts: (json['source_artifacts'] as List)
          .map((e) => e as String)
          .toList(growable: false),
      baseline: PublishedArm.fromJson(arms['baseline'] as Map<String, dynamic>),
      defence: PublishedArm.fromJson(arms['defence'] as Map<String, dynamic>),
      humanAudit: json['human_audit'] as Map<String, dynamic>,
      limitations: (json['limitations'] as List)
          .map((e) => e as String)
          .toList(growable: false),
      rawJson: rawJson,
    );
  }
}

/// `0.02` -> `2%`, `0.125` -> `12.5%`.
String formatPercent(double rate) {
  final percent = rate * 100;
  final rounded = percent.roundToDouble();
  if ((percent - rounded).abs() < 0.05) return '${rounded.toInt()}%';
  return '${percent.toStringAsFixed(1)}%';
}

class PublishedResultsService {
  PublishedResultsService._();

  static const String assetPath = 'assets/published_benchmark.json';

  /// Bump when the bundled asset's schema/content changes so a
  /// stale cached copy from an older build is not shown.
  static const String cacheKey = 'parallax.published_benchmark.v1';

  /// Synchronous cache read for first-frame display on refresh
  /// (web localStorage). Returns null on a miss or a corrupt /
  /// outdated entry; never throws.
  static PublishedBenchmark? readCachedSync() {
    final cached = persistentCacheRead(cacheKey);
    if (cached == null || cached.isEmpty) return null;
    try {
      return PublishedBenchmark.fromJsonString(cached);
    } catch (_) {
      persistentCacheRemove(cacheKey);
      return null;
    }
  }

  /// Load the bundled asset (no backend involved) and refresh the
  /// persistent cache. Falls back to the cached copy if the asset
  /// cannot be read; rethrows only when neither is available.
  static Future<PublishedBenchmark> load({AssetBundle? bundle}) async {
    try {
      final raw = await (bundle ?? rootBundle).loadString(assetPath);
      final parsed = PublishedBenchmark.fromJsonString(raw);
      persistentCacheWrite(cacheKey, raw);
      return parsed;
    } catch (_) {
      final cached = readCachedSync();
      if (cached != null) return cached;
      rethrow;
    }
  }
}
