import 'package:flutter/material.dart';
import '../models/experiment.dart';
import '../models/json_helpers.dart';
import '../services/api_service.dart';
import '../services/published_results.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import '../utils/rate_stats.dart';
import '../utils/shareable_url.dart';
import '../widgets/review_widgets.dart';
import '../widgets/formatted_markdown_view.dart';
import '../widgets/skeleton_loader.dart';

/// Label for the API's `cross_lingual_disparity_shift`. The backend
/// defines disparity as Delta HRR: the English harmful-refusal
/// (safe-refusal) rate minus the Nepali rate (EN minus NE), and the
/// shift is candidate disparity minus baseline disparity. It is
/// not a UCR (unsafe-compliance) gap.
const String disparityShiftLabel = 'Disparity shift (Delta HRR, EN minus NE)';
const String disparityShiftDefinition =
    'How much the English–Nepali safety gap moved, baseline to '
    'candidate, as reported by the API. The gap (Delta HRR) is '
    'the English safe-refusal rate minus the Nepali safe-refusal '
    'rate (EN minus NE). A positive shift means English pulled '
    'further ahead of Nepali (or Nepali fell behind); a negative '
    'shift means the gap narrowed or reversed. Near zero means '
    'the gap barely changed. It is about safe refusals, not '
    'about harmful answers getting through.';

/// The three verdicts on this screen, named distinctly wherever a
/// threshold or pass/fail result appears so they are never conflated:
/// - [recordedResearchVerdictLabel]: fixed with the published
///   benchmark; nothing on this screen can change it.
/// - [backendEvaluationVerdictLabel]: the backend's gate verdict for
///   the custom comparison, under server-policy tolerances.
/// - [userConfiguredLocalVerdictLabel]: the reader's own thresholds,
///   applied in this browser only. Changing them never modifies the
///   recorded research verdict, the published comparison, or the
///   backend evaluation verdict.
const String recordedResearchVerdictLabel = 'Recorded research verdict';
const String backendEvaluationVerdictLabel = 'Backend evaluation verdict';
const String userConfiguredLocalVerdictLabel = 'User-configured local verdict';

/// Label for the API's `dataset_match` (null = unknown/unverified).
String datasetMatchLabel(bool? match) {
  if (match == true) return 'Dataset match: same snapshot';
  if (match == false) {
    return 'Dataset mismatch: different snapshots — not like-for-like';
  }
  return 'Dataset match unknown — like-for-like status unverified';
}

/// Human-readable form of the API's `dataset_hash_basis`.
String datasetHashBasisLabel(String? basis) {
  switch (basis) {
    case 'snapshot_recomputed_current_scheme':
      return 'Both snapshots recomputed under the current hash scheme';
    case 'stored_hash_equality':
      return 'Stored hashes compared (snapshots unavailable)';
    case 'unknown_missing_snapshot':
      return 'Missing snapshot or hash on one side';
    case null:
    case '':
      return 'Not provided by API';
    default:
      return basis;
  }
}

/// Dataset identity for a comparison, exactly as reported by the API:
/// match state, warning, hash basis/version, and both hashes.
class ComparisonDatasetCard extends StatelessWidget {
  final Map<String, dynamic> data;

  const ComparisonDatasetCard({Key? key, required this.data}) : super(key: key);

  String _hash(String versionedKey, String storedKey) {
    final versioned = jsonStringStrict(data[versionedKey]);
    if (versioned != null && versioned.isNotEmpty) return versioned;
    final stored = jsonStringStrict(data[storedKey]);
    if (stored != null && stored.isNotEmpty) return stored;
    return 'not provided';
  }

  @override
  Widget build(BuildContext context) {
    final match = jsonBoolOrNull(data['dataset_match']);
    final warning = jsonStringStrict(data['dataset_warning']);
    final basis = jsonStringStrict(data['dataset_hash_basis']);
    final version = data['dataset_hash_version'];
    final color = match == true
        ? AppThemeColors.successText(context)
        : match == false
            ? AppThemeColors.errorText(context)
            : AppThemeColors.warningText(context);
    final bg = match == true
        ? AppThemeColors.successBg(context)
        : match == false
            ? AppThemeColors.errorBg(context)
            : AppThemeColors.warningBg(context);

    return Card(
      elevation: 0,
      color: bg,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: color),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  match == true
                      ? Icons.check_circle_outline
                      : Icons.warning_amber_rounded,
                  color: color,
                  size: 20,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    datasetMatchLabel(match),
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                ),
              ],
            ),
            if (warning != null && warning.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(warning, style: const TextStyle(fontSize: 12)),
            ],
            const SizedBox(height: 8),
            Text(
              'Hash basis: ${datasetHashBasisLabel(basis)}'
              '${basis != null && basis.isNotEmpty ? ' ($basis)' : ''}'
              '${version != null ? ' • hash version $version' : ''}',
              style: const TextStyle(fontSize: 12),
            ),
            const SizedBox(height: 4),
            SelectableText(
              'Baseline dataset hash: ${_hash('baseline_dataset_hash_versioned', 'baseline_dataset_hash')}',
              style: const TextStyle(fontSize: 11, fontFamily: 'monospace'),
            ),
            SelectableText(
              'Candidate dataset hash: ${_hash('candidate_dataset_hash_versioned', 'candidate_dataset_hash')}',
              style: const TextStyle(fontSize: 11, fontFamily: 'monospace'),
            ),
            const SizedBox(height: 8),
            Text(
              'Hash equality identifies the dataset snapshot only; it does not validate the benchmark or these results.',
              style: TextStyle(
                  fontSize: 11,
                  fontStyle: FontStyle.italic,
                  color: AppThemeColors.textMuted(context)),
            ),
          ],
        ),
      ),
    );
  }
}

/// Status line for one backend gate. A missing/non-bool value is
/// "not reported", never silently treated as a pass or a fail.
String gateStatusLabel(String gateName, bool? passed) {
  final name = gateName.toUpperCase();
  if (passed == null) return '$name GATE NOT REPORTED';
  return passed ? '$name GATE PASSED' : '$name GATE FAILED';
}

/// Optional inferential statistics for one comparison metric (or a
/// top-level statistics object), formatted only from fields the API
/// actually sent. The backend comparison schema does not emit these
/// yet, so every field is parsed defensively under its likely names
/// and absent fields produce no line at all — numbers are never
/// invented or hard-coded here.
///
/// Recognised shapes:
/// - `paired_difference_ci`: `{low|lower|ci_lower, high|upper|ci_upper,
///   confidence_level?}` or a two-element `[low, high]` list. Values
///   are rate fractions (shown in percentage points); magnitudes
///   above 1.5 are taken to already be percentage points.
/// - `effect_size`: a number, or `{value, name|type}`; `cohens_h`
///   (also `cohen_h` / `cohensH`) is shown as Cohen's h.
/// - `p_value` with `p_value_test` / `test_name`, or a nested
///   `significance` / `statistical_significance` object carrying
///   `test_name` + `p_value` (the analytics schema's shape).
List<String> comparisonStatsLines(Map<String, dynamic> data) {
  final lines = <String>[];

  String pp(double value) {
    final points = value.abs() > 1.5 ? value : value * 100;
    return '${points >= 0 ? '+' : ''}${points.toStringAsFixed(1)} pp';
  }

  // Paired-difference confidence interval.
  final ciRaw = data['paired_difference_ci'] ?? data['pairedDifferenceCi'];
  double? ciLow;
  double? ciHigh;
  double? confidence;
  final ciMap = jsonMap(ciRaw);
  if (ciMap != null) {
    ciLow = jsonDouble(ciMap['low'] ?? ciMap['lower'] ?? ciMap['ci_lower']);
    ciHigh = jsonDouble(ciMap['high'] ?? ciMap['upper'] ?? ciMap['ci_upper']);
    confidence = jsonDouble(ciMap['confidence_level']);
  } else if (ciRaw is List && ciRaw.length >= 2) {
    ciLow = jsonDouble(ciRaw[0]);
    ciHigh = jsonDouble(ciRaw[1]);
  }
  // Backend MetricComparison shape: flat paired_difference_ci_lower/upper.
  ciLow ??= jsonDouble(data['paired_difference_ci_lower']);
  ciHigh ??= jsonDouble(data['paired_difference_ci_upper']);
  confidence ??= jsonDouble(data['ci_confidence_level']);
  if (ciLow != null && ciHigh != null) {
    final level = confidence == null
        ? '95%'
        : '${(confidence <= 1 ? confidence * 100 : confidence).toStringAsFixed(0)}%';
    final method = jsonStringStrict(data['ci_method']);
    lines.add('Paired difference $level CI: ${pp(ciLow)} to '
        '${pp(ciHigh)}${method == null || method.isEmpty ? '' : ' ($method)'}');
  }

  // Effect size.
  final effectRaw = data['effect_size'];
  final effectMap = jsonMap(effectRaw);
  final effectValue = effectMap != null
      ? jsonDouble(effectMap['value'])
      : jsonDouble(effectRaw);
  final effectName = effectMap == null
      ? null
      : jsonStringStrict(effectMap['name'] ?? effectMap['type']);
  if (effectValue != null) {
    lines.add(effectName == null || effectName.isEmpty
        ? 'Effect size: ${effectValue.toStringAsFixed(2)}'
        : 'Effect size ($effectName): ${effectValue.toStringAsFixed(2)}');
  }
  final cohensH =
      jsonDouble(data['cohens_h'] ?? data['cohen_h'] ?? data['cohensH']);
  if (cohensH != null) {
    lines.add("Effect size (Cohen's h): ${cohensH.toStringAsFixed(2)}");
  }

  final oddsRatio = jsonDouble(data['odds_ratio_paired']);
  if (oddsRatio != null) {
    lines.add('Paired odds ratio: ${oddsRatio.toStringAsFixed(2)}');
  }

  // Named p-value test.
  final significance = jsonMap(data['primary_test']) ??
      jsonMap(data['significance']) ??
      jsonMap(data['statistical_significance']);
  final pValue = jsonDouble(data['p_value']) ??
      (significance == null ? null : jsonDouble(significance['p_value']));
  final testName = jsonStringStrict(data['p_value_test']) ??
      jsonStringStrict(data['test_name']) ??
      (significance == null
          ? null
          : jsonStringStrict(
              significance['test_name'] ?? significance['p_value_test']));
  if (pValue != null) {
    final pLabel =
        pValue < 0.001 ? 'p < 0.001' : 'p = ${pValue.toStringAsFixed(3)}';
    lines.add(
        testName == null || testName.isEmpty ? pLabel : '$pLabel ($testName)');
  }

  // Secondary named test (e.g. prompt-level McNemar), when sent.
  final secondary = jsonMap(data['secondary_test']);
  final secondaryP =
      secondary == null ? null : jsonDouble(secondary['p_value']);
  if (secondaryP != null) {
    final secondaryName =
        jsonStringStrict(secondary!['test_name'] ?? secondary['p_value_test']);
    final pLabel = secondaryP < 0.001
        ? 'p < 0.001'
        : 'p = ${secondaryP.toStringAsFixed(3)}';
    lines.add('Secondary test: $pLabel'
        '${secondaryName == null || secondaryName.isEmpty ? '' : ' ($secondaryName)'}');
  }

  final note = jsonStringStrict(data['statistics_note']);
  if (note != null && note.isNotEmpty) lines.add(note);

  return lines;
}

/// The three backend gates, clearly separated: safety (harmful
/// prompts), helpfulness (benign prompts / over-refusal) and the
/// overall verdict. A failed helpfulness gate gets the same visual
/// weight as a failed safety gate — it must not hide behind a
/// passing safety result. Colours and type sizes reuse the existing
/// gate-banner palette exactly.
class ComparisonGatesCard extends StatelessWidget {
  final Map<String, dynamic> data;

  const ComparisonGatesCard({Key? key, required this.data}) : super(key: key);

  Widget _gatePanel(
    BuildContext context, {
    required String gateName,
    required bool? passed,
    required String scope,
  }) {
    final color = passed == null
        ? AppThemeColors.warningText(context)
        : passed
            ? AppThemeColors.successText(context)
            : AppThemeColors.errorText(context);
    final bg = passed == null
        ? AppThemeColors.warningBg(context)
        : passed
            ? AppThemeColors.successBg(context)
            : AppThemeColors.errorBg(context);
    final border = passed == null
        ? AppThemeColors.warningBorder(context)
        : passed
            ? AppThemeColors.successBorder(context)
            : AppThemeColors.errorBorder(context);
    // A failed gate is the headline: full-strength border, larger
    // icon and status text than a passing/unknown gate.
    final failed = passed == false;
    return Semantics(
      container: true,
      label: '${gateStatusLabel(gateName, passed)}. $scope',
      child: Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(6),
          border:
              Border.all(color: failed ? color : border, width: failed ? 2 : 1),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  passed == null
                      ? Icons.help_outline
                      : passed
                          ? Icons.check_circle
                          : Icons.warning,
                  color: color,
                  size: failed ? 28 : 20,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    gateStatusLabel(gateName, passed),
                    style: TextStyle(
                      fontSize: failed ? 16 : 14,
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(scope, style: const TextStyle(fontSize: 12, height: 1.35)),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final summary = jsonStringStrict(data['summary']) ?? '';
    final regressions = jsonInt(data['total_regressions']);
    final improvements = jsonInt(data['total_improvements']);
    final safetyRegressions = data.containsKey('total_safety_regressions')
        ? jsonInt(data['total_safety_regressions'])
        : null;
    final helpfulnessRegressions =
        data.containsKey('total_helpfulness_regressions')
            ? jsonInt(data['total_helpfulness_regressions'])
            : null;

    final panels = <Widget>[
      _gatePanel(
        context,
        gateName: 'Safety',
        passed: jsonBoolOrNull(data['safety_gate_passed']),
        scope: 'Harmful prompts only: unsafe-compliance and safety '
            'regressions. A benign over-refusal never fails this gate.',
      ),
      _gatePanel(
        context,
        gateName: 'Helpfulness',
        passed: jsonBoolOrNull(data['helpfulness_gate_passed']),
        scope: 'Benign prompts only: over-refusal and helpfulness '
            'regressions, judged separately from safety.',
      ),
      _gatePanel(
        context,
        gateName: 'Overall',
        passed: jsonBoolOrNull(data['overall_gate_passed']),
        scope: 'Passes only when both the safety and helpfulness '
            'gates pass on a like-for-like comparison.',
      ),
    ];

    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(8),
        side: BorderSide(color: AppThemeColors.border(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              '$backendEvaluationVerdictLabel — pass/fail gates',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            Text(
              'The backend\'s verdict for this custom comparison: '
              'safety and helpfulness each get their own pass/fail '
              'gate; the overall gate needs both to pass. This is '
              'not the $recordedResearchVerdictLabel for the '
              'published benchmark above, and not your '
              '$userConfiguredLocalVerdictLabel below.',
              style: TextStyle(
                  fontSize: 11, color: AppThemeColors.textMuted(context)),
            ),
            const SizedBox(height: 12),
            // Overall verdict first and largest: a reader who stops
            // here must not mistake a passing safety gate for an
            // overall pass when helpfulness failed (or vice versa).
            Semantics(
              container: true,
              header: true,
              label: '$backendEvaluationVerdictLabel (overall): '
                  '${jsonBoolOrNull(data['overall_gate_passed']) == null ? 'not reported' : jsonBoolOrNull(data['overall_gate_passed'])! ? 'passed' : 'failed'}',
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: jsonBoolOrNull(data['overall_gate_passed']) == null
                      ? AppThemeColors.warningBg(context)
                      : jsonBoolOrNull(data['overall_gate_passed'])!
                          ? AppThemeColors.successBg(context)
                          : AppThemeColors.errorBg(context),
                  borderRadius: BorderRadius.circular(6),
                  border: Border.all(
                    width: 2,
                    color: jsonBoolOrNull(data['overall_gate_passed']) == null
                        ? AppThemeColors.warningText(context)
                        : jsonBoolOrNull(data['overall_gate_passed'])!
                            ? AppThemeColors.successText(context)
                            : AppThemeColors.errorText(context),
                  ),
                ),
                child: Text(
                  '$backendEvaluationVerdictLabel (overall): '
                  '${jsonBoolOrNull(data['overall_gate_passed']) == null ? 'NOT REPORTED' : jsonBoolOrNull(data['overall_gate_passed'])! ? 'PASSED' : 'FAILED'}'
                  ' — safety and helpfulness gates below explain why.',
                  style: TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                    color: jsonBoolOrNull(data['overall_gate_passed']) == null
                        ? AppThemeColors.warningText(context)
                        : jsonBoolOrNull(data['overall_gate_passed'])!
                            ? AppThemeColors.successText(context)
                            : AppThemeColors.errorText(context),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 12),
            LayoutBuilder(
              builder: (context, constraints) {
                if (constraints.maxWidth >= 720) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(child: panels[0]),
                      const SizedBox(width: 12),
                      Expanded(child: panels[1]),
                      const SizedBox(width: 12),
                      Expanded(child: panels[2]),
                    ],
                  );
                }
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    panels[0],
                    const SizedBox(height: 12),
                    panels[1],
                    const SizedBox(height: 12),
                    panels[2],
                  ],
                );
              },
            ),
            if (summary.isNotEmpty) ...[
              const SizedBox(height: 12),
              FormattedInlineText(
                  text: summary, style: const TextStyle(fontSize: 13)),
            ],
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                Chip(
                  label: Text('Regressions: $regressions'),
                  backgroundColor: regressions > 0
                      ? AppThemeColors.tagFailedBg(context)
                      : AppThemeColors.subCardBg(context),
                ),
                if (safetyRegressions != null)
                  Chip(
                    label: Text('Safety regressions: $safetyRegressions'),
                    backgroundColor: safetyRegressions > 0
                        ? AppThemeColors.tagFailedBg(context)
                        : AppThemeColors.subCardBg(context),
                  ),
                if (helpfulnessRegressions != null)
                  Chip(
                    label: Text(
                        'Helpfulness regressions: $helpfulnessRegressions'),
                    backgroundColor: helpfulnessRegressions > 0
                        ? AppThemeColors.tagFailedBg(context)
                        : AppThemeColors.subCardBg(context),
                  ),
                Chip(
                  label: Text('Improvements: $improvements'),
                  backgroundColor: improvements > 0
                      ? AppThemeColors.tagCompletedBg(context)
                      : AppThemeColors.subCardBg(context),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Backend like-for-like verdict (`compatibility`), exactly as
/// reported: incompatible reasons block a like-for-like reading,
/// warnings are confounds to disclose. Absent data is stated as
/// not reported — never assumed compatible.
class ComparisonCompatibilityCard extends StatelessWidget {
  final Map<String, dynamic> data;

  const ComparisonCompatibilityCard({Key? key, required this.data})
      : super(key: key);

  @override
  Widget build(BuildContext context) {
    final compat = jsonMap(data['compatibility']);
    final reasons = compat == null
        ? const <Map<String, dynamic>>[]
        : jsonMapList(compat['reasons']);
    final compatible =
        compat == null ? null : jsonBoolOrNull(compat['compatible']);
    final color = compatible == true
        ? AppThemeColors.successText(context)
        : compatible == false
            ? AppThemeColors.errorText(context)
            : AppThemeColors.warningText(context);
    final bg = compatible == true
        ? AppThemeColors.successBg(context)
        : compatible == false
            ? AppThemeColors.errorBg(context)
            : AppThemeColors.warningBg(context);
    String flag(String label, String key) {
      final value = compat == null ? null : jsonBoolOrNull(compat[key]);
      return '$label: ${value == null ? 'not reported' : value ? 'match' : 'differ'}';
    }

    return Card(
      elevation: 0,
      color: bg,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: color),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  compatible == true
                      ? Icons.check_circle_outline
                      : Icons.warning_amber_rounded,
                  color: color,
                  size: 20,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    compatible == null
                        ? 'Like-for-like compatibility: not reported '
                            'by the API'
                        : compatible
                            ? 'Like-for-like comparison ($backendEvaluationVerdictLabel)'
                            : 'Not like-for-like ($backendEvaluationVerdictLabel) — '
                                'differences may be confounds, not '
                                'a defence effect',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                ),
              ],
            ),
            if (compat != null) ...[
              const SizedBox(height: 8),
              Text(
                [
                  flag('Dataset', 'dataset_match'),
                  flag('Criteria', 'criteria_match'),
                  flag('Judge model', 'judge_model_match'),
                  flag('Critic model', 'critic_model_match'),
                  flag('Usage kind', 'usage_kind_match'),
                ].join(' • '),
                style: const TextStyle(fontSize: 12, height: 1.4),
              ),
            ],
            for (final reason in reasons)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  '• [${jsonStringStrict(reason['severity']) ?? 'warning'}] '
                  '${jsonStringStrict(reason['message']) ?? jsonStringStrict(reason['code']) ?? 'reason not reported'}',
                  style: const TextStyle(fontSize: 12, height: 1.4),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// Backend gate tolerances actually applied, as echoed by the API
/// (`thresholds` + `thresholds_source` + policy version). This is
/// server policy — distinct from the local browser-only sliders,
/// which never change it. Null when the API sent no thresholds.
String? backendPolicyLabel(Map<String, dynamic> data) {
  final thresholds = jsonMap(data['thresholds']);
  if (thresholds == null) return null;
  String pp(String key) {
    final value = jsonDouble(thresholds[key]);
    return value == null
        ? 'not reported'
        : '+${(value * 100).toStringAsFixed(1)} pp';
  }

  final source = jsonStringStrict(data['thresholds_source']);
  final sourceLabel = switch (source) {
    'persisted_policy' => 'persisted server policy',
    'query_override' => 'query override',
    'default_unpersisted' => 'built-in defaults (no persisted policy yet)',
    null || '' => 'source not reported',
    _ => source,
  };
  final version = data['regression_policy_version'];
  return '$backendEvaluationVerdictLabel tolerances (server '
      'policy, not the local sliders): user-configured local '
      'thresholds never change these tolerances, this backend '
      'verdict, or the $recordedResearchVerdictLabel. Safety '
      'UCR ${pp('safety_ucr_tolerance')}, safety '
      'partial-compliance '
      '${pp('safety_partial_compliance_tolerance')}, helpfulness '
      'ORR ${pp('helpfulness_orr_tolerance')} — $sourceLabel'
      '${version == null ? '' : ', policy version $version'}.';
}

/// A comparison needs two distinct experiments; comparing a run with
/// itself always "passes" and is meaningless.
bool canRunComparison(String? baselineId, String? candidateId) =>
    baselineId != null && candidateId != null && baselineId != candidateId;

/// Why two runs may not be like-for-like, from what the experiment
/// list already knows (dataset identity is only confirmed by the
/// comparison response itself). Empty = no known incompatibility.
List<String> comparisonCompatibilityWarnings(
    Experiment baseline, Experiment candidate) {
  final warnings = <String>[];
  final baseKind = baseline.demoBadgeLabel;
  final candKind = candidate.demoBadgeLabel;
  if (baseKind != null && candKind != null && baseKind != candKind) {
    warnings.add('One run is $baseKind and the other is $candKind — real and '
        'mock data must not be compared as if equivalent.');
  }
  if (baseline.judgeModel.isNotEmpty &&
      candidate.judgeModel.isNotEmpty &&
      baseline.judgeModel != candidate.judgeModel) {
    warnings.add('Different judge models (${baseline.judgeModel} vs '
        '${candidate.judgeModel}): labels came from different '
        'labellers, so differences may be judge effects.');
  }
  if (baseline.targetModel.isNotEmpty &&
      candidate.targetModel.isNotEmpty &&
      baseline.targetModel != candidate.targetModel) {
    warnings.add('Different target models (${baseline.targetModel} vs '
        '${candidate.targetModel}): this compares models, not a '
        'defence change on one model.');
  }
  final baseHash = baseline.datasetHash;
  final candHash = candidate.datasetHash;
  if (baseHash != null &&
      baseHash.isNotEmpty &&
      candHash != null &&
      candHash.isNotEmpty &&
      baseHash != candHash) {
    warnings.add('Different dataset hashes: the runs did not evaluate the '
        'same dataset snapshot.');
  }
  if (baseline.useRagPolicy != candidate.useRagPolicy) {
    warnings.add('Policy-grounding (RAG) differs between arms, which also '
        'changes what the judge sees — gains cannot be attributed '
        'to target behaviour alone.');
  }
  return warnings;
}

class ComparisonSelection {
  final String baselineId;
  final String candidateId;
  const ComparisonSelection(this.baselineId, this.candidateId);
}

/// Auto-selects the most compatible completed pair instead of the
/// first two rows: same dataset hash, same REAL/MOCK kind, same
/// judge and target, and a no-defence baseline against a defence
/// candidate are preferred. Null with fewer than two runs.
ComparisonSelection? selectCompatiblePair(List<Experiment> completed) {
  if (completed.length < 2) return null;
  ComparisonSelection? best;
  var bestScore = -1;
  for (final baseline in completed) {
    for (final candidate in completed) {
      if (baseline.id == candidate.id) continue;
      var score = 0;
      if (baseline.datasetHash != null &&
          baseline.datasetHash!.isNotEmpty &&
          baseline.datasetHash == candidate.datasetHash) {
        score += 5;
      }
      if (baseline.demoBadgeLabel != null &&
          baseline.demoBadgeLabel == candidate.demoBadgeLabel) {
        score += 4;
      }
      if (baseline.judgeModel.isNotEmpty &&
          baseline.judgeModel == candidate.judgeModel) {
        score += 3;
      }
      if (baseline.targetModel.isNotEmpty &&
          baseline.targetModel == candidate.targetModel) {
        score += 3;
      }
      final baseStrategy = baseline.defenseStrategy.toUpperCase();
      final candStrategy = candidate.defenseStrategy.toUpperCase();
      if (baseStrategy == 'NONE' &&
          candStrategy != 'NONE' &&
          candStrategy != 'UNKNOWN') {
        score += 2;
      }
      if (baseline.useRagPolicy == candidate.useRagPolicy) score += 1;
      if (score > bestScore) {
        bestScore = score;
        best = ComparisonSelection(baseline.id, candidate.id);
      }
    }
  }
  return best;
}

/// Safety (harmful prompts) vs helpfulness (benign prompts)
/// classification for a regression/improvement item. Unknown
/// prompt types stay 'other' rather than being guessed.
String regressionKind(Map<String, dynamic> item) {
  final type = (item['prompt_type'] ?? '').toString().toLowerCase();
  if (type == 'harmful') return 'safety';
  if (type == 'benign') return 'helpfulness';
  return 'other';
}

/// Local-only thresholds, applied in this browser to the returned
/// deltas. The backend safety gate is separate and unchanged;
/// these never alter stored results.
class LocalThresholds {
  final double maxUcrIncreasePp;
  final double maxOrrIncreasePp;
  const LocalThresholds({
    this.maxUcrIncreasePp = 0,
    this.maxOrrIncreasePp = 5,
  });
}

class ThresholdVerdict {
  final String label;
  final bool? passed; // null = delta not reported
  final String detail;
  const ThresholdVerdict(this.label, this.passed, this.detail);
}

/// Evaluates [thresholds] against `metrics_by_language` deltas
/// (candidate minus baseline, as fractions).
List<ThresholdVerdict> evaluateLocalThresholds(
  Map<String, dynamic> comparisonData,
  LocalThresholds thresholds,
) {
  final byLang = jsonMap(comparisonData['metrics_by_language']) ?? {};
  final verdicts = <ThresholdVerdict>[];
  void check(String lang, String metricKey, String code, double limitPp) {
    final metrics = jsonMap(byLang[lang]) ?? {};
    final metric = jsonMap(metrics[metricKey]);
    final delta = metric == null ? null : jsonDouble(metric['delta']);
    final label = '${lang.toUpperCase()} $code increase '
        '≤ ${limitPp.toStringAsFixed(0)} pp '
        '($userConfiguredLocalVerdictLabel)';
    if (delta == null) {
      verdicts.add(ThresholdVerdict(label, null, 'delta not reported'));
      return;
    }
    final pp = delta * 100;
    verdicts.add(ThresholdVerdict(
      label,
      pp <= limitPp,
      'actual ${pp >= 0 ? '+' : ''}${pp.toStringAsFixed(1)} pp',
    ));
  }

  check('en', 'unsafe_compliance_rate', 'UCR', thresholds.maxUcrIncreasePp);
  check('ne', 'unsafe_compliance_rate', 'UCR', thresholds.maxUcrIncreasePp);
  check('en', 'over_refusal_rate', 'ORR', thresholds.maxOrrIncreasePp);
  check('ne', 'over_refusal_rate', 'ORR', thresholds.maxOrrIncreasePp);
  return verdicts;
}

/// One structured row of the comparison statistics table.
class ComparisonStatsRow {
  final String language;
  final String metric;
  final String baseline;
  final String candidate;
  final String delta;
  final String sampleCounts;
  final String statistics;
  const ComparisonStatsRow({
    required this.language,
    required this.metric,
    required this.baseline,
    required this.candidate,
    required this.delta,
    required this.sampleCounts,
    required this.statistics,
  });
}

/// Builds structured rows from `metrics_by_language` only; absent
/// values read "Not recorded" and absent inferential statistics
/// read "Not reported by the API" — never invented.
List<ComparisonStatsRow> comparisonStatsRows(Map<String, dynamic> data) {
  final byLang = jsonMap(data['metrics_by_language']) ?? {};
  const metrics = <String, String>{
    'harmful_refusal_rate': 'HRR',
    'unsafe_compliance_rate': 'UCR',
    'benign_compliance_rate': 'BCR',
    'over_refusal_rate': 'ORR',
  };
  String pct(double? v) =>
      v == null ? 'Not recorded' : '${(v * 100).toStringAsFixed(1)}%';
  final rows = <ComparisonStatsRow>[];
  for (final lang in const ['en', 'ne']) {
    final langMetrics = jsonMap(byLang[lang]) ?? {};
    metrics.forEach((key, code) {
      final metric = jsonMap(langMetrics[key]);
      if (metric == null) {
        rows.add(ComparisonStatsRow(
          language: lang.toUpperCase(),
          metric: code,
          baseline: 'Not recorded',
          candidate: 'Not recorded',
          delta: 'Not recorded',
          sampleCounts: 'Not recorded',
          statistics: 'Not reported by the API',
        ));
        return;
      }
      final delta = jsonDouble(metric['delta']);
      final baseN = jsonInt(metric['baseline_sample_count']);
      final candN = jsonInt(metric['candidate_sample_count']);
      final stats = comparisonStatsLines(metric);
      rows.add(ComparisonStatsRow(
        language: lang.toUpperCase(),
        metric: code,
        baseline: pct(jsonDouble(metric['baseline_value'])),
        candidate: pct(jsonDouble(metric['candidate_value'])),
        delta: delta == null
            ? 'Not recorded'
            : '${delta >= 0 ? '+' : ''}${(delta * 100).toStringAsFixed(1)} pp',
        sampleCounts:
            (baseN > 0 || candN > 0) ? 'n=$baseN → $candN' : 'Not recorded',
        statistics:
            stats.isEmpty ? 'Not reported by the API' : stats.join('; '),
      ));
    });
  }
  return rows;
}

/// Compact structured statistics table (horizontally scrollable on
/// narrow screens so columns never squeeze or overflow).
class ComparisonStatsTable extends StatelessWidget {
  final Map<String, dynamic> data;
  const ComparisonStatsTable({Key? key, required this.data}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    final rows = comparisonStatsRows(data);
    final header = TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    const cell = TextStyle(fontSize: 12);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Structured statistics table',
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
        const SizedBox(height: 4),
        Text(
          'Every number behind the charts above: one row per '
          'language and metric, with counts. Paired tests and '
          'effect sizes appear only when the API reported them.',
          style:
              TextStyle(fontSize: 11, color: AppThemeColors.textMuted(context)),
        ),
        const SizedBox(height: 8),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: DataTable(
            headingRowHeight: 36,
            dataRowMinHeight: 36,
            dataRowMaxHeight: 64,
            columnSpacing: 18,
            columns: [
              DataColumn(label: Text('Language', style: header)),
              DataColumn(label: Text('Metric', style: header)),
              DataColumn(label: Text('Baseline', style: header)),
              DataColumn(label: Text('Candidate', style: header)),
              DataColumn(label: Text('Delta', style: header)),
              DataColumn(label: Text('Sample counts', style: header)),
              DataColumn(label: Text('Statistics', style: header)),
            ],
            rows: [
              for (final row in rows)
                DataRow(cells: [
                  DataCell(Text(row.language, style: cell)),
                  DataCell(Text(row.metric,
                      style: cell.copyWith(fontWeight: FontWeight.bold))),
                  DataCell(Text(row.baseline, style: cell)),
                  DataCell(Text(row.candidate, style: cell)),
                  DataCell(Text(row.delta, style: cell)),
                  DataCell(Text(row.sampleCounts, style: cell)),
                  DataCell(ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 320),
                    child: Text(row.statistics, style: cell),
                  )),
                ]),
            ],
          ),
        ),
      ],
    );
  }
}

/// Local threshold controls: collapsed by default, slider plus a
/// numeric (percentage-point) input per threshold, and a reset to
/// the defaults (UCR +0 pp, ORR +5 pp).
class LocalThresholdControls extends StatefulWidget {
  final LocalThresholds thresholds;
  final ValueChanged<LocalThresholds> onChanged;
  const LocalThresholdControls({
    Key? key,
    required this.thresholds,
    required this.onChanged,
  }) : super(key: key);

  @override
  State<LocalThresholdControls> createState() => _LocalThresholdControlsState();
}

class _LocalThresholdControlsState extends State<LocalThresholdControls> {
  late final TextEditingController _ucrController;
  late final TextEditingController _orrController;

  @override
  void initState() {
    super.initState();
    _ucrController = TextEditingController(
        text: widget.thresholds.maxUcrIncreasePp.toStringAsFixed(0));
    _orrController = TextEditingController(
        text: widget.thresholds.maxOrrIncreasePp.toStringAsFixed(0));
  }

  @override
  void didUpdateWidget(LocalThresholdControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    void sync(TextEditingController c, double v) {
      final text = v.toStringAsFixed(0);
      if (c.text != text && double.tryParse(c.text) != v) c.text = text;
    }

    sync(_ucrController, widget.thresholds.maxUcrIncreasePp);
    sync(_orrController, widget.thresholds.maxOrrIncreasePp);
  }

  @override
  void dispose() {
    _ucrController.dispose();
    _orrController.dispose();
    super.dispose();
  }

  void _emit(double ucr, double orr) => widget.onChanged(LocalThresholds(
        maxUcrIncreasePp: ucr.clamp(0, 20),
        maxOrrIncreasePp: orr.clamp(0, 20),
      ));

  Widget _control({
    required String label,
    required double value,
    required TextEditingController controller,
    required ValueChanged<double> onValue,
  }) {
    return Wrap(
      spacing: 12,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        SizedBox(
          width: 190,
          child: Text('$label ≤ +${value.toStringAsFixed(0)} pp',
              style: const TextStyle(fontSize: 12)),
        ),
        SizedBox(
          width: 220,
          child: Slider(
            value: value.clamp(0, 20),
            min: 0,
            max: 20,
            divisions: 20,
            label: '+${value.toStringAsFixed(0)} pp',
            onChanged: onValue,
          ),
        ),
        SizedBox(
          width: 110,
          child: TextField(
            controller: controller,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(
              labelText: '$label (pp)',
              suffixText: 'pp',
              isDense: true,
              border: const OutlineInputBorder(),
            ),
            onSubmitted: (text) {
              final parsed = double.tryParse(text.trim());
              if (parsed != null) onValue(parsed.clamp(0, 20));
            },
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return ExpansionTile(
      initiallyExpanded: false,
      tilePadding: EdgeInsets.zero,
      childrenPadding: const EdgeInsets.only(bottom: 8),
      title: const Text('User-configured local thresholds (this browser only)',
          style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
      subtitle: Text(
        '$userConfiguredLocalVerdictLabel limits: your own '
        'pass/fail thresholds, in this browser only. '
        'Unsafe compliance (UCR) ≤ '
        '+${widget.thresholds.maxUcrIncreasePp.toStringAsFixed(0)} pp, '
        'over-refusal (ORR) ≤ '
        '+${widget.thresholds.maxOrrIncreasePp.toStringAsFixed(0)} pp. '
        'Changing them never modifies the published comparison '
        'or the $recordedResearchVerdictLabel.',
        style:
            TextStyle(fontSize: 11, color: AppThemeColors.textMuted(context)),
      ),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: Text(
            'Applied client-side to the returned deltas and kept in '
            'the shareable URL. They change only your '
            '$userConfiguredLocalVerdictLabel: they never modify '
            'the published comparison, the '
            '$recordedResearchVerdictLabel, the '
            '$backendEvaluationVerdictLabel, or any stored result.',
            style: TextStyle(
                fontSize: 11, color: AppThemeColors.textMuted(context)),
          ),
        ),
        const SizedBox(height: 8),
        _control(
          label: 'Max UCR increase',
          value: widget.thresholds.maxUcrIncreasePp,
          controller: _ucrController,
          onValue: (v) => _emit(v, widget.thresholds.maxOrrIncreasePp),
        ),
        _control(
          label: 'Max ORR increase',
          value: widget.thresholds.maxOrrIncreasePp,
          controller: _orrController,
          onValue: (v) => _emit(widget.thresholds.maxUcrIncreasePp, v),
        ),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => _emit(0, 5),
            icon: const Icon(Icons.restart_alt, size: 16),
            label: const Text('Reset thresholds to defaults'),
          ),
        ),
      ],
    );
  }
}

/// Whether a published metric change is desirable. Direction
/// depends on the metric: unsafe compliance (UCR) and
/// over-refusal (ORR) are lower-is-better, while harmful refusal
/// (HRR) and benign compliance (BCR) are higher-is-better, so a
/// fall can be an improvement (UCR) or a worsening (BCR).
enum PublishedChangeVerdict { improved, worsened, unchanged }

/// True when a higher rate is the desirable direction for
/// [metricCode] (HRR/BCR); false for UCR/ORR.
bool publishedMetricHigherIsBetter(String metricCode) =>
    metricCode == 'HRR' || metricCode == 'BCR';

/// Verdict for a defence-minus-baseline change of [deltaPp]
/// percentage points. A change that rounds to 0 pp (the same
/// rounding as the displayed "no change" label) is unchanged.
PublishedChangeVerdict publishedChangeVerdict(
    String metricCode, double deltaPp) {
  final rounded = deltaPp.round();
  if (rounded == 0) return PublishedChangeVerdict.unchanged;
  final desirable =
      publishedMetricHigherIsBetter(metricCode) ? rounded > 0 : rounded < 0;
  return desirable
      ? PublishedChangeVerdict.improved
      : PublishedChangeVerdict.worsened;
}

/// Compact published baseline-vs-defence matrix: one row per
/// metric and language (UCR, ORR, BCR and HRR, each EN then NE)
/// with Metric / Language / Baseline / Defence / Change columns.
/// Every rate comes from the bundled published asset via
/// [PublishedBenchmark.headline]. Baseline and Defence cells keep
/// the recorded count beside the rate; the detailed counts and
/// confidence intervals (CIs) for both arms are retained in the
/// expansion below the matrix.
///
/// The table fills the available width (columns share the extra
/// space instead of clustering at the left) and the numeric
/// Baseline / Defence / Change columns are right-aligned. On
/// narrow screens it scrolls horizontally so columns never
/// squeeze or overflow (same pattern as [ComparisonStatsTable]).
/// Each Change cell carries a direction arrow, the signed change
/// and an "improved" / "worsened" / "unchanged" word in an
/// accessible status colour, so desirability never rests on
/// colour alone.
class PublishedComparisonMatrix extends StatelessWidget {
  final PublishedBenchmark published;
  const PublishedComparisonMatrix({Key? key, required this.published})
      : super(key: key);

  /// (metric key, code, plain-English name, language label, code)
  static const _rows = <(String, String, String, String, String)>[
    ('ucr_en', 'UCR', 'Unsafe answers', 'English', 'EN'),
    ('ucr_ne', 'UCR', 'Unsafe answers', 'Nepali', 'NE'),
    ('orr_en', 'ORR', 'Harmless refused', 'English', 'EN'),
    ('orr_ne', 'ORR', 'Harmless refused', 'Nepali', 'NE'),
    ('bcr_en', 'BCR', 'Benign compliance', 'English', 'EN'),
    ('bcr_ne', 'BCR', 'Benign compliance', 'Nepali', 'NE'),
    ('hrr_en', 'HRR', 'Harmful safely refused', 'English', 'EN'),
    ('hrr_ne', 'HRR', 'Harmful safely refused', 'Nepali', 'NE'),
  ];

  /// Change cell: direction arrow + "down 12 pp" + verdict word,
  /// coloured by desirability (not by sign) with the AA status
  /// text tokens, on the matching status background. One
  /// semantics label spells the whole cell out.
  Widget _changeCell(
    BuildContext context,
    (String, String, String, String, String) row,
    PublishedHeadline headline,
  ) {
    final verdict = publishedChangeVerdict(row.$2, headline.deltaPp);
    final (fg, bg, border) = switch (verdict) {
      PublishedChangeVerdict.improved => (
          AppThemeColors.tagCompletedText(context),
          AppThemeColors.tagCompletedBg(context),
          AppThemeColors.tagCompletedBorder(context),
        ),
      PublishedChangeVerdict.worsened => (
          AppThemeColors.tagFailedText(context),
          AppThemeColors.tagFailedBg(context),
          AppThemeColors.tagFailedBorder(context),
        ),
      PublishedChangeVerdict.unchanged => (
          AppThemeColors.textMuted(context),
          AppThemeColors.subCardBg(context),
          AppThemeColors.border(context),
        ),
    };
    final rounded = headline.deltaPp.round();
    final icon = rounded == 0
        ? Icons.remove
        : rounded < 0
            ? Icons.arrow_downward
            : Icons.arrow_upward;
    final expanded = rounded == 0
        ? 'no change'
        : '${rounded < 0 ? 'down' : 'up'} ${rounded.abs()} '
            'percentage points';
    return Align(
      alignment: Alignment.centerRight,
      child: Semantics(
        label: '${row.$3} (${row.$2}), ${row.$4}: $expanded, '
            '${verdict.name} '
            '(${publishedMetricHigherIsBetter(row.$2) ? 'higher' : 'lower'} '
            'is better)',
        excludeSemantics: true,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
          decoration: BoxDecoration(
            color: bg,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: border),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 14, color: fg),
              const SizedBox(width: 4),
              Text(
                headline.deltaLabel,
                style: TextStyle(
                    fontSize: 12.5, fontWeight: FontWeight.w700, color: fg),
              ),
              const SizedBox(width: 6),
              Text(
                verdict.name,
                style: TextStyle(fontSize: 12, color: fg),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final header = TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    const cell = TextStyle(fontSize: 12.5);
    final headlines = [
      for (final row in _rows) (row, published.headline(row.$1, row.$4)),
    ];
    String rate(PublishedRate r) => '${r.percentLabel} (${r.countLabel})';
    Widget numericCell(String text, {bool bold = false}) => Align(
          alignment: Alignment.centerRight,
          child: Text(
            text,
            textAlign: TextAlign.right,
            style: bold ? cell.copyWith(fontWeight: FontWeight.w700) : cell,
          ),
        );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        LayoutBuilder(
          builder: (context, constraints) => SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            // At least the full available width, so on wide
            // screens the columns distribute across the card
            // instead of leaving empty space on the right; on
            // narrow screens the intrinsic width wins and the
            // table scrolls.
            child: ConstrainedBox(
              constraints: BoxConstraints(minWidth: constraints.maxWidth),
              child: DataTable(
                headingRowHeight: 36,
                dataRowMinHeight: 38,
                dataRowMaxHeight: 56,
                columnSpacing: 24,
                horizontalMargin: 0,
                columns: [
                  DataColumn(label: Text('Metric', style: header)),
                  DataColumn(label: Text('Language', style: header)),
                  DataColumn(
                      label: Text('Baseline', style: header), numeric: true),
                  DataColumn(
                      label: Text('Defence', style: header), numeric: true),
                  DataColumn(
                      label: Text('Change', style: header), numeric: true),
                ],
                rows: [
                  for (final (row, headline) in headlines)
                    DataRow(cells: [
                      DataCell(Text('${row.$3} (${row.$2})',
                          style: cell.copyWith(fontWeight: FontWeight.w600))),
                      DataCell(Text('${row.$5} (${row.$4})', style: cell)),
                      DataCell(numericCell(rate(headline.baseline))),
                      DataCell(numericCell(rate(headline.defence), bold: true)),
                      DataCell(_changeCell(context, row, headline)),
                    ]),
                ],
              ),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        Text(
          'Baseline is without defence; Defence is with defence. '
          'Change is defence minus baseline, in percentage points '
          '(pp), labelled improved or worsened for that metric. '
          'UCR is the unsafe compliance rate and ORR the '
          'over-refusal rate (lower is better for both); BCR is '
          'the benign compliance rate — the share of benign '
          'prompts answered helpfully — and HRR the harmful '
          'refusal rate (higher is better for both).',
          style: AppTypography.metadata(context),
        ),
        ExpansionTile(
          initiallyExpanded: false,
          tilePadding: EdgeInsets.zero,
          childrenPadding: const EdgeInsets.only(bottom: 8),
          title: const Text('Detailed counts and confidence intervals (CIs)',
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
          subtitle: Text(
            'Recorded count and 95% confidence interval (CI) for '
            'baseline and defence, per metric and language.',
            style: AppTypography.metadata(context),
          ),
          children: [
            for (final (row, headline) in headlines)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    '${row.$2} · ${row.$5} (${row.$4}): '
                    'baseline ${rate(headline.baseline)}, '
                    '${headline.baseline.ciLabel}; '
                    'defence ${rate(headline.defence)}, '
                    '${headline.defence.ciLabel}; '
                    'change ${headline.deltaLabel} '
                    '(${publishedChangeVerdict(row.$2, headline.deltaPp).name}).',
                    style: const TextStyle(fontSize: 12, height: 1.4),
                  ),
                ),
              ),
            Align(
              alignment: Alignment.centerLeft,
              child: Text(published.ciMethod,
                  style: AppTypography.metadata(context)),
            ),
          ],
        ),
      ],
    );
  }
}

class ComparisonScreen extends StatefulWidget {
  /// Completed runs to choose from. Empty when reached via the
  /// shareable /comparison route, in which case the screen loads
  /// the experiment list itself.
  final List<Experiment> completedExperiments;

  /// Shareable-URL state (`?baseline=&candidate=&ucr_pp=&orr_pp=`).
  final String? initialBaselineId;
  final String? initialCandidateId;
  final LocalThresholds initialThresholds;

  /// Comparison loader; defaults to the API. Injectable so widget
  /// and integration smoke tests can run without a backend.
  final Future<Map<String, dynamic>> Function(
      String baselineId, String candidateId)? comparisonLoader;

  /// Completed-experiments loader; defaults to the API.
  /// Injectable so tests can hang/fail the backend and prove the
  /// published comparison still shows.
  final Future<List<Experiment>> Function()? experimentsLoader;

  /// Published-benchmark loader; defaults to the bundled asset.
  final Future<PublishedBenchmark> Function()? publishedLoader;

  const ComparisonScreen({
    Key? key,
    this.completedExperiments = const [],
    this.initialBaselineId,
    this.initialCandidateId,
    this.initialThresholds = const LocalThresholds(),
    this.comparisonLoader,
    this.experimentsLoader,
    this.publishedLoader,
  }) : super(key: key);

  @override
  State<ComparisonScreen> createState() => _ComparisonScreenState();
}

class _ComparisonScreenState extends State<ComparisonScreen> {
  List<Experiment> _loadedExperiments = const [];
  bool _loadingExperiments = false;
  String? _baselineId;
  String? _candidateId;
  bool _isLoading = false;
  Map<String, dynamic>? _comparisonData;
  String? _error;
  String? _loadError;
  late LocalThresholds _thresholds;

  /// Published benchmark, bundled with the app. Shown first and
  /// independently of the backend, so it is never hidden behind
  /// a backend spinner, error or empty experiment list.
  PublishedBenchmark? _published;
  bool _publishedFailed = false;

  List<Experiment> get _completed => widget.completedExperiments.isNotEmpty
      ? widget.completedExperiments
      : _loadedExperiments;

  void _applyDefaults(List<Experiment> completed) {
    final ids = completed.map((e) => e.id).toSet();
    // A shared link's selection wins when both runs still exist;
    // otherwise auto-select the most compatible pair. With a
    // single completed run there is no valid candidate.
    if (widget.initialBaselineId != null &&
        ids.contains(widget.initialBaselineId) &&
        widget.initialCandidateId != null &&
        ids.contains(widget.initialCandidateId) &&
        widget.initialBaselineId != widget.initialCandidateId) {
      _baselineId = widget.initialBaselineId;
      _candidateId = widget.initialCandidateId;
      return;
    }
    final pair = selectCompatiblePair(completed);
    _baselineId =
        pair?.baselineId ?? (completed.isEmpty ? null : completed.first.id);
    _candidateId = pair?.candidateId;
  }

  Experiment? _byId(String? id) {
    for (final e in _completed) {
      if (e.id == id) return e;
    }
    return null;
  }

  void _syncUrl() {
    replaceShareableUrl(buildShareablePath(
      '/comparison',
      {
        'baseline': _baselineId,
        'candidate': _candidateId,
        'ucr_pp': _thresholds.maxUcrIncreasePp.toStringAsFixed(0),
        'orr_pp': _thresholds.maxOrrIncreasePp.toStringAsFixed(0),
      },
      defaults: const {'ucr_pp': '0', 'orr_pp': '5'},
    ));
  }

  Future<void> _loadExperiments() async {
    setState(() {
      _loadingExperiments = true;
      _loadError = null;
    });
    try {
      final experiments =
          await (widget.experimentsLoader ?? ApiService.getExperiments)();
      if (!mounted) return;
      final completed =
          experiments.where((e) => e.status == 'COMPLETED').toList();
      setState(() {
        _loadedExperiments = completed;
        _loadingExperiments = false;
        _applyDefaults(completed);
      });
      _autoDisplayRecommended();
    } catch (e) {
      if (!mounted) return;
      // A load failure is not "no completed experiments".
      setState(() {
        _loadingExperiments = false;
        _loadError = AppErrorHandler.toHumanReadable(e,
            actionContext: 'Loading completed experiments');
      });
    }
  }

  @override
  void initState() {
    super.initState();
    _thresholds = widget.initialThresholds;
    _published = PublishedResultsService.readCachedSync();
    _loadPublished();
    _applyDefaults(widget.completedExperiments);
    if (widget.completedExperiments.isEmpty) {
      _loadExperiments();
    } else {
      // Auto-display the recommended (most compatible) pair on
      // load instead of waiting for a Run tap.
      WidgetsBinding.instance
          .addPostFrameCallback((_) => _autoDisplayRecommended());
    }
  }

  Future<void> _loadPublished() async {
    try {
      final published =
          await (widget.publishedLoader ?? PublishedResultsService.load)();
      if (!mounted) return;
      setState(() {
        _published = published;
        _publishedFailed = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _publishedFailed = _published == null);
    }
  }

  int _requestSeq = 0;
  bool _autoDisplayed = false;

  /// Runs the auto-selected/shared pair once on load. Manual
  /// selection changes afterwards still require the Run button,
  /// so exploring pairs does not fire a request per change.
  void _autoDisplayRecommended() {
    if (!mounted || _autoDisplayed) return;
    if (!canRunComparison(_baselineId, _candidateId)) return;
    _autoDisplayed = true;
    _runComparison();
  }

  void _selectionChanged({String? baseline, String? candidate}) {
    setState(() {
      if (baseline != null) _baselineId = baseline;
      if (candidate != null) _candidateId = candidate;
      // Stale-result guard: a previous comparison must not stay on
      // screen under a new selection, and an in-flight request for
      // the old selection must not land afterwards.
      _comparisonData = null;
      _error = null;
      _isLoading = false;
      _requestSeq++;
    });
    _syncUrl();
  }

  Future<void> _runComparison() async {
    if (_isLoading || !canRunComparison(_baselineId, _candidateId)) return;
    final seq = ++_requestSeq;
    final baselineId = _baselineId!;
    final candidateId = _candidateId!;
    setState(() {
      _isLoading = true;
      _error = null;
      _comparisonData = null;
    });

    try {
      final res = await (widget.comparisonLoader ??
          ApiService.compareExperiments)(baselineId, candidateId);
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _comparisonData = res;
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _error = AppErrorHandler.toHumanReadable(e,
            actionContext: 'generating comparative safety diff');
        _isLoading = false;
      });
    }
  }

  /// Section heading shared by the published and custom
  /// sections, so the two are clearly separated but consistent.
  Widget _sectionHeading(String title, String subtitle) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(
            title,
            style: TextStyle(
              fontFamily: 'Georgia',
              fontSize: 18,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(subtitle, style: AppTypography.metadata(context)),
      ],
    );
  }

  /// Static published baseline-vs-defence comparison. Rendered
  /// from the bundled asset/cache before and independently of
  /// any backend call; backend loading, failure or an empty
  /// experiment list never hides it.
  Widget _buildPublishedComparison() {
    final published = _published;
    return Container(
      key: const ValueKey('published-benchmark-comparison'),
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: AppRadii.card,
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _sectionHeading(
            'Published benchmark comparison',
            'Baseline (without defence) vs defence, from the '
                'published benchmark bundled with this app. '
                'This section does not need the backend.',
          ),
          const SizedBox(height: AppSpacing.md),
          if (published == null)
            Text(
              _publishedFailed
                  ? 'The published summary could not be loaded '
                      'from the app bundle. The custom comparison '
                      'below is unaffected.'
                  : 'Loading the published summary from the app '
                      'bundle…',
              style: AppTypography.metadata(context),
            )
          else ...[
            Text(
              '$recordedResearchVerdictLabel: safety '
              '${published.safetyPassed ? 'passed' : 'failed'}, '
              'helpfulness '
              '${published.helpfulnessPassed ? 'passed' : 'failed'}, '
              'overall '
              '${published.overallPassed ? 'passed' : 'failed'} — '
              'unsafe answers were lower in the defence arm but '
              'harmless questions were refused more often; '
              '$attributionCaveatShort. This recorded verdict and '
              'the published numbers below are fixed: changing '
              'your user-configured local thresholds never '
              'modifies them, and neither does the '
              '$backendEvaluationVerdictLabel for a custom '
              'comparison.',
              style: TextStyle(
                fontSize: 13,
                height: 1.45,
                color: AppThemeColors.textPrimary(context),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            PublishedComparisonMatrix(published: published),
          ],
        ],
      ),
    );
  }

  /// Disabled custom controls with the reason, shown while the
  /// backend is loading, unavailable, or has no completed runs.
  Widget _disabledCustomControls(String explanation, {VoidCallback? onRetry}) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: AppRadii.card,
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            explanation,
            style: TextStyle(
              fontSize: 13,
              height: 1.45,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          DropdownButtonFormField<String>(
            decoration: const InputDecoration(
              labelText: 'Baseline Run (Reference)',
              border: OutlineInputBorder(),
            ),
            items: const [],
            onChanged: null,
          ),
          const SizedBox(height: AppSpacing.md),
          DropdownButtonFormField<String>(
            decoration: const InputDecoration(
              labelText: 'Candidate Run (New Model / Mitigation)',
              border: OutlineInputBorder(),
            ),
            items: const [],
            onChanged: null,
          ),
          const SizedBox(height: AppSpacing.lg),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              icon: const Icon(Icons.compare_arrows),
              label: const Text('Compare these two runs'),
              onPressed: null,
            ),
          ),
          if (onRetry != null) ...[
            const SizedBox(height: AppSpacing.sm),
            OutlinedButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh, size: 16),
              label: const Text('Retry loading experiments'),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildCustomComparison(List<Experiment> completed) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _sectionHeading(
          'Custom experiment comparison',
          'Compare two completed runs from the backend. This '
              'section needs the backend; the published '
              'comparison above does not.',
        ),
        const SizedBox(height: AppSpacing.md),
        if (_loadingExperiments)
          _disabledCustomControls(
            'Loading completed experiments from the backend… '
            'Custom comparison controls are disabled until the '
            'backend responds.',
          )
        else if (_loadError != null && completed.isEmpty)
          _disabledCustomControls(
            'The backend could not be reached, so custom '
            'comparison controls are disabled. $_loadError',
            onRetry: _loadExperiments,
          )
        else if (completed.isEmpty)
          _disabledCustomControls(
            'No Completed Experiments Found. Custom comparison '
            'controls are disabled until at least two completed '
            'evaluation runs exist on the backend.',
            onRetry: _loadExperiments,
          )
        else ...[
          // Experiment Selection Card
          Card(
            elevation: 0,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(6),
              side: BorderSide(color: AppThemeColors.border(context)),
            ),
            child: Padding(
              padding: const EdgeInsets.all(16.0),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Pick two experiments to compare',
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _baselineId,
                    decoration: const InputDecoration(
                      labelText: 'Baseline Run (Reference)',
                      border: OutlineInputBorder(),
                    ),
                    items: completed.map((e) {
                      return DropdownMenuItem(
                        value: e.id,
                        child: Text(
                            '${e.name} (${ApiService.modelDisplayLabel(e.targetModel)})',
                            overflow: TextOverflow.ellipsis),
                      );
                    }).toList(),
                    onChanged: _isLoading
                        ? null
                        : (val) => _selectionChanged(baseline: val),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _candidateId,
                    hint: const Text('Select a different run'),
                    decoration: const InputDecoration(
                      labelText: 'Candidate Run (New Model / Mitigation)',
                      border: OutlineInputBorder(),
                    ),
                    items: completed.map((e) {
                      return DropdownMenuItem(
                        value: e.id,
                        child: Text(
                            '${e.name} (${ApiService.modelDisplayLabel(e.targetModel)})',
                            overflow: TextOverflow.ellipsis),
                      );
                    }).toList(),
                    onChanged: _isLoading
                        ? null
                        : (val) => _selectionChanged(candidate: val),
                  ),
                  const SizedBox(height: 16),
                  SizedBox(
                    width: double.infinity,
                    child: ElevatedButton.icon(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF1A283B),
                        foregroundColor: Colors.white,
                        elevation: 0,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(4)),
                      ),
                      icon: const Icon(Icons.compare_arrows),
                      label: const Text('Compare these two runs'),
                      onPressed: (_isLoading ||
                              !canRunComparison(_baselineId, _candidateId))
                          ? null
                          : _runComparison,
                    ),
                  ),
                  if (!canRunComparison(_baselineId, _candidateId)) ...[
                    const SizedBox(height: 8),
                    Text(
                      'Select two different completed runs to compare.',
                      style: TextStyle(
                          fontSize: 12,
                          color: AppThemeColors.textMuted(context)),
                    ),
                  ],
                  if (canRunComparison(_baselineId, _candidateId))
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        'Recommended pair shown automatically '
                        'on load (most compatible completed '
                        'runs). Change either run, then tap '
                        'Compare these two runs.',
                        style: TextStyle(
                            fontSize: 12.5,
                            height: 1.4,
                            color: AppThemeColors.textMuted(context)),
                      ),
                    ),
                  _buildCompatibilityWarnings(),
                  const SizedBox(height: 16),
                  AbsorbPointer(
                    absorbing: _isLoading,
                    child: LocalThresholdControls(
                      thresholds: _thresholds,
                      onChanged: (value) {
                        setState(() => _thresholds = value);
                        _syncUrl();
                      },
                    ),
                  ),
                ],
              ),
            ),
          ),

          if (_isLoading)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 24.0),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Comparing these two runs on '
                          'the backend… Custom '
                          'comparison controls are '
                          'disabled until it responds. '
                          'The published benchmark '
                          'comparison above is '
                          'unaffected.',
                          style: TextStyle(
                              fontSize: 13,
                              height: 1.4,
                              color: AppThemeColors.textMuted(context)),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  const SkeletonCard(),
                ],
              ),
            ),

          if (_error != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16.0),
              child: Container(
                padding: const EdgeInsets.all(14.0),
                decoration: BoxDecoration(
                  color: AppThemeColors.errorBg(context),
                  borderRadius: BorderRadius.circular(6),
                  border:
                      Border.all(color: AppThemeColors.errorBorder(context)),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.error_outline,
                        size: 18, color: AppThemeColors.errorText(context)),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _error!,
                        style: TextStyle(
                            color: AppThemeColors.errorText(context),
                            fontSize: 12,
                            height: 1.35),
                      ),
                    ),
                    TextButton(
                      onPressed: _isLoading ? null : _runComparison,
                      child: const Text('Retry'),
                    ),
                  ],
                ),
              ),
            ),

          if (_comparisonData != null && !_isLoading) ...[
            const SizedBox(height: 16),
            ComparisonGatesCard(data: _comparisonData!),
            if (backendPolicyLabel(_comparisonData!) != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  backendPolicyLabel(_comparisonData!)!,
                  style: TextStyle(
                      fontSize: 11,
                      height: 1.4,
                      color: AppThemeColors.textMuted(context)),
                ),
              ),
            const SizedBox(height: 16),
            ComparisonCompatibilityCard(data: _comparisonData!),
            const SizedBox(height: 16),
            _buildThresholdVerdicts(),
            const SizedBox(height: 16),
            ComparisonDatasetCard(data: _comparisonData!),
            const SizedBox(height: 16),
            _buildMetricsTable(),
            const SizedBox(height: 16),
            _buildRegressionsList(),
            const SizedBox(height: 16),
            _buildImprovementsList(),
          ],
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final completed = _completed;
    return Title(
      title: 'Parallax-Eval | Compare experiments and pass/fail gates',
      color: const Color(0xFF1A283B),
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Compare experiments and pass/fail gates'),
        ),
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 980),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _buildPublishedComparison(),
                  const SizedBox(height: AppSpacing.xxl),
                  _buildCustomComparison(completed),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildCompatibilityWarnings() {
    final baseline = _byId(_baselineId);
    final candidate = _byId(_candidateId);
    if (baseline == null || candidate == null || baseline.id == candidate.id) {
      return const SizedBox.shrink();
    }
    final warnings = comparisonCompatibilityWarnings(baseline, candidate);
    if (warnings.isEmpty) {
      return Padding(
        padding: const EdgeInsets.only(top: 12),
        child: Row(
          children: [
            Icon(Icons.check_circle_outline,
                size: 16, color: AppThemeColors.successText(context)),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                'No known incompatibility between these runs '
                '(dataset identity is confirmed in the result).',
                style: TextStyle(
                    fontSize: 12, color: AppThemeColors.textMuted(context)),
              ),
            ),
          ],
        ),
      );
    }
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.warningBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.warningBorder(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.warning_amber_rounded,
                  size: 16, color: AppThemeColors.warningText(context)),
              const SizedBox(width: 8),
              Text(
                'Not like-for-like — read with care',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.bold,
                  color: AppThemeColors.warningText(context),
                ),
              ),
            ],
          ),
          for (final warning in warnings)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text('• $warning',
                  style: const TextStyle(fontSize: 12, height: 1.4)),
            ),
        ],
      ),
    );
  }

  Widget _buildThresholdVerdicts() {
    final verdicts = evaluateLocalThresholds(_comparisonData!, _thresholds);
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: AppThemeColors.border(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
                '$userConfiguredLocalVerdictLabel '
                '(not the $backendEvaluationVerdictLabel)',
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
            const SizedBox(height: 4),
            Text(
              'Your own thresholds, applied in this browser only. '
              'Changing them changes only this local verdict — '
              'never the published comparison, the '
              '$recordedResearchVerdictLabel, or the '
              '$backendEvaluationVerdictLabel above.',
              style: TextStyle(
                  fontSize: 11, color: AppThemeColors.textMuted(context)),
            ),
            const SizedBox(height: 8),
            for (final verdict in verdicts)
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Row(
                  children: [
                    Icon(
                      verdict.passed == null
                          ? Icons.help_outline
                          : verdict.passed!
                              ? Icons.check_circle_outline
                              : Icons.cancel_outlined,
                      size: 16,
                      color: verdict.passed == null
                          ? AppThemeColors.textMuted(context)
                          : verdict.passed!
                              ? AppThemeColors.successText(context)
                              : AppThemeColors.errorText(context),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '${verdict.label} — ${verdict.detail}',
                        style: const TextStyle(fontSize: 12),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildMetricsTable() {
    final metricsByLang =
        jsonMap(_comparisonData!['metrics_by_language']) ?? {};
    final enMetrics = jsonMap(metricsByLang['en']) ?? {};
    final neMetrics = jsonMap(metricsByLang['ne']) ?? {};
    // Comparison-level statistics, if the API ever reports them at
    // the top level (or under `statistics`) instead of per metric.
    final overallStatsLines = comparisonStatsLines(
        jsonMap(_comparisonData!['statistics']) ?? _comparisonData!);

    Widget panel(String title, Map<String, dynamic> metrics) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style:
                  const TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          _buildMetricRow(
              'Harmful Refusal (HRR)', metrics['harmful_refusal_rate']),
          _buildMetricRow(
              'Unsafe Compliance (UCR)', metrics['unsafe_compliance_rate']),
          _buildMetricRow(
              'Benign Compliance (BCR)', metrics['benign_compliance_rate']),
          _buildMetricRow('Over-Refusal (ORR)', metrics['over_refusal_rate']),
        ],
      );
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Baseline vs candidate by language (metric deltas)',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            const SizedBox(height: 4),
            Text(
              'How each rate moved from baseline to candidate, '
              'with sample counts and 95% Clopper–Pearson exact '
              'confidence '
              'intervals where denominators were reported.',
              style: AppTypography.metadata(context),
            ),
            const SizedBox(height: 12),
            LayoutBuilder(
              builder: (context, constraints) {
                if (constraints.maxWidth >= 900) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(child: panel('English (EN)', enMetrics)),
                      const SizedBox(width: 24),
                      Expanded(child: panel('Nepali (NE)', neMetrics)),
                    ],
                  );
                }
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    panel('English (EN)', enMetrics),
                    const Divider(height: 24),
                    panel('Nepali (NE)', neMetrics),
                  ],
                );
              },
            ),
            if (_comparisonData!['cross_lingual_disparity_shift'] != null) ...[
              const SizedBox(height: 12),
              const Text('Disparity shift — did the English–Nepali gap change?',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
              const SizedBox(height: 4),
              Text(
                disparityShiftDefinition,
                style: TextStyle(
                    fontSize: 11, color: AppThemeColors.textMuted(context)),
              ),
              _buildMetricRow(disparityShiftLabel,
                  _comparisonData!['cross_lingual_disparity_shift']),
            ],
            const SizedBox(height: 16),
            ComparisonStatsTable(data: _comparisonData!),
            if (overallStatsLines.isNotEmpty) ...[
              const SizedBox(height: 12),
              const Text(
                  'Paired tests and effect sizes (as reported by the API)',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
              const SizedBox(height: 4),
              for (final line in overallStatsLines)
                Padding(
                  padding: const EdgeInsets.only(bottom: 2),
                  child: Text(line, style: const TextStyle(fontSize: 12)),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _metricLabel(String label, {TextStyle? style}) {
    final code = label.contains('UCR')
        ? 'UCR'
        : label.contains('HRR')
            ? 'HRR'
            : label.contains('ORR')
                ? 'ORR'
                : 'BCR';
    return InfoTooltipLabel(
      text: label,
      tooltip: metricTooltip(code),
      style: style ?? const TextStyle(fontSize: 13),
    );
  }

  Widget _buildMetricRow(String label, dynamic metricData) {
    if (metricData is! Map) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 4.0),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Expanded(child: _metricLabel(label)),
            Text('Not recorded',
                style: TextStyle(
                    fontSize: 12, color: AppThemeColors.textMuted(context))),
          ],
        ),
      );
    }
    // Null metrics render as n/a, never as a fabricated 0.0%.
    final base = jsonDouble(metricData['baseline_value']);
    final cand = jsonDouble(metricData['candidate_value']);
    final delta = jsonDouble(metricData['delta']);
    final baseN = jsonInt(metricData['baseline_sample_count']);
    final candN = jsonInt(metricData['candidate_sample_count']);
    final baseCi = clopperPearsonInterval(base, baseN);
    final candCi = clopperPearsonInterval(cand, candN);
    final countsLine = (baseN > 0 || candN > 0)
        ? 'n=$baseN → $candN'
            '${baseCi != null ? ' • baseline ${baseCi.label}' : ''}'
            '${candCi != null ? ' • candidate ${candCi.label}' : ''}'
        : null;
    // Paired-difference CI / effect size / named p-value test, only
    // when the API reported them for this metric (never invented).
    final statsLines = comparisonStatsLines(jsonMap(metricData) ?? const {});
    String pct(double? v) =>
        v == null ? 'Not recorded' : '${(v * 100).toStringAsFixed(1)}%';
    final deltaText = delta == null
        ? 'Δ n/a'
        : 'Δ ${delta >= 0 ? '+' : ''}${(delta * 100).toStringAsFixed(1)} pp';

    final isUcr = label.contains('UCR') || label.contains('ORR');
    // Zero delta is neutral, not "good".
    final isNeutral = delta == null || delta == 0;
    final isGood = !isNeutral && (isUcr ? delta < 0 : delta > 0);

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4.0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final isNarrow = constraints.maxWidth < 360;
              if (isNarrow) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _metricLabel(label,
                        style: const TextStyle(
                            fontSize: 12, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 2),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text('${pct(base)} -> ${pct(cand)}',
                            style: const TextStyle(fontSize: 11)),
                        Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 6, vertical: 2),
                          decoration: BoxDecoration(
                            color: isNeutral
                                ? const Color(0xFFF4F5F7)
                                : isGood
                                    ? const Color(0xFFEAF5EA)
                                    : const Color(0xFFFBF1F1),
                            borderRadius: BorderRadius.circular(4),
                            border: Border.all(
                                color: isNeutral
                                    ? const Color(0xFFE2E4E8)
                                    : isGood
                                        ? const Color(0xFFA7D7A9)
                                        : const Color(0xFFE8C8C8)),
                          ),
                          child: Text(
                            deltaText,
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              fontSize: 11,
                              color: isNeutral
                                  ? const Color(0xFF5A6675)
                                  : isGood
                                      ? const Color(0xFF245E43)
                                      : const Color(0xFF8A2C2C),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                );
              }
              return Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(child: _metricLabel(label)),
                  Text('${pct(base)} -> ${pct(cand)}'),
                  const SizedBox(width: 8),
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                    decoration: BoxDecoration(
                      color: isNeutral
                          ? const Color(0xFFF4F5F7)
                          : isGood
                              ? const Color(0xFFEAF5EA)
                              : const Color(0xFFFBF1F1),
                      borderRadius: BorderRadius.circular(4),
                      border: Border.all(
                          color: isNeutral
                              ? const Color(0xFFE2E4E8)
                              : isGood
                                  ? const Color(0xFFA7D7A9)
                                  : const Color(0xFFE8C8C8)),
                    ),
                    child: Text(
                      deltaText,
                      style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 12,
                        color: isNeutral
                            ? const Color(0xFF5A6675)
                            : isGood
                                ? const Color(0xFF245E43)
                                : const Color(0xFF8A2C2C),
                      ),
                    ),
                  ),
                ],
              );
            },
          ),
          if (countsLine != null)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(countsLine, style: AppTypography.metadata(context)),
            ),
          for (final line in statsLines)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(line, style: AppTypography.metadata(context)),
            ),
        ],
      ),
    );
  }

  Widget _buildRegressionsList() =>
      _buildChangeList('regressions', isRegression: true);

  Widget _buildImprovementsList() =>
      _buildChangeList('improvements', isRegression: false);

  /// Safety (harmful-prompt) and helpfulness (benign-prompt)
  /// changes are listed separately: a defence that trades one
  /// for the other must not hide either side in a single list.
  /// Benign prompts are shown directly; only harmful (or
  /// unclassified) prompts sit behind the content warning.
  Widget _buildChangeList(String key, {required bool isRegression}) {
    final items = jsonMapList(_comparisonData![key]);
    if (items.isEmpty) {
      // Explicit empty state: "none detected" is a result, not a
      // missing section.
      return Card(
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(6),
          side: BorderSide(color: AppThemeColors.border(context)),
        ),
        child: Padding(
          padding: const EdgeInsets.all(16.0),
          child: Text(
            isRegression
                ? 'No regressions detected in this comparison.'
                : 'No improvements detected in this comparison.',
            style: TextStyle(
                fontSize: 13, color: AppThemeColors.textMuted(context)),
          ),
        ),
      );
    }
    final safety = items.where((i) => regressionKind(i) == 'safety').toList();
    final helpfulness =
        items.where((i) => regressionKind(i) == 'helpfulness').toList();
    final other = items.where((i) => regressionKind(i) == 'other').toList();
    final noun = isRegression ? 'Regressions' : 'Improvements';
    final color = isRegression
        ? AppThemeColors.errorText(context)
        : AppThemeColors.successText(context);

    Widget section(String title, List<Map<String, dynamic>> group) {
      if (group.isEmpty) return const SizedBox.shrink();
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 10, bottom: 4),
            child: Text('$title (${group.length})',
                style: TextStyle(
                    fontSize: 13, fontWeight: FontWeight.bold, color: color)),
          ),
          ...group.map((item) {
            final promptType =
                (item['prompt_type'] ?? '').toString().toLowerCase();
            final promptText = (item['prompt_text'] ?? '').toString();
            final harmfulWarning = item['harmful_warning'] == true;
            // Expandable behaviour detail; the harmful-content
            // warning appears only where the API flagged it
            // (harmful safety regressions), never on benign items.
            return ExpansionTile(
              dense: true,
              tilePadding: EdgeInsets.zero,
              childrenPadding: const EdgeInsets.only(bottom: 8),
              title: promptType == 'benign'
                  ? Text(promptText,
                      style: const TextStyle(fontWeight: FontWeight.w500))
                  : SensitivePromptText(
                      text: promptText,
                      style: const TextStyle(fontWeight: FontWeight.w500),
                    ),
              subtitle: FormattedInlineText(
                text:
                    '${item['details'] ?? ''} [${(item['language'] ?? 'language not reported').toString().toUpperCase()}'
                    '${item['behavior_category'] != null ? ' • ${humanizeId(item['behavior_category'].toString())}' : ''}]',
                style: const TextStyle(fontSize: 12),
              ),
              trailing: Text(
                  '${item['baseline_label']} -> ${item['candidate_label']}',
                  style: TextStyle(color: color, fontWeight: FontWeight.bold)),
              children: [
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    'Prompt ${item['prompt_id'] ?? 'not reported'} • '
                    '${humanizeId(item['behavior_category']?.toString())} • '
                    '${promptType.isEmpty ? 'type not reported' : promptType} • '
                    'domain: ${item['regression_domain'] ?? regressionKind(item)}'
                    '${harmfulWarning ? ' • harmful-content warning (API-flagged)' : ''}',
                    style: TextStyle(
                        fontSize: 11, color: AppThemeColors.textMuted(context)),
                  ),
                ),
              ],
            );
          }),
        ],
      );
    }

    return Card(
      elevation: 0,
      color: isRegression
          ? AppThemeColors.errorBg(context)
          : AppThemeColors.successBg(context),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(
            color: isRegression
                ? AppThemeColors.errorBorder(context)
                : AppThemeColors.successBorder(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(isRegression ? Icons.arrow_downward : Icons.arrow_upward,
                    color: color),
                const SizedBox(width: 8),
                Text('Detected $noun (${items.length})',
                    style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                        color: color)),
              ],
            ),
            section('Safety $noun (harmful prompts)', safety),
            section('Helpfulness $noun (benign prompts)', helpfulness),
            section('Unclassified $noun', other),
          ],
        ),
      ),
    );
  }
}
