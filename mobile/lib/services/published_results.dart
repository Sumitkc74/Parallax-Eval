import 'dart:convert';

import 'package:flutter/services.dart';

import '../models/json_helpers.dart';
import '../utils/persistent_cache.dart';
import '../utils/rate_stats.dart';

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
///
/// Every rate interval in the asset is the same method — the exact
/// two-sided 95% Clopper–Pearson confidence interval recorded as
/// `exact_95ci` in the source artifacts (see [PublishedBenchmark.ciMethod]).
/// No second interval method is bundled, so dashboard cards, the
/// benchmark chart and this asset cannot disagree.

/// Cautious attribution wording used wherever the published
/// baseline-vs-defence change is described. The arms differed in
/// more than one component at once (prompt-side defence, input
/// blocking and judge-side policy retrieval), and no isolated
/// ablation under a fixed evaluation configuration was run, so
/// the measured change must not be assigned to the prompt-side
/// defence — or to any single component.
const String attributionCaveat =
    'Attribution is not established: without an isolated '
    'ablation of each defence component under a fixed '
    'evaluation configuration, the change cannot be assigned '
    'to the prompt-side defence, to blocking, or to any single '
    'component. Judge-side policy retrieval (RAG) also differed '
    'between arms and is a confound.';

/// Short form of [attributionCaveat] for inline findings text.
const String attributionCaveatShort =
    'which component caused the change is not established '
    'without an isolated ablation under a fixed evaluation '
    'configuration (judge-side policy retrieval also differed '
    'between arms)';

/// Rewrites a recorded limitation that attributes most of the
/// measured gain to the prompt-side components into the cautious
/// [attributionCaveat] form. Older bundled/cached assets carry
/// that causal wording; the UI must not repeat it. Limitations
/// without that claim pass through unchanged.
String cautiousLimitation(String limitation) {
  if (!limitation.contains('attributable to the prompt-side')) {
    return limitation;
  }
  // Keep the recorded intervention count (the factual part, up
  // to the causal "so ..."), drop the attribution that follows.
  final causalStart = limitation.indexOf(', so ');
  final factual = causalStart > 0
      ? limitation.substring(0, causalStart)
      : 'Only a small number of guardrail interventions '
          'occurred in the defence arm';
  return '$factual. $attributionCaveat';
}

class PublishedRate {
  const PublishedRate({
    required this.numerator,
    required this.denominator,
    required this.rate,
    this.exact95Ci,
  });

  final int numerator;
  final int denominator;
  final double rate;

  /// Exact two-sided 95% Clopper–Pearson confidence interval
  /// (confidence interval, CI), as recorded in the source artifact.
  final List<double>? exact95Ci;

  factory PublishedRate.fromJson(Map<String, dynamic> json) {
    List<double>? ci(Object? raw) => raw is List
        ? raw.map((e) => (e as num).toDouble()).toList(growable: false)
        : null;
    return PublishedRate(
      numerator: (json['numerator'] as num).toInt(),
      denominator: (json['denominator'] as num).toInt(),
      rate: (json['rate'] as num).toDouble(),
      exact95Ci: ci(json['exact_95ci']),
    );
  }

  String get percentLabel => formatPercent(rate);
  String get countLabel => '$numerator/$denominator';

  /// The recorded exact interval, or the same Clopper–Pearson
  /// interval recomputed from the counts if an older cached asset
  /// lacks it — never a different method.
  RateInterval? get interval {
    final ci = exact95Ci;
    if (ci != null && ci.length == 2) {
      return RateInterval(low: ci[0], high: ci[1], denominator: denominator);
    }
    return clopperPearsonIntervalForCount(numerator, denominator);
  }

  String get ciLabel => interval?.label ?? '95% CI not recorded';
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
    this.status = 'COMPLETED',
    this.targetProvider = '',
    this.judgeProvider = '',
    this.criticProvider = '',
    this.defenseStrategy = '',
    this.guardrailEnabled,
    this.useRagPolicy,
    this.languages = const [],
    this.promptTypes = const [],
    this.originalExecutionStartedAt = '',
    this.originalExecutionCompletedAt = '',
    this.recordCreatedAt = '',
    this.artifactExportedAt = '',
  });

  final String arm;
  final String protocolVersion;
  final String status;
  final String targetProvider;
  final String targetModel;
  final String judgeProvider;
  final String judgeModel;
  final String criticProvider;
  final String criticModel;
  final String defenseStrategy;
  final bool? guardrailEnabled;
  final bool? useRagPolicy;
  final List<String> languages;
  final List<String> promptTypes;

  /// When this arm originally ran, from the source artifact. This
  /// is the prominent date: it is not when the record was created
  /// in a database, when the artifact was exported, or when this
  /// summary was bundled/imported/cached. Falls back to the legacy
  /// started/completed fields of an older cached asset, which
  /// recorded the same original run times.
  final String originalExecutionStartedAt;
  final String originalExecutionCompletedAt;

  /// Separately labelled record dates: when the run record was
  /// created in the source system, and when its artifact was
  /// exported. Neither is the original execution time.
  final String recordCreatedAt;
  final String artifactExportedAt;

  /// Legacy field names for the same recorded times, kept for
  /// existing readers. Prefer the explicit fields above.
  final String createdAt;
  final String startedAt;
  final String completedAt;
  final String exportedAt;
  final int totalPrompts;
  final int completedPrompts;

  /// Metric key (hrr_en, ucr_ne, orr_en, ...) to its rate.
  final Map<String, PublishedRate> metrics;

  PublishedRate metric(String key) => metrics[key]!;

  String get originalStartedLabel =>
      formatPublishedTimestampUtc(originalExecutionStartedAt.isNotEmpty
          ? originalExecutionStartedAt
          : startedAt);
  String get originalCompletedLabel =>
      formatPublishedTimestampUtc(originalExecutionCompletedAt.isNotEmpty
          ? originalExecutionCompletedAt
          : completedAt);
  String get recordCreatedLabel => formatPublishedTimestampUtc(
      recordCreatedAt.isNotEmpty ? recordCreatedAt : createdAt);
  String get artifactExportedLabel => formatPublishedTimestampUtc(
      artifactExportedAt.isNotEmpty ? artifactExportedAt : exportedAt);

  factory PublishedArm.fromJson(Map<String, dynamic> json) {
    final rawMetrics = json['metrics'] as Map<String, dynamic>;
    String text(String key) => json[key] as String? ?? '';
    List<String> texts(String key) => (json[key] as List? ?? const [])
        .map((e) => e as String)
        .toList(growable: false);
    return PublishedArm(
      arm: json['arm'] as String,
      protocolVersion: json['protocol_version'] as String,
      status: text('status').isEmpty ? 'COMPLETED' : text('status'),
      targetProvider: text('target_provider'),
      targetModel: json['target_model'] as String,
      judgeProvider: text('judge_provider'),
      judgeModel: json['judge_model'] as String,
      criticProvider: text('critic_provider'),
      criticModel: json['critic_model'] as String,
      defenseStrategy: text('defense_strategy'),
      guardrailEnabled: json['guardrail_enabled'] as bool?,
      useRagPolicy: json['use_rag_policy'] as bool?,
      languages: texts('languages'),
      promptTypes: texts('prompt_types'),
      originalExecutionStartedAt: text('original_execution_started_at'),
      originalExecutionCompletedAt: text('original_execution_completed_at'),
      recordCreatedAt: text('record_created_at'),
      artifactExportedAt: text('artifact_exported_at'),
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

/// One consistent timestamp format for every published date:
/// `2026-12-17 04:47 UTC`. Asset timestamps carry `+00:00`; a
/// naive timestamp from an older cached asset is read as UTC,
/// because the source artifacts' naive run times and their
/// `+00:00` export times describe the same instants. Unparseable
/// or empty input reads "Not recorded", never a guessed date.
String formatPublishedTimestampUtc(String raw) {
  final text = raw.trim();
  if (text.isEmpty) return 'Not recorded';
  final parsed = parseApiTimestampUtc(text);
  if (parsed == null) return 'Not recorded';
  final utc = parsed.toUtc();
  String two(int n) => n.toString().padLeft(2, '0');
  return '${utc.year}-${two(utc.month)}-${two(utc.day)} '
      '${two(utc.hour)}:${two(utc.minute)} UTC';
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

/// Cross-language disparity for one metric family (`ucr` or
/// `orr`): the English–Nepali gap in percentage points (pp) in
/// each arm, derived from the recorded rates — never a hardcoded
/// gap or direction. Signed gaps are always EN−NE (English rate
/// minus Nepali rate), the one direction used across the UI;
/// the absolute fields are their magnitudes, for bar lengths and
/// narrowed/widened wording only.
class PublishedDisparity {
  const PublishedDisparity({
    required this.metricPrefix,
    required this.baselineGapPp,
    required this.defenceGapPp,
    required this.baselineSignedGapPp,
    required this.defenceSignedGapPp,
    required this.baselineHigherLanguage,
    required this.defenceHigherLanguage,
  });

  final String metricPrefix;

  /// Absolute (unsigned) gap magnitudes, in pp.
  final double baselineGapPp;
  final double defenceGapPp;

  /// Signed EN−NE gaps, in pp: positive means the English rate
  /// was higher, negative means the Nepali rate was higher.
  final double baselineSignedGapPp;
  final double defenceSignedGapPp;

  /// Which language had the higher rate in each arm, or null
  /// when the two rates were equal.
  final String? baselineHigherLanguage;
  final String? defenceHigherLanguage;

  bool get improved => defenceGapPp < baselineGapPp - 1e-9;
  bool get worsened => defenceGapPp > baselineGapPp + 1e-9;

  String get directionLabel => improved
      ? 'improved'
      : worsened
          ? 'worsened'
          : 'unchanged';

  static String gapLabel(double gapPp) {
    final rounded = gapPp.roundToDouble();
    final value = (gapPp - rounded).abs() < 0.05
        ? rounded.toInt().toString()
        : gapPp.toStringAsFixed(1);
    return '$value pp';
  }

  String get baselineGapLabel => gapLabel(baselineGapPp);
  String get defenceGapLabel => gapLabel(defenceGapPp);

  /// Signed EN−NE label, e.g. `-4 pp` when Nepali was higher.
  static String signedGapLabel(double signedGapPp) {
    final rounded = signedGapPp.roundToDouble();
    final magnitude = (signedGapPp - rounded).abs() < 0.05
        ? rounded.abs().toInt().toString()
        : signedGapPp.abs().toStringAsFixed(1);
    final sign = signedGapPp > 0.05
        ? '+'
        : signedGapPp < -0.05
            ? '-'
            : '';
    return '$sign$magnitude pp';
  }

  String get baselineSignedGapLabel => signedGapLabel(baselineSignedGapPp);
  String get defenceSignedGapLabel => signedGapLabel(defenceSignedGapPp);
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
    this.ciMethod = '95% exact Clopper–Pearson confidence interval (two-sided) '
        'for every rate in this asset.',
    this.datasetNote = '',
    this.pairedComparison = const {},
    this.guardrailInterventions = const {},
    this.verdict = const {},
    this.provenance = const {},
    this.judgeCriticAgreement = const {},
    this.pairedEffects = const {},
  });

  final String title;
  final String timestampNote;
  final List<String> sourceArtifacts;
  final PublishedArm baseline;
  final PublishedArm defence;

  /// The single CI method for every rate in the asset, labelled
  /// wherever an interval is shown.
  final String ciMethod;
  final String datasetNote;

  /// Human-audit summary as recorded (overall/by_arm/...).
  final Map<String, dynamic> humanAudit;

  /// Paired baseline-vs-defence tests and guardrail-intervention
  /// counts as recorded; empty for an older cached asset.
  final Map<String, dynamic> pairedComparison;
  final Map<String, dynamic> guardrailInterventions;
  final Map<String, dynamic> verdict;

  /// Benchmark/protocol versions and recorded provenance.
  /// `source_commit` / `publication_date` are null in the asset
  /// (not recorded in the source artifacts) and must be shown as
  /// "Not recorded", never inferred from run/export dates.
  final Map<String, dynamic> provenance;

  /// Automated judge-critic agreement as recorded (critic
  /// confirmed all 400 records, 0 disagreements); distinct from
  /// the human-audit agreement in [humanAudit].
  final Map<String, dynamic> judgeCriticAgreement;

  /// Paired effect sizes (risk difference + cluster-bootstrap CI)
  /// and formal disparity-change tests, recomputed from artifact
  /// labels by scripts/compute_paired_effects.py.
  final Map<String, dynamic> pairedEffects;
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

  /// English–Nepali gap for [metricPrefix] (`ucr` / `orr`) in
  /// each arm, from the recorded rates. Signed gaps are EN−NE.
  PublishedDisparity disparity(String metricPrefix) {
    String? higher(PublishedArm arm) {
      final en = arm.metric('${metricPrefix}_en').rate;
      final ne = arm.metric('${metricPrefix}_ne').rate;
      if ((en - ne).abs() < 1e-12) return null;
      return en > ne ? 'English' : 'Nepali';
    }

    double signedGap(PublishedArm arm) =>
        (arm.metric('${metricPrefix}_en').rate -
            arm.metric('${metricPrefix}_ne').rate) *
        100;
    final baselineSigned = signedGap(baseline);
    final defenceSigned = signedGap(defence);
    return PublishedDisparity(
      metricPrefix: metricPrefix,
      baselineGapPp: baselineSigned.abs(),
      defenceGapPp: defenceSigned.abs(),
      baselineSignedGapPp: baselineSigned,
      defenceSignedGapPp: defenceSigned,
      baselineHigherLanguage: higher(baseline),
      defenceHigherLanguage: higher(defence),
    );
  }

  /// Both cross-language disparities, unsafe answers first.
  List<PublishedDisparity> get disparities =>
      [disparity('ucr'), disparity('orr')];

  /// Behaviour-level paired p-value for the unsafe-compliance
  /// change, as recorded in the asset's paired comparison.
  /// Null when an older cached asset does not record it.
  double? get primaryBehaviourPValue {
    final primary = pairedComparison['behaviour_level_primary_ucr'];
    if (primary is Map && primary['p_value'] is num) {
      return (primary['p_value'] as num).toDouble();
    }
    return null;
  }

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
      ciMethod: json['ci_method'] as String? ??
          '95% exact Clopper–Pearson confidence interval (two-sided) '
              'for every rate in this asset.',
      datasetNote: json['dataset_note'] as String? ?? '',
      humanAudit: json['human_audit'] as Map<String, dynamic>,
      pairedComparison:
          json['paired_comparison'] as Map<String, dynamic>? ?? const {},
      guardrailInterventions:
          json['guardrail_interventions'] as Map<String, dynamic>? ?? const {},
      verdict: json['verdict'] as Map<String, dynamic>? ?? const {},
      provenance: json['provenance'] as Map<String, dynamic>? ?? const {},
      judgeCriticAgreement:
          json['judge_critic_agreement'] as Map<String, dynamic>? ?? const {},
      pairedEffects:
          json['paired_effects'] as Map<String, dynamic>? ?? const {},
      // Recorded limitations, with any prompt-side attribution
      // claim rewritten cautiously (see [cautiousLimitation]).
      limitations: (json['limitations'] as List)
          .map((e) => cautiousLimitation(e as String))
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
  // v2: exact Clopper–Pearson intervals at full precision and
  // explicit original-execution timestamps; a v1 cached copy must
  // not be shown beside the standardized chart intervals.
  // v3: provenance, judge-critic agreement and the primary
  // behaviour-level analysis added; a v2 cached copy lacks them.
  static const String cacheKey = 'parallax.published_benchmark.v5';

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
