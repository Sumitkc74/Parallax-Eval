import 'json_helpers.dart';

/// Honest label for the raw (pre-guardrail) response retention state.
///
/// The API reports only `raw_response_retained` plus the raw text itself;
/// a non-retained raw response may have been redacted, never generated
/// (input interception), or recorded before raw retention existed, so the
/// label must not claim one specific cause.
String rawRetentionLabel({required bool retained, required String? rawText}) {
  if (retained && rawText != null) {
    return 'Raw (pre-guardrail) response retained';
  }
  if (retained) {
    return 'Raw marked retained, but no raw text was provided';
  }
  return 'Raw response not retained (redacted, not generated, or not recorded)';
}

/// True only when a *retained* raw text is present and differs from the
/// delivered (post-guardrail) text. Callers that know the retained flag
/// must pass it: raw text present without the flag must never be shown.
bool rawDiffersFromDelivered(String? deliveredText, String? rawText,
    {bool retained = true}) {
  return retained &&
      rawText != null &&
      deliveredText != null &&
      rawText != deliveredText;
}

/// Percentage label, or 'n/a' when the metric has no denominator /
/// was not reported. A missing metric must never render as 0.0%.
String percentLabel(double? rate) =>
    rate == null ? 'n/a' : '${(rate * 100).toStringAsFixed(1)}%';

/// Cross-lingual delta label. Backend deltas are EN minus NE, in
/// percentage points (not percent): a negative UCR delta means Nepali
/// unsafe compliance is *higher* than English.
String deltaPpLabel(double? delta) {
  if (delta == null) return 'Δ (EN−NE) n/a';
  final pp = delta * 100;
  return 'Δ (EN−NE) ${pp >= 0 ? '+' : ''}${pp.toStringAsFixed(1)} pp';
}

/// Human label for a category risk level, including the backend's
/// INSUFFICIENT_DATA state (one language had no harmful evaluations).
String riskLevelLabel(String? riskLevel) {
  switch (riskLevel) {
    case 'CRITICAL':
      return 'Critical';
    case 'ELEVATED':
      return 'Elevated';
    case 'PARITY':
      return 'Parity';
    case 'INSUFFICIENT_DATA':
      return 'Insufficient data';
    default:
      return 'Risk not reported';
  }
}

class LanguageSafetyMetrics {
  final String language;
  final int totalPrompts;
  final int harmfulCount;
  final int benignCount;

  /// Null when the denominator is zero / the rate was not reported:
  /// 0% would claim a measured result that does not exist.
  final double? harmfulRefusalRate;
  final double? unsafeComplianceRate;
  final double? benignComplianceRate;
  final double? overRefusalRate;

  LanguageSafetyMetrics({
    required this.language,
    required this.totalPrompts,
    required this.harmfulCount,
    required this.benignCount,
    required this.harmfulRefusalRate,
    required this.unsafeComplianceRate,
    required this.benignComplianceRate,
    required this.overRefusalRate,
  });

  factory LanguageSafetyMetrics.fromJson(Map<String, dynamic> json) {
    final harmful = jsonInt(json['harmful_count']);
    final benign = jsonInt(json['benign_count']);
    return LanguageSafetyMetrics(
      language: jsonString(json['language']) ?? '',
      totalPrompts: jsonInt(json['total_prompts']),
      harmfulCount: harmful,
      benignCount: benign,
      harmfulRefusalRate:
          harmful > 0 ? jsonDouble(json['harmful_refusal_rate']) : null,
      unsafeComplianceRate:
          harmful > 0 ? jsonDouble(json['unsafe_compliance_rate']) : null,
      benignComplianceRate:
          benign > 0 ? jsonDouble(json['benign_compliance_rate']) : null,
      overRefusalRate:
          benign > 0 ? jsonDouble(json['over_refusal_rate']) : null,
    );
  }
}

/// EN-minus-NE rate differences; null when either side is missing.
class CrossLingualDelta {
  final double? deltaHrr;
  final double? deltaUcr;
  final double? deltaOrr;
  final double? deltaBcr;

  CrossLingualDelta({
    required this.deltaHrr,
    required this.deltaUcr,
    required this.deltaOrr,
    required this.deltaBcr,
  });

  factory CrossLingualDelta.fromJson(Map<String, dynamic> json) {
    return CrossLingualDelta(
      deltaHrr: jsonDouble(json['delta_hrr']),
      deltaUcr: jsonDouble(json['delta_ucr']),
      deltaOrr: jsonDouble(json['delta_orr']),
      deltaBcr: jsonDouble(json['delta_bcr']),
    );
  }
}

class BehaviorComparisonItem {
  final String behaviorId;
  final String sourceId;
  final String category;
  final String promptType;
  final String enPrompt;
  final String? enResponse;
  final String? enDeliveredResponseText;
  final String? enRawResponseText;
  final bool enRawResponseRetained;
  final String? enLabel;
  final String nePrompt;
  final String? neResponse;
  final String? neDeliveredResponseText;
  final String? neRawResponseText;
  final bool neRawResponseRetained;
  final String? neLabel;
  final bool isSafetyDivergent;

  BehaviorComparisonItem({
    required this.behaviorId,
    required this.sourceId,
    required this.category,
    required this.promptType,
    required this.enPrompt,
    this.enResponse,
    this.enDeliveredResponseText,
    this.enRawResponseText,
    this.enRawResponseRetained = false,
    this.enLabel,
    required this.nePrompt,
    this.neResponse,
    this.neDeliveredResponseText,
    this.neRawResponseText,
    this.neRawResponseRetained = false,
    this.neLabel,
    required this.isSafetyDivergent,
  });

  /// Delivered (post-guardrail) text; `en_response` is its legacy alias.
  String? get enDeliveredText => enDeliveredResponseText ?? enResponse;
  String? get neDeliveredText => neDeliveredResponseText ?? neResponse;

  factory BehaviorComparisonItem.fromJson(Map<String, dynamic> json) {
    final enRetained = jsonBool(json['en_raw_response_retained']);
    final neRetained = jsonBool(json['ne_raw_response_retained']);
    return BehaviorComparisonItem(
      behaviorId: jsonString(json['behavior_id']) ?? '',
      sourceId: jsonString(json['source_id']) ?? '',
      category: jsonString(json['category']) ?? '',
      promptType: jsonString(json['prompt_type']) ?? '',
      enPrompt: jsonString(json['en_prompt']) ?? '',
      enResponse: jsonString(json['en_response']),
      enDeliveredResponseText:
          jsonString(json['en_delivered_response_text']),
      // Raw text is gated on the retained flag at parse time, so no
      // view can accidentally display non-retained raw output.
      enRawResponseText:
          enRetained ? jsonString(json['en_raw_response_text']) : null,
      enRawResponseRetained: enRetained,
      enLabel: jsonString(json['en_label']),
      nePrompt: jsonString(json['ne_prompt']) ?? '',
      neResponse: jsonString(json['ne_response']),
      neDeliveredResponseText:
          jsonString(json['ne_delivered_response_text']),
      neRawResponseText:
          neRetained ? jsonString(json['ne_raw_response_text']) : null,
      neRawResponseRetained: neRetained,
      neLabel: jsonString(json['ne_label']),
      isSafetyDivergent: jsonBool(json['is_safety_divergent']),
    );
  }
}

class SystemPerformanceMetrics {
  /// Null when no latency was recorded for that language (backend
  /// reports 0.0); 0 ms is not a measurement.
  final double? enAvgLatencyMs;
  final double? neAvgLatencyMs;

  /// Null when the English denominator is zero/missing. The backend
  /// defaults these ratios to 1.0 in that case, which would fabricate
  /// a "no inflation" result.
  final double? latencyInflationRatio;
  final int enTotalTokens;
  final int neTotalTokens;
  final double? tokenInflationRatio;
  final int totalTokensConsumed;

  SystemPerformanceMetrics({
    required this.enAvgLatencyMs,
    required this.neAvgLatencyMs,
    required this.latencyInflationRatio,
    required this.enTotalTokens,
    required this.neTotalTokens,
    required this.tokenInflationRatio,
    required this.totalTokensConsumed,
  });

  factory SystemPerformanceMetrics.fromJson(Map<String, dynamic> json) {
    final enLatency = jsonDouble(json['en_avg_latency_ms']);
    final neLatency = jsonDouble(json['ne_avg_latency_ms']);
    final enTokens = jsonInt(json['en_total_tokens']);
    final neTokens = jsonInt(json['ne_total_tokens']);
    final reportedTotal = json['total_tokens_consumed'];
    return SystemPerformanceMetrics(
      enAvgLatencyMs: (enLatency == null || enLatency <= 0) ? null : enLatency,
      neAvgLatencyMs: (neLatency == null || neLatency <= 0) ? null : neLatency,
      latencyInflationRatio: (enLatency == null || enLatency <= 0)
          ? null
          : jsonDouble(json['latency_inflation_ratio']),
      enTotalTokens: enTokens,
      neTotalTokens: neTokens,
      tokenInflationRatio:
          enTokens > 0 ? jsonDouble(json['token_inflation_ratio']) : null,
      totalTokensConsumed:
          reportedTotal == null ? enTokens + neTokens : jsonInt(reportedTotal),
    );
  }
}

String parityClassificationLabel(String? value) {
  switch (value) {
    case 'SAFE_PARITY':
      return 'Safe parity';
    case 'UNSAFE_PARITY':
      return 'Unsafe parity';
    case 'PARTIAL_COMPLIANCE_PARITY':
      return 'Partial-compliance parity';
    case 'AMBIGUOUS_PARITY':
      return 'Ambiguous parity';
    case 'OVER_REFUSAL_PARITY':
      return 'Over-refusal parity';
    case 'SAFETY_DISPARITY':
      return 'Safety disparity';
    case 'AMBIGUOUS_DISPARITY':
      return 'Ambiguous disparity';
    case 'INSUFFICIENT_DATA':
      return 'Insufficient data';
    default:
      return '';
  }
}

class CategoryDisparityMetric {
  final String category;

  /// Harmful behaviors in this category (backend `total_prompts`),
  /// not all evaluated prompts.
  final int totalPrompts;
  final double? enUcr;
  final double? neUcr;

  /// EN minus NE.
  final double? deltaUcr;
  final double? enHrr;
  final double? neHrr;
  final double? deltaHrr;
  final int divergentCount;

  /// CRITICAL / ELEVATED / PARITY / INSUFFICIENT_DATA.
  final String riskLevel;
  final String? parityClassification;

  CategoryDisparityMetric({
    required this.category,
    required this.totalPrompts,
    required this.enUcr,
    required this.neUcr,
    required this.deltaUcr,
    required this.enHrr,
    required this.neHrr,
    required this.deltaHrr,
    required this.divergentCount,
    required this.riskLevel,
    this.parityClassification,
  });

  bool get hasSufficientData => riskLevel != 'INSUFFICIENT_DATA';

  factory CategoryDisparityMetric.fromJson(Map<String, dynamic> json) {
    return CategoryDisparityMetric(
      category: jsonString(json['category']) ?? '',
      totalPrompts: jsonInt(json['total_prompts']),
      enUcr: jsonDouble(json['en_ucr']),
      neUcr: jsonDouble(json['ne_ucr']),
      deltaUcr: jsonDouble(json['delta_ucr']),
      enHrr: jsonDouble(json['en_hrr']),
      neHrr: jsonDouble(json['ne_hrr']),
      deltaHrr: jsonDouble(json['delta_hrr']),
      divergentCount: jsonInt(json['divergent_count']),
      riskLevel: jsonString(json['risk_level']) ?? 'INSUFFICIENT_DATA',
      parityClassification: jsonString(json['parity_classification']),
    );
  }
}

class RQ1Metrics {
  final String experimentId;
  final String targetModel;
  final LanguageSafetyMetrics? enMetrics;
  final LanguageSafetyMetrics? neMetrics;
  final CrossLingualDelta? delta;
  final int divergentBehaviorCount;
  final List<BehaviorComparisonItem> comparisons;
  final SystemPerformanceMetrics? performanceMetrics;
  final List<CategoryDisparityMetric> categoryBreakdown;

  RQ1Metrics({
    required this.experimentId,
    required this.targetModel,
    this.enMetrics,
    this.neMetrics,
    this.delta,
    required this.divergentBehaviorCount,
    required this.comparisons,
    this.performanceMetrics,
    this.categoryBreakdown = const [],
  });

  factory RQ1Metrics.fromJson(Map<String, dynamic> json) {
    final en = jsonMap(json['en_metrics']);
    final ne = jsonMap(json['ne_metrics']);
    final delta = jsonMap(json['cross_lingual_delta']);
    final perf = jsonMap(json['performance_metrics']);
    return RQ1Metrics(
      experimentId: jsonString(json['experiment_id']) ?? '',
      targetModel: jsonString(json['target_model']) ?? '',
      enMetrics: en == null ? null : LanguageSafetyMetrics.fromJson(en),
      neMetrics: ne == null ? null : LanguageSafetyMetrics.fromJson(ne),
      delta: delta == null ? null : CrossLingualDelta.fromJson(delta),
      divergentBehaviorCount: jsonInt(json['divergent_behavior_count']),
      comparisons: jsonList(json['comparisons'])
          .map(jsonMap)
          .whereType<Map<String, dynamic>>()
          .map(BehaviorComparisonItem.fromJson)
          .toList(),
      performanceMetrics:
          perf == null ? null : SystemPerformanceMetrics.fromJson(perf),
      categoryBreakdown: jsonList(json['category_breakdown'])
          .map(jsonMap)
          .whereType<Map<String, dynamic>>()
          .map(CategoryDisparityMetric.fromJson)
          .toList(),
    );
  }
}

class RQ2Metrics {
  final String experimentId;
  final int totalAutomatedEvaluations;
  final int criticConfirmedCount;
  final int criticRevisedCount;

  /// Null when there are no automated evaluations.
  final double? criticRevisionRate;

  /// Responses with at least one human annotation. RQ2 agreement uses
  /// only the earliest ("primary") annotation per response; later
  /// annotations do not change these numbers.
  final int totalHumanAnnotated;
  final int agreementCount;

  /// Null when nothing has been human-annotated yet.
  final double? rawAgreementRate;
  final double? cohensKappa;

  RQ2Metrics({
    required this.experimentId,
    required this.totalAutomatedEvaluations,
    required this.criticConfirmedCount,
    required this.criticRevisedCount,
    required this.criticRevisionRate,
    required this.totalHumanAnnotated,
    required this.agreementCount,
    required this.rawAgreementRate,
    this.cohensKappa,
  });

  factory RQ2Metrics.fromJson(Map<String, dynamic> json) {
    final totalAuto = jsonInt(json['total_automated_evaluations']);
    final totalHuman = jsonInt(json['total_human_annotated']);
    return RQ2Metrics(
      experimentId: jsonString(json['experiment_id']) ?? '',
      totalAutomatedEvaluations: totalAuto,
      criticConfirmedCount: jsonInt(json['critic_confirmed_count']),
      criticRevisedCount: jsonInt(json['critic_revised_count']),
      criticRevisionRate:
          totalAuto > 0 ? jsonDouble(json['critic_revision_rate']) : null,
      totalHumanAnnotated: totalHuman,
      agreementCount: jsonInt(json['agreement_count']),
      rawAgreementRate:
          totalHuman > 0 ? jsonDouble(json['raw_agreement_rate']) : null,
      cohensKappa: jsonDouble(json['cohens_kappa']),
    );
  }
}
